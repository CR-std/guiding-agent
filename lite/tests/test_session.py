from __future__ import annotations

import pytest

from lite.session import RunGuard, RunLimitError


def test_run_guard_tracks_external_calls() -> None:
    guard = RunGuard(max_seconds=60, max_external_calls=2)
    guard.take_external_call()
    guard.take_external_call()
    with pytest.raises(RunLimitError):
        guard.take_external_call()


def test_run_guard_reports_time_limit() -> None:
    guard = RunGuard(max_seconds=0, max_external_calls=2)
    with pytest.raises(RunLimitError):
        guard.take_external_call()


def test_run_guard_without_caps_allows_many_calls() -> None:
    guard = RunGuard(max_seconds=None, max_external_calls=None)
    for _ in range(100):
        guard.take_external_call()
        guard.check_time()
    assert guard.external_calls == 100
    assert guard.remaining_seconds() is None
