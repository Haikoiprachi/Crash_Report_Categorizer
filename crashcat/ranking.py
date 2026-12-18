"""Importance: how many people the issue is hurting in the latest file."""
from __future__ import annotations

from .issues import Issue

CAUGHT_ERROR_WEIGHT = 0.25  # a user who only saw a caught error is hurt less than one who crashed


def impact(issue: Issue, file_index: int) -> float:
    """Weighted distinct users affected in one file (crashed users count fully)."""
    stats = issue.per_file.get(file_index)
    if stats is None:
        return 0.0
    caught_only = len(stats.users - stats.crashed_users)
    return len(stats.crashed_users) + CAUGHT_ERROR_WEIGHT * caught_only


def rank_key(issue: Issue, file_index: int) -> tuple:
    """Sort key (descending): current impact, then current reports, then history."""
    stats = issue.per_file.get(file_index)
    return (
        impact(issue, file_index),
        stats.reports if stats else 0,
        len(issue.users),
        len(issue.reports),
        issue.id,
    )
