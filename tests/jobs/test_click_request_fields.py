from copy import deepcopy

import pytest
from job_support import (
    INSTRUMENT,
    SEARCH,
    SHEET,
    STRATEGY,
    STRATEGY_NAME,
    make_project,
)

from strategy_lab.config.models import SearchConfig
from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.start import start_search
from strategy_lab.storage.queue.tasks import get_task, list_tasks


INSTRUMENT_FIELDS = {
    "timeframes": ["M1"],
    "trading_days": ["mon", "tue"],
    "first_entry_time": "09:00",
    "last_entry_time": "10:00",
    "forced_close_time": "10:00",
    "stop_points": {"default": {"from": 100, "to": 300, "step": 100}},
}
STRATEGY_FIELDS = {
    "exit_modes": ["no_signal_exit"],
    "instruments": deepcopy(STRATEGY["instruments"]),
    "main_parameters": ["channel_period", "offset_ticks"],
}
SEARCH_FIELDS = deepcopy(SEARCH)
SEARCH_FIELDS["max_tests_per_round"] = 20
SEARCH_FIELDS["directions"] = ["long", "short"]
SEARCH_FIELDS["seed_min_fr"] = 6.0


def start_error(root, changes):
    with pytest.raises(SlabError) as info:
        start_search(root, STRATEGY_NAME, INSTRUMENT, changes=changes)
    error = info.value
    assert error.message and error.hint
    return error


def test_all_accepted_fields_are_applied_to_the_click_configuration(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    cases = (
        (
            f"instruments/{INSTRUMENT}",
            INSTRUMENT_FIELDS,
            "instrument",
        ),
        (
            f"strategies/{STRATEGY_NAME}",
            STRATEGY_FIELDS,
            "strategy",
        ),
        ("search", SEARCH_FIELDS, "search"),
    )
    for section, fields, key in cases:
        started = start_search(
            project.root, STRATEGY_NAME, INSTRUMENT, changes={section: fields}
        )
        task = get_task(project.data_path, started["id"])
        for name, value in fields.items():
            assert task.click_configuration[key][name] == value


@pytest.mark.parametrize(
    ("changes", "code", "file", "field"),
    [
        (
            {f"instruments/{INSTRUMENT}": {"slippage_ticks": 2}},
            "config_invalid_value",
            f"configs/instruments/{INSTRUMENT}.json",
            "slippage_ticks",
        ),
        (
            {f"instruments/{INSTRUMENT}": {"brokerage": 0.0}},
            "config_invalid_value",
            f"configs/instruments/{INSTRUMENT}.json",
            "brokerage",
        ),
        (
            {f"instruments/{INSTRUMENT}": {"threads": 2}},
            "config_unknown_field",
            f"configs/instruments/{INSTRUMENT}.json",
            "threads",
        ),
        (
            {f"strategies/{STRATEGY_NAME}": {"bogus": 1}},
            "config_unknown_field",
            f"configs/strategies/{STRATEGY_NAME}.json",
            "bogus",
        ),
        (
            {"search": {"bogus": 1}},
            "config_unknown_field",
            "configs/search.json",
            "bogus",
        ),
        (
            {"search": {"instruments": {}}},
            "config_unknown_field",
            "configs/search.json",
            "instruments",
        ),
        (
            {"instruments/beta": {"timeframes": ["M1"]}},
            "config_invalid_value",
            "configs/instruments/beta.json",
            "instruments/beta",
        ),
        (
            {"strategies/other": {"exit_modes": ["no_signal_exit"]}},
            "config_invalid_value",
            "configs/strategies/other.json",
            "strategies/other",
        ),
        (
            {"device": {"cores": 2}},
            "config_invalid_value",
            "configs/device.json",
            "device",
        ),
        (
            {"import": {"source_path": "other"}},
            "config_invalid_value",
            "configs/import.json",
            "import",
        ),
        (
            {"bogus": {"field": 1}},
            "config_unknown_field",
            None,
            "bogus",
        ),
    ],
)
def test_refused_sections_and_fields_report_file_and_field(
    tmp_path, changes, code, file, field
):
    project = make_project(tmp_path, candles=False, marker=False)
    error = start_error(project.root, changes)
    assert (error.code, error.file, error.field) == (code, file, field)
    assert not (project.data_path / "slab.db").exists()


def test_family_min_equal_trades_is_never_accepted_in_a_request(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    changes = {"search": {"family_min_equal_trades": 0.7}}
    exists = "family_min_equal_trades" in SearchConfig.model_fields
    expected = "config_invalid_value" if exists else "config_unknown_field"
    error = start_error(project.root, changes)
    assert (error.code, error.file, error.field) == (
        expected,
        "configs/search.json",
        "family_min_equal_trades",
    )


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        (
            {f"instruments/{INSTRUMENT}": {"timeframes": []}},
            "timeframes",
        ),
        (
            {f"instruments/{INSTRUMENT}": {"last_entry_time": "08:00"}},
            "last_entry_time",
        ),
        (
            {"search": {"seed_min_fr": 0.00001}},
            "seed_min_fr",
        ),
        (
            {f"strategies/{STRATEGY_NAME}": {"exit_modes": []}},
            "exit_modes",
        ),
    ],
)
def test_invalid_values_use_the_saved_configuration_errors(tmp_path, changes, field):
    project = make_project(tmp_path, candles=False, marker=False)
    error = start_error(project.root, changes)
    assert error.code == "config_invalid_value"
    section = next(iter(changes))
    assert error.file == f"configs/{section}.json"
    assert error.field == field


def test_several_changes_with_one_invalid_store_nothing(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    baseline = start_search(project.root, STRATEGY_NAME, INSTRUMENT)
    configs = {
        path.relative_to(project.root).as_posix(): path.read_bytes()
        for path in sorted((project.root / "configs").rglob("*.json"))
    }
    changes = {
        f"instruments/{INSTRUMENT}": {
            "timeframes": ["M1"],
            "trading_days": ["mon", "tue"],
            "first_entry_time": "09:00",
            "last_entry_time": "10:00",
            "forced_close_time": "10:00",
            "stop_points": {"default": {"from": 100, "to": 300, "step": 100}},
        },
        f"strategies/{STRATEGY_NAME}": {"exit_modes": ["no_signal_exit"]},
        "search": {"directions": ["short"], "max_tests_per_round": 5},
    }
    error = start_error(
        project.root,
        {
            **changes,
            f"instruments/{INSTRUMENT}": {
                **changes[f"instruments/{INSTRUMENT}"],
                "slippage_ticks": 2,
            },
        },
    )
    assert (error.code, error.field) == ("config_invalid_value", "slippage_ticks")
    assert [task.id for task in list_tasks(project.data_path)] == [baseline["id"]]
    after = {
        path.relative_to(project.root).as_posix(): path.read_bytes()
        for path in sorted((project.root / "configs").rglob("*.json"))
    }
    assert after == configs


def test_combined_valid_sections_apply_together(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    changes = {
        f"instruments/{INSTRUMENT}": INSTRUMENT_FIELDS,
        f"strategies/{STRATEGY_NAME}": STRATEGY_FIELDS,
        "search": SEARCH_FIELDS,
    }
    started = start_search(project.root, STRATEGY_NAME, INSTRUMENT, changes=changes)
    task = get_task(project.data_path, started["id"])
    assert task.request["changes"] == changes
    assert task.click_configuration["instrument"]["last_entry_time"] == "10:00"
    assert task.click_configuration["strategy"]["main_parameters"] == [
        "channel_period",
        "offset_ticks",
    ]
    assert task.click_configuration["search"]["directions"] == ["long", "short"]
    assert SHEET["last_entry_time"] == "10:30"


def test_request_body_shape_errors_use_usage_error(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    with pytest.raises(SlabError) as info:
        start_search(
            project.root, STRATEGY_NAME, INSTRUMENT, changes=["not", "a", "mapping"]
        )
    assert info.value.code == "usage_error"
    with pytest.raises(SlabError) as info:
        start_search(
            project.root,
            STRATEGY_NAME,
            INSTRUMENT,
            changes={"search": ["not", "a", "mapping"]},
        )
    assert info.value.code == "usage_error"
    assert not (project.data_path / "slab.db").exists()
