import pytest

from strategy_lab.config.models import InstrumentSheet, SearchConfig, StrategyConfig
from strategy_lab.jobs.prepare.configuration import (
    configuration_snapshot,
    job_plan,
    weekdays_from_sheet,
)

SEARCH = {
    "directions": ["long"],
    "stop_types": ["points"],
    "stop_percent": {"from": 0.1, "to": 1.0, "step": "25%"},
    "target_types": ["stop_multiple"],
    "target_multiple": {"from": 2.0, "to": 2.0, "step": 1.0},
    "time_step_minutes": 30,
    "min_weekdays": 1,
    "max_tests_per_round": 50,
    "max_tests_without_new": 0,
    "batch_size": 2,
    "stop_bins": 1,
    "target_bins": 1,
    "parameter_bins": 1,
    "max_split_parameters": 3,
    "good_region_min_trades": 1,
    "good_region_min_fr": 0.0001,
    "near_copy_max_steps": 2,
    "good_marker_min_members": 3,
    "seed_min_fr": 5.0,
}
STRATEGY = {
    "exit_modes": ["no_signal_exit"],
    "instruments": {
        "alpha": {
            "channel_period": {
                "default": {"from": 2, "to": 2, "step": 1, "test_zero": False}
            },
            "offset_ticks": {
                "default": {"from": 0, "to": 0, "step": 1, "test_zero": False}
            },
            "min_width_points": {
                "default": {"from": 0, "to": 0, "step": 1, "test_zero": False}
            },
        }
    },
}
SHEET = {
    "source_folder": "ALPHA_P",
    "source_symbol": "ALPHA$P",
    "price_scale": 100,
    "tick_size": 0.25,
    "point_value": 2.5,
    "currency": "USD",
    "timezone": "UTC",
    "clock_offset_minutes": 0,
    "brokerage": 0.1,
    "fees": 0.05,
    "slippage_ticks": 1,
    "holdout_months": 1,
    "timeframes": ["M1"],
    "trading_days": ["mon", "tue", "wed", "thu", "fri"],
    "first_entry_time": "09:00",
    "last_entry_time": "10:30",
    "forced_close_time": "10:30",
    "stop_points": {"default": {"from": 100, "to": 200, "step": 100}},
}


def models():
    return (
        StrategyConfig.model_validate(STRATEGY),
        SearchConfig.model_validate(SEARCH),
        InstrumentSheet.model_validate(SHEET),
    )


def test_snapshot_round_trips_and_rebuilds_plan():
    strategy_model, search_model, sheet = models()
    snapshot = configuration_snapshot(strategy_model, search_model, sheet)
    assert set(snapshot) == {"strategy", "search", "instrument"}
    assert snapshot["search"]["max_tests_per_round"] == 50
    assert snapshot["instrument"]["tick_size"] == 0.25
    job = job_plan(snapshot, "channel_breakout", "alpha")
    assert job.search.max_tests_per_round == 50
    assert job.sheet.timeframes == ["M1"]
    assert len(job.plan.rounds) == 1
    assert job.plan.rounds[0].combinations == 6
    assert [weekdays_from_sheet(job.sheet)] == [(1, 2, 3, 4, 5)]


def test_snapshot_changes_plan():
    strategy_model, search_model, sheet = models()
    snapshot = configuration_snapshot(strategy_model, search_model, sheet)
    assert len(job_plan(snapshot, "channel_breakout", "alpha").plan.rounds) == 1
    snapshot["search"]["stop_types"] = ["points", "percent"]
    snapshot["search"]["stop_percent"]["to"] = 0.2
    snapshot["strategy"]["exit_modes"] = ["no_signal_exit", "opposite_signal"]
    changed = job_plan(snapshot, "channel_breakout", "alpha")
    assert len(changed.plan.rounds) == 4


def test_weekdays_mapping():
    sheet = InstrumentSheet.model_validate(
        {**SHEET, "trading_days": ["mon", "wed", "sun"]}
    )
    assert weekdays_from_sheet(sheet) == (1, 3, 7)
    with pytest.raises(ValueError):
        weekdays_from_sheet(
            InstrumentSheet.model_validate({**SHEET, "trading_days": ["monday"]})
        )
