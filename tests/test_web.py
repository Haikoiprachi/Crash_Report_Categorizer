"""The JSON API and static pages, exercised over real HTTP on an ephemeral port."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from crashcat.storage import load_tracker
from crashcat.tracker import Tracker
from crashcat.web import Service, make_server

from .conftest import make_report, weekly

WEEK1 = weekly(
    make_report("r_1", user="u_1"),
    make_report("r_2", user="u_2"),
    make_report("r_3", exception="java.lang.NullPointerException: x",
                frames=("com.acme.app.other.Thing.run",), user="u_3"),
)
WEEK2 = weekly(make_report("r_10", user="u_9"))


@pytest.fixture
def server(tmp_path):
    state = tmp_path / "state.json.gz"
    srv = make_server(Service(Tracker(), state), port=0, max_body=10_000)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", state
    srv.shutdown()
    srv.server_close()


def call(base, path, method="GET", body=None):
    request = urllib.request.Request(base + path, data=body, method=method)
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read()


def call_json(base, path, method="GET", body=None):
    status, _, raw = call(base, path, method, body)
    return status, json.loads(raw)


def upload(base, name, text):
    return call_json(base, f"/api/files?name={name}", "POST", text.encode())


def test_static_files_are_served_with_security_headers(server):
    base, _ = server
    for path, kind in [("/", "text/html"), ("/app.js", "text/javascript"), ("/style.css", "text/css")]:
        status, headers, body = call(base, path)
        assert status == 200 and headers["Content-Type"].startswith(kind) and body
        assert headers["Content-Security-Policy"] == "default-src 'self'"
        assert headers["X-Content-Type-Options"] == "nosniff"


def test_page_has_landmarks_and_language(server):
    html = call(server[0], "/")[2].decode()
    for needle in ('lang="en"', "<main>", "<h1>", 'role="status"', "skip", "<caption"):
        assert needle in html


def test_empty_state(server):
    status, data = call_json(server[0], "/api/state")
    assert status == 200 and data == {"files": [], "as_of": None, "issues": []}


def test_import_groups_reports_and_ranks_by_users(server):
    base, _ = server
    status, data = upload(base, "week1.txt", WEEK1)
    assert status == 200
    assert data["summary"]["added"] == 3 and data["summary"]["new_issues"] == 2
    top = data["issues"][0]
    assert top["rank"] == 1 and top["users_now"] == 2 and top["status"] == "new"


def test_second_week_updates_status_and_history(server):
    base, _ = server
    upload(base, "week1.txt", WEEK1)
    _, data = upload(base, "week2.txt", WEEK2)
    by_status = {i["id"]: i for i in data["issues"]}
    assert by_status["ISS-0001"]["status"] == "ongoing"
    assert by_status["ISS-0001"]["history"] == ["new", "ongoing"]
    assert by_status["ISS-0002"]["status"] == "quiet"


def test_as_of_shows_the_past_and_hides_later_issues(server):
    base, _ = server
    upload(base, "week1.txt", WEEK1)
    upload(base, "week2.txt", weekly(make_report("r_20", exception="java.lang.Error: later",
                                                  frames=("com.acme.app.z.Late.go",), user="u_5")))
    _, past = call_json(base, "/api/state?as_of=0")
    assert past["as_of"] == 0 and len(past["issues"]) == 2
    assert all(i["status"] == "new" for i in past["issues"])
    _, now = call_json(base, "/api/state")
    assert len(now["issues"]) == 3
    _, junk = call_json(base, "/api/state?as_of=banana")
    assert junk["as_of"] == 1
    _, out_of_range = call_json(base, "/api/state?as_of=99")
    assert out_of_range["as_of"] == 1


def test_issue_detail_has_trace_and_reports(server):
    base, _ = server
    upload(base, "week1.txt", WEEK1)
    status, issue = call_json(base, "/api/issues/ISS-0001")
    assert status == 200
    assert "IllegalStateException" in issue["example"]["trace"]
    assert [r["id"] for r in issue["reports"]] == ["r_1", "r_2"]
    assert issue["users_total"] == 2 and issue["reports_total"] == 2
    assert issue["releases"] == ["1.0.0"]


def test_issue_detail_respects_as_of(server):
    base, _ = server
    upload(base, "week1.txt", WEEK1)
    upload(base, "week2.txt", weekly(make_report("r_30", exception="java.lang.Error: later",
                                                  frames=("com.acme.app.z.Late.go",))))
    assert call_json(base, "/api/issues/ISS-0003?as_of=0")[0] == 404
    assert call_json(base, "/api/issues/ISS-0003")[0] == 200
    _, early = call_json(base, "/api/issues/ISS-0001?as_of=0")
    assert early["reports_total"] == 2


def test_unknown_issue_and_route_are_404_json(server):
    base, _ = server
    assert call_json(base, "/api/issues/ISS-9999")[0] == 404
    status, data = call_json(base, "/api/nope")
    assert status == 404 and "error" in data
    assert call_json(base, "/api/nope", "POST", b"")[0] == 404


def test_reimporting_same_file_is_a_noop(server):
    base, _ = server
    upload(base, "week1.txt", WEEK1)
    _, again = upload(base, "week1.txt", WEEK1)
    assert again["summary"]["already_imported"] is True
    assert len(again["files"]) == 1


def test_bad_input_is_reported_not_crashed(server):
    base, _ = server
    status, data = upload(base, "junk.txt", "this is not a crash report\n=== report broken\n")
    assert status == 200
    assert data["summary"]["added"] == 0 and data["summary"]["invalid"] >= 1
    assert data["issues"] == []
    status, data = call_json(base, "/api/files", "POST", b"\xff\xfe\x00 garbage")
    assert status == 200


def test_oversized_upload_is_rejected(server):
    base, _ = server
    status, data = call_json(base, "/api/files?name=big.txt", "POST", b"x" * 20_000)
    assert status == 413 and "too large" in data["error"].lower()


def test_state_persists_and_reset_clears_it(server):
    base, state = server
    upload(base, "week1.txt", WEEK1)
    assert len(load_tracker(state).issues) == 2
    _, data = call_json(base, "/api/reset", "POST", b"")
    assert data["issues"] == [] and data["files"] == []
    assert not state.exists()


def test_report_trace_endpoint(server):
    base, _ = server
    upload(base, "week1.txt", WEEK1)
    status, data = call_json(base, "/api/issues/ISS-0001/reports/r_2")
    assert status == 200 and "IllegalStateException" in data["trace"]
    assert call_json(base, "/api/issues/ISS-0001/reports/r_3")[0] == 404


def test_merged_issue_id_resolves_to_survivor(server):
    base, _ = server
    upload(base, "week1.txt", WEEK1)
    service_tracker = Tracker()
    service_tracker.ingest_text("w", WEEK1, "h")
    service_tracker.merged_into["ISS-0099"] = "ISS-0001"
    srv = make_server(Service(service_tracker), port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        status, data = call_json(f"http://127.0.0.1:{srv.server_address[1]}", "/api/issues/ISS-0099")
        assert status == 200 and data["id"] == "ISS-0001"
    finally:
        srv.shutdown()
        srv.server_close()
