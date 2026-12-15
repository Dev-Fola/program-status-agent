from datetime import date
from pathlib import Path

import pytest

from status_agent import github
from status_agent.model import load_snapshot, view_as_of
from status_agent.render import raid_log, status_report
from status_agent.rules import AMBER, AT_RISK, DONE, GREEN, LATE, ON_TRACK, RED, Settings, assess
from status_agent.summary import Summary, check_summary, facts, summarize

DEMO = Path(__file__).resolve().parent.parent / "demo" / "eval-program.json"


def ms(n, key, due, depends="—", closed=None, **extra):
    return {"number": n, "title": f"Milestone {key}", "due_on": due, "created_at": "2026-11-01T00:00:00Z",
            "closed_at": closed, "description": f"Key: {key}\nDepends on: {depends}", **extra}


def issue(n, milestone=None, created="2026-11-02T10:00:00Z", closed=None, labels=(), body="", **extra):
    return {"number": n, "title": f"Issue {n}", "milestone": milestone, "assignees": ["me"], "created_at": created,
            "closed_at": closed, "labels": list(labels), "body": body, **extra}


def snap(milestones, issues):
    return {"program": "Test", "repo": "o/r", "milestones": milestones, "issues": issues}


# ---- as-of view -----------------------------------------------------------

def test_as_of_hides_the_future():
    s = snap([ms(1, "M1", "2026-11-10")], [
        issue(1, 1, closed="2026-11-06T12:00:00Z"),
        issue(2, 1, created="2026-11-07T09:00:00Z"),
        issue(3, 1, body="Outcome: Open",
              comments=[{"created_at": "2026-11-04T09:00:00Z", "body": "Outcome: Happened"},
                        {"created_at": "2026-11-08T09:00:00Z", "body": "Outcome: Closed out"}]),
        issue(4, labels=["risk", "blocked"], label_events=[
            {"at": "2026-11-02T10:00:00Z", "action": "labeled", "label": "risk"},
            {"at": "2026-11-03T10:00:00Z", "action": "labeled", "label": "blocked"},
            {"at": "2026-11-06T10:00:00Z", "action": "unlabeled", "label": "blocked"}]),
    ])
    p = view_as_of(s, date(2026, 11, 5))
    by = {i.number: i for i in p.issues}
    assert set(by) == {1, 3, 4}                       # #2 not created yet
    assert by[1].is_open                              # closed on the 6th
    assert by[3].fields["outcome"] == "Happened"      # later comment not seen yet
    assert by[4].labels == {"risk", "blocked"}
    later = {i.number: i for i in view_as_of(s, date(2026, 11, 6)).issues}
    assert later[4].labels == {"risk"}


def test_due_date_history_replays():
    m = ms(1, "M1", "2026-11-20", description="Key: M1\nBaseline due: 2026-11-10",
           due_on_history=[{"at": "2026-11-09T12:00:00Z", "due_on": "2026-11-20"}])
    s = snap([m], [])
    assert view_as_of(s, date(2026, 11, 8)).milestones[0].due_on == date(2026, 11, 10)
    later = view_as_of(s, date(2026, 11, 9)).milestones[0]
    assert later.due_on == date(2026, 11, 20) and later.baseline_due == date(2026, 11, 10)


# ---- rules ----------------------------------------------------------------

def statuses(s, as_of, **kw):
    a = assess(view_as_of(s, as_of), **kw)
    return a, {m.milestone.key: m for m in a.milestones}


def test_done_late_counts_days_against_baseline():
    s = snap([ms(1, "M1", "2026-11-10")], [issue(1, 1, closed="2026-11-12T08:00:00Z")])
    a, st = statuses(s, date(2026, 11, 15))
    assert st["M1"].status == DONE and st["M1"].days_late == 2
    assert a.overall == GREEN and a.closed


def test_late_without_recovery_date_is_red():
    s = snap([ms(1, "M1", "2026-11-10")], [issue(1, 1)])
    a, st = statuses(s, date(2026, 11, 10))  # due today, open at end of day
    assert st["M1"].status == LATE and st["M1"].replanned_to is None
    assert a.overall == RED


def test_late_but_replanned_is_amber_and_dependants_noted():
    m1 = ms(1, "M1", "2026-11-20", description="Key: M1\nBaseline due: 2026-11-10")
    s = snap([m1, ms(2, "M2", "2026-11-30", depends="M1")], [issue(1, 1), issue(2, 2)])
    a, st = statuses(s, date(2026, 11, 12))
    assert st["M1"].status == LATE and st["M1"].replanned_to == date(2026, 11, 20)
    assert st["M2"].status == AT_RISK and "waits on M1 (late)" in st["M2"].reasons
    assert a.overall == AMBER


def test_blocked_issue_and_low_progress_mean_at_risk():
    s = snap([ms(1, "M1", "2026-11-30"), ms(2, "M2", "2026-11-13"), ms(3, "M3", "2026-12-30")],
             [issue(1, 1, labels=["blocked"]), issue(2, 2), issue(3, 2), issue(4, 3)])
    a, st = statuses(s, date(2026, 11, 12))
    assert st["M1"].status == AT_RISK and "blocked" in st["M1"].reasons[0]
    assert st["M2"].status == AT_RISK and "0/2" in st["M2"].reasons[0]
    assert st["M3"].status == ON_TRACK
    assert a.overall == AMBER


def test_hygiene_flags():
    s = snap([ms(1, "M1", "2026-12-30")], [
        issue(1, 1, created="2026-11-01T00:00:00Z"),
        issue(2, 1, created="2026-11-20T00:00:00Z", assignees=[]),
        issue(3, labels=["ask"], created="2026-11-20T00:00:00Z"),
    ])
    a = assess(view_as_of(s, date(2026, 11, 21)), settings=Settings(stale_days=7))
    kinds = {(f.kind, f.issue.number) for f in a.flags}
    assert ("stale", 1) in kinds and ("unassigned", 2) in kinds and ("ask", 3) in kinds
    assert ("stale", 2) not in kinds


# ---- summary guard ---------------------------------------------------------

@pytest.fixture
def demo_dec1():
    return assess(view_as_of(load_snapshot(DEMO), date(2026, 12, 1)), since=date(2026, 11, 30))


def fake_reply(text):
    return lambda payload, key: {"choices": [{"message": {"content": text}}]}


def test_no_key_uses_template(demo_dec1, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    s = summarize(demo_dec1)
    assert s.source == "template" and "no GROQ_API_KEY" in s.note


def test_good_ai_summary_is_used(demo_dec1, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    text = "Overall Amber. 3 of 6 milestones are done; M4, M5 and M6 slipped from Dec 1 to Dec 3."
    s = summarize(demo_dec1, post=fake_reply(text))
    assert s.text == text and "checked" in s.source


@pytest.mark.parametrize("text, why", [
    ("Overall Amber. 97 percent of the work is done.", "numbers"),
    ("Overall Green. Things are fine.", "colour"),
    ("Overall Amber, trending Red.", "colour"),
])
def test_bad_ai_summary_falls_back(demo_dec1, monkeypatch, text, why):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    s = summarize(demo_dec1, post=fake_reply(text))
    assert s.source == "template" and why in s.note


def test_api_error_falls_back(demo_dec1, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    def boom(payload, key):
        raise TimeoutError
    s = summarize(demo_dec1, post=boom)
    assert s.source == "template" and "TimeoutError" in s.note


def test_check_summary_accepts_numbers_from_facts(demo_dec1):
    f = facts(demo_dec1)
    assert check_summary("Overall Amber. 3 of 6 done, re-planned to Dec 3.", f) is None


# ---- demo: regenerate the hand-written Dec 1 and Dec 3 reports -------------

def test_demo_dec1_matches_hand_written_report(demo_dec1):
    st = {m.milestone.key: m for m in demo_dec1.milestones}
    assert demo_dec1.overall == AMBER                        # hand-written: Amber
    assert [st[k].status for k in ("M1", "M2", "M3")] == [DONE] * 3
    assert st["M4"].status == LATE and st["M4"].replanned_to == date(2026, 12, 3)  # "was Dec 1, now Dec 3"
    assert any(f.kind == "ask" and "Groq" in f.issue.title for f in demo_dec1.flags)  # the Groq key ask
    decisions = [i.fields["id"] for i in demo_dec1.closed_items if i.raid_type == "decision"]
    assert "D2" in decisions


def test_demo_dec3_matches_hand_written_report():
    a = assess(view_as_of(load_snapshot(DEMO), date(2026, 12, 3)), since=date(2026, 12, 2))
    assert a.overall == GREEN and a.closed                   # hand-written: Green, program closed
    late = {m.milestone.key: m.days_late for m in a.milestones if m.days_late}
    assert late == {"M3": 1, "M4": 2, "M5": 2, "M6": 2}
    open_risks = sorted(i.fields["id"] for i in a.program.issues if i.raid_type == "risk" and i.is_open)
    assert open_risks == ["R5", "R6"]                        # "Open risks carried forward"


def test_render_outputs(demo_dec1):
    report = status_report(demo_dec1, Summary("x", "template"))
    assert "Overall: 🟠 Amber" in report and "Late: was Dec 1, now Dec 3" in report
    raid = raid_log(demo_dec1)
    assert "| R5 #" in raid and "R6" not in raid             # R6 was logged on Dec 3


# ---- GitHub export ---------------------------------------------------------

def test_export_shapes_api_data():
    calls = []
    pages = {
        "milestones": [{"number": 1, "title": "M", "description": "Key: M1", "due_on": "2026-12-07T08:00:00Z",
                        "created_at": "2026-12-01T00:00:00Z", "closed_at": None}],
        "issues": [
            {"number": 1, "title": "Task", "body": "", "labels": [{"name": "ask"}], "milestone": {"number": 1},
             "assignees": [{"login": "me"}], "created_at": "2026-12-01T00:00:00Z", "closed_at": None,
             "comments": 1, "html_url": "u"},
            {"number": 2, "title": "PR", "pull_request": {}, "created_at": "2026-12-01T00:00:00Z"},
        ],
        "issues/1/events": [{"event": "labeled", "created_at": "2026-12-01T00:00:00Z", "label": {"name": "ask"}},
                            {"event": "assigned", "created_at": "2026-12-01T00:00:00Z"}],
        "issues/1/comments": [{"created_at": "2026-12-02T00:00:00Z", "body": "Resolution: done"}],
    }

    def get(url):
        calls.append(url)
        path = url.split("/repos/o/r/")[1].split("?")[0]
        return pages[path] if "page=1" in url else []

    out = github.export("o/r", get=get)
    assert [i["number"] for i in out["issues"]] == [1]
    i = out["issues"][0]
    assert i["label_events"] == [{"at": "2026-12-01T00:00:00Z", "action": "labeled", "label": "ask"}]
    assert i["milestone"] == 1 and i["comments"][0]["body"] == "Resolution: done"
    p = view_as_of(out, date(2026, 12, 3))
    assert p.milestones[0].due_on == date(2026, 12, 7) and p.issues[0].fields["resolution"] == "done"


def test_due_today_is_not_late_until_the_day_ends():
    s = snap([ms(1, "M1", "2026-11-10")], [issue(1, 1), issue(2, 1, closed="2026-11-09T00:00:00Z")])
    _, during = statuses(s, date(2026, 11, 10), day_complete=False)
    _, after = statuses(s, date(2026, 11, 10), day_complete=True)
    assert during["M1"].status == ON_TRACK and after["M1"].status == LATE


def test_closed_program_has_no_stale_nags():
    s = snap([ms(1, "M1", "2026-11-10")], [
        issue(1, 1, closed="2026-11-09T00:00:00Z"),
        issue(2, labels=["risk"], created="2026-11-01T00:00:00Z"),
    ])
    a = assess(view_as_of(s, date(2026, 12, 1)))
    assert a.closed and not [f for f in a.flags if f.kind == "stale"]
    open_prog = snap([ms(1, "M1", "2026-12-30")], [issue(1, 1), issue(2, labels=["risk"], created="2026-11-01T00:00:00Z")])
    assert any(f.kind == "stale" for f in assess(view_as_of(open_prog, date(2026, 12, 1))).flags)
