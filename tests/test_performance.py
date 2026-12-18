import time

from crashcat.tracker import Tracker

from .conftest import APP, make_report, weekly

BUGS = [
    dict(exception=f"java.lang.RuntimeException: bug {k}", frames=(f"{APP}.m{k}.C{k}.run", f"{APP}.m{k}.D{k}.go"))
    for k in range(40)
]


def synthetic_week(start, count):
    return weekly(*(make_report(f"r_{start + n}", user=f"u_{(start + n) % 5000}", line=n % 300, **BUGS[n % 40])
                    for n in range(count)))


def timed_ingest(count):
    tracker = Tracker()
    text = synthetic_week(0, count)
    began = time.perf_counter()
    tracker.ingest_text("w", text)
    return time.perf_counter() - began, tracker


def test_throughput_and_linear_scaling():
    small, _ = timed_ingest(2_000)
    large, tracker = timed_ingest(16_000)
    assert len(tracker.issues) == 40
    assert large < 30                       # generous absolute bound for a slow CI machine
    assert large < small * 8 * 2.5          # 8x the reports must not cost much more than 8x the time


def test_matching_does_not_scan_all_issues():
    """With 2,000 distinct issues, per-report matching must stay fast (index candidates only)."""
    tracker = Tracker()
    reports = [make_report(f"r_{k}", exception=f"java.lang.RuntimeException: bug {k}",
                           frames=(f"{APP}.m{k}.C{k}.run", f"{APP}.shared.Base.go")) for k in range(2_000)]
    began = time.perf_counter()
    tracker.ingest_text("w", weekly(*reports))
    assert time.perf_counter() - began < 15 and len(tracker.issues) == 2_000
