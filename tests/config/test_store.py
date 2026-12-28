import json
from pathlib import Path

import pytest

import strategy_lab.config.files as files
import strategy_lab.config.store as store
from strategy_lab.config.load import FieldValue, load_config
from strategy_lab.config.paths import user_path
from strategy_lab.config.store import reset_config, reset_value, set_value
from strategy_lab.errors import SlabError

FACTORY = {
    "max_parallel_jobs": 1,
    "max_memory_mb": 1024,
    "data_path": "data",
    "cores": 1,
    "signal_cache_mb": 128,
}
USER_FILE = "configs/device.json"
BASE_USER = b'{\n  "max_parallel_jobs": 4\n}\n'


def folder_snapshot(path: Path) -> dict[str, bytes]:
    files = sorted(p for p in path.rglob("*") if p.is_file())
    return {p.relative_to(path).as_posix(): p.read_bytes() for p in files}


@pytest.fixture
def root(tmp_path):
    project = tmp_path / "project"
    defaults = project / "configs" / "defaults"
    defaults.mkdir(parents=True)
    (defaults / "device.json").write_text(json.dumps(FACTORY), encoding="utf-8")
    before = folder_snapshot(defaults)
    yield project
    assert folder_snapshot(defaults) == before


def config_files(root: Path) -> set[str]:
    return {p.name for p in (root / "configs").iterdir() if p.is_file()}


def expect_error(
    func, *args, code: str, file: str | None, field: str | None = None
) -> SlabError:
    with pytest.raises(SlabError) as info:
        func(*args)
    error = info.value
    assert (error.code, error.file, error.field) == (code, file, field)
    assert error.message and error.hint
    return error


def assert_factory(loaded):
    assert all(entry.origin == "factory" for entry in loaded.fields.values())


def test_set_writes_changed_and_keeps_other_fields(root):
    loaded = set_value(root, "device", "max_parallel_jobs", 4)
    path = user_path(root, "device")
    assert path.read_text(encoding="utf-8") == '{\n  "max_parallel_jobs": 4\n}\n'
    assert loaded.fields["max_parallel_jobs"] == FieldValue(4, "user")
    assert loaded.fields["max_memory_mb"] == FieldValue(1024, "factory")
    assert config_files(root) == {"device.json"}
    loaded = set_value(root, "device", "data_path", "storage")
    expected = '{\n  "max_parallel_jobs": 4,\n  "data_path": "storage"\n}\n'
    assert path.read_text(encoding="utf-8") == expected
    assert loaded.fields["max_parallel_jobs"] == FieldValue(4, "user")
    assert loaded.fields["data_path"] == FieldValue("storage", "user")


@pytest.mark.parametrize(
    ("initial", "field", "value", "code", "expected_field"),
    [
        (BASE_USER, "max_memory_mb", 0, "config_invalid_value", "max_memory_mb"),
        (BASE_USER, "max_memory_mb", "1024", "config_invalid_value", "max_memory_mb"),
        (BASE_USER, "data_path", "   ", "config_invalid_value", "data_path"),
        (BASE_USER, "threads", 8, "config_unknown_field", "threads"),
        (b'{"max_parallel_jobs":', "data_path", "storage", "config_invalid_json", None),
    ],
)
def test_refused_set_leaves_bytes_identical(
    root, initial, field, value, code, expected_field
):
    path = user_path(root, "device")
    path.write_bytes(initial)
    expect_error(
        set_value,
        root,
        "device",
        field,
        value,
        code=code,
        file=USER_FILE,
        field=expected_field,
    )
    assert path.read_bytes() == initial
    assert config_files(root) == {"device.json"}


def test_replace_failure_keeps_old_bytes_and_removes_temp(root, monkeypatch):
    path = user_path(root, "device")
    path.write_bytes(BASE_USER)
    seen = {}

    def fail_replace(src, dst):
        seen["src"] = Path(src)
        raise OSError("replace failed")

    monkeypatch.setattr(files.os, "replace", fail_replace)
    error = expect_error(
        set_value,
        root,
        "device",
        "max_parallel_jobs",
        8,
        code="internal_error",
        file=USER_FILE,
    )
    assert USER_FILE in error.message
    assert path.read_bytes() == BASE_USER
    assert config_files(root) == {"device.json"}
    assert seen["src"].parent == path.parent
    assert not seen["src"].name.endswith(".json")
    assert not seen["src"].exists()


def test_fsync_failure_keeps_old_bytes_and_removes_temp(root, monkeypatch):
    path = user_path(root, "device")
    path.write_bytes(BASE_USER)

    def fail_fsync(fd):
        raise OSError("sync failed")

    monkeypatch.setattr(files.os, "fsync", fail_fsync)
    error = expect_error(
        set_value,
        root,
        "device",
        "max_parallel_jobs",
        8,
        code="internal_error",
        file=USER_FILE,
    )
    assert USER_FILE in error.message
    assert path.read_bytes() == BASE_USER
    assert config_files(root) == {"device.json"}


def test_reset_one_field_and_last_field(root):
    set_value(root, "device", "max_parallel_jobs", 4)
    set_value(root, "device", "data_path", "storage")
    loaded = reset_value(root, "device", "max_parallel_jobs")
    path = user_path(root, "device")
    assert path.read_text(encoding="utf-8") == '{\n  "data_path": "storage"\n}\n'
    assert loaded.fields["max_parallel_jobs"] == FieldValue(1, "factory")
    assert loaded.fields["data_path"] == FieldValue("storage", "user")
    loaded = reset_value(root, "device", "data_path")
    assert not path.exists()
    assert config_files(root) == set()
    assert_factory(loaded)
    assert loaded.fields["max_parallel_jobs"].value == 1


def test_reset_absent_field_succeeds_without_writing(root, monkeypatch):
    loaded = reset_value(root, "device", "max_memory_mb")
    assert not user_path(root, "device").exists()
    assert loaded.fields["max_memory_mb"] == FieldValue(1024, "factory")
    path = user_path(root, "device")
    path.write_bytes(BASE_USER)

    def forbid_replace(src, dst):
        raise AssertionError("write attempted")

    monkeypatch.setattr(files.os, "replace", forbid_replace)
    loaded = reset_value(root, "device", "max_memory_mb")
    assert path.read_bytes() == BASE_USER
    assert loaded.fields["max_memory_mb"] == FieldValue(1024, "factory")
    assert loaded.fields["max_parallel_jobs"] == FieldValue(4, "user")


def test_reset_value_repairs_invalid_field(root):
    path = user_path(root, "device")
    path.write_text('{\n  "max_parallel_jobs": 0\n}\n', encoding="utf-8")
    loaded = reset_value(root, "device", "max_parallel_jobs")
    assert not path.exists()
    assert_factory(loaded)
    assert loaded.fields["max_parallel_jobs"].value == 1
    content = '{\n  "max_parallel_jobs": 0,\n  "data_path": "storage"\n}\n'
    path.write_text(content, encoding="utf-8")
    loaded = reset_value(root, "device", "max_parallel_jobs")
    assert path.read_text(encoding="utf-8") == '{\n  "data_path": "storage"\n}\n'
    assert loaded.fields["max_parallel_jobs"] == FieldValue(1, "factory")
    assert loaded.fields["data_path"] == FieldValue("storage", "user")


@pytest.mark.parametrize(
    ("content", "code", "expected_field"),
    [
        (
            b'{\n  "max_parallel_jobs": 0,\n  "max_memory_mb": 0\n}\n',
            "config_invalid_value",
            "max_memory_mb",
        ),
        (
            b'{\n  "max_parallel_jobs": 0,\n  "threads": 4\n}\n',
            "config_unknown_field",
            "threads",
        ),
        (b'{"max_parallel_jobs": 0,', "config_invalid_json", None),
    ],
)
def test_reset_value_refuses_remaining_problems(root, content, code, expected_field):
    path = user_path(root, "device")
    path.write_bytes(content)
    expect_error(
        reset_value,
        root,
        "device",
        "max_parallel_jobs",
        code=code,
        file=USER_FILE,
        field=expected_field,
    )
    assert path.read_bytes() == content
    assert config_files(root) == {"device.json"}


def test_reset_config_deletes_malformed_file(root):
    path = user_path(root, "device")
    path.write_bytes(b'{"max_parallel_jobs":')
    loaded = reset_config(root, "device")
    assert not path.exists()
    assert config_files(root) == set()
    assert_factory(loaded)
    loaded = reset_config(root, "device")
    assert not path.exists()
    assert loaded.fields["max_memory_mb"].value == 1024


def test_delete_oserror_becomes_internal_error(root, monkeypatch):
    path = user_path(root, "device")
    set_value(root, "device", "max_parallel_jobs", 4)
    before = path.read_bytes()

    def fail_unlink(self, *args, **kwargs):
        raise OSError("delete failed")

    monkeypatch.setattr(Path, "unlink", fail_unlink)
    error = expect_error(
        reset_config, root, "device", code="internal_error", file=USER_FILE
    )
    assert USER_FILE in error.message
    assert path.read_bytes() == before


def test_unknown_config_and_field_refused(root):
    expect_error(
        set_value,
        root,
        "storage",
        "max_parallel_jobs",
        4,
        code="config_not_found",
        file=None,
    )
    expect_error(
        reset_value,
        root,
        "storage",
        "max_parallel_jobs",
        code="config_not_found",
        file=None,
    )
    expect_error(reset_config, root, "storage", code="config_not_found", file=None)
    expect_error(
        set_value,
        root,
        "device",
        "threads",
        4,
        code="config_unknown_field",
        file=USER_FILE,
        field="threads",
    )
    expect_error(
        reset_value,
        root,
        "device",
        "threads",
        code="config_unknown_field",
        file=USER_FILE,
        field="threads",
    )
    assert config_files(root) == set()


def test_manual_line_removal_and_file_deletion_restore_factory(root):
    set_value(root, "device", "max_parallel_jobs", 4)
    set_value(root, "device", "max_memory_mb", 2048)
    path = user_path(root, "device")
    path.write_text('{\n  "max_parallel_jobs": 4\n}\n', encoding="utf-8")
    loaded = load_config(root, "device")
    assert loaded.fields["max_memory_mb"] == FieldValue(1024, "factory")
    assert loaded.fields["max_parallel_jobs"] == FieldValue(4, "user")
    path.unlink()
    loaded = load_config(root, "device")
    assert_factory(loaded)
    assert loaded.fields["max_parallel_jobs"].value == 1
