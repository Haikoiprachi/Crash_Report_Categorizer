"""Reduce a trace to a Signature: the part that identifies the underlying bug."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .stack import collapse_cycles, normalise_symbol, parse_stack

FALLBACK_DEPTH = 6  # frames used when a trace has no app frames at all

_VARIABLE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    r"|0x[0-9a-f]+"
    r"|(?<!\w)(?:[0-9a-f]*\d[0-9a-f]*|[0-9a-f]{3,})(?!\w)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Signature:
    """Bug-identifying features of one report. Line numbers never appear here."""

    root_type: str          # exception type of the innermost cause
    frames: tuple[str, ...]  # normalised app frames, root cause first
    files: frozenset[str]   # source files of those frames
    skeleton: str           # root-cause message with variable values masked


def build_signature(trace: str, app_prefix: str) -> Signature:
    segments = parse_stack(trace)
    if not segments:
        return Signature("", (), frozenset(), "")
    root = segments[-1]
    chain = [f for seg in reversed(segments) for f in seg.frames]
    kept = [(normalise_symbol(f.symbol), f.file) for f in chain]
    kept = [(s, file) for s, file in kept if s]
    app = [(s, file) for s, file in kept if s.startswith(app_prefix)] if app_prefix else []
    chosen = app or kept[:FALLBACK_DEPTH]
    return Signature(
        root_type=root.type,
        frames=collapse_cycles([s for s, _ in chosen]),
        files=frozenset(file for _, file in chosen if file),
        skeleton=mask_message(root.message),
    )


def mask_message(message: str) -> str:
    """Replace ids, numbers and hex values so changing values do not matter."""
    return " ".join(_VARIABLE.sub("<x>", message).split())


def message_similarity(a: str, b: str) -> float:
    """Jaccard similarity of the word sets of two masked messages."""
    left, right = set(a.split()), set(b.split())
    if not left and not right:
        return 1.0
    return len(left & right) / len(left | right)


def is_informative(skeleton: str) -> bool:
    """A message with at least two real words can identify a bug on its own."""
    return sum(1 for w in skeleton.split() if w.isalpha()) >= 2
