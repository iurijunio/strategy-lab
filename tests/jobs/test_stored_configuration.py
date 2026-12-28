import json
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

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage.start import start_search
from strategy_lab.jobs.prepare.configuration import configuration_models
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.storage.database import open_database, write_transaction
from strategy_lab.storage.queue.tasks import get_task


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


def snapshot():
    return {
        "strategy": deepcopy(STRATEGY),
        "search": deepcopy(SEARCH),
        "instrument": deepcopy(SHEET),
    }


@pytest.mark.parametrize("section", ("strategy", "search", "instrument"))
def test_configuration_models_missing_section_is_schema_invalid(section):
    configuration = snapshot()
    del configuration[section]
    with pytest.raises(SlabError) as info:
        configuration_models(configuration)
    assert info.value.code == "schema_invalid"
    assert section in info.value.message
    assert info.value.hint


@pytest.mark.parametrize("value", ([], "text", None))
def test_configuration_models_wrong_top_level_type_is_schema_invalid(value):
    with pytest.raises(SlabError) as info:
        configuration_models(value)
    assert info.value.code == "schema_invalid"
    assert "object" in info.value.message
    assert info.value.hint


@pytest.mark.parametrize("section", ("strategy", "search", "instrument"))
def test_configuration_models_wrong_section_type_is_schema_invalid(section):
    configuration = snapshot()
    configuration[section] = []
    with pytest.raises(SlabError) as info:
        configuration_models(configuration)
    assert info.value.code == "schema_invalid"
    assert section in info.value.message
    assert info.value.hint


@pytest.mark.parametrize(
    ("section", "field", "value"),
    (
        ("strategy", "exit_modes", 7),
        ("search", "max_tests_per_round", "many"),
        ("instrument", "price_scale", "x"),
    ),
)
def test_configuration_models_validation_error_is_schema_invalid(section, field, value):
    configuration = snapshot()
    configuration[section][field] = value
    with pytest.raises(SlabError) as info:
        configuration_models(configuration)
    assert info.value.code == "schema_invalid"
    assert section in info.value.message
    assert field in info.value.message
    assert info.value.hint


def test_worker_fails_task_with_missing_click_configuration_section(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    started = start_search(project.root, STRATEGY_NAME, INSTRUMENT, run_requested=True)
    task = get_task(project.data_path, started["id"])
    incomplete = snapshot()
    del incomplete["strategy"]
    with open_database(project.data_path) as connection:
        with write_transaction(connection) as transaction:
            transaction.execute(
                "UPDATE tasks SET click_configuration_json = ? WHERE id = ?",
                (json.dumps(incomplete), task.id),
            )
    answer = run_worker(project.root, stream=Quiet(), signature="sig")
    assert answer["tasks"][0]["state"] == "failed"
    saved = get_task(project.data_path, task.id)
    assert saved.failure_code == "schema_invalid"
    assert "strategy" in saved.failure_message


def test_worker_stops_with_schema_invalid_on_malformed_task_json(tmp_path):
    project = make_project(tmp_path, candles=False, marker=False)
    started = start_search(project.root, STRATEGY_NAME, INSTRUMENT, run_requested=True)
    task = get_task(project.data_path, started["id"])
    with open_database(project.data_path) as connection:
        with write_transaction(connection) as transaction:
            transaction.execute(
                "UPDATE tasks SET request_json = ? WHERE id = ?",
                ("{broken", task.id),
            )
    with pytest.raises(SlabError) as info:
        run_worker(project.root, stream=Quiet(), signature="sig")
    assert info.value.code == "schema_invalid"
    assert str(task.id) in info.value.message
    assert "request_json" in info.value.message
