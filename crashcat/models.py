"""Plain data types shared across the package."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class Report:
    """One valid crash / caught-error report."""

    id: str
    time: datetime
    release: str
    device: str
    crashed: bool
    user: str | None
    trace: str


@dataclass(frozen=True)
class InvalidBlock:
    """A block that could not be turned into a Report, with the reason why."""

    reason: str
    header: str


@dataclass
class FileSummary:
    """What happened when one weekly file was ingested."""

    name: str
    index: int
    added: int = 0
    duplicates: int = 0
    invalid: int = 0
    invalid_reasons: Counter = field(default_factory=Counter)
    new_issues: int = 0
    merged_issues: int = 0
    already_imported: bool = False
