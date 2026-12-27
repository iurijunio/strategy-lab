import json

import pytest

from strategy_lab.config import commands
from strategy_lab.config.load import load_config
from strategy_lab.config.models import ApiConfig
from strategy_lab.config.paths import user_path
from strategy_lab.errors import SlabError

USER_FILE = "configs/api.json"


def expect_error(func, *args, field: str) -> SlabError:
    with pytest.raises(SlabError) as info:
        func(*args)
    error = info.value
    assert (error.code, error.file, error.field) == (
        "config_invalid_value",
        USER_FILE,
        field,
    )
    assert error.message and error.hint
    return error


def test_api_factory_values(factory_root):
    loaded = load_config(factory_root, "api")
    assert loaded.model.host == "127.0.0.1"
    assert loaded.model.port == 8765
    assert loaded.model.allowed_origins == []
    assert all(entry.origin == "factory" for entry in loaded.fields.values())


def test_api_commands_handle_the_configuration(factory_root):
    names = [item["name"] for item in commands.list_configs(factory_root)["configs"]]
    assert "api" in names
    shown = commands.show_config(factory_root, "api")
    assert set(shown["fields"]) == {"host", "port", "allowed_origins"}
    for entry in shown["fields"].values():
        assert set(entry) == {"value", "origin", "description", "example"}
        assert entry["description"]
        assert entry["example"] is not None
    schema = commands.schema_config(factory_root, "api")
    assert set(schema["properties"]) == {"host", "port", "allowed_origins"}
    patched = commands.patch_config(
        factory_root,
        "api",
        {
            "host": "0.0.0.0",
            "port": 9000,
            "allowed_origins": ["https://app.example.com"],
        },
    )
    assert patched["fields"]["host"] == {
        "value": "0.0.0.0",
        "origin": "user",
        "description": ApiConfig.model_fields["host"].description,
        "example": ApiConfig.model_fields["host"].examples[0],
    }
    assert patched["fields"]["port"]["value"] == 9000
    assert patched["fields"]["allowed_origins"]["value"] == ["https://app.example.com"]
    assert json.loads(user_path(factory_root, "api").read_text(encoding="utf-8")) == {
        "host": "0.0.0.0",
        "port": 9000,
        "allowed_origins": ["https://app.example.com"],
    }
    reset = commands.reset_config(factory_root, "api", ["host"])
    assert reset["fields"]["host"]["origin"] == "factory"
    assert reset["fields"]["host"]["value"] == "127.0.0.1"
    assert reset["fields"]["port"]["origin"] == "user"
    commands.reset_config(factory_root, "api")
    assert not user_path(factory_root, "api").exists()


@pytest.mark.parametrize(
    "host",
    ["localhost", "127.0.0.1", "0.0.0.0", "192.168.15.3", "::", "::1", "fe80::1"],
)
def test_api_accepts_localhost_or_ip_host(factory_root, host):
    loaded = commands.patch_config(factory_root, "api", {"host": host})
    assert loaded["fields"]["host"]["value"] == host


@pytest.mark.parametrize(
    "host",
    [
        "",
        "   ",
        "example.com",
        "localhost.evil.com",
        "localhost:8765",
        "http://localhost",
        "127.0.0.1 ",
        "127.0.0.999",
        "[::1]",
    ],
)
def test_api_refuses_other_hosts(factory_root, host):
    expect_error(
        commands.patch_config, factory_root, "api", {"host": host}, field="host"
    )
    assert not user_path(factory_root, "api").exists()


@pytest.mark.parametrize("port", [1, 80, 8765, 65535])
def test_api_accepts_valid_ports(factory_root, port):
    loaded = commands.patch_config(factory_root, "api", {"port": port})
    assert loaded["fields"]["port"]["value"] == port


@pytest.mark.parametrize("port", [0, -1, 65536, 70000, "8765", 8765.0, True])
def test_api_refuses_invalid_ports(factory_root, port):
    expect_error(
        commands.patch_config, factory_root, "api", {"port": port}, field="port"
    )
    assert not user_path(factory_root, "api").exists()


@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost",
        "http://localhost:5173",
        "https://app.example.com",
        "http://192.168.15.5:3000",
        "https://[::1]:8443",
        "https://sub.domain.example.com:443",
    ],
)
def test_api_accepts_exact_origins(factory_root, origin):
    loaded = commands.patch_config(factory_root, "api", {"allowed_origins": [origin]})
    assert loaded["fields"]["allowed_origins"]["value"] == [origin]


@pytest.mark.parametrize(
    "origin",
    [
        "",
        "null",
        "*",
        "http://*",
        "http://*.example.com",
        "example.com",
        "ftp://example.com",
        "http://example.com/",
        "http://example.com/path",
        "http://example.com?x=1",
        "http://example.com#fragment",
        "http://user@example.com",
        "http://localhost:abc",
        "http://localhost:0",
        "http://localhost:00",
        "http://localhost:080",
        "http://localhost:８０",
        "http://localhost:70000",
        "http://localhost:",
        "http://",
        "https://",
        "http://localhost ",
        "HTTP://localhost",
        "http://localhost.evil.com/",
        "http://[::1",
        "http://[not-ip]:80",
    ],
)
def test_api_refuses_invalid_origins(factory_root, origin):
    expect_error(
        commands.patch_config,
        factory_root,
        "api",
        {"allowed_origins": [origin]},
        field="allowed_origins",
    )
    assert not user_path(factory_root, "api").exists()


def test_api_refuses_non_list_origins(factory_root):
    expect_error(
        commands.patch_config,
        factory_root,
        "api",
        {"allowed_origins": "http://localhost"},
        field="allowed_origins",
    )
