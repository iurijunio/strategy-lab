import json

import pytest

from attempts_support import DELETED_FIELDS, seed_attempt, seed_standard_attempts
from api_results_support import (
    JSON_HEADERS,
    assert_error,
    assert_types,
    client_for_project,
    run_cli,
)
from job_support import make_project

BAD_BODIES = [
    ({}, None),
    ({"confirm": True}, None),
    ({"id": None}, None),
    ({"strategy": None, "instrument": None}, None),
    ({"strategy": "", "confirm": True}, "strategy"),
    ({"strategy": "   ", "confirm": True}, "strategy"),
    ({"instrument": "", "confirm": True}, "instrument"),
    ({"instrument": "  ", "confirm": True}, "instrument"),
    ({"strategy": "", "id": 1}, "strategy"),
    ({"instrument": "", "id": 1}, "instrument"),
    ({"id": "1"}, "id"),
    ({"id": True}, "id"),
    ({"id": 1.5}, "id"),
    ({"id": 0}, "id"),
    ({"id": -1}, "id"),
    ({"id": 2**63}, "id"),
    ({"confirm": "true", "strategy": "s1"}, "confirm"),
    ({"confirm": 1, "strategy": "s1"}, "confirm"),
    ({"confirm": None, "strategy": "s1"}, "confirm"),
    ({"strategy": 1}, "strategy"),
    ({"strategy": ["s1"]}, "strategy"),
    ({"instrument": {"x": 1}}, "instrument"),
    ({"extra": 1, "strategy": "s1"}, "extra"),
    ({"id": 1, "unknown": True}, "unknown"),
]


def _project(tmp_path, name="attempts"):
    project = make_project(tmp_path, candles=False, marker=False, name=name)
    seed_standard_attempts(project.data_path)
    return project


@pytest.mark.parametrize(
    ("field", "confirm"),
    [
        ("strategy", False),
        ("strategy", True),
        ("instrument", False),
        ("instrument", True),
    ],
)
def test_delete_attempts_refuses_lone_surrogate_text(tmp_path, field, confirm):
    project = _project(tmp_path)
    confirm_text = "true" if confirm else "false"
    raw = f'{{"{field}": "\\ud800", "confirm": {confirm_text}}}'
    with client_for_project(project.root) as client:
        before = client.get("/api/v1/attempts").json()
        response = client.post(
            "/api/v1/attempts/delete",
            content=raw,
            headers=JSON_HEADERS,
        )
        payload = assert_error(response, 400, "usage_error")
        assert payload["field"] == field
        assert payload["message"].encode("utf-8")
        assert payload["hint"].encode("utf-8")
        assert response.content.decode("utf-8")
        assert client.get("/api/v1/attempts").json() == before


def test_delete_attempts_needs_protection_and_changes_nothing(tmp_path, snapshot):
    project = _project(tmp_path)
    with client_for_project(project.root) as client:
        before = snapshot(project.root)
        bad_headers = [
            {"Content-Type": "application/json"},
            {"Content-Type": "application/json", "X-Slab-Client": "0"},
            {
                "Content-Type": "application/json",
                "X-Slab-Client": "1",
                "Origin": "http://evil.example",
            },
            {
                "Content-Type": "application/json",
                "X-Slab-Client": "1",
                "Host": "evil.example",
            },
        ]
        for headers in bad_headers:
            response = client.post(
                "/api/v1/attempts/delete",
                json={"strategy": "s1", "confirm": True},
                headers=headers,
            )
            assert_error(response, 403, "origin_refused")
        plain = client.post(
            "/api/v1/attempts/delete",
            content=json.dumps({"strategy": "s1", "confirm": True}),
            headers={"Content-Type": "text/plain", "X-Slab-Client": "1"},
        )
        assert_error(plain, 400, "usage_error")
        assert snapshot(project.root) == before
        listed = client.get("/api/v1/attempts")
        assert listed.json()["total"] == 5


def test_delete_attempts_confirmation_selectors_and_cli_parity(tmp_path, capsys):
    project = _project(tmp_path)
    seed_attempt(project.data_path, 6, strategy="s9", instrument="gamma", tests=60)
    with client_for_project(project.root) as client:
        refused = client.post(
            "/api/v1/attempts/delete",
            json={"strategy": "s1"},
            headers=JSON_HEADERS,
        )
        payload = assert_error(refused, 409, "confirmation_required")
        assert set(payload) == {"code", "message", "hint", "count", "effect"}
        assert type(payload["count"]) is int and payload["count"] == 3
        assert type(payload["effect"]) is str
        assert "underestimate" in payload["effect"]
        assert payload["hint"] == "Send the same request with confirm set to true."
        assert client.get("/api/v1/attempts").json()["total"] == 6

        deleted = client.post(
            "/api/v1/attempts/delete",
            json={"strategy": "s1", "confirm": True},
            headers=JSON_HEADERS,
        )
        assert deleted.status_code == 200
        deleted_payload = deleted.json()
        assert_types(deleted_payload, DELETED_FIELDS)
        assert deleted_payload["deleted"] == 3
        assert deleted_payload["effect"] == payload["effect"]
        assert client.get("/api/v1/attempts").json()["total"] == 3

        by_id_refused = client.post(
            "/api/v1/attempts/delete",
            json={"id": 3},
            headers=JSON_HEADERS,
        )
        refused_payload = assert_error(by_id_refused, 409, "confirmation_required")
        assert refused_payload["count"] == 1
        by_id = client.post(
            "/api/v1/attempts/delete",
            json={"id": 3, "confirm": True},
            headers=JSON_HEADERS,
        )
        assert by_id.status_code == 200
        assert_types(by_id.json(), DELETED_FIELDS)
        assert by_id.json()["deleted"] == 1
        assert by_id.json()["effect"] == payload["effect"]

        by_instrument = client.post(
            "/api/v1/attempts/delete",
            json={"instrument": "beta", "confirm": True},
            headers=JSON_HEADERS,
        )
        assert by_instrument.status_code == 200
        assert by_instrument.json()["deleted"] == 1
        remaining = client.get("/api/v1/attempts").json()
        assert [item["tests"] for item in remaining["attempts"]] == [60]

        combined = client.post(
            "/api/v1/attempts/delete",
            json={"strategy": "s9", "instrument": "gamma", "confirm": True},
            headers=JSON_HEADERS,
        )
        assert combined.status_code == 200
        assert combined.json()["deleted"] == 1
        assert client.get("/api/v1/attempts").json()["total"] == 0

        nothing = client.post(
            "/api/v1/attempts/delete",
            json={"instrument": "beta"},
            headers=JSON_HEADERS,
        )
        assert assert_error(nothing, 409, "confirmation_required")["count"] == 0
        nothing_deleted = client.post(
            "/api/v1/attempts/delete",
            json={"instrument": "beta", "confirm": True},
            headers=JSON_HEADERS,
        )
        assert nothing_deleted.status_code == 200
        assert nothing_deleted.json() == {
            "deleted": 0,
            "effect": payload["effect"],
        }

    cli_project = _project(tmp_path, name="cli")
    from strategy_lab.cli.main import main

    code = main(["attempts", "delete", "--strategy", "s1"], cli_project.root)
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert captured.err == (
        '{"code": "confirmation_required", '
        '"message": "3 attempt rows would be deleted.", '
        '"hint": "Run the same command with --yes to delete them.", '
        '"count": 3, '
        '"effect": "Later statistics will underestimate how many attempts were made."}\n'
    )
    cli_payload = run_cli(
        capsys,
        ["attempts", "delete", "--strategy", "s1", "--yes"],
        cli_project.root,
    )
    assert cli_payload["deleted"] == deleted_payload["deleted"]
    assert cli_payload["effect"] == deleted_payload["effect"]


@pytest.mark.parametrize(
    ("body", "field"),
    BAD_BODIES,
    ids=[repr(item[0]) for item in BAD_BODIES],
)
def test_delete_attempts_invalid_bodies_are_usage_error(tmp_path, body, field):
    project = _project(tmp_path)
    with client_for_project(project.root) as client:
        before = client.get("/api/v1/attempts").json()
        response = client.post(
            "/api/v1/attempts/delete",
            json=body,
            headers=JSON_HEADERS,
        )
        payload = assert_error(response, 400, "usage_error")
        if field is not None:
            assert payload["field"] == field
        if body == {}:
            assert payload["hint"] == (
                "Send id, strategy or instrument to select the attempts to delete."
            )
        after = client.get("/api/v1/attempts").json()
        assert after == before


RAW_BODIES = [
    "{",
    "[]",
    "null",
    '"text"',
    '{"strategy": "s1", "strategy": "s2", "confirm": true}',
    '{"id": NaN}',
    '{"id": Infinity}',
    '{"id": 999999999999999999999999999999}',
    '{"\\ud800": 1, "strategy": "s1"}',
    '{"\\ud800": 1, "\\ud800": 2}',
    '{"\\u00e9\\ud800": 1, "\\u00e9\\ud800": 2}',
]


@pytest.mark.parametrize("raw", RAW_BODIES)
def test_delete_attempts_raw_bad_bodies_are_usage_error(tmp_path, raw):
    project = _project(tmp_path)
    with client_for_project(project.root) as client:
        before = client.get("/api/v1/attempts").json()
        response = client.post(
            "/api/v1/attempts/delete",
            content=raw,
            headers=JSON_HEADERS,
        )
        assert_error(response, 400, "usage_error")
        assert client.get("/api/v1/attempts").json() == before


def test_delete_attempts_without_database_deletes_zero_and_creates_nothing(
    tmp_path, snapshot
):
    project = make_project(tmp_path, candles=False, marker=False, name="fresh")
    with client_for_project(project.root) as client:
        before = snapshot(project.root)
        refused = client.post(
            "/api/v1/attempts/delete",
            json={"strategy": "none"},
            headers=JSON_HEADERS,
        )
        payload = assert_error(refused, 409, "confirmation_required")
        assert payload["count"] == 0
        deleted = client.post(
            "/api/v1/attempts/delete",
            json={"strategy": "none", "confirm": True},
            headers=JSON_HEADERS,
        )
        assert deleted.status_code == 200
        assert_types(deleted.json(), DELETED_FIELDS)
        assert deleted.json()["deleted"] == 0
        assert deleted.json()["effect"] == payload["effect"]
        assert snapshot(project.root) == before
        assert not (project.data_path / "slab.db").exists()
