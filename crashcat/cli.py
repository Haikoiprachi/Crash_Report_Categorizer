"""Command line interface: ingest weekly files, list issues, inspect one issue."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .issues import Issue
from .models import FileSummary
from .ranking import impact
from .storage import load_tracker, save_tracker
from .tracker import Tracker
from .views import ranked_rows
from .web import Service, make_server

DEFAULT_STATE = ".crashcat-state.json.gz"


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    state = Path(args.state)
    if args.command == "reset":
        state.unlink(missing_ok=True)
        print("State cleared.")
        return 0
    tracker = load_tracker(state) if state.exists() else Tracker()
    if args.command == "ingest":
        for path in args.files:
            try:
                summary = tracker.ingest_file(path)
            except OSError as error:
                print(f"\nSkipped {path}: {error.strerror or error}", file=sys.stderr)
                continue
            print_summary(summary)
            print_issues(tracker, args.top)
        save_tracker(tracker, state)
    elif args.command == "issues":
        print_issues(tracker, args.top)
    elif args.command == "show":
        return show_issue(tracker, args.issue_id, args.traces)
    elif args.command == "serve":
        serve(tracker, state, args.host, args.port)
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="crashcat", description="Group crash reports into issues.")
    parser.add_argument("--state", default=DEFAULT_STATE, help="state file (default: %(default)s)")
    sub = parser.add_subparsers(dest="command", required=True)
    ingest = sub.add_parser("ingest", help="read weekly files, in order")
    ingest.add_argument("files", nargs="+")
    ingest.add_argument("--top", type=int, default=15, help="issues to print per file")
    issues = sub.add_parser("issues", help="list issues as of the latest file")
    issues.add_argument("--top", type=int, default=15)
    show = sub.add_parser("show", help="show one issue and all its reports")
    show.add_argument("issue_id")
    show.add_argument("--traces", action="store_true", help="print every stack trace")
    serve = sub.add_parser("serve", help="open the web interface")
    serve.add_argument("--host", default="127.0.0.1", help="address to listen on (default: %(default)s)")
    serve.add_argument("--port", type=int, default=8000)
    sub.add_parser("reset", help="forget every file read so far")
    return parser


def serve(tracker: Tracker, state: Path, host: str, port: int) -> None:
    server = make_server(Service(tracker, state), host, port)
    print(f"crashcat web interface: http://{host}:{port}/   (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()


def print_summary(s: FileSummary) -> None:
    print(f"\n=== {s.name} (file {s.index + 1}) ===")
    if s.already_imported:
        print("Already imported: nothing changed.")
        return
    reasons = ", ".join(f"{k}: {v}" for k, v in sorted(s.invalid_reasons.items()))
    print(f"added to issues: {s.added}   duplicates: {s.duplicates}   invalid: {s.invalid}"
          + (f" ({reasons})" if reasons else ""))
    print(f"new issues: {s.new_issues}   merged: {s.merged_issues}")


def print_issues(tracker: Tracker, top: int) -> None:
    rows = ranked_rows(tracker)
    print(f"{len(rows)} issues, most important first (users/reports: this file / all files)")
    print(f"{'#':>3} {'ID':8} {'status':8} {'users':>11} {'reports':>13} {'first seen':16} "
          f"{'last seen':16} releases  title")
    for row in rows[:top]:
        print(f"{row.rank:>3} {row.id:8} {row.status:8} "
              f"{f'{row.users_now}/{row.users_total}':>11} "
              f"{f'{row.reports_now}/{row.reports_total}':>13} "
              f"{_fmt(row.first_seen):16} {_fmt(row.last_seen):16} "
              f"{','.join(row.releases)}  {row.title[:80]}")


def show_issue(tracker: Tracker, issue_id: str, traces: bool) -> int:
    issue_id = tracker.merged_into.get(issue_id, issue_id)
    issue: Issue | None = tracker.issues.get(issue_id)
    if issue is None:
        print(f"Unknown issue: {issue_id}", file=sys.stderr)
        return 1
    stats = issue.per_file.get(tracker.current)
    print(f"{issue.id}: {issue.title}")
    print(f"status: {tracker.status(issue)}   impact now: {impact(issue, tracker.current):g}")
    print(f"reports: {len(issue.reports)}   users: {len(issue.users)} "
          f"(this file: {stats.reports if stats else 0} reports, "
          f"{len(stats.users) if stats else 0} users)")
    print(f"first: {_fmt(issue.first_seen)}   last: {_fmt(issue.last_seen)}   "
          f"releases: {', '.join(sorted(issue.releases))}")
    print(f"\nExample stack trace ({issue.example.id}):\n{issue.example.trace}\n")
    print(f"All {len(issue.reports)} reports:")
    for report in issue.reports:
        print(f"  {report.id}  {_fmt(report.time)}  {report.release:8} "
              f"{report.user or '-':10} {'crashed' if report.crashed else 'caught':8} {report.device}")
        if traces:
            print(report.trace + "\n")
    return 0


def _fmt(moment) -> str:
    return moment.strftime("%Y-%m-%d %H:%M") if moment else "-"
