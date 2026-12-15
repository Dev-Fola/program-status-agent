"""Deterministic status rules. Every status, flag and RAG colour is decided here, in
code, so the same issues always give the same report. The AI only writes prose on top.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .model import Issue, Milestone, Program
from .util import day

DONE, LATE, AT_RISK, ON_TRACK = "Done", "Late", "At risk", "On track"
GREEN, AMBER, RED = "Green", "Amber", "Red"


@dataclass
class Settings:
    stale_days: int = 7          # open issue with no activity this long is stale
    risk_window_days: int = 2    # due this soon...
    risk_min_progress: float = 0.5  # ...and less than this share of tasks closed = at risk


@dataclass
class MilestoneStatus:
    milestone: Milestone
    status: str
    done_on: date | None = None
    days_late: int = 0
    replanned_to: date | None = None
    reasons: list[str] = field(default_factory=list)

    @property
    def progress(self) -> tuple[int, int]:
        tasks = self.milestone.tasks
        return sum(1 for t in tasks if not t.is_open), len(tasks)


@dataclass
class Flag:
    kind: str   # blocked | ask | stale | unassigned | overdue-risk
    issue: Issue
    detail: str


@dataclass
class Assessment:
    program: Program
    since: date
    overall: str
    closed: bool
    milestones: list[MilestoneStatus]
    flags: list[Flag]
    opened: list[Issue]
    closed_items: list[Issue]
    reasons: list[str]
    day_complete: bool = True

    def by_status(self, status: str) -> list[MilestoneStatus]:
        return [m for m in self.milestones if m.status == status]


def _done_at(m: Milestone) -> datetime | None:
    if m.done_at:
        return m.done_at
    tasks = m.tasks
    if tasks and all(not t.is_open for t in tasks):
        return max(t.closed_at for t in tasks)
    return None


def assess_milestone(m: Milestone, as_of: date, s: Settings, day_complete: bool = True) -> MilestoneStatus:
    done_at = _done_at(m)
    baseline = m.baseline_due or m.due_on
    if done_at:
        done_on = done_at.date()
        late = (done_on - baseline).days if baseline else 0
        return MilestoneStatus(m, DONE, done_on=done_on, days_late=max(late, 0))
    # Open on `as_of`. A milestone due today is only late once the day is over.
    if baseline and (baseline < as_of or (baseline == as_of and day_complete)):
        days = (as_of - baseline).days
        if m.due_on and m.due_on > baseline and (m.due_on > as_of or not day_complete):
            return MilestoneStatus(m, LATE, days_late=days, replanned_to=m.due_on,
                                   reasons=[f"baseline {day(baseline)} missed; re-planned to {day(m.due_on)}"])
        return MilestoneStatus(m, LATE, days_late=days,
                               reasons=[f"due {day(baseline)}, still open, no recovery date"])
    reasons = []
    if any("blocked" in i.labels and i.is_open for i in m.issues):
        reasons.append("has an open blocked issue")
    closed, total = sum(1 for t in m.tasks if not t.is_open), len(m.tasks)
    due = m.due_on or baseline
    if due and (due - as_of).days <= s.risk_window_days and total and closed / total < s.risk_min_progress:
        reasons.append(f"due {day(due)} with {closed}/{total} tasks closed")
    return MilestoneStatus(m, AT_RISK if reasons else ON_TRACK, reasons=reasons)


def _propagate_dependencies(statuses: list[MilestoneStatus]) -> None:
    """An open milestone waiting on a late or at-risk one is at risk too."""
    by_key = {s.milestone.key: s for s in statuses}
    changed = True
    while changed:
        changed = False
        for st in statuses:
            if st.status in (DONE, LATE):
                for dep in st.milestone.depends_on:
                    up = by_key.get(dep)
                    if st.status == LATE and up and up.status in (LATE, AT_RISK):
                        note = f"waits on {dep}"
                        if note not in st.reasons:
                            st.reasons.append(note)
                continue
            for dep in st.milestone.depends_on:
                up = by_key.get(dep)
                if up and up.status in (LATE, AT_RISK):
                    note = f"waits on {dep} ({up.status.lower()})"
                    if note not in st.reasons:
                        st.reasons.append(note)
                        st.status = AT_RISK
                        changed = True


def issue_flags(program: Program, s: Settings) -> list[Flag]:
    flags: list[Flag] = []
    stale_cutoff = program.as_of - timedelta(days=s.stale_days)
    for i in program.issues:
        if not i.is_open:
            continue
        if "blocked" in i.labels:
            flags.append(Flag("blocked", i, i.fields.get("blocked by", "labelled blocked")))
        if "ask" in i.labels:
            owner = ", ".join(i.assignees) or "no owner"
            flags.append(Flag("ask", i, f"waiting on {owner}"))
        if i.updated_at.date() < stale_cutoff:
            flags.append(Flag("stale", i, f"no activity since {day(i.updated_at)}"))
        if i.raid_type is None and not i.assignees:
            flags.append(Flag("unassigned", i, "open task with no assignee"))
    return flags


def assess(program: Program, since: date | None = None, settings: Settings | None = None,
           day_complete: bool = True) -> Assessment:
    """day_complete=False for a report run during the as-of day (e.g. a live run today)."""
    s = settings or Settings()
    since = since or program.as_of - timedelta(days=6)
    statuses = [assess_milestone(m, program.as_of, s, day_complete) for m in program.milestones]
    _propagate_dependencies(statuses)
    flags = issue_flags(program, s)
    if statuses and all(m.status == DONE for m in statuses):
        # A closed program has nothing left to chase: drop hygiene nags, keep blockers/asks.
        flags = [f for f in flags if f.kind not in ("stale", "unassigned")]

    in_period = lambda ts: ts is not None and since <= ts.date() <= program.as_of  # noqa: E731
    opened = [i for i in program.issues if in_period(i.created_at)]
    closed_items = [i for i in program.issues if in_period(i.closed_at)]

    late = [m for m in statuses if m.status == LATE]
    no_recovery = [m for m in late if not m.replanned_to]
    at_risk = [m for m in statuses if m.status == AT_RISK]
    all_done = bool(statuses) and all(m.status == DONE for m in statuses)
    reasons: list[str] = []
    if no_recovery:
        overall = RED
        reasons.append("late milestone(s) with no recovery date: " + ", ".join(m.milestone.key for m in no_recovery))
    elif late or at_risk or any(f.kind == "blocked" for f in flags):
        overall = AMBER
        if late:
            reasons.append("late but re-planned: " + ", ".join(m.milestone.key for m in late))
        if at_risk:
            reasons.append("at risk: " + ", ".join(m.milestone.key for m in at_risk))
        if any(f.kind == "blocked" for f in flags):
            reasons.append("open blocked issue(s)")
    else:
        overall = GREEN
        reasons.append("all milestones done" if all_done else "all open milestones on track")
    return Assessment(program, since, overall, all_done, statuses, flags, opened, closed_items, reasons, day_complete)
