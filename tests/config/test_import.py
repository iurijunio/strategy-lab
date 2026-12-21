import json
from pathlib import Path

import pytest

from strategy_lab.config.load import load_config
from strategy_lab.config.models import CONFIG_MODELS, ImportConfig
from strategy_lab.config.paths import factory_path, user_path
from strategy_lab.errors import SlabError

FACTORY = {"source_path": "data/source"}
FACTORY_FILE = "configs/defaults/import.json"
USER_FILE = "configs/import.json"


def write_value(path: Path, value: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, bytes):
        path.write_bytes(value)
    else:
        path.write_text(value, encoding="utf-8")


def make_root(
    tmp_path: Path,
    factory: str | bytes | dict | None = FACTORY,
    user: str | bytes | dict | None = None,
) -> Path:
    root = tmp_path / "project"
    (root / "configs" / "defaults").mkdir(parents=True, exist_ok=True)
    if factory is not None:
        if isinstance(factory, dict):
            factory = json.dumps(factory)
        write_value(factory_path(root, "import"), factory)
    if user is not None:
        if isinstance(user, dict):
            user = json.dumps(user)
        write_value(user_path(root, "import"), user)
    return root


def expect_error(root: Path, code: str, *, file: str | None, field: str | None = None):
    with pytest.raises(SlabError) as info:
        load_config(root, "import")
    error = info.value
    assert (error.code, error.file, error.field) == (code, file, field)
    assert error.message and error.hint
    return error


def test_import_model_is_registered():
    assert CONFIG_MODELS["import"] is ImportConfig
    schema = ImportConfig.model_json_schema()
    info = schema["properties"]["source_path"]
    assert info["description"]
    assert info["examples"] == ["data/source"]
    assert schema["required"] == ["source_path"]


def test_import_factory_and_user_origin(tmp_path):
    loaded = load_config(make_root(tmp_path), "import")
    assert loaded.name == "import"
    assert isinstance(loaded.model, ImportConfig)
    assert loaded.fields["source_path"].value == "data/source"
    assert loaded.fields["source_path"].origin == "factory"
    root = make_root(tmp_path / "override", user={"source_path": "other"})
    loaded = load_config(root, "import")
    assert loaded.fields["source_path"].value == "other"
    assert loaded.fields["source_path"].origin == "user"


def test_import_does_not_require_folder_to_exist(tmp_path):
    root = make_root(tmp_path, user={"source_path": "missing/folder"})
    loaded = load_config(root, "import")
    assert loaded.model.source_path == "missing/folder"
    assert not (root / "missing").exists()
    assert not (root / "missing" / "folder").exists()


@pytest.mark.parametrize(
    "source_path",
    [4, None, True, "", "   ", "\t\n", "bad\x00path", ["data/source"]],
)
def test_import_invalid_values_refused(tmp_path, source_path):
    root = make_root(tmp_path, user={"source_path": source_path})
    expect_error(root, "config_invalid_value", file=USER_FILE, field="source_path")


def test_import_unknown_field_and_invalid_factory(tmp_path):
    root = make_root(tmp_path, user={"source_path": "data", "extra": 1})
    expect_error(root, "config_unknown_field", file=USER_FILE, field="extra")
    root = make_root(tmp_path / "bad", factory={"source_path": ""})
    expect_error(root, "config_invalid_value", file=FACTORY_FILE, field="source_path")


def test_import_missing_factory_is_config_not_found(tmp_path):
    root = make_root(tmp_path, factory=None)
    expect_error(root, "config_not_found", file=FACTORY_FILE)
