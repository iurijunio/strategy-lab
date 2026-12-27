import pytest

GOOD = {"X-Slab-Client": "1", "Content-Type": "application/json"}


def without(headers, name):
    return {key: value for key, value in headers.items() if key != name}


@pytest.mark.parametrize(
    "method,path,body",
    [
        (
            "PATCH",
            "/api/v1/config?name=device",
            '{"changes": {"max_parallel_jobs": 9}}',
        ),
        ("POST", "/api/v1/config/reset?name=device", "{}"),
    ],
)
def test_config_writes_are_protected_and_nothing_changes(
    client, project, snapshot, method, path, body
):
    user = project / "configs" / "device.json"
    user.write_bytes(b'{\n  "max_parallel_jobs": 4\n}\n')
    before = snapshot(project)
    cases = [
        ({**GOOD, "Origin": "http://evil.example.com"}, 403, "origin_refused"),
        ({**GOOD, "Host": "evil.com"}, 403, "origin_refused"),
        (without(GOOD, "X-Slab-Client"), 403, "origin_refused"),
        ({**GOOD, "X-Slab-Client": "0"}, 403, "origin_refused"),
        ({**GOOD, "Content-Type": "text/plain"}, 400, "usage_error"),
        (without(GOOD, "Content-Type"), 400, "usage_error"),
    ]
    for headers, status, code in cases:
        response = client.request(method, path, headers=headers, content=body)
        assert response.status_code == status, (headers, response.text)
        payload = response.json()
        assert payload["code"] == code
        assert payload["message"] and payload["hint"]
        assert "detail" not in payload
        assert snapshot(project) == before
        assert user.read_bytes() == b'{\n  "max_parallel_jobs": 4\n}\n'
    assert not (project / "configs" / "instruments" / ".device.lock").exists()


def test_config_writes_accept_default_local_origin(client, project):
    user = project / "configs" / "device.json"
    response = client.patch(
        "/api/v1/config",
        params={"name": "device"},
        json={"changes": {"max_parallel_jobs": 4}},
        headers={**GOOD, "Origin": "http://localhost:5173"},
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert user.exists()
