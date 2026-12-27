import pytest
from search_support import (
    BODY_ERROR_CASES,
    CONFIG_ERROR_CASES,
    HEADERS,
    SEARCH_PATHS,
    post_plan,
    post_search,
    raw_post,
)

POST_BY_PATH = {
    "/api/v1/searches/plan": post_plan,
    "/api/v1/searches": post_search,
}


@pytest.mark.parametrize("path", SEARCH_PATHS)
@pytest.mark.parametrize(("body", "field"), BODY_ERROR_CASES)
def test_body_errors_use_usage_error_and_create_nothing(
    client, project, path, body, field
):
    response = POST_BY_PATH[path](client, body)
    assert response.status_code == 400
    payload = response.json()
    assert payload["code"] == "usage_error"
    assert payload["field"] == field
    assert payload["message"] and payload["hint"]
    assert "detail" not in payload
    assert not (project / "data").exists()


@pytest.mark.parametrize("path", SEARCH_PATHS)
@pytest.mark.parametrize("raw", ["{", "[]", "null", '"text"'])
def test_malformed_body_uses_usage_error_and_creates_nothing(
    client, project, path, raw
):
    response = raw_post(client, path, raw, HEADERS)
    assert response.status_code == 400
    payload = response.json()
    assert payload["code"] == "usage_error"
    assert payload["message"] and payload["hint"]
    assert "detail" not in payload
    assert not (project / "data").exists()


@pytest.mark.parametrize("path", SEARCH_PATHS)
@pytest.mark.parametrize(
    "raw",
    [
        '{"strategy": "channel_breakout", "strategy": "channel_breakout", "instrument": "win"}',
        '{"strategy": "channel_breakout", "instrument": "win", "changes": {"search": {"directions": ["long"], "directions": ["both"]}}}',
    ],
)
def test_duplicate_body_keys_are_usage_error_and_create_no_task(
    client, project, path, raw
):
    response = raw_post(client, path, raw, HEADERS)
    assert response.status_code == 400
    payload = response.json()
    assert payload["code"] == "usage_error"
    assert payload["message"] and payload["hint"]
    assert "detail" not in payload
    assert not (project / "data").exists()


@pytest.mark.parametrize("path", SEARCH_PATHS)
@pytest.mark.parametrize(("changes", "code", "field"), CONFIG_ERROR_CASES)
def test_config_errors_use_contract_codes_and_create_nothing(
    client, project, path, changes, code, field
):
    response = POST_BY_PATH[path](
        client,
        {
            "strategy": "channel_breakout",
            "instrument": "win",
            "changes": changes,
        },
    )
    assert response.status_code == 400
    payload = response.json()
    assert payload["code"] == code
    if field is not None:
        assert payload["field"] == field
    assert payload["message"] and payload["hint"]
    assert "detail" not in payload
    assert not (project / "data").exists()


@pytest.mark.parametrize("path", SEARCH_PATHS)
@pytest.mark.parametrize(
    ("strategy", "instrument", "code"),
    [
        ("missing_strategy", "win", "strategy_not_found"),
        ("channel_breakout", "missing_instrument", "instrument_not_found"),
    ],
)
def test_unknown_strategy_or_instrument_is_404_and_creates_nothing(
    client, project, path, strategy, instrument, code
):
    response = POST_BY_PATH[path](
        client, {"strategy": strategy, "instrument": instrument}
    )
    assert response.status_code == 404
    payload = response.json()
    assert payload["code"] == code
    assert payload["message"] and payload["hint"]
    assert "detail" not in payload
    assert not (project / "data").exists()
