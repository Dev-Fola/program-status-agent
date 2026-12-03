"""Create the labels, milestones and issues in program/plan.json in this repo.

Safe to re-run: anything whose title already exists is skipped. Runs in GitHub
Actions with the built-in token (see .github/workflows/seed-plan.yml).

  GITHUB_TOKEN=... GITHUB_REPOSITORY=owner/name python scripts/seed_github.py
"""
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.github.com"


def call(method, path, data=None):
    req = urllib.request.Request(
        f"{API}/repos/{os.environ['GITHUB_REPOSITORY']}{path}", method=method,
        data=json.dumps(data).encode() if data is not None else None,
        headers={"Accept": "application/vnd.github+json", "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
                 "User-Agent": "program-status-agent", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read()
        return json.loads(body) if body else None


def main(plan_path="program/plan.json"):
    plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    owner = os.environ["GITHUB_REPOSITORY"].split("/")[0]

    have_labels = {l["name"] for l in call("GET", "/labels?per_page=100")}
    for name, colour in plan["labels"].items():
        if name not in have_labels:
            call("POST", "/labels", {"name": name, "color": colour})
            print(f"label {name}")

    have_ms = {m["title"]: m["number"] for m in call("GET", "/milestones?state=all&per_page=100")}
    key_to_number = {}
    for m in plan["milestones"]:
        if m["title"] not in have_ms:
            created = call("POST", "/milestones", {
                "title": m["title"], "due_on": f"{m['due']}T12:00:00Z",
                "description": f"Key: {m['key']}\nBaseline due: {m['due']}\nDepends on: {m['depends']}"})
            have_ms[m["title"]] = created["number"]
            print(f"milestone {m['key']}")
        key_to_number[m["key"]] = have_ms[m["title"]]

    have_issues = {i["title"] for i in call("GET", "/issues?state=all&per_page=100")}
    for i in plan["issues"]:
        if i["title"] in have_issues:
            continue
        payload = {"title": i["title"], "body": i.get("body", ""), "labels": i.get("labels", []),
                   "assignees": i.get("assignees", [owner])}
        if i.get("milestone"):
            payload["milestone"] = key_to_number[i["milestone"]]
        created = call("POST", "/issues", payload)
        if i.get("state") == "closed":
            call("PATCH", f"/issues/{created['number']}", {"state": "closed"})
        print(f"issue #{created['number']} {i['title']}")


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except urllib.error.HTTPError as e:
        sys.exit(f"GitHub API error {e.code}: {e.read().decode()[:500]}")
