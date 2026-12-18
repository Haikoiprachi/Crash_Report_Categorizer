from crashcat.signature import build_signature, is_informative, mask_message, message_similarity
from crashcat.stack import collapse_cycles, infer_app_prefix, normalise_symbol, parse_stack

from .conftest import APP, frame, make_report

PREFIX = "com.acme."


def trace_of(text: str) -> str:
    return text.split("\n\n", 1)[1]


def sig(**kwargs):
    return build_signature(trace_of(make_report(**kwargs)), PREFIX)


def test_exception_chain_is_split_outermost_first():
    trace = ("java.lang.RuntimeException: wrapper\n" + frame(f"{APP}.A.outer") +
             "\nCaused by: java.io.IOException: disk\n" + frame(f"{APP}.B.inner") + "\n\t... 4 more\n")
    chain = parse_stack(trace)
    assert [s.type for s in chain] == ["java.lang.RuntimeException", "java.io.IOException"]
    assert chain[1].message == "disk" and chain[1].frames[0].symbol == f"{APP}.B.inner"


def test_suppressed_traces_are_ignored():
    trace = ("java.io.IOException: close\n" + frame(f"{APP}.A.run") +
             "\n\tSuppressed: java.io.IOException: other\n\t\tat com.acme.app.Zzz.skip(Zzz.kt:1)\n")
    (segment,) = parse_stack(trace)
    assert [f.symbol for f in segment.frames] == [f"{APP}.A.run"]


def test_multiline_message_is_kept_with_the_exception():
    (segment,) = parse_stack('x.ApiException: HTTP 500\n{"error":"internal"}\n' + frame("a.B.c"))
    assert "internal" in segment.message


def test_garbage_trace_never_raises():
    assert parse_stack("") == []
    assert isinstance(parse_stack("\t\tat \n((((\nCaused by:\n"), list)


def test_root_cause_is_the_innermost_exception():
    trace = ("java.lang.RuntimeException: Sync failed for 12 entries\n" + frame(f"{APP}.W.doWork") +
             "\nCaused by: java.net.SocketTimeoutException: timeout\n" + frame(f"{APP}.N.read") + "\n")
    s = build_signature(trace, PREFIX)
    assert s.root_type == "java.net.SocketTimeoutException"
    assert s.frames == (f"{APP}.N.read", f"{APP}.W.doWork")  # root cause frames first


def test_line_numbers_do_not_change_the_signature():
    assert sig(line=10) == sig(line=999)


def test_platform_frames_do_not_change_the_signature():
    assert sig(tail=()) == sig()


def test_different_exception_type_changes_the_signature():
    assert sig(exception="java.lang.IllegalStateException: x") != sig(exception="java.lang.IllegalArgumentException: x")


def test_anonymous_class_and_lambda_numbers_are_normalised():
    assert normalise_symbol("com.acme.A$onClick$1.invokeSuspend") == normalise_symbol("com.acme.A$onClick$2.invokeSuspend")
    assert normalise_symbol("com.acme.A.f$lambda$3") == normalise_symbol("com.acme.A.f$lambda$9")


def test_synthetic_frames_are_dropped():
    assert normalise_symbol("com.acme.A$$ExternalSyntheticLambda4.run") is None


def test_recursion_depth_does_not_change_the_signature():
    shallow = sig(frames=(f"{APP}.T.visit", f"{APP}.T.flatten") * 3 + (f"{APP}.T.load",))
    deep = sig(frames=(f"{APP}.T.visit", f"{APP}.T.flatten") * 400 + (f"{APP}.T.load",))
    assert shallow == deep


def test_collapse_cycles():
    assert collapse_cycles(list("aabbbc")) == tuple("abc")
    assert collapse_cycles(list("xyxyxyz")) == tuple("xyz")
    assert collapse_cycles(list("abcab")) == tuple("abcab")


def test_framework_only_trace_falls_back_to_leading_frames():
    s = sig(frames=(), tail=("androidx.recyclerview.widget.RecyclerView.layout", "android.os.Looper.loop"))
    assert s.frames and s.frames[0].startswith("androidx.")


def test_message_masking_hides_ids_numbers_and_hex():
    a = mask_message("Draft 09a9025e-6c10-2eb0-8758-9da865c6beb5 failed after 30 tries at 0x7f09")
    b = mask_message("Draft aaaaaaaa-1111-2222-3333-bbbbbbbbbbbb failed after 7 tries at 0x1")
    assert a == b == "Draft <x> failed after <x> tries at <x>"
    assert mask_message("HTTP 401 for /me") == mask_message("HTTP 500 for /me")


def test_message_similarity_bounds():
    assert message_similarity("", "") == 1.0
    assert message_similarity("a b c", "a b c") == 1.0
    assert message_similarity("a b", "c d") == 0.0


def test_is_informative():
    assert is_informative("Cannot round NaN value.".replace(".", ""))
    assert not is_informative("")
    assert not is_informative("<x> <x>")


def test_infer_app_prefix_ignores_platform_and_picks_commonest():
    symbols = ["android.os.Looper.loop", "kotlinx.coroutines.X.run"] + ["com.acme.app.A.f"] * 5 + ["com.squareup.moshi.J.read"]
    assert infer_app_prefix(symbols) == "com.acme."
    assert infer_app_prefix(["java.lang.Thread.run"]) == ""
