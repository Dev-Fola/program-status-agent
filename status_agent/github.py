"""Export a GitHub repo's milestones and issues to a snapshot (stdlib only, no SDK).

Needs a token in GITHUB_TOKEN (the default token inside GitHub Actions is enough for
the repo the workflow runs in). Pull requests are skipped.
"""
from __future__ import annotations

import json
import os
import urllib.request
from typing import Callable

API = "https://api.github.com"
Getter = Callable[[str], list | dict]


def _get_factory(token: str) -> Getter:
    def get(url: str):
        req = urllib.request.Request(url, headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "program-status-agent",
        })
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())
    return get


def _paged(get: Getter, url: str) -> list:
    out, page = [], 1
    sep = "&" if "?" in url else "?"
    while True:
        batch = get(f"{url}{sep}per_page=100&page={page}")
        out.extend(batch)
        if len(batch) < 100:
            return out
        page += 1


def export(repo: str, get: Getter | None = None, program: str | None = None) -> dict:
    get = get or _get_factory(os.environ["GITHUB_TOKEN"])
    base = f"{API}/repos/{repo}"
    milestones = [{
        "number": m["number"], "title": m["title"], "description": m.get("description") or "",
        "due_on": m.get("due_on"), "created_at": m["created_at"], "closed_at": m.get("closed_at"),
    } for m in _paged(get, f"{base}/milestones?state=all")]

    issues = []
    for i in _paged(get, f"{base}/issues?state=all"):
        if "pull_request" in i:
            continue
        n = i["number"]
        events = _paged(get, f"{base}/issues/{n}/events")
        label_events = [{"at": e["created_at"], "action": e["event"], "label": e["label"]["name"]}
                        for e in events if e["event"] in ("labeled", "unlabeled") and e.get("label")]
        comments = _paged(get, f"{base}/issues/{n}/comments") if i.get("comments") else []
        issues.append({
            "number": n, "title": i["title"], "body": i.get("body") or "",
            "labels": [l["name"] for l in i.get("labels", [])],
            # Issues created with labels attached produce 'labeled' events, so the
            # history is complete; fall back to current labels if there are none.
            **({"label_events": label_events} if label_events else {}),
            "milestone": (i.get("milestone") or {}).get("number"),
            "assignees": [a["login"] for a in i.get("assignees", [])],
            "created_at": i["created_at"], "closed_at": i.get("closed_at"),
            "html_url": i.get("html_url", ""),
            "comments": [{"created_at": c["created_at"], "body": c.get("body") or ""} for c in comments],
        })
    return {"program": program or repo, "repo": repo, "milestones": milestones, "issues": issues}
