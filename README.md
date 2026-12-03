# Program Status Agent

Turns a GitHub repo's **milestones and issues** into a weekly **status report** and **RAID log** (risks, assumptions, issues, decisions), and flags work that is late, at risk, blocked or stale.

Every status and RAG colour is decided by **rules in code**, so the same issues always give the same report. An LLM (free tier on Groq) only rewrites the summary paragraph, and its output is checked against the rule output before it is used.

**Status:** built and tested. It runs on this repo's own issues: the build of this agent is tracked as [milestones and issues](https://github.com/Dev-Fola/program-status-agent/issues?q=is%3Aissue), and the report refreshes every Monday and whenever an issue changes ([reports](reports/)). It has not yet been used on a team's program.

[![CI](https://github.com/Dev-Fola/program-status-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Dev-Fola/program-status-agent/actions/workflows/ci.yml)

## Why

Most of a weekly status report is bookkeeping: which milestones slipped, what got blocked, what was decided, which risks are still open. That information already exists in the tracker. Done by hand, it's slow and easy to soften. This agent does the bookkeeping the same way every week and leaves the judgement calls to the program manager.

## How it works

```mermaid
flowchart LR
  A[GitHub milestones + issues<br/>labels, comments, events] -->|export| B[Snapshot JSON]
  B -->|replay history to date| C[Program as of date]
  C --> D[Rules: milestone status,<br/>overall RAG, flags]
  D --> E[Template summary]
  D --> F[LLM summary<br/>Groq free tier]
  F -->|numbers + colour check| G{Pass?}
  G -- yes --> H[Status report + RAID log]
  G -- no --> E
  E --> H
```

1. **Export.** Milestones, issues, label add/remove events and comments come from the GitHub REST API (standard library only, no SDK).
2. **As-of view.** The history is replayed up to the report date, so a report for a past date only sees what was known that day: issues not yet created are hidden, later closes and comments are ignored, labels and due dates are rolled back.
3. **Rules** ([status_agent/rules.py](status_agent/rules.py)):

   | Milestone status | Rule |
   |---|---|
   | Done | All its task issues closed (or the milestone closed). Days late = done date minus baseline date |
   | Late | Still open after its baseline due date (a milestone due today turns late when the day ends). If a later due date was set, it's **re-planned**; if not, there's **no recovery date** |
   | At risk | Has an open `blocked` issue, or is due within 2 days with under half its tasks closed, or waits on a milestone that is late or at risk |
   | On track | Anything else |

   | Overall | Rule |
   |---|---|
   | 🔴 Red | Any late milestone with no recovery date |
   | 🟠 Amber | Late but re-planned, at risk, or an open blocked issue |
   | 🟢 Green | Everything done or on track |

   Issue flags: `blocked`, `ask` (waiting on someone), stale (no activity in 7 days), unassigned tasks.
4. **Summary.** By default a fixed template. With `GROQ_API_KEY` set, an LLM rewrites it from the computed facts only. The text is rejected and the template used instead if it contains **any number not in the facts** or states a **different RAG colour**. API errors and missing keys also fall back. The report footer says which summary was used and why.

## Demo: regenerating a real program's status reports

My [two-pass AI evaluation](https://github.com/Dev-Fola/llm-two-pass-eval) ran Nov 30 – Dec 3, 2026, and I wrote its status reports by hand ([program pack](https://github.com/Dev-Fola/llm-two-pass-eval/tree/main/program)). That program was tracked in markdown, not GitHub Issues, so I rebuilt it as a snapshot of 6 milestones and 34 issues from its plan, RAID log and commit history ([scripts/build_demo_snapshot.py](scripts/build_demo_snapshot.py)): dates are real, times of day approximate. Then the agent regenerated both reports:

| | Hand-written | Agent |
|---|---|---|
| Dec 1 overall | 🟠 Amber | 🟠 Amber: [report](reports/demo/status-2026-12-01.md), [RAID](reports/demo/raid-2026-12-01.md) |
| Dec 1, M4 second-model run | Late, was Dec 1, now Dec 3 | Late: was Dec 1, now Dec 3 |
| Dec 1, M5 write-up | At risk | **Late** (re-planned), waits on M4 |
| Dec 1, M3 second-model support | Done | Done, **1 day late** |
| Dec 1 asks | Groq account and key | Same (open `ask` issue) |
| Dec 3 overall | 🟢 Green, program closed | 🟢 Green, program closed: [report](reports/demo/status-2026-12-03.md), [RAID](reports/demo/raid-2026-12-03.md) |
| Dec 3 slips | M4–M6 two days late | M4–M6 two days late |
| Dec 3 open risks | R5, R6 | R5, R6 |

Where they differ, the agent is stricter than I was. M5's Dec 1 date had passed, so by rule it was late, not at risk; and M3 closed a day after its date, which my report didn't mention. What the agent can't write is the narrative: why the vendor slipped, or the results table. That stays with the program manager.

CI regenerates both demo reports on every push and fails if they change.

## Run it

Python 3.11+, no dependencies (pytest for the tests).

```bash
# Demo: the eval program as of Dec 1
python -m status_agent report --snapshot demo/eval-program.json --as-of 2026-12-01 --since 2026-11-30 --out reports/demo

# Live: any repo you can read (token needs read access to issues)
GITHUB_TOKEN=... python -m status_agent report --repo owner/name --out reports

# Optional AI summary (free key at console.groq.com)
GROQ_API_KEY=... python -m status_agent report --repo owner/name --out reports

# Save a snapshot to inspect or replay later
GITHUB_TOKEN=... python -m status_agent export --repo owner/name --out snapshot.json

pytest -q
```

## Conventions in the tracker

| What | How |
|---|---|
| Milestone ID, baseline, dependencies | Lines in the milestone description: `Key: M4`, `Baseline due: 2026-12-01`, `Depends on: M1, M3`. Re-plan by changing the milestone's due date and keeping the baseline line |
| RAID items | Issues labelled `risk`, `assumption`, `issue` or `decision` |
| RAID fields | `Key: value` lines in the body, e.g. `ID: R1`, `Likelihood: High`, `Mitigation: ...`, `Outcome: ...`, `Resolution: ...`, `Why: ...`. A later comment with the same key updates it from that date |
| Blockers and asks | Labels `blocked` and `ask` |

[program/plan.json](program/plan.json) is this repo's own plan in that format; [scripts/seed_github.py](scripts/seed_github.py) creates it as labels, milestones and issues (run by the [seed workflow](.github/workflows/seed-plan.yml)).

## Weekly run

[.github/workflows/weekly-status.yml](.github/workflows/weekly-status.yml) runs every Monday, on demand, and whenever an issue is opened, closed, relabelled, moved between milestones or commented on. It reads this repo's issues with the built-in Actions token, and commits `reports/status-<date>.md` and `reports/raid-<date>.md`. Add a `GROQ_API_KEY` repository secret to turn on the AI summary. Everything runs on free tiers.

## Limits

- The number check catches digits, not numbers written as words, and it can't catch a wrong claim made without numbers. The summary is kept short and generated only from the computed facts to limit that.
- GitHub doesn't keep a history of milestone due-date changes, so in live mode a past-dated report uses the current due date. The baseline line in the description keeps slips visible.
- The demo snapshot is a reconstruction, not an export (see above).

## Built with

Python standard library, GitHub REST API, GitHub Actions, Groq free tier (`openai/gpt-oss-120b` by default, set `STATUS_AGENT_MODEL` to change). Built with Claude as an AI coding assistant; design, review and decisions are mine.
