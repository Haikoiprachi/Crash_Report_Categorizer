"""Local web interface: a small JSON API plus one static page (standard library only).

Routes
    GET  /api/state[?as_of=N]            files read so far and the ranked issues as of file N
    POST /api/files?name=week1.txt       import one weekly file (request body = file contents)
    GET  /api/issues/<id>[?as_of=N]      one issue with its example trace and reports
    GET  /api/issues/<id>/reports/<rid>  the full stack trace of one report
    POST /api/reset                      forget everything
"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import asdict
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .issues import Issue
from .models import FileSummary
from .storage import save_tracker
from .tracker import Tracker
from .views import clamp_as_of, issue_row, ranked_rows

STATIC_DIR = Path(__file__).with_name("static")
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
}
MAX_BODY_BYTES = 512 * 1024 * 1024
MAX_REPORTS_LISTED = 500


class ApiError(Exception):
    def __init__(self, status: HTTPStatus, message: str) -> None:
        super().__init__(message)
        self.status, self.message = status, message


class Service:
    """The operations behind the API. One lock keeps concurrent requests consistent."""

    def __init__(self, tracker: Tracker, state_path: str | Path | None = None) -> None:
        self.tracker = tracker
        self.state_path = state_path
        self.lock = threading.Lock()

    def state(self, as_of: int | None) -> dict:
        return {
            "files": [_file_json(f) for f in self.tracker.files],
            "as_of": clamp_as_of(self.tracker, as_of) if self.tracker.files else None,
            "issues": [_json(r) for r in ranked_rows(self.tracker, as_of)],
        }

    def ingest(self, name: str, data: bytes) -> dict:
        summary = self.tracker.ingest_bytes(name, data)
        if self.state_path:
            save_tracker(self.tracker, self.state_path)
        return {"summary": _file_json(summary), **self.state(None)}

    def reset(self) -> dict:
        self.tracker.reset()
        if self.state_path:
            Path(self.state_path).unlink(missing_ok=True)
        return self.state(None)

    def issue(self, issue_id: str, as_of: int | None) -> dict:
        issue = self._find(issue_id)
        at = clamp_as_of(self.tracker, as_of)
        if issue.first_file > at:
            raise ApiError(HTTPStatus.NOT_FOUND, f"{issue.id} did not exist yet at that file")
        row = _json(issue_row(issue, 0, at))
        return {
            **row,
            "example": {"id": issue.example.id, "trace": issue.example.trace},
            "reports_total_listed": min(len(issue.reports), MAX_REPORTS_LISTED),
            "reports": [_report_json(r) for r in issue.reports[:MAX_REPORTS_LISTED]],
        }

    def trace(self, issue_id: str, report_id: str) -> dict:
        report = next((r for r in self._find(issue_id).reports if r.id == report_id), None)
        if report is None:
            raise ApiError(HTTPStatus.NOT_FOUND, f"No report {report_id} in {issue_id}")
        return {"id": report.id, "trace": report.trace}

    def _find(self, issue_id: str) -> Issue:
        issue_id = self.tracker.merged_into.get(issue_id, issue_id)
        issue = self.tracker.issues.get(issue_id)
        if issue is None:
            raise ApiError(HTTPStatus.NOT_FOUND, f"Unknown issue: {issue_id}")
        return issue


def _json(obj) -> dict:
    return {k: v.isoformat() if isinstance(v, datetime) else v for k, v in asdict(obj).items()}


def _file_json(summary: FileSummary) -> dict:
    return {**asdict(summary), "invalid_reasons": dict(summary.invalid_reasons)}


def _report_json(report) -> dict:
    return {
        "id": report.id, "time": report.time.isoformat(), "release": report.release,
        "user": report.user, "crashed": report.crashed, "device": report.device,
    }


class Handler(BaseHTTPRequestHandler):
    service: Service
    max_body: int = MAX_BODY_BYTES
    ISSUE = re.compile(r"^/api/issues/([\w-]+)$")
    TRACE = re.compile(r"^/api/issues/([\w-]+)/reports/([^/]+)$")

    def do_GET(self) -> None:
        self._respond(self._route_get)

    def do_POST(self) -> None:
        self._respond(self._route_post)

    def _route_get(self, path: str, query: dict) -> tuple[bytes, str]:
        if path in STATIC_FILES:
            name, kind = STATIC_FILES[path]
            return (STATIC_DIR / name).read_bytes(), kind
        as_of = _int(query.get("as_of", [None])[0])
        with self.service.lock:
            if path == "/api/state":
                return _body(self.service.state(as_of))
            if match := self.TRACE.match(path):
                return _body(self.service.trace(match[1], unquote(match[2])))
            if match := self.ISSUE.match(path):
                return _body(self.service.issue(match[1], as_of))
        raise ApiError(HTTPStatus.NOT_FOUND, "Not found")

    def _route_post(self, path: str, query: dict) -> tuple[bytes, str]:
        if path == "/api/files":
            name = (query.get("name", [""])[0] or "upload.txt")[:200]
            data = self._read_body()
            with self.service.lock:
                return _body(self.service.ingest(name, data))
        if path == "/api/reset":
            with self.service.lock:
                return _body(self.service.reset())
        raise ApiError(HTTPStatus.NOT_FOUND, "Not found")

    def _read_body(self) -> bytes:
        length = _int(self.headers.get("Content-Length"))
        if length is None:
            raise ApiError(HTTPStatus.LENGTH_REQUIRED, "Content-Length is required")
        if length > self.max_body:
            raise ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "File too large")
        return self.rfile.read(length)

    def _respond(self, route) -> None:
        url = urlparse(self.path)
        try:
            body, kind = route(url.path, parse_qs(url.query))
            status = HTTPStatus.OK
        except ApiError as error:
            body, kind = _body({"error": error.message})[0], "application/json"
            status = error.status
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args) -> None:  # keep the terminal quiet
        pass


def _body(payload: dict) -> tuple[bytes, str]:
    return json.dumps(payload).encode("utf-8"), "application/json"


def _int(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def make_server(service: Service, host: str = "127.0.0.1", port: int = 8000,
                max_body: int = MAX_BODY_BYTES) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"service": service, "max_body": max_body})
    return ThreadingHTTPServer((host, port), handler)
