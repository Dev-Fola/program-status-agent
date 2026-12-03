"""Build demo/eval-program.json: the two-pass eval program as GitHub-style issues.

The program ran Nov 30 – Dec 3, 2026 and was tracked in markdown, not GitHub Issues,
so this snapshot is rebuilt by hand from that program's plan, RAID log and commit
history (github.com/Dev-Fola/llm-two-pass-eval/tree/main/program). Dates are real;
times of day are approximate. Nothing here is invented beyond splitting each
milestone into the tasks the plan describes.

Run:  python scripts/build_demo_snapshot.py
"""
import json
from pathlib import Path

ME = ["Dev-Fola"]
REPLAN = "2026-12-01T21:00:00Z"  # D2: second model moves to Groq; M4-M6 re-planned to Dec 3


def ms(n, key, title, due, closed, depends="—", replan_to=None):
    m = {"number": n, "title": title, "due_on": due, "created_at": "2026-11-30T14:00:00Z",
         "closed_at": closed, "description": f"Key: {key}\nBaseline due: {due}\nDepends on: {depends}"}
    if replan_to:
        m["due_on"] = replan_to
        m["due_on_history"] = [{"at": REPLAN, "due_on": replan_to}]
    return m


milestones = [
    ms(1, "M1", "Baseline eval published (Gemini Flash-Lite, 25 claims)", "2026-11-30", "2026-11-30T22:00:00Z"),
    ms(2, "M2", "Dashboard live + CI on every push + Docker", "2026-11-30", "2026-11-30T23:30:00Z"),
    ms(3, "M3", "Second-model support built and tested", "2026-11-30", "2026-12-01T19:00:00Z"),
    ms(4, "M4", "Second model: full 25-claim run", "2026-12-01", "2026-12-03T17:00:00Z", "M1, M3", "2026-12-03"),
    ms(5, "M5", "Results, comparison and write-up published", "2026-12-01", "2026-12-03T19:00:00Z", "M4", "2026-12-03"),
    ms(6, "M6", "Ship decision on the audit pass", "2026-12-01", "2026-12-03T20:00:00Z", "M5", "2026-12-03"),
]


def task(title, milestone, created, closed, labels=()):
    return {"title": title, "milestone": milestone, "assignees": ME, "created_at": created,
            "closed_at": closed, "labels": list(labels), "body": ""}


def raid(kind, rid, title, created, closed=None, milestone=None, body=None, comments=()):
    text = f"ID: {rid}\n" + "\n".join(f"{k}: {v}" for k, v in (body or {}).items())
    return {"title": title, "milestone": milestone, "assignees": ME, "created_at": created, "closed_at": closed,
            "labels": [kind], "body": text,
            "comments": [{"created_at": at, "body": "\n".join(f"{k}: {v}" for k, v in f.items())} for at, f in comments]}


issues = [
    # Tasks
    task("Build the synthetic test set: 25 claims, 139 planted discrepancies", 1, "2026-11-30T14:05:00Z", "2026-11-30T17:00:00Z"),
    task("Run Gemini Flash-Lite: single pass vs two pass", 1, "2026-11-30T14:10:00Z", "2026-11-30T21:30:00Z"),
    task("Streamlit dashboard on Community Cloud", 2, "2026-11-30T14:15:00Z", "2026-11-30T23:00:00Z"),
    task("GitHub Actions CI: pytest on every push", 2, "2026-11-30T14:15:00Z", "2026-11-30T23:10:00Z"),
    task("Dockerfile so the eval runs anywhere", 2, "2026-11-30T14:15:00Z", "2026-11-30T23:20:00Z"),
    task("Ollama provider (local model)", 3, "2026-11-30T14:20:00Z", "2026-11-30T22:30:00Z"),
    task("Gemma provider (Gemini API)", 3, "2026-11-30T14:20:00Z", "2026-11-30T22:30:00Z"),
    task("Full 25-claim run on a second model family", 4, "2026-11-30T14:25:00Z", "2026-12-03T17:00:00Z"),
    task("Write-up: results, three-model comparison, README", 5, "2026-11-30T14:25:00Z", "2026-12-03T19:00:00Z"),
    task("Write the ship decision on the audit pass", 6, "2026-11-30T14:25:00Z", "2026-12-03T20:00:00Z"),
    task("Groq provider", 3, "2026-12-01T18:00:00Z", "2026-12-01T19:00:00Z"),
    task("Create a Groq account and API key", 4, "2026-12-01T21:00:00Z", "2026-12-03T15:00:00Z", labels=["ask"]),
    task("Dashboard model picker", 5, "2026-12-03T17:30:00Z", "2026-12-03T18:30:00Z"),

    # Risks
    raid("risk", "R1", "Free-tier vendors throttle or go down mid-run", "2026-11-30T14:30:00Z", "2026-12-01T21:00:00Z",
         body={"Likelihood": "High", "Impact": "High", "Outcome": "Open",
               "Mitigation": "Cache every response so runs resume; retry with back-off; keep more than one candidate vendor"},
         comments=[("2026-12-01T21:00:00Z", {"Outcome": "Happened (I1, I3). Caching and the vendor fallback (D2) contained it"})]),
    raid("risk", "R2", "Results don't generalize beyond one model", "2026-11-30T14:30:00Z", "2026-12-03T20:00:00Z",
         body={"Likelihood": "Medium", "Impact": "High", "Outcome": "Open",
               "Mitigation": "Second model from a different family (M4)"},
         comments=[("2026-12-03T20:00:00Z", {"Outcome": "Tested: pattern held, with a twist (see ship decision)"})]),
    raid("risk", "R3", "8 GB laptop can't run a useful local model", "2026-11-30T14:30:00Z", "2026-12-03T16:00:00Z",
         body={"Likelihood": "High", "Impact": "Medium", "Outcome": "Open",
               "Mitigation": "Size the model to the RAM; don't make the local run critical-path"},
         comments=[("2026-12-01T22:00:00Z", {"Outcome": "Happened (I4)"}),
                   ("2026-12-03T16:00:00Z", {"Outcome": "Happened (I4). Local run cut to a labelled pilot (D4)"})]),
    raid("risk", "R4", "Scoring bugs make results wrong", "2026-11-30T14:30:00Z", "2026-12-03T16:30:00Z",
         body={"Likelihood": "Medium", "Impact": "High", "Outcome": "Open",
               "Mitigation": "Unit tests on the scorer; spot-check surprising results by hand"},
         comments=[("2026-12-03T16:30:00Z", {"Outcome": "Happened (I6). Caught by the spot-check before publishing"})]),
    raid("risk", "R5", "Model versions get retired, so results can't be reproduced", "2026-11-30T14:30:00Z",
         body={"Likelihood": "Medium", "Impact": "Medium", "Outcome": "Open",
               "Mitigation": "Commit every raw response and the exact model IDs"},
         comments=[("2026-12-01T21:00:00Z", {"Outcome": "Open. One candidate model was already closed to new users (I3)"})]),

    # Assumptions
    raid("assumption", "A1", "Synthetic claims with planted discrepancies exercise the same failure modes as real claims",
         "2026-11-30T14:35:00Z", body={"Status": "Unverified. Real claims are out of scope for privacy"}),
    raid("assumption", "A2", "One run per model is enough for a directional answer", "2026-11-30T14:35:00Z",
         body={"Status": "Accepted, stated as a caveat"}),
    raid("assumption", "A3", "Free tiers have enough capacity for 50 calls per model", "2026-11-30T14:35:00Z", "2026-12-03T17:00:00Z",
         body={"Status": "Unverified"},
         comments=[("2026-12-01T21:00:00Z", {"Status": "Wrong for Google's free Gemma and Flash"}),
                   ("2026-12-03T17:00:00Z", {"Status": "Wrong for Google's free Gemma and Flash; right for Groq"})]),

    # Decisions (logged when made, so opened and closed together)
    raid("decision", "D1", "$0 budget: free tiers and local compute only", "2026-11-30T14:40:00Z", "2026-11-30T14:40:00Z",
         body={"Why": "The point is evidence anyone can reproduce for free"}),

    # Issues
    raid("issue", "I1", "Gemma 4 31B free endpoint overloaded (repeated 503s, 2-4 minutes per answer)", "2026-11-30T20:00:00Z",
         "2026-12-01T21:00:00Z", milestone=4,
         comments=[("2026-12-01T21:00:00Z", {"Resolution": "Kept the 3 finished claims; moved to other candidates (D2)"})]),
    raid("issue", "I2", "A slow response (no answer within 180 s) crashed the run instead of retrying", "2026-11-30T21:00:00Z",
         "2026-11-30T23:45:00Z", milestone=3,
         comments=[("2026-11-30T23:45:00Z", {"Resolution": "Timeouts back off and retry like a 503; timeout raised to 300 s; test added"})]),
    raid("issue", "I3", "Gemini 3.5 Flash overloaded; Gemini 2.5 Flash closed to new users", "2026-12-01T15:00:00Z",
         "2026-12-01T21:00:00Z", milestone=4,
         comments=[("2026-12-01T21:00:00Z", {"Resolution": "Switched vendor (D2)"})]),
    raid("issue", "I4", "Llama 3.2 3B on the laptop: 5-8 min per claim, stalled on claim 5", "2026-12-01T17:00:00Z",
         "2026-12-03T16:00:00Z", milestone=4,
         comments=[("2026-12-03T16:00:00Z", {"Resolution": "Stopped the run; kept 4 claims as a pilot (D4)"})]),
    raid("decision", "D2", "Second model moves from Google's free tier to gpt-oss-120b on Groq", REPLAN, REPLAN,
         body={"Why": "Google's free endpoints were overloaded or closed (I1, I3); Groq's free limits cover the 50 calls"}),
    raid("decision", "D3", "Local model is Llama 3.2 3B, not Qwen 2.5 7B", "2026-12-01T16:30:00Z", "2026-12-01T16:30:00Z",
         body={"Why": "8 GB RAM; the 7B model needs more headroom"}),
    raid("issue", "I5", "Groq sign-in failed with both GitHub and Google", "2026-12-03T13:00:00Z", "2026-12-03T15:00:00Z",
         milestone=4, comments=[("2026-12-03T15:00:00Z", {"Resolution": "Resolved the same morning; key created"})]),
    raid("issue", "I6", "Scorer compared money as floating-point numbers, so a 1-cent miss could fail the 1-cent tolerance",
         "2026-12-03T16:00:00Z", "2026-12-03T16:30:00Z", milestone=5,
         comments=[("2026-12-03T16:30:00Z", {"Resolution": "Compare in whole cents; test added; all results rescored"})]),
    raid("decision", "D4", "Local run published as a 4-claim pilot, clearly labelled", "2026-12-03T16:00:00Z", "2026-12-03T16:00:00Z",
         body={"Why": "A full run would take days on this laptop; 4 claims already showed a consistent pattern"}),
    raid("decision", "D5", "Gemma's 3-claim partial run left out of the comparison", "2026-12-03T17:00:00Z", "2026-12-03T17:00:00Z",
         body={"Why": "Too small to say anything; it would add noise, not evidence"}),
    raid("decision", "D6", "Publish the scorer bug (I6) in the README instead of fixing it quietly", "2026-12-03T16:45:00Z",
         "2026-12-03T16:45:00Z", body={"Why": "Readers need to know the numbers were checked and what changed"}),
    raid("risk", "R6", "gpt-oss ran at low reasoning effort to fit the free tokens-per-minute limit", "2026-12-03T17:00:00Z",
         body={"Likelihood": "Medium", "Impact": "Medium", "Outcome": "Open. Logged as a caveat in the README",
               "Mitigation": "State it as a caveat next to the result"}),
]

issues.sort(key=lambda i: i["created_at"])
for n, issue in enumerate(issues, start=1):
    issue["number"] = n

snapshot = {
    "program": "Two-pass AI evaluation",
    "repo": "Dev-Fola/llm-two-pass-eval (snapshot rebuilt from its program pack)",
    "milestones": milestones,
    "issues": issues,
}
out = Path(__file__).resolve().parent.parent / "demo" / "eval-program.json"
out.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
print(f"wrote {out}: {len(milestones)} milestones, {len(issues)} issues")
