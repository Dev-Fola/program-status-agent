"""Command line.

  python -m status_agent report --snapshot demo/eval-program.json --as-of 2026-12-01 --since 2026-11-30 --out reports/demo
  python -m status_agent report --repo owner/name --out reports            # live, as of today
  python -m status_agent export --repo owner/name --out snapshot.json
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from . import github
from .model import load_snapshot, view_as_of
from .render import raid_log, status_report
from .rules import Settings, assess
from .summary import summarize


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="status_agent", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    rep = sub.add_parser("report", help="write a status report and RAID log")
    src = rep.add_mutually_exclusive_group(required=True)
    src.add_argument("--snapshot", help="snapshot JSON file")
    src.add_argument("--repo", help="owner/name: read live from GitHub (needs GITHUB_TOKEN)")
    rep.add_argument("--program", help="program name for the report header")
    rep.add_argument("--as-of", type=date.fromisoformat, default=None, help="YYYY-MM-DD: report as of the end of that day. Default: now (UTC)")
    rep.add_argument("--since", type=date.fromisoformat, default=None, help="start of the reporting period, default 6 days before as-of")
    rep.add_argument("--out", default="reports", help="output folder")
    rep.add_argument("--no-ai", action="store_true", help="always use the template summary")
    rep.add_argument("--stale-days", type=int, default=7)

    exp = sub.add_parser("export", help="save a repo's milestones and issues as a snapshot")
    exp.add_argument("--repo", required=True)
    exp.add_argument("--program")
    exp.add_argument("--out", required=True)

    args = ap.parse_args(argv)
    if args.cmd == "export":
        snap = github.export(args.repo, program=args.program)
        Path(args.out).write_text(json.dumps(snap, indent=2), encoding="utf-8")
        print(f"wrote {args.out}: {len(snap['milestones'])} milestones, {len(snap['issues'])} issues")
        return 0

    snap = load_snapshot(args.snapshot) if args.snapshot else github.export(args.repo, program=args.program)
    if args.program:
        snap["program"] = args.program
    today = datetime.now(timezone.utc).date()
    as_of = args.as_of or today
    program = view_as_of(snap, as_of)
    a = assess(program, since=args.since, settings=Settings(stale_days=args.stale_days),
               day_complete=args.as_of is not None)  # explicit date = end of that day; default = now
    summary = summarize(a, use_ai=not args.no_ai)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"status-{as_of}.md").write_text(status_report(a, summary), encoding="utf-8")
    (out / f"raid-{as_of}.md").write_text(raid_log(a), encoding="utf-8")
    print(f"{as_of}: overall {a.overall}; summary from {summary.source}"
          + (f" ({summary.note})" if summary.note else "") + f"; wrote {out}/status-{as_of}.md and raid-{as_of}.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
