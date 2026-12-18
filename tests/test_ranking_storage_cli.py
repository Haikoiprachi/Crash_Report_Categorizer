import json

import pytest

from crashcat.cli import main
from crashcat.ranking import CAUGHT_ERROR_WEIGHT, impact
from crashcat.storage import load_tracker, save_tracker
from crashcat.tracker import Tracker

from .conftest import APP, make_report, weekly

BUG_A = dict(exception="java.lang.RuntimeException: bug a", frames=(f"{APP}.a.A.run",))
BUG_B = dict(exception="java.lang.RuntimeException: bug b", frames=(f"{APP}.b.B.run",))


def reports(prefix, count, bug, crashed="yes", anonymous=False):
    return [make_report(f"{prefix}{n}", user=None if anonymous else f"{prefix}u{n}", crashed=crashed, **bug) for n in range(count)]


def order(tracker):
    return [i.title.split(" in ")[0] for i in tracker.ranked()]


def test_more_distinct_users_ranks_higher_than_more_reports():
    t = Tracker()
    many_reports_one_user = [make_report(f"a{n}", user="u_same", **BUG_A) for n in range(50)]
    t.ingest_text("w1", weekly(*many_reports_one_user, *reports("b", 5, BUG_B)))
    assert order(t) == ["RuntimeException: bug b", "RuntimeException: bug a"]


def test_current_week_beats_lifetime_history():
    t = Tracker()
    t.ingest_text("w1", weekly(*reports("a", 30, BUG_A)))
    t.ingest_text("w2", weekly(*reports("b", 3, BUG_B)))
    assert order(t)[0] == "RuntimeException: bug b"          # 3 users now beats 30 users last week
    quiet = t.issues["ISS-0001"]
    assert impact(quiet, t.current) == 0 and len(quiet.users) == 30


def test_crashes_weigh_more_than_caught_errors():
    t = Tracker()
    t.ingest_text("w1", weekly(*reports("a", 4, BUG_A, crashed="no"), *reports("b", 2, BUG_B, crashed="yes")))
    a, b = t.issues["ISS-0001"], t.issues["ISS-0002"]
    assert impact(a, 0) == 4 * CAUGHT_ERROR_WEIGHT and impact(b, 0) == 2
    assert t.ranked()[0] is b


def test_anonymous_reports_are_never_a_common_user():
    t = Tracker()
    t.ingest_text("w1", weekly(*reports("a", 10, BUG_A, anonymous=True)))
    (issue,) = t.issues.values()
    assert len(issue.reports) == 10 and issue.users == set() and impact(issue, 0) == 0


def test_user_who_crashed_and_saw_caught_error_counts_once_as_crashed():
    t = Tracker()
    t.ingest_text("w1", weekly(make_report("r_1", user="u_1", crashed="no", **BUG_A),
                               make_report("r_2", user="u_1", crashed="yes", **BUG_A)))
    assert impact(t.issues["ISS-0001"], 0) == 1


def test_ranking_uses_no_future_information():
    t = Tracker()
    t.ingest_text("w1", weekly(*reports("a", 2, BUG_A)))
    snapshot = [i.id for i in t.ranked()]
    t.ingest_text("w2", weekly(*reports("b", 9, BUG_B)))
    assert snapshot == ["ISS-0001"]


def test_state_roundtrip_preserves_results_and_continues(tmp_path):
    t = Tracker()
    t.ingest_text("w1", weekly(make_report("r_1", **BUG_A), make_report("r_2", **BUG_B)))
    t.ingest_text("w2", make_report("r_3", release="2.0", **BUG_A))
    path = tmp_path / "state.json.gz"
    save_tracker(t, path)
    loaded = load_tracker(path)
    snapshot = lambda x: [(i.id, x.status(i), len(i.reports), sorted(i.users), sorted(i.releases)) for i in x.ranked()]  # noqa: E731
    assert snapshot(loaded) == snapshot(t)
    for tracker in (t, loaded):   # both continue identically
        tracker.ingest_text("w3", weekly(make_report("r_3", **BUG_A), make_report("r_4", **BUG_B)))
    assert snapshot(loaded) == snapshot(t)


def test_state_with_unknown_version_is_rejected(tmp_path):
    import gzip
    path = tmp_path / "bad.json.gz"
    with gzip.open(path, "wt") as handle:
        json.dump({"version": 99}, handle)
    with pytest.raises(ValueError):
        load_tracker(path)


def test_cli_ingest_show_reset(tmp_path, capsys):
    f1, f2 = tmp_path / "w1.txt", tmp_path / "w2.txt"
    f1.write_text(weekly(make_report("r_1", **BUG_A), make_report("r_1", **BUG_A), "=== report ===\n"))
    f2.write_text(make_report("r_2", **BUG_B))
    state = str(tmp_path / "state.gz")
    assert main(["--state", state, "ingest", str(f1), str(f2)]) == 0
    out = capsys.readouterr().out
    assert "added to issues: 1   duplicates: 1   invalid: 1" in out
    assert "new" in out and "quiet" in out
    assert main(["--state", state, "show", "ISS-0001", "--traces"]) == 0
    shown = capsys.readouterr().out
    assert "ISS-0001" in shown and "Example stack trace" in shown and "r_1" in shown
    assert main(["--state", state, "show", "ISS-9999"]) == 1
    assert main(["--state", state, "reset"]) == 0
    assert main(["--state", state, "issues"]) == 0
    assert "0 issues" in capsys.readouterr().out


def test_cli_skips_unreadable_file_and_keeps_going(tmp_path, capsys):
    good = tmp_path / "w1.txt"
    good.write_text(make_report("r_1", **BUG_A))
    state = str(tmp_path / "state.gz")
    assert main(["--state", state, "ingest", str(tmp_path / "missing.txt"), str(tmp_path), str(good)]) == 0
    captured = capsys.readouterr()
    assert captured.err.count("Skipped") == 2 and "added to issues: 1" in captured.out
