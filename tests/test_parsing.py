import pytest

from crashcat.models import InvalidBlock, Report
from crashcat.parsing import build_report, iter_blocks, parse_time

from .conftest import make_report


def parse_all(text):
    return [build_report(b) for b in iter_blocks(text.splitlines())]


def test_valid_report_fields():
    (report,) = parse_all(make_report("r_x", user="u_9", crashed="no"))
    assert isinstance(report, Report)
    assert (report.id, report.user, report.crashed, report.release) == ("r_x", "u_9", False, "1.0.0")
    assert report.time.isoformat() == "2026-11-02T10:00:00+00:00"
    assert report.trace.startswith("java.lang.IllegalStateException: boom")


def test_missing_user_is_valid_and_anonymous():
    (report,) = parse_all(make_report(user=None))
    assert report.user is None


@pytest.mark.parametrize("field", ["time", "release", "device", "crashed"])
def test_missing_required_field_is_invalid(field):
    text = "\n".join(l for l in make_report().splitlines() if not l.startswith(field + ":"))
    (result,) = parse_all(text)
    assert isinstance(result, InvalidBlock) and result.reason == f"missing {field}"


def test_empty_field_value_is_invalid():
    (result,) = parse_all(make_report().replace("release: 1.0.0", "release: "))
    assert isinstance(result, InvalidBlock)


@pytest.mark.parametrize("bad_time", ["yesterday", "2026-11-0", "", "12", "2026-13-45T00:00:00Z"])
def test_unparseable_time_is_invalid(bad_time):
    (result,) = parse_all(make_report(time=bad_time))
    assert isinstance(result, InvalidBlock)


def test_unknown_crashed_value_is_invalid():
    (result,) = parse_all(make_report(crashed="maybe"))
    assert result.reason == "invalid crashed value"


def test_missing_stack_trace_is_invalid():
    text = make_report().split("\n\n")[0] + "\n\n"
    (result,) = parse_all(text)
    assert result.reason == "missing stack trace"


def test_exception_line_without_frames_is_invalid():
    text = make_report().split("\n\n")[0] + "\n\njava.lang.RuntimeException\n"
    (result,) = parse_all(text)
    assert result.reason == "missing stack trace"


@pytest.mark.parametrize("header", ["=== report ===", "=== report  ===", "=== report r_1", "=== report a b ==="])
def test_malformed_headers_are_invalid_not_fatal(header):
    text = make_report().replace("=== report r_1 ===", header)
    (result,) = parse_all(text)
    assert isinstance(result, InvalidBlock) and result.reason == "malformed header"


def test_truncated_block_does_not_hide_the_next_report():
    text = "=== report r_cut ===\ntime: 2026-11-02T10:00:00Z\nrele\n\n" + make_report("r_ok")
    results = parse_all(text)
    assert [type(r) for r in results] == [InvalidBlock, Report]
    assert results[1].id == "r_ok"


def test_text_before_first_header_is_reported_invalid():
    results = parse_all("garbage line\n" + make_report("r_ok"))
    assert isinstance(results[0], InvalidBlock) and isinstance(results[1], Report)


def test_empty_and_whitespace_files_have_no_blocks():
    assert parse_all("") == [] and parse_all("\n  \n\n") == []


def test_crlf_and_lf_give_identical_reports():
    lf = make_report()
    assert parse_all(lf.replace("\n", "\r\n")) == parse_all(lf)


def test_extra_whitespace_around_values_is_tolerated():
    text = make_report().replace("release: 1.0.0", "release:    1.0.0   ")
    (report,) = parse_all(text)
    assert report.release == "1.0.0"


def test_unicode_is_preserved():
    (report,) = parse_all(make_report(device="Pixel 8 – 日本語 (Android 15)", exception="java.lang.RuntimeException: ü ✓"))
    assert "日本語" in report.device and "✓" in report.trace


def test_unknown_extra_fields_are_ignored():
    (report,) = parse_all(make_report(extra=("issue_id: issue-01",)))
    assert isinstance(report, Report)


def test_field_order_does_not_matter():
    lines = make_report().splitlines()
    shuffled = [lines[0], lines[4], lines[2], lines[1], lines[3], *lines[5:]]
    assert isinstance(parse_all("\n".join(shuffled))[0], Report)


def test_many_reports_in_one_file_keep_order():
    text = "\n".join(make_report(f"r_{i}") for i in range(50))
    assert [r.id for r in parse_all(text)] == [f"r_{i}" for i in range(50)]


def test_parse_time_accepts_offsets_and_naive():
    assert parse_time("2026-11-02T10:00:00+05:30").utcoffset().total_seconds() == 19800
    assert parse_time("2026-11-02T10:00:00").tzinfo is not None
