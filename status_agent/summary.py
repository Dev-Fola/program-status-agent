"""Executive summary: a fixed template by default, optionally rewritten by an LLM.

The LLM gets only the facts the rules computed and may only rephrase them. Its output
is checked before use: it must state the same overall RAG colour and must not contain
any number that is not in the facts. If either check fails, the template is used and
the report says why. No key, no network, or an API error also falls back to the template.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable

from .rules import AT_RISK, DONE, LATE, Assessment
from .util import day

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_MODEL = "llama-3.3-70b-versatile"
NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


@dataclass
class Summary:
    text: str
    source: str  # "template" | "<model> (checked)"
    note: str = ""


def facts(a: Assessment) -> dict:
    late = a.by_status(LATE)
    return {
        "overall": a.overall,
        "program_closed": a.closed,
        "as_of": day(a.program.as_of),
        "milestones_total": len(a.milestones),
        "milestones_done": len(a.by_status(DONE)),
        "milestones_late": [
            {"key": m.milestone.key, "title": m.milestone.title,
             "baseline": day(m.milestone.baseline_due) if m.milestone.baseline_due else None,
             "replanned_to": day(m.replanned_to) if m.replanned_to else None}
            for m in late
        ],
        "milestones_at_risk": [
            {"key": m.milestone.key, "title": m.milestone.title, "why": m.reasons} for m in a.by_status(AT_RISK)
        ],
        "done_late": [
            {"key": m.milestone.key, "title": m.milestone.title, "days_late": m.days_late, "done": day(m.done_on)}
            for m in a.by_status(DONE) if m.days_late and m.done_on and m.done_on >= a.since
        ],
        "done_this_period": [m.milestone.key for m in a.by_status(DONE) if m.done_on and m.done_on >= a.since],
        "issues_opened_this_period": len(a.opened),
        "issues_closed_this_period": len(a.closed_items),
        "decisions_this_period": [i.title for i in a.closed_items if i.raid_type == "decision"],
        "new_issues_this_period": [i.title for i in a.opened if i.raid_type == "issue"],
        "blocked": [f.issue.title for f in a.flags if f.kind == "blocked"],
        "asks": [f.issue.title for f in a.flags if f.kind == "ask"],
    }


def template_summary(a: Assessment) -> str:
    f = facts(a)
    parts = []
    if f["program_closed"]:
        parts.append(f"All {f['milestones_total']} milestones are done; the program is closed.")
    else:
        parts.append(f"{f['milestones_done']} of {f['milestones_total']} milestones done.")
    if f["done_late"]:
        parts.append("Finished late against baseline: " + "; ".join(
            f"{d['key']} {d['title']} ({d['days_late']} day{'s' * (d['days_late'] != 1)})" for d in f["done_late"]) + ".")
    if f["milestones_late"]:
        parts.append("Late: " + "; ".join(
            f"{m['key']} {m['title']} (baseline {m['baseline']}"
            + (f", re-planned to {m['replanned_to']})" if m["replanned_to"] else ", no recovery date)")
            for m in f["milestones_late"]) + ".")
    if f["milestones_at_risk"]:
        parts.append("At risk: " + "; ".join(
            f"{m['key']} {m['title']} ({', '.join(m['why'])})" for m in f["milestones_at_risk"]) + ".")
    if f["decisions_this_period"]:
        n = len(f["decisions_this_period"])
        parts.append(f"{n} decision{'s' * (n != 1)} logged this period.")
    if f["blocked"] or f["asks"]:
        nb, na = len(f["blocked"]), len(f["asks"])
        parts.append(f"{nb} blocked item{'s' * (nb != 1)} and {na} open ask{'s' * (na != 1)}.")
    return " ".join(parts)


def check_summary(text: str, fact_sheet: dict) -> str | None:
    """Return a reason to reject the text, or None if it passes."""
    allowed = set(NUMBER_RE.findall(json.dumps(fact_sheet)))
    extra = sorted(set(NUMBER_RE.findall(text)) - allowed)
    if extra:
        return f"introduced numbers not in the facts: {', '.join(extra)}"
    colours = {c for c in ("Green", "Amber", "Red") if re.search(rf"\b{c}\b", text, re.I)}
    if fact_sheet["overall"] not in colours or len(colours) > 1:
        return f"overall status must be stated as {fact_sheet['overall']} and no other colour"
    return None


PROMPT = """You write the executive summary of a weekly program status report.
Use ONLY the facts in the JSON below. Do not add causes, numbers, dates or names that are not in it.
Write 2 to 3 plain sentences for a busy executive. Start with "Overall {overall}."
Facts:
{facts}"""


def _groq_post(payload: dict, key: str) -> dict:
    req = urllib.request.Request(
        GROQ_URL, data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                 "User-Agent": "program-status-agent"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read())


def summarize(a: Assessment, use_ai: bool = True,
              post: Callable[[dict, str], dict] | None = None) -> Summary:
    base = template_summary(a)
    key = os.environ.get("GROQ_API_KEY", "")
    if not use_ai:
        return Summary(base, "template")
    if not key:
        return Summary(base, "template", "no GROQ_API_KEY set")
    model = os.environ.get("STATUS_AGENT_MODEL", DEFAULT_MODEL)
    fact_sheet = facts(a)
    payload = {
        "model": model, "temperature": 0,
        "messages": [{"role": "user", "content": PROMPT.format(
            overall=a.overall, facts=json.dumps(fact_sheet, indent=1))}],
    }
    try:
        reply = (post or _groq_post)(payload, key)
        text = reply["choices"][0]["message"]["content"].strip()
    except urllib.error.HTTPError as exc:  # quota, bad key, retired model: never break the report
        detail = exc.read().decode(errors="replace")[:160].replace("\n", " ")
        return Summary(base, "template", f"AI call failed: HTTP {exc.code} {detail}")
    except Exception as exc:  # network or malformed response
        return Summary(base, "template", f"AI call failed ({type(exc).__name__})")
    problem = check_summary(text, fact_sheet)
    if problem:
        return Summary(base, "template", f"AI summary rejected: {problem}")
    return Summary(text, f"{model} (checked against the rule output)")
