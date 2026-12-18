"""Builders for synthetic reports; the real sample data is optional (see data_dir)."""
import os
from pathlib import Path

import pytest

ANDROID_TAIL = (
    "android.os.Handler.dispatchMessage(Handler.java:112)",
    "android.os.Looper.loop(Looper.java:289)",
)
APP = "com.acme.app"


def frame(symbol: str, line: int = 10) -> str:
    file_name = symbol.split("(")[0].rsplit(".", 2)[-2].split("$")[0] + ".kt"
    return f"\tat {symbol}({file_name}:{line})"


def make_report(
    report_id="r_1",
    exception="java.lang.IllegalStateException: boom",
    frames=(f"{APP}.feature.Widget.render",),
    user="u_1",
    release="1.0.0",
    crashed="yes",
    time="2026-11-02T10:00:00Z",
    device="Pixel 8 (Android 15)",
    line=10,
    tail=ANDROID_TAIL,
    extra=(),
) -> str:
    head = [f"=== report {report_id} ===", f"time: {time}", f"release: {release}"]
    if user is not None:
        head.append(f"user: {user}")
    head += [f"device: {device}", f"crashed: {crashed}", *extra, "", exception]
    body = [frame(f, line) for f in frames] + [frame(t, line) for t in tail]
    return "\n".join(head + body) + "\n"


def weekly(*reports: str) -> str:
    return "\n".join(reports)


@pytest.fixture(scope="session")
def data_dir() -> Path:
    path = Path(os.environ.get("CRASHCAT_DATA", Path(__file__).resolve().parent.parent / "data"))
    if not (path / "reports-week1.txt").exists():
        pytest.skip("sample data not present (set CRASHCAT_DATA or unzip into ./data)")
    return path
