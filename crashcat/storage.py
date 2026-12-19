"""Persist a Tracker as gzip-compressed JSON so state survives restarts.

Only facts are stored (reports, per-file statistics, ids). Matching variants and
indexes are rebuilt from the reports on load, so the format never goes stale.
"""
from __future__ import annotations

import gzip
import json
from collections import Counter
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .issues import FileStats, Issue
from .matching import MatchParams
from .models import FileSummary, Report
from .signature import build_signature
from .tracker import Tracker

FORMAT_VERSION = 2


def save_tracker(tracker: Tracker, path: str | Path) -> None:
    state = {
        "version": FORMAT_VERSION,
        "app_prefix": tracker.app_prefix,
        "merged_into": tracker.merged_into,
        "files": [_summary_to_dict(f) for f in tracker.files],
        "imported": {digest: s.index for digest, s in tracker._imported.items()},
        "issues": [_issue_to_dict(i) for i in tracker.issues.values()],
    }
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        json.dump(state, handle)


def load_tracker(path: str | Path, params: MatchParams = MatchParams()) -> Tracker:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        state = json.load(handle)
    if state.get("version") != FORMAT_VERSION:
        raise ValueError(f"unsupported state file version: {state.get('version')}")
    tracker = Tracker(params)
    tracker.app_prefix = state["app_prefix"]
    tracker.merged_into = state["merged_into"]
    tracker.files = [_summary_from_dict(f) for f in state["files"]]
    tracker._imported = {d: tracker.files[i] for d, i in state["imported"].items()}
    for data in state["issues"]:
        issue = _issue_from_dict(data, tracker.app_prefix)
        tracker.issues[issue.id] = issue
        tracker.seen_ids.update(r.id for r in issue.reports)
        for signature in issue.variants:
            tracker.index.register(issue, signature)
    return tracker


def _summary_to_dict(summary: FileSummary) -> dict:
    return {**vars(summary), "invalid_reasons": dict(summary.invalid_reasons)}


def _summary_from_dict(data: dict) -> FileSummary:
    return FileSummary(**{**data, "invalid_reasons": Counter(data["invalid_reasons"])})


def _issue_to_dict(issue: Issue) -> dict:
    return {
        "id": issue.id,
        "title": issue.title,
        "reports": [{**asdict(r), "time": r.time.isoformat()} for r in issue.reports],
        "per_file": {
            str(i): {
                "reports": s.reports,
                "users": sorted(s.users),
                "crashed_users": sorted(s.crashed_users),
                "releases": sorted(s.releases),
                "first_seen": s.first_seen.isoformat(),
                "last_seen": s.last_seen.isoformat(),
            }
            for i, s in issue.per_file.items()
        },
    }


def _issue_from_dict(data: dict, app_prefix: str) -> Issue:
    issue = Issue(id=data["id"], title=data["title"])
    for raw in data["reports"]:
        report = Report(**{**raw, "time": datetime.fromisoformat(raw["time"])})
        issue.reports.append(report)
        issue.releases.add(report.release)
        issue.first_seen = min(issue.first_seen or report.time, report.time)
        issue.last_seen = max(issue.last_seen or report.time, report.time)
        if report.user:
            issue.users.add(report.user)
        issue.remember(build_signature(report.trace, app_prefix))
    for index, stats in data["per_file"].items():
        issue.per_file[int(index)] = FileStats(
            stats["reports"],
            set(stats["users"]),
            set(stats["crashed_users"]),
            set(stats["releases"]),
            datetime.fromisoformat(stats["first_seen"]),
            datetime.fromisoformat(stats["last_seen"]),
        )
    return issue
