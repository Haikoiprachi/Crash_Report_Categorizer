"""Decide which existing issue (if any) a signature belongs to.

Matching is tiered, cheapest and most certain first:
  1. exact signature already stored on an issue (hash lookup);
  2. same bug: same root cause type, enough shared app frames, compatible message;
  3. moved/renamed code: nothing shares frames, but a newer release reports the
     same distinctive message from the same source files as exactly one issue.
Anything else becomes a new issue, so ambiguous reports never force a merge.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

from .issues import Issue
from .signature import Signature, is_informative, message_similarity


@dataclass(frozen=True)
class MatchParams:
    min_shared_frames: int = 2     # frames two reports must share if their stacks differ
    same_frames_similarity: float = 0.5   # message similarity needed when stacks are equal
    partial_similarity: float = 0.9       # message similarity needed when stacks differ
    max_candidates: int = 20


def same_bug(a: Signature, b: Signature, params: MatchParams) -> bool:
    if a.root_type != b.root_type:
        return False
    similarity = message_similarity(a.skeleton, b.skeleton)
    if a.frames == b.frames:
        return similarity >= params.same_frames_similarity
    needed = min(params.min_shared_frames, len(a.frames), len(b.frames))
    shared = len(set(a.frames) & set(b.frames))
    return shared >= max(needed, 1) and similarity >= params.partial_similarity


def release_key(release: str) -> tuple:
    """Order releases numerically where possible ('4.10.0' > '4.9.0')."""
    return tuple(int(p) if p.isdigit() else -1 for p in release.split("."))


class IssueIndex:
    """Inverted indexes over issue variants so matching never scans all issues."""

    def __init__(self, params: MatchParams = MatchParams()) -> None:
        self.params = params
        self._by_signature: dict[Signature, Issue] = {}
        self._by_frame: dict[tuple[str, str], set[str]] = defaultdict(set)
        self._by_file: dict[tuple[str, str], set[str]] = defaultdict(set)
        self._issues: dict[str, Issue] = {}

    def register(self, issue: Issue, signature: Signature) -> None:
        """Index a newly stored variant of an issue."""
        self._issues[issue.id] = issue
        self._by_signature[signature] = issue
        for frame in signature.frames:
            self._by_frame[(signature.root_type, frame)].add(issue.id)
        for file_name in signature.files:
            self._by_file[(signature.root_type, file_name)].add(issue.id)

    def find(self, signature: Signature, release: str) -> list[Issue]:
        """All issues this signature belongs to (several means they are one bug)."""
        exact = self._by_signature.get(signature)
        if exact:
            return [exact]
        same = self._find_same_bug(signature)
        if same:
            return same
        renamed = self._find_renamed(signature, release)
        return [renamed] if renamed else []

    def merge(self, keep: Issue, gone: Issue) -> None:
        """Repoint every index entry of `gone` to `keep`."""
        for signature in gone.variants:
            self._by_signature[signature] = keep
        for index in (self._by_frame, self._by_file):
            for ids in index.values():
                if gone.id in ids:
                    ids.discard(gone.id)
                    ids.add(keep.id)
        del self._issues[gone.id]

    def _find_same_bug(self, signature: Signature) -> list[Issue]:
        hits = Counter(
            issue_id
            for frame in set(signature.frames)
            for issue_id in self._by_frame.get((signature.root_type, frame), ())
        )
        candidates = (self._issues[i] for i, _ in hits.most_common(self.params.max_candidates))
        return [
            issue
            for issue in candidates
            if any(same_bug(signature, v, self.params) for v in issue.variants)
        ]

    def _find_renamed(self, signature: Signature, release: str) -> Issue | None:
        if not is_informative(signature.skeleton):
            return None
        ids = {
            issue_id
            for file_name in signature.files
            for issue_id in self._by_file.get((signature.root_type, file_name), ())
        }
        candidates = [
            issue
            for issue in (self._issues[i] for i in ids)
            if self._is_older_release_of_same_message(issue, signature, release)
        ]
        return candidates[0] if len(candidates) == 1 else None

    def _is_older_release_of_same_message(
        self, issue: Issue, signature: Signature, release: str
    ) -> bool:
        newest = max(release_key(r) for r in issue.releases)
        if release_key(release) <= newest:
            return False
        return any(
            v.root_type == signature.root_type
            and message_similarity(v.skeleton, signature.skeleton) >= self.params.partial_similarity
            for v in issue.variants
        )
