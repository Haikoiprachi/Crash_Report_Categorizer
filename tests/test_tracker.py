"""Issue matching, identity, lifecycle and statistics on small synthetic weeks."""
import pytest

from crashcat.tracker import Tracker

from .conftest import APP, make_report, weekly

NAN = dict(exception="java.lang.IllegalArgumentException: Cannot round NaN value.",
           frames=(f"{APP}.insights.MoodChart.drawAverage", f"{APP}.insights.MoodChart.onDraw"))
SYNC = dict(exception="java.net.SocketTimeoutException: timeout",
            frames=(f"{APP}.sync.SyncClient.push", f"{APP}.sync.SyncWorker.doWork"))


def issue_of(tracker, report_id):
    return next(i for i in tracker.issues.values() if any(r.id == report_id for r in i.reports))


def statuses(tracker):
    return {i.id: tracker.status(i) for i in tracker.issues.values()}


def test_appendix_example_statuses_over_four_weeks():
    """The worked example of the assignment: A = NaN chart, B = sync timeout."""
    t = Tracker()
    weeks = [
        [make_report("r_01", **NAN)],
        [make_report("r_02", **NAN), make_report("r_03", **SYNC)],
        [make_report("r_04", **SYNC)],
        [make_report("r_05", **NAN)],
    ]
    expected = [
        {"A": "new"},
        {"A": "ongoing", "B": "new"},
        {"A": "quiet", "B": "ongoing"},
        {"A": "back", "B": "quiet"},
    ]
    for number, (reports, want) in enumerate(zip(weeks, expected), 1):
        t.ingest_text(f"w{number}", weekly(*reports))
        a, b = issue_of(t, "r_01"), (issue_of(t, "r_03") if number > 1 else None)
        got = {"A": t.status(a)}
        if b:
            got["B"] = t.status(b)
        assert got == want
    assert len(t.issues) == 2


def test_issue_ids_never_change_and_quiet_issues_are_kept():
    t = Tracker()
    t.ingest_text("w1", make_report("r_1", **NAN))
    original = issue_of(t, "r_1").id
    t.ingest_text("w2", make_report("r_2", **SYNC))
    assert original in t.issues and t.status(t.issues[original]) == "quiet"
    t.ingest_text("w3", make_report("r_3", **NAN))
    assert issue_of(t, "r_3").id == original and t.status(t.issues[original]) == "back"


def test_new_release_does_not_create_a_new_issue():
    t = Tracker()
    t.ingest_text("w1", make_report("r_1", release="1.0.0", line=10, **NAN))
    t.ingest_text("w2", make_report("r_2", release="2.0.0", line=77, **NAN))
    assert len(t.issues) == 1
    assert next(iter(t.issues.values())).releases == {"1.0.0", "2.0.0"}


def test_same_exception_type_alone_never_merges():
    t = Tracker()
    t.ingest_text("w1", weekly(
        make_report("r_1", exception="java.lang.NullPointerException", frames=(f"{APP}.a.Editor.save",)),
        make_report("r_2", exception="java.lang.NullPointerException", frames=(f"{APP}.b.Sync.merge",)),
    ))
    assert len(t.issues) == 2


def test_twin_bugs_sharing_one_helper_frame_stay_apart():
    helper = f"{APP}.ui.BaseFragment.getBinding"
    msg = "kotlin.UninitializedPropertyAccessException: lateinit property binding has not been initialized"
    t = Tracker()
    t.ingest_text("w1", weekly(
        make_report("r_1", exception=msg, frames=(helper, f"{APP}.profile.ProfileFragment.onDestroyView")),
        make_report("r_2", exception=msg, frames=(helper, f"{APP}.search.SearchFragment.onResume")),
        make_report("r_3", exception=msg, frames=(helper, f"{APP}.profile.ProfileFragment.onDestroyView")),
    ))
    assert len(t.issues) == 2
    assert issue_of(t, "r_1") is issue_of(t, "r_3") and issue_of(t, "r_1") is not issue_of(t, "r_2")


def test_same_stack_with_changing_message_values_is_one_issue():
    t = Tracker()
    t.ingest_text("w1", weekly(*[
        make_report(f"r_{n}", exception=f"java.lang.RuntimeException: Sync failed for {n * 7} entries",
                    frames=(f"{APP}.sync.W.doWork",)) for n in range(1, 6)
    ]))
    assert len(t.issues) == 1


def test_wrapped_exceptions_group_by_root_cause():
    def wrapped(report_id, cause):
        trace = f"java.lang.RuntimeException: Unable to start activity\n\tat android.app.A.launch(A.java:1)\nCaused by: {cause}\n\tat {APP}.E.onCreate(E.kt:5)\n"
        return make_report(report_id).split("\n\n")[0] + "\n\n" + trace
    t = Tracker()
    t.ingest_text("w1", weekly(
        wrapped("r_1", "java.lang.IllegalArgumentException: Unknown entry type: VOICE"),
        wrapped("r_2", "java.lang.IllegalArgumentException: Unknown entry type: VIDEO"),
        wrapped("r_3", "java.lang.NullPointerException: Parameter specified as non-null is null"),
    ))
    assert issue_of(t, "r_1") is issue_of(t, "r_2") and issue_of(t, "r_1") is not issue_of(t, "r_3")


def test_renamed_method_in_newer_release_keeps_the_issue():
    msg = "java.lang.IllegalStateException: Draft 11111111-2222-3333-4444-555555555555 already committed"
    t = Tracker()
    t.ingest_text("w1", make_report("r_1", release="4.2.0", exception=msg,
                                    frames=(f"{APP}.editor.DraftStore.autosave", f"{APP}.editor.EditorViewModel.save")))
    t.ingest_text("w2", make_report("r_2", release="4.3.0", exception=msg.replace("1111", "9999"),
                                    frames=(f"{APP}.editor.DraftRepository.persist", f"{APP}.editor.EditorViewModel.save")))
    assert len(t.issues) == 1


def test_rename_is_not_assumed_within_the_same_release():
    msg = "java.lang.IllegalStateException: Draft already committed here"
    t = Tracker()
    t.ingest_text("w1", weekly(
        make_report("r_1", release="4.2.0", exception=msg, frames=(f"{APP}.editor.DraftStore.autosave",)),
        make_report("r_2", release="4.2.0", exception=msg, frames=(f"{APP}.other.Different.method",)),
    ))
    assert len(t.issues) == 2


def test_rename_with_two_possible_old_issues_is_left_new():
    msg = "java.lang.IllegalStateException: Draft already committed here"
    old = lambda rid, cls: make_report(rid, release="1.0.0", exception=msg, frames=(f"{APP}.editor.{cls}.go", f"{APP}.editor.Shared.entry"))  # noqa: E731
    t = Tracker()
    t.ingest_text("w1", weekly(old("r_1", "One"), old("r_2", "Two").replace("Shared.entry", "Other.entry")))
    assert len(t.issues) == 2
    t.ingest_text("w2", make_report("r_3", release="2.0.0", exception=msg, frames=(f"{APP}.editor.Renamed.go", f"{APP}.editor.Shared.entry")))
    assert len(t.issues) == 3  # ambiguous: do not guess


def test_bridging_report_merges_split_issue_keeping_oldest_id():
    msg = "android.database.SQLiteLockedException: database is locked"
    shared = (f"{APP}.data.Dao.update", f"{APP}.data.Repo.save")
    t = Tracker()
    t.ingest_text("w1", weekly(
        make_report("r_1", exception=msg, frames=(*shared, f"{APP}.sync.Worker.apply")),
        make_report("r_2", exception=msg, frames=(f"{APP}.data.Dao.insert", f"{APP}.data.Repo.save", f"{APP}.ui.Vm.run")),
    ))
    assert len(t.issues) == 2
    t.ingest_text("w2", make_report("r_3", exception=msg, frames=(*shared, f"{APP}.ui.Vm.run")))
    assert len(t.issues) == 1
    (kept,) = t.issues.values()
    assert kept.id == "ISS-0001" and t.merged_into == {"ISS-0002": "ISS-0001"} and len(kept.reports) == 3


def test_invalid_and_duplicate_reports_are_excluded_and_counted():
    t = Tracker()
    broken = make_report("r_bad").replace("crashed: yes\n", "")
    summary = t.ingest_text("w1", weekly(make_report("r_1", **NAN), make_report("r_1", **NAN), broken,
                                         "=== report ===\nnonsense", make_report("r_2", **NAN)))
    assert (summary.added, summary.duplicates, summary.invalid) == (2, 1, 2)
    assert sum(len(i.reports) for i in t.issues.values()) == 2
    assert summary.invalid_reasons == {"missing crashed": 1, "malformed header": 1}


def test_duplicate_id_across_files_is_a_duplicate_and_first_copy_wins():
    t = Tracker()
    t.ingest_text("w1", make_report("r_1", user="u_first", **NAN))
    s = t.ingest_text("w2", make_report("r_1", user="u_other", release="9.9.9", **NAN))
    assert (s.added, s.duplicates) == (0, 1)
    (issue,) = t.issues.values()
    assert [r.user for r in issue.reports] == ["u_first"] and issue.releases == {"1.0.0"}
    assert t.status(issue) == "quiet"


def test_invalid_report_does_not_claim_its_id():
    t = Tracker()
    t.ingest_text("w1", make_report("r_1", **NAN).replace("crashed: yes\n", ""))
    s = t.ingest_text("w2", make_report("r_1", **NAN))
    assert s.added == 1


def test_reimporting_the_same_file_changes_nothing():
    t = Tracker()
    w1, w2 = make_report("r_1", **NAN), make_report("r_2", **SYNC)
    t.ingest_text("w1", w1)
    t.ingest_text("w2", w2)
    before = statuses(t)
    again = t.ingest_text("w2-copy", w2)
    assert again.already_imported and len(t.files) == 2 and statuses(t) == before


def test_reset_forgets_everything():
    t = Tracker()
    t.ingest_text("w1", make_report("r_1", **NAN))
    t.reset()
    assert not t.issues and not t.files and not t.seen_ids
    s = t.ingest_text("w1", make_report("r_1", **NAN))
    assert s.added == 1 and next(iter(t.issues)) == "ISS-0001"


@pytest.mark.parametrize("text", ["", "\n\n", "no reports at all", "=== report ===\n"])
def test_degenerate_files_do_not_crash(text):
    t = Tracker()
    t.ingest_text("w1", text)
    t.ingest_text("w2", make_report("r_1", **NAN))
    assert len(t.issues) == 1


def test_empty_week_turns_everything_quiet_but_keeps_history():
    t = Tracker()
    t.ingest_text("w1", make_report("r_1", **NAN))
    t.ingest_text("w2", "")
    (issue,) = t.issues.values()
    assert t.status(issue) == "quiet" and len(issue.reports) == 1


def test_reports_in_random_order_group_identically():
    reports = [make_report(f"r_{i}", user=f"u_{i}", **(NAN if i % 2 else SYNC)) for i in range(40)]
    a, b = Tracker(), Tracker()
    a.ingest_text("w", weekly(*reports))
    b.ingest_text("w", weekly(*reversed(reports)))
    groups = lambda t: sorted(sorted(r.id for r in i.reports) for i in t.issues.values())  # noqa: E731
    assert groups(a) == groups(b)


def test_cumulative_statistics_across_files():
    t = Tracker()
    t.ingest_text("w1", weekly(
        make_report("r_1", user="u_1", release="1.0.0", time="2026-11-02T10:00:00Z", **NAN),
        make_report("r_2", user="u_1", release="1.0.0", time="2026-11-03T10:00:00Z", **NAN),
        make_report("r_3", user=None, release="1.0.0", time="2026-11-04T10:00:00Z", **NAN),
    ))
    t.ingest_text("w2", make_report("r_4", user="u_2", release="1.1.0", time="2026-11-10T10:00:00Z", **NAN))
    (issue,) = t.issues.values()
    assert len(issue.reports) == 4 and issue.users == {"u_1", "u_2"}   # anonymous report: reports only
    assert issue.releases == {"1.0.0", "1.1.0"}
    assert issue.first_seen.day == 2 and issue.last_seen.day == 10
    assert issue.per_file[0].reports == 3 and issue.per_file[0].users == {"u_1"}
    assert issue.per_file[1].reports == 1 and issue.example.id == "r_1"


def test_title_is_readable():
    t = Tracker()
    t.ingest_text("w1", make_report("r_1", **NAN))
    (issue,) = t.issues.values()
    assert issue.title == "IllegalArgumentException: Cannot round NaN value. in MoodChart.drawAverage"


def test_no_app_frames_still_groups_by_framework_frames():
    fw = dict(exception="java.lang.IndexOutOfBoundsException: Inconsistency detected. Invalid view holder",
              frames=(), tail=("androidx.recyclerview.widget.RecyclerView.layout", "androidx.recyclerview.widget.RecyclerView.onLayout"))
    t = Tracker()
    t.ingest_text("w1", weekly(make_report("r_1", **fw), make_report("r_2", **fw), make_report("r_3", **NAN)))
    assert len(t.issues) == 2


def test_status_in_a_past_file_ignores_later_files():
    tracker = Tracker()
    tracker.ingest_text("w1", weekly(make_report("r_1")), "h1")
    tracker.ingest_text("w2", weekly(make_report("r_2", user="u_2")), "h2")
    issue = next(iter(tracker.issues.values()))
    assert [issue.status(n) for n in (0, 1)] == ["new", "ongoing"]
