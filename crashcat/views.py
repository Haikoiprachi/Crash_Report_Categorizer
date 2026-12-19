"""Display-ready facts about issues, shared by the command line and the web page."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .issues import Issue
from .ranking import impact
from .tracker import Tracker


@dataclass(frozen=True)
class IssueRow:
    rank: int
    id: str
    title: str
    status: str
    impact: float
    users_now: int
    users_total: int
    reports_now: int
    reports_total: int
    first_seen: datetime
    last_seen: datetime
    releases: list[str]
    history: list[str | None]   # status in every file; None before the issue existed


def clamp_as_of(tracker: Tracker, value: int | None) -> int:
    """A valid file index: the latest file unless a (valid) earlier one is asked for."""
    if value is None or not 0 <= value <= tracker.current:
        return tracker.current
    return value


def issue_row(issue: Issue, rank: int, as_of: int) -> IssueRow:
    """Facts about an issue using only files up to `as_of`."""
    files = [stats for n, stats in sorted(issue.per_file.items()) if n <= as_of]
    now = issue.per_file.get(as_of)
    return IssueRow(
        rank=rank,
        id=issue.id,
        title=issue.title,
        status=issue.status(as_of),
        impact=impact(issue, as_of),
        users_now=len(now.users) if now else 0,
        users_total=len(set().union(*(f.users for f in files))),
        reports_now=now.reports if now else 0,
        reports_total=sum(f.reports for f in files),
        first_seen=min(f.first_seen for f in files),
        last_seen=max(f.last_seen for f in files),
        releases=sorted(set().union(*(f.releases for f in files))),
        history=status_history(issue, as_of),
    )


def status_history(issue: Issue, as_of: int) -> list[str | None]:
    return [issue.status(n) if n >= issue.first_file else None for n in range(as_of + 1)]


def ranked_rows(tracker: Tracker, as_of: int | None = None) -> list[IssueRow]:
    at = clamp_as_of(tracker, as_of)
    return [issue_row(issue, rank, at) for rank, issue in enumerate(tracker.ranked(at), 1)]
