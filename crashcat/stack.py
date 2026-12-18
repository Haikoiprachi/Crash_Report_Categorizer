"""Parse a stack trace into its exception chain and normalise frame symbols."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Sequence

# Namespaces that are never the app's own code.
PLATFORM_PREFIXES = (
    "java.", "javax.", "jdk.", "sun.", "dalvik.", "libcore.",
    "android.", "androidx.", "com.android.", "com.google.",
    "kotlin.", "kotlinx.", "org.jetbrains.", "org.apache.", "org.json.",
)

_FRAME = re.compile(r"^\s+at\s+(?P<symbol>[^\s(]+)\((?P<location>[^)]*)\)\s*$")
_CAUSE = "Caused by:"
_GENERATED = re.compile(r"\$\$")
_ANONYMOUS_INDEX = re.compile(r"\$\d+")
_FRAME_TEXT_INDENT = 4  # first-level frames; anything deeper is a suppressed trace


@dataclass(frozen=True)
class Frame:
    symbol: str
    file: str


@dataclass
class Segment:
    """One exception of a chain: its type, message and frames."""

    type: str
    message: str
    frames: list[Frame] = field(default_factory=list)


def parse_stack(trace: str) -> list[Segment]:
    """Return the exception chain, outermost first. Never raises."""
    segments: list[Segment] = []
    for raw in trace.splitlines():
        line = raw.expandtabs(_FRAME_TEXT_INDENT)
        stripped = line.strip()
        if not stripped or stripped.startswith("..."):
            continue
        indent = len(line) - len(line.lstrip())
        if segments and indent > _FRAME_TEXT_INDENT:
            continue
        frame = _FRAME.match(line)
        if frame:
            if segments:
                segments[-1].frames.append(_to_frame(frame))
        elif stripped.startswith(_CAUSE):
            segments.append(_to_segment(stripped[len(_CAUSE):]))
        elif stripped.startswith("Suppressed:"):
            continue
        elif not segments:
            segments.append(_to_segment(stripped))
        elif not segments[-1].frames:
            segments[-1].message += "\n" + stripped
    return segments


def _to_segment(header: str) -> Segment:
    exc_type, _, message = header.strip().partition(": ")
    return Segment(exc_type.strip(), message.strip())


def _to_frame(match: re.Match) -> Frame:
    file_name = match.group("location").split(":")[0]
    return Frame(match.group("symbol"), "" if file_name == "Native Method" else file_name)


def normalise_symbol(symbol: str) -> str | None:
    """Drop numbering that changes between builds; None for generated frames."""
    if _GENERATED.search(symbol):
        return None
    return _ANONYMOUS_INDEX.sub("$", symbol)


def infer_app_prefix(symbols: Iterable[str]) -> str:
    """The app's namespace: the commonest two-segment prefix of non-platform frames."""
    counts = Counter(
        ".".join(s.split(".")[:2]) + "."
        for s in symbols
        if not s.startswith(PLATFORM_PREFIXES)
    )
    return counts.most_common(1)[0][0] if counts else ""


def collapse_cycles(items: Sequence[str], max_cycle: int = 4) -> tuple[str, ...]:
    """Remove immediate repeats, so recursion depth does not change the result."""
    result = list(items)
    for size in range(1, max_cycle + 1):
        kept: list[str] = []
        for item in result:
            kept.append(item)
            n = len(kept)
            if n >= 2 * size and kept[n - size:] == kept[n - 2 * size:n - size]:
                del kept[n - size:]
        result = kept
    return tuple(result)
