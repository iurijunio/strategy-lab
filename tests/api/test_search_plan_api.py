import io
import json
import shutil
from contextlib import redirect_stderr, redirect_stdout

from search_support import (
    CHANGES,
    M5_ONLY,
    config_bytes,
    post_plan,
    snapshot,
)

from strategy_lab.cli.main import main

PLAN_FIELDS = {
    "strategy": str,
    "instrument": str,
    "total_rounds": int,
    "total_combinations": int,
    "rounds": list,
    "removed": list,
    "warnings": list,
}
ROUND_FIELDS = {
    "key": str,
    "timeframe": str,
    "direction": str,
    "stop_type": str,
    "target_type": str,
    "exit_mode": str,
    "options": dict,
    "combinations": int,
}
REMOVED_FIELDS = {
    "combination": dict,
    "reason": str,
    "rounds_removed": int,
}
WARNING_FIELDS = {"code": str, "message": str}


def assert_fields(payload, spec):
    assert set(payload) == set(spec)
    for name, expected in spec.items():
        assert type(payload[name]) is expected


def cli_plan(root, args):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(["search", "plan", *args], root)
    assert code == 0, err.getvalue()
    return json.loads(out.getvalue())


def test_plan_fields_and_types(client):
    response = post_plan(client, {"strategy": "channel_breakout", "instrument": "win"})
    assert response.status_code == 200
    payload = response.json()
    assert_fields(payload, PLAN_FIELDS)
    assert payload["strategy"] == "channel_breakout"
    assert payload["instrument"] == "win"
    assert payload["total_rounds"] == len(payload["rounds"]) == 182
    assert payload["total_combinations"] == sum(
        item["combinations"] for item in payload["rounds"]
    )
    for item in payload["rounds"]:
        assert_fields(item, ROUND_FIELDS)
        assert isinstance(item["options"], dict)
        for values in item["options"].values():
            assert isinstance(values, list)
    assert len(payload["removed"]) == 2
    for item in payload["removed"]:
        assert_fields(item, REMOVED_FIELDS)
    for item in payload["warnings"]:
        assert_fields(item, WARNING_FIELDS)


def test_plan_api_equals_cli_plan_for_same_configuration(client, project):
    api = post_plan(client, {"strategy": "channel_breakout", "instrument": "win"})
    assert api.status_code == 200
    assert api.json() == cli_plan(project, ["channel_breakout", "win"])


def test_plan_api_equals_cli_after_same_changes_are_saved_in_second_project(
    client, project, tmp_path
):
    api = post_plan(
        client,
        {
            "strategy": "channel_breakout",
            "instrument": "win",
            "changes": CHANGES,
            "run": False,
        },
    )
    assert api.status_code == 200
    second = tmp_path / "saved"
    shutil.copytree(project / "configs" / "defaults", second / "configs" / "defaults")
    (second / "configs" / "instruments").mkdir(parents=True, exist_ok=True)
    (second / "configs" / "instruments" / "win.json").write_text(
        json.dumps(CHANGES["instruments/win"]), encoding="utf-8"
    )
    (second / "configs" / "search.json").write_text(
        json.dumps(CHANGES["search"]), encoding="utf-8"
    )
    assert api.json() == cli_plan(second, ["channel_breakout", "win"])


def write_user_files(root):
    (root / "configs" / "instruments").mkdir(parents=True, exist_ok=True)
    (root / "configs" / "instruments" / "win.json").write_text(
        json.dumps({"timeframes": ["M5"]}), encoding="utf-8"
    )
    (root / "configs" / "search.json").write_text(
        json.dumps({"directions": ["long", "both"]}), encoding="utf-8"
    )


M5_LONG_BOTH_ROUNDS = [
    "M5:long:points:stop_multiple:opposite_signal",
    "M5:long:points:stop_multiple:no_signal_exit",
    "M5:long:percent:stop_multiple:opposite_signal",
    "M5:long:percent:stop_multiple:no_signal_exit",
    "M5:both:points:stop_multiple:opposite_signal",
    "M5:both:points:stop_multiple:no_signal_exit",
    "M5:both:points:stop_multiple:reverse",
    "M5:both:percent:stop_multiple:opposite_signal",
    "M5:both:percent:stop_multiple:no_signal_exit",
    "M5:both:percent:stop_multiple:reverse",
]


def test_plan_reads_project_user_files_and_equals_cli_for_that_project(client, project):
    write_user_files(project)
    api = post_plan(client, {"strategy": "channel_breakout", "instrument": "win"})
    assert api.status_code == 200
    payload = api.json()
    assert payload["total_rounds"] == 10
    assert [item["key"] for item in payload["rounds"]] == M5_LONG_BOTH_ROUNDS
    assert payload == cli_plan(project, ["channel_breakout", "win"])


def test_plan_ignores_run_and_writes_no_database_or_task(client, project):
    before = snapshot(project)
    for run in (True, False):
        response = post_plan(
            client,
            {
                "strategy": "channel_breakout",
                "instrument": "win",
                "run": run,
            },
        )
        assert response.status_code == 200
    after = snapshot(project)
    assert set(after) - set(before) <= {
        "configs/instruments",
        "configs/instruments/.device.lock",
    }
    assert not (project / "data").exists()
    for name, digest in before.items():
        assert after[name] == digest


def test_m5_only_plan_has_only_m5_rounds_and_keeps_configuration_bytes(client, project):
    before = config_bytes(project)
    response = post_plan(
        client,
        {
            "strategy": "channel_breakout",
            "instrument": "win",
            "changes": M5_ONLY,
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rounds"] == 14
    assert len(payload["rounds"]) == 14
    assert {item["timeframe"] for item in payload["rounds"]} == {"M5"}
    assert config_bytes(project) == before
    assert not (project / "configs" / "instruments" / "win.json").exists()


def test_plan_protection_refuses_before_running(client, project):
    before = snapshot(project)
    body = {"strategy": "channel_breakout", "instrument": "win"}
    refused = [
        ({"Content-Type": "application/json"}, 403, "origin_refused"),
        (
            {"Content-Type": "application/json", "X-Slab-Client": "0"},
            403,
            "origin_refused",
        ),
        (
            {
                "Content-Type": "application/json",
                "X-Slab-Client": "1",
                "Origin": "http://evil.example",
            },
            403,
            "origin_refused",
        ),
        (
            {
                "Content-Type": "application/json",
                "X-Slab-Client": "1",
                "Host": "evil.example",
            },
            403,
            "origin_refused",
        ),
        (
            {"Content-Type": "text/plain", "X-Slab-Client": "1"},
            400,
            "usage_error",
        ),
    ]
    for headers, status, code in refused:
        response = client.post(
            "/api/v1/searches/plan",
            content=json.dumps(body),
            headers=headers,
        )
        assert response.status_code == status
        assert response.json()["code"] == code
    assert snapshot(project) == before
