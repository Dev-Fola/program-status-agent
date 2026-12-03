"""Snapshot model: a program's milestones and issues, viewable as of any date.

A snapshot is plain JSON in the shape GitHub's REST API returns (trimmed), so the
same code reads a live export or a hand-built demo file. `view_as_of` replays the
history in the snapshot (closes, label changes, comments, due-date changes) up to a
cutoff, so a report for a past date only sees what was known on that date.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

RAID_LABELS = ("risk", "assumption", "issue", "decision")
FIELD_RE = re.compile(r"^\s*([A-Za-z][A-Za-z ]{0,30}):\s*(.+?)\s*$")


def parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    if len(value) == 10:  # plain date
        return datetime.combine(date.fromisoformat(value), time(0), timezone.utc)
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def parse_date(value: str | None) -> date | None:
    if not value:
        return None
    return date.fromisoformat(value[:10])


def end_of_day(d: date) -> datetime:
    """Reports are 'as of end of day' in UTC."""
    return datetime.combine(d + timedelta(days=1), time(0), timezone.utc)


def parse_fields(text: str | None) -> dict[str, str]:
    """Read `Key: value` lines (e.g. 'Mitigation: cache responses') from a body or comment."""
    fields: dict[str, str] = {}
    for line in (text or "").splitlines():
        m = FIELD_RE.match(line)
        if m:
            fields[m.group(1).strip().lower()] = m.group(2)
    return fields


@dataclass
class Issue:
    number: int
    title: str
    labels: set[str]
    milestone: int | None
    assignees: list[str]
    created_at: datetime
    closed_at: datetime | None
    updated_at: datetime
    fields: dict[str, str]
    url: str = ""

    @property
    def is_open(self) -> bool:
        return self.closed_at is None

    @property
    def raid_type(self) -> str | None:
        for label in RAID_LABELS:
            if label in self.labels:
                return label
        return None


@dataclass
class Milestone:
    number: int
    title: str
    key: str
    due_on: date | None          # effective due date on the cutoff
    baseline_due: date | None    # the first committed date
    depends_on: list[str]
    done_at: datetime | None     # explicit close of the milestone, if any
    issues: list[Issue] = field(default_factory=list)

    @property
    def tasks(self) -> list[Issue]:
        return [i for i in self.issues if i.raid_type is None]


@dataclass
class Program:
    name: str
    repo: str
    as_of: date
    milestones: list[Milestone]
    issues: list[Issue]

    def milestone_by_key(self, key: str) -> Milestone | None:
        return next((m for m in self.milestones if m.key == key), None)


def load_snapshot(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _labels_as_of(raw: dict, cutoff: datetime) -> set[str]:
    events = raw.get("label_events")
    if events is None:
        return {l.lower() for l in raw.get("labels", [])}
    labels: set[str] = set()
    for ev in sorted(events, key=lambda e: e["at"]):
        if parse_ts(ev["at"]) >= cutoff:
            break
        name = ev["label"].lower()
        if ev["action"] == "labeled":
            labels.add(name)
        else:
            labels.discard(name)
    return labels


def _issue_as_of(raw: dict, cutoff: datetime) -> Issue | None:
    created = parse_ts(raw["created_at"])
    if created >= cutoff:
        return None
    closed = parse_ts(raw.get("closed_at"))
    if closed and closed >= cutoff:
        closed = None
    fields = parse_fields(raw.get("body"))
    touched = [created] + ([closed] if closed else [])
    for c in sorted(raw.get("comments", []), key=lambda c: c["created_at"]):
        at = parse_ts(c["created_at"])
        if at >= cutoff:
            break
        fields.update(parse_fields(c.get("body")))
        touched.append(at)
    for ev in raw.get("label_events", []):
        at = parse_ts(ev["at"])
        if at < cutoff:
            touched.append(at)
    return Issue(
        number=raw["number"],
        title=raw["title"],
        labels=_labels_as_of(raw, cutoff),
        milestone=raw.get("milestone"),
        assignees=list(raw.get("assignees", [])),
        created_at=created,
        closed_at=closed,
        updated_at=max(touched),
        fields=fields,
        url=raw.get("html_url", ""),
    )


def _milestone_as_of(raw: dict, cutoff: datetime) -> Milestone | None:
    created = parse_ts(raw.get("created_at"))
    if created and created >= cutoff:
        return None
    meta = parse_fields(raw.get("description"))
    baseline = parse_date(meta.get("baseline due")) or parse_date(raw.get("due_on"))
    due = parse_date(raw.get("due_on"))
    history = raw.get("due_on_history")
    if history:  # replay due-date changes; before the first change the baseline applies
        due = baseline
        for h in sorted(history, key=lambda h: h["at"]):
            if parse_ts(h["at"]) < cutoff:
                due = parse_date(h["due_on"])
    closed = parse_ts(raw.get("closed_at"))
    if closed and closed >= cutoff:
        closed = None
    deps = [d.strip() for d in re.split(r"[,\s]+", meta.get("depends on", "")) if d.strip() and d.strip() != "—"]
    return Milestone(
        number=raw["number"],
        title=raw["title"],
        key=meta.get("key", f"#{raw['number']}"),
        due_on=due,
        baseline_due=baseline,
        depends_on=deps,
        done_at=closed,
    )


def view_as_of(snapshot: dict, as_of: date) -> Program:
    cutoff = end_of_day(as_of)
    milestones = [m for m in (_milestone_as_of(r, cutoff) for r in snapshot["milestones"]) if m]
    issues = [i for i in (_issue_as_of(r, cutoff) for r in snapshot["issues"]) if i]
    by_number = {m.number: m for m in milestones}
    for issue in issues:
        if issue.milestone in by_number:
            by_number[issue.milestone].issues.append(issue)
    milestones.sort(key=lambda m: (m.baseline_due or date.max, m.number))
    return Program(
        name=snapshot.get("program", snapshot.get("repo", "Program")),
        repo=snapshot.get("repo", ""),
        as_of=as_of,
        milestones=milestones,
        issues=sorted(issues, key=lambda i: i.number),
    )
