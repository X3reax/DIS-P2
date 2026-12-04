from datetime import datetime, timezone

from lumigrid.simulator.main import next_interval_start


def test_next_interval_start_continues_after_latest_stored_interval():
    now = datetime(2026, 12, 4, 8, 50, tzinfo=timezone.utc)
    latest = datetime(2026, 12, 9, 5, 45, tzinfo=timezone.utc)

    assert next_interval_start(now, latest) == datetime(2026, 12, 9, 6, 0, tzinfo=timezone.utc)


def test_next_interval_start_uses_current_time_after_past_history():
    now = datetime(2026, 12, 4, 8, 50, tzinfo=timezone.utc)
    latest = datetime(2026, 12, 4, 8, 30, tzinfo=timezone.utc)

    assert next_interval_start(now, latest) == datetime(2026, 12, 4, 8, 45, tzinfo=timezone.utc)


def test_next_interval_start_uses_current_time_without_history():
    now = datetime(2026, 12, 4, 8, 50, tzinfo=timezone.utc)

    assert next_interval_start(now, None) == datetime(2026, 12, 4, 8, 45, tzinfo=timezone.utc)
