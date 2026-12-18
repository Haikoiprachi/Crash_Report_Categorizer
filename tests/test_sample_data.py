"""End-to-end checks on the supplied dataset. Expected values are derived independently
of the implementation (plain regex passes over the raw files)."""
import re
from collections import Counter, defaultdict

import pytest

from crashcat.parsing import iter_blocks
from crashcat.tracker import Tracker

pytestmark = pytest.mark.usefixtures("data_dir")

TIME = re.compile(r"^time: \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$", re.M)


def crude_valid_blocks(text):
    """A deliberately naive validity check, written separately from crashcat.parsing."""
    result = []
    for chunk in re.split(r"(?m)^(?==== report )", text)[1:]:
        match = re.match(r"=== report (\S+) ===\n", chunk)
        if (match and TIME.search(chunk) and re.search(r"^release: \S", chunk, re.M)
                and re.search(r"^device: \S", chunk, re.M) and re.search(r"^crashed: (yes|no)$", chunk, re.M)
                and re.search(r"^\s+at \S+\(", chunk, re.M)):
            user = re.search(r"^user: (\S+)", chunk, re.M)
            result.append((match.group(1), user.group(1) if user else None))
    return result


@pytest.fixture(scope="module")
def run(data_dir):
    tracker, history, expected = Tracker(), [], []
    seen = set()
    for week in range(1, 5):
        path = data_dir / f"reports-week{week}.txt"
        text = path.read_text(encoding="utf-8")
        summary = tracker.ingest_file(path)
        valid = crude_valid_blocks(text)
        fresh = [(i, u) for i, u in valid if i not in seen]
        unique_fresh = dict(fresh)
        expected.append({
            "blocks": text.count("\n=== report ") + text.startswith("=== report "),
            "added": len(unique_fresh), "duplicates": len(valid) - len(unique_fresh),
            "users": unique_fresh,
        })
        seen |= set(unique_fresh)
        history.append((summary, {i.id: tracker.status(i) for i in tracker.issues.values()}))
    return tracker, history, expected


def test_every_block_is_accounted_for_in_every_file(run):
    _, history, expected = run
    for (summary, _), want in zip(history, expected):
        assert summary.added + summary.duplicates + summary.invalid == want["blocks"]


def test_added_and_duplicate_counts_match_independent_count(run):
    _, history, expected = run
    for (summary, _), want in zip(history, expected):
        assert (summary.added, summary.duplicates) == (want["added"], want["duplicates"])


def test_known_dirty_inputs_are_reported_as_invalid(run):
    _, history, _ = run
    for summary, _ in history:
        assert summary.invalid >= 15 and "malformed header" in summary.invalid_reasons


def test_every_added_report_is_under_exactly_one_issue(run):
    tracker, _, expected = run
    ids = [r.id for i in tracker.issues.values() for r in i.reports]
    assert len(ids) == len(set(ids)) == sum(w["added"] for w in expected)


def test_issue_user_counts_match_independent_counts(run):
    tracker, _, expected = run
    user_of = {}
    for want in expected:
        user_of.update(want["users"])
    for issue in tracker.issues.values():
        assert issue.users == {user_of[r.id] for r in issue.reports if user_of[r.id]}


def test_ids_are_stable_and_issues_never_disappear(run):
    tracker, history, _ = run
    for (_, before), (_, after) in zip(history, history[1:]):
        for issue_id in before:
            assert issue_id in after or tracker.merged_into[issue_id] in after   # only a merge may retire an id
    assert all(target in tracker.issues for target in tracker.merged_into.values())


def test_statuses_follow_the_assignment_rules(run):
    """Re-derive each week's status from which weeks the issue has reports in."""
    tracker, history, _ = run
    for number, (_, statuses) in enumerate(history):
        for issue_id, status in statuses.items():
            if issue_id not in tracker.issues:
                continue                       # merged away later; its history lives on under the kept id
            seen = {w for w in tracker.issues[issue_id].per_file if w <= number}
            if number not in seen:
                want = "quiet"
            elif seen == {number}:
                want = "new"
            else:
                want = "ongoing" if number - 1 in seen else "back"
            assert status == want


def test_all_four_statuses_occur_in_the_dataset(run):
    _, history, _ = run
    seen = Counter(status for _, statuses in history for status in statuses.values())
    assert set(seen) == {"new", "ongoing", "back", "quiet"}


def test_grouping_accuracy_on_labelled_sample(data_dir):
    text = (data_dir / "labelled-sample.txt").read_text(encoding="utf-8")
    label_of = {b.header.split()[2]: b.fields["issue_id"] for b in iter_blocks(text.splitlines())}
    tracker = Tracker()
    tracker.ingest_text("labelled", text)
    pairs = lambda n: n * (n - 1) // 2  # noqa: E731
    joint = Counter((i.id, label_of[r.id]) for i in tracker.issues.values() for r in i.reports)
    per_cluster, per_label = Counter(), Counter()
    for (cluster, label), n in joint.items():
        per_cluster[cluster] += n
        per_label[label] += n
    tp = sum(pairs(n) for n in joint.values())
    precision = tp / sum(pairs(n) for n in per_cluster.values())
    recall = tp / sum(pairs(n) for n in per_label.values())
    assert precision == 1.0           # no false merges at all
    assert recall >= 0.995


def test_labelled_reports_are_not_a_weekly_import(data_dir):
    """labelled-sample.txt is week-1 data; ingesting it must not be needed or change week results."""
    week1 = {b.header.split()[2] for b in iter_blocks((data_dir / "reports-week1.txt").read_text(encoding="utf-8").splitlines())}
    labelled = {b.header.split()[2] for b in iter_blocks((data_dir / "labelled-sample.txt").read_text(encoding="utf-8").splitlines())}
    assert labelled <= week1
