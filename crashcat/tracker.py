"""Session state: reads weekly files in order and keeps every issue across them."""
from __future__ import annotations

import hashlib
from dataclasses import replace
from itertools import islice
from pathlib import Path
from typing import Iterable

from .issues import Issue
from .matching import IssueIndex, MatchParams
from .models import FileSummary, InvalidBlock, Report
from .parsing import RawBlock, build_report, iter_blocks
from .ranking import rank_key
from .signature import Signature, build_signature
from .stack import infer_app_prefix, parse_stack

PREFIX_SAMPLE_REPORTS = 500


class Tracker:
    def __init__(self, params: MatchParams = MatchParams()) -> None:
        self.params = params
        self.reset()

    def reset(self) -> None:
        """Forget every file read so far."""
        self.index = IssueIndex(self.params)
        self.issues: dict[str, Issue] = {}
        self.files: list[FileSummary] = []
        self.seen_ids: set[str] = set()
        self.app_prefix = ""
        self.merged_into: dict[str, str] = {}
        self._imported: dict[str, FileSummary] = {}

    @property
    def current(self) -> int:
        """Index of the latest ingested file (-1 before any file)."""
        return len(self.files) - 1

    # ---- ingestion -------------------------------------------------------

    def ingest_file(self, path: str | Path) -> FileSummary:
        return self.ingest_bytes(Path(path).name, Path(path).read_bytes())

    def ingest_bytes(self, name: str, data: bytes) -> FileSummary:
        text = data.decode("utf-8", errors="replace")
        return self.ingest_text(name, text, hashlib.sha256(data).hexdigest())

    def ingest_text(self, name: str, text: str, digest: str | None = None) -> FileSummary:
        digest = digest or hashlib.sha256(text.encode("utf-8")).hexdigest()
        if digest in self._imported:
            return replace(self._imported[digest], already_imported=True)
        summary = self.ingest_blocks(name, iter_blocks(text.splitlines()))
        self._imported[digest] = summary
        return summary

    def ingest_blocks(self, name: str, blocks: Iterable[RawBlock]) -> FileSummary:
        summary = FileSummary(name=name, index=len(self.files))
        fresh: list[Report] = []
        for block in blocks:
            result = build_report(block)
            if isinstance(result, InvalidBlock):
                summary.invalid += 1
                summary.invalid_reasons[result.reason] += 1
            elif result.id in self.seen_ids:
                summary.duplicates += 1
            else:
                self.seen_ids.add(result.id)
                fresh.append(result)
        self.files.append(summary)
        self._learn_app_prefix(fresh)
        created, merged = len(self.issues), len(self.merged_into)
        for report in fresh:
            self._assign(report, summary.index)
        summary.added = len(fresh)
        summary.merged_issues = len(self.merged_into) - merged
        summary.new_issues = len(self.issues) - created + summary.merged_issues
        return summary

    def _learn_app_prefix(self, reports: list[Report]) -> None:
        if self.app_prefix:
            return
        symbols = (
            frame.symbol
            for report in islice(reports, PREFIX_SAMPLE_REPORTS)
            for segment in parse_stack(report.trace)
            for frame in segment.frames
        )
        self.app_prefix = infer_app_prefix(symbols)

    def _assign(self, report: Report, file_index: int) -> Issue:
        signature = build_signature(report.trace, self.app_prefix)
        matches = self.index.find(signature, report.release)
        if matches:
            issue = self._merge_matches(matches)
        else:
            issue = self._create_issue(signature)
        if issue.remember(signature):
            self.index.register(issue, signature)
        issue.add(report, file_index)
        return issue

    def _create_issue(self, signature: Signature) -> Issue:
        number = len(self.issues) + len(self.merged_into) + 1
        issue = Issue(id=f"ISS-{number:04d}", title=make_title(signature))
        self.issues[issue.id] = issue
        return issue

    def _merge_matches(self, matches: list[Issue]) -> Issue:
        """A report that fits several issues proves they are one bug: the oldest ID survives."""
        keep, *others = sorted(matches, key=lambda i: i.id)
        for gone in others:
            keep.absorb(gone)
            self.index.merge(keep, gone)
            del self.issues[gone.id]
            self.merged_into[gone.id] = keep.id
        return keep

    # ---- queries ---------------------------------------------------------

    def ranked(self, as_of: int | None = None) -> list[Issue]:
        """Issues known at file `as_of` (default: the latest), most important first."""
        at = self.current if as_of is None else as_of
        known = (i for i in self.issues.values() if i.first_file <= at)
        return sorted(known, key=lambda i: rank_key(i, at), reverse=True)

    def status(self, issue: Issue, as_of: int | None = None) -> str:
        return issue.status(self.current if as_of is None else as_of)


def make_title(signature: Signature) -> str:
    kind = signature.root_type.rsplit(".", 1)[-1] or "Error"
    where = ".".join(signature.frames[0].rsplit(".", 2)[-2:]) if signature.frames else ""
    message = signature.skeleton.replace("<x>", "…")
    if len(message) > 70:
        message = message[:67] + "..."
    head = f"{kind}: {message}" if message else kind
    return f"{head} in {where}" if where else head
