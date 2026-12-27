import json

from strategy_lab.cli.main import main

WRITE_HEADERS = {"X-Slab-Client": "1", "Content-Type": "application/json"}
NAMES = [
    "api",
    "device",
    "import",
    "search",
    "instruments/win",
    "strategies/channel_breakout",
]


def cli_payload(capsys, argv, root):
    code = main(argv, root)
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert captured.err == ""
    return json.loads(captured.out)


def assert_same_fields(api_payload, cli_payload):
    assert set(api_payload) == set(cli_payload)
    assert api_payload["name"] == cli_payload["name"]
    assert set(api_payload["fields"]) == set(cli_payload["fields"])
    for field, api_entry in api_payload["fields"].items():
        cli_entry = cli_payload["fields"][field]
        assert set(api_entry) == set(cli_entry)
        assert type(api_entry["value"]) is type(cli_entry["value"])
        assert api_entry["value"] == cli_entry["value"]
        assert api_entry["origin"] == cli_entry["origin"]
        assert api_entry["description"] == cli_entry["description"]
        assert api_entry["example"] == cli_entry["example"]


def test_api_and_cli_return_same_fields_for_each_config(client, project, capsys):
    for name in NAMES:
        response = client.get("/api/v1/config", params={"name": name})
        assert response.status_code == 200
        cli_answer = cli_payload(capsys, ["config", "show", name], project)
        assert_same_fields(response.json(), cli_answer)
    schema = client.get("/api/v1/config/schema", params={"name": "device"})
    assert schema.status_code == 200
    assert schema.json() == cli_payload(capsys, ["config", "schema", "device"], project)
    api_list = client.get("/api/v1/configs")
    assert api_list.status_code == 200
    assert api_list.json() == cli_payload(capsys, ["config", "list"], project)


def test_api_writes_are_visible_to_cli_and_cli_writes_to_api(client, project, capsys):
    response = client.patch(
        "/api/v1/config",
        params={"name": "device"},
        json={"changes": {"max_parallel_jobs": 4}},
        headers=WRITE_HEADERS,
    )
    assert response.status_code == 200
    cli_answer = cli_payload(capsys, ["config", "show", "device"], project)
    assert_same_fields(response.json(), cli_answer)
    assert cli_answer["fields"]["max_parallel_jobs"]["value"] == 4
    code = main(["config", "set", "device", "data_path", "storage"], project)
    captured = capsys.readouterr()
    assert (code, captured.err) == (0, "")
    api_answer = client.get("/api/v1/config", params={"name": "device"}).json()
    cli_answer = json.loads(captured.out)
    assert_same_fields(api_answer, cli_answer)
    assert api_answer["fields"]["data_path"]["value"] == "storage"
    assert api_answer["fields"]["max_parallel_jobs"]["value"] == 4
    api_reset = client.post(
        "/api/v1/config/reset",
        params={"name": "device"},
        json={"fields": ["data_path"]},
        headers=WRITE_HEADERS,
    )
    assert api_reset.status_code == 200
    cli_answer = cli_payload(capsys, ["config", "show", "device"], project)
    assert_same_fields(api_reset.json(), cli_answer)
    assert cli_answer["fields"]["data_path"]["origin"] == "factory"
    assert cli_answer["fields"]["max_parallel_jobs"]["origin"] == "user"
