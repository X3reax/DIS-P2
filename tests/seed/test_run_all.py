
import pytest

from scripts.seed import run_all


@pytest.fixture
def seed_calls(monkeypatch):
    calls = []

    monkeypatch.setattr(
        run_all,
        "run_regional_seed",
        lambda **kwargs: calls.append(("regional", kwargs)) or {
            "participants": 30
        },
    )
    monkeypatch.setattr(
        run_all,
        "run_global_seed",
        lambda **kwargs: calls.append(("global", kwargs)) or {
            "users": 33
        },
    )
    monkeypatch.setattr(
        run_all,
        "run_readings_seed",
        lambda **kwargs: calls.append(("readings", kwargs)) or {
            "total_readings": 1440
        },
    )

    return calls


def test_run_all_executes_in_dependency_order(seed_calls, tmp_path):
    config = tmp_path / "config.json"
    config.write_text(
        """
        {
            "seed": 42,
            "regional": {
                "regions": ["SOUTH_WEST_FINLAND"],
                "participants_per_region": 10,
                "resources_per_installation": {"min": 0, "max": 4}
            },
            "global": {"administrators": 3},
            "readings": {"history_hours": 24, "interval_minutes": 15}
        }
        """,
        encoding="utf-8",
    )

    summary = run_all.run_all(config_path=config)

    assert [call[0] for call in seed_calls] == [
        "regional",
        "global",
        "readings",
    ]
    assert all(call[1]["reset"] is False for call in seed_calls)
    assert summary["regional"]["participants"] == 30
    assert summary["global"]["users"] == 33


def test_run_all_propagates_reset(seed_calls, tmp_path):
    config = tmp_path / "config.json"
    config.write_text(
        """
        {
            "seed": 42,
            "regional": {
                "regions": ["SOUTH_WEST_FINLAND"],
                "participants_per_region": 10,
                "resources_per_installation": {"min": 0, "max": 4}
            },
            "global": {"administrators": 3},
            "readings": {"history_hours": 24, "interval_minutes": 15}
        }
        """,
        encoding="utf-8",
    )

    run_all.run_all(config_path=config, reset=True)

    assert all(call[1]["reset"] is True for call in seed_calls)


def test_run_all_requires_south_west_finland(seed_calls, tmp_path):
    config = tmp_path / "config.json"
    config.write_text(
        """
        {
            "seed": 42,
            "regional": {
                "regions": ["NORTH_FINLAND"],
                "participants_per_region": 10,
                "resources_per_installation": {"min": 0, "max": 4}
            },
            "global": {"administrators": 3},
            "readings": {"history_hours": 24, "interval_minutes": 15}
        }
        """,
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="SOUTH_WEST_FINLAND"):
        run_all.run_all(config_path=config)

    assert seed_calls == []


def test_run_all_stops_when_a_seed_fails(seed_calls, tmp_path, monkeypatch):
    config = tmp_path / "config.json"
    config.write_text(
        """
        {
            "seed": 42,
            "regional": {
                "regions": ["SOUTH_WEST_FINLAND"],
                "participants_per_region": 10,
                "resources_per_installation": {"min": 0, "max": 4}
            },
            "global": {"administrators": 3},
            "readings": {"history_hours": 24, "interval_minutes": 15}
        }
        """,
        encoding="utf-8",
    )

    def fail_global(**kwargs):
        raise RuntimeError("Global seed failed")

    monkeypatch.setattr(run_all, "run_global_seed", fail_global)

    with pytest.raises(RuntimeError, match="Global seed failed"):
        run_all.run_all(config_path=config)

    assert [call[0] for call in seed_calls] == ["regional"]
