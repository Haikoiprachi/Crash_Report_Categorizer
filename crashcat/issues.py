"""An issue: the group of reports caused by one bug, with cumulative statistics."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .models import Report
from .signature import Signature

MAX_VARIANTS = 64  # distinct signatures kept per issue for matching


@dataclass
class FileStats:
    """What one weekly file contributed to an issue."""

    reports: int = 0
    users: set[str] = field(default_factory=set)
    crashed_users: set[str] = field(default_factory=set)
    releases: set[str] = field(default_factory=set)
    first_seen: datetime | None = None
    last_seen: datetime | None = None

    def add(self, report: Report) -> None:
        self.reports += 1
        self.releases.add(report.release)
        self.first_seen = min(self.first_seen or report.time, report.time)
        self.last_seen = max(self.last_seen or report.time, report.time)
        if report.user:
            self.users.add(report.user)
            if report.crashed:
                self.crashed_users.add(report.user)

    def absorb(self, other: FileStats) -> None:
        self.reports += other.reports
        self.users |= other.users
        self.crashed_users |= other.crashed_users
        self.releases |= other.releases
        self.first_seen = min(self.first_seen or other.first_seen, other.first_seen)
        self.last_seen = max(self.last_seen or other.last_seen, other.last_seen)


@dataclass
class Issue:
    id: str
    title: str
    reports: list[Report] = field(default_factory=list)
    variants: dict[Signature, int] = field(default_factory=dict)
    users: set[str] = field(default_factory=set)
    releases: set[str] = field(default_factory=set)
    per_file: dict[int, FileStats] = field(default_factory=dict)
    first_seen: datetime | None = None
    last_seen: datetime | None = None

    @property
    def first_file(self) -> int:
        return min(self.per_file)

    @property
    def example(self) -> Report:
        return self.reports[0]

    def add(self, report: Report, file_index: int) -> None:
        self.reports.append(report)
        self.releases.add(report.release)
        self.first_seen = min(self.first_seen or report.time, report.time)
        self.last_seen = max(self.last_seen or report.time, report.time)
        self.per_file.setdefault(file_index, FileStats()).add(report)
        if report.user:
            self.users.add(report.user)

    def absorb(self, other: Issue) -> None:
        """Take over everything another issue of the same bug has collected."""
        self.reports.extend(other.reports)
        self.users |= other.users
        self.releases |= other.releases
        self.first_seen = min(self.first_seen, other.first_seen)
        self.last_seen = max(self.last_seen, other.last_seen)
        for index, theirs in other.per_file.items():
            self.per_file.setdefault(index, FileStats()).absorb(theirs)
        for signature, count in other.variants.items():
            if signature in self.variants or len(self.variants) < MAX_VARIANTS:
                self.variants[signature] = self.variants.get(signature, 0) + count

    def remember(self, signature: Signature) -> bool:
        """Count a signature; True if it is a newly stored variant."""
        if signature in self.variants:
            self.variants[signature] += 1
            return False
        if len(self.variants) >= MAX_VARIANTS:
            return False
        self.variants[signature] = 1
        return True

    def status(self, current: int) -> str:
        seen = {n for n in self.per_file if n <= current}  # never look past `current`
        if current not in seen:
            return "quiet"
        if len(seen) == 1:
            return "new"
        return "ongoing" if current - 1 in seen else "back"
