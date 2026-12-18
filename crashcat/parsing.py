"""Split a weekly file into report blocks and validate each block.

Parsing is line based and streaming, and a malformed block can only ever make
itself invalid: it never raises and never swallows its neighbours.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Iterable, Iterator

from .models import InvalidBlock, Report

_HEADER_START = re.compile(r"^===\s*report\b")
_HEADER = re.compile(r"^=== report (\S+) ===\s*$")
_FIELD = re.compile(r"^([a-z_]+):[ \t]*(.*)$")
_FRAME_LINE = re.compile(r"^\s+at\s+\S+\(.*\)\s*$")
REQUIRED_FIELDS = ("time", "release", "device", "crashed")


class RawBlock:
    """Header line, key/value fields and trace text of one block, unvalidated."""

    __slots__ = ("header", "fields", "trace")

    def __init__(self, header: str, fields: dict[str, str], trace: str) -> None:
        self.header = header
        self.fields = fields
        self.trace = trace


def iter_blocks(lines: Iterable[str]) -> Iterator[RawBlock]:
    """Yield one RawBlock per `=== report ... ===` header (also malformed ones).

    Text before the first header becomes a block with an empty header so that it
    is reported as invalid instead of being dropped silently.
    """
    header: str | None = None
    body: list[str] = []
    for line in lines:
        line = line.rstrip("\r\n")
        if _HEADER_START.match(line):
            if header is not None or any(b.strip() for b in body):
                yield _make_block(header or "", body)
            header, body = line, []
        else:
            body.append(line)
    if header is not None or any(b.strip() for b in body):
        yield _make_block(header or "", body)


def _make_block(header: str, body: list[str]) -> RawBlock:
    fields: dict[str, str] = {}
    pos = 0
    while pos < len(body):
        line = body[pos]
        match = _FIELD.match(line)
        if match:
            fields.setdefault(match.group(1), match.group(2).strip())
        elif line.strip():
            break
        pos += 1
    return RawBlock(header, fields, "\n".join(body[pos:]).strip("\n"))


def build_report(block: RawBlock) -> Report | InvalidBlock:
    """Validate a block according to the assignment's definition of valid."""
    match = _HEADER.match(block.header)
    if not match:
        return InvalidBlock("malformed header", block.header)
    report_id = match.group(1)
    for name in REQUIRED_FIELDS:
        if not block.fields.get(name):
            return InvalidBlock(f"missing {name}", block.header)
    time = parse_time(block.fields["time"])
    if time is None:
        return InvalidBlock("invalid time", block.header)
    crashed = {"yes": True, "no": False}.get(block.fields["crashed"].lower())
    if crashed is None:
        return InvalidBlock("invalid crashed value", block.header)
    if not any(_FRAME_LINE.match(line) for line in block.trace.split("\n")):
        return InvalidBlock("missing stack trace", block.header)
    return Report(
        id=report_id,
        time=time,
        release=block.fields["release"],
        device=block.fields["device"],
        crashed=crashed,
        user=block.fields.get("user") or None,
        trace=block.trace,
    )


def parse_time(value: str) -> datetime | None:
    """Parse an ISO-8601 timestamp; naive values are taken as UTC."""
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
