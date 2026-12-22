import json
from pathlib import Path

import pytest

from strategy_lab.config.load import load_config
from strategy_lab.config.paths import factory_path, user_path
from strategy_lab.config.store import reset_config, reset_value, set_value
from strategy_lab.errors import SlabError
from strategy_lab.config.models import InstrumentSheet

INSTRUMENT = {
    "source_folder": "ALPHA_N",
    "source_symbol": "ALPHA$N",
    "price_scale": 100,
    "tick_size": 0.5,
    "point_value": 2.5,
    "currency": "USD",
    "timezone": "UTC",
    "clock_offset_minutes": 360,
    "brokerage": 0.0,
    "fees": 0.25,
    "slippage_ticks": 1,
    "holdout_months": 6,
}
NAME = "instruments/alpha"
FACTORY_FILE = "configs/defaults/instruments/alpha.json"
USER_FILE = "configs/instruments/alpha.json"


def write_value(path: Path, value: str | bytes | dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, dict):
        value = json.dumps(value)
    if isinstance(value, bytes):
        path.write_bytes(value)
    else:
        path.write_text(value, encoding="utf-8")


def make_root(
    tmp_path: Path,
    factory: dict | str | bytes | None = INSTRUMENT,
    user: dict | str | bytes | None = None,
) -> Path:
    root = tmp_path / "project"
    (root / "configs" / "defaults").mkdir(parents=True, exist_ok=True)
    if factory is not None:
        write_value(factory_path(root, NAME), factory)
    if user is not None:
        write_value(user_path(root, NAME), user)
    return root


def snapshot(root: Path) -> dict[str, bytes]:
    files = [path for path in sorted(root.rglob("*")) if path.is_file()]
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in files}


def expect_error(
    func, *args, code: str, file: str | None = None, field: str | None = None
) -> SlabError:
    with pytest.raises(SlabError) as info:
        func(*args)
    error = info.value
    assert (error.code, error.file, error.field) == (code, file, field)
    assert error.message and error.hint
    return error


def test_factory_backed_instrument_loads_and_user_overrides(tmp_path):
    root = make_root(tmp_path)
    before = snapshot(root)
    loaded = load_config(root, NAME)
    assert loaded.name == NAME
    assert isinstance(loaded.model, InstrumentSheet)
    assert snapshot(root) == before
    assert set(loaded.fields) == set(InstrumentSheet.model_fields)
    for field, value in INSTRUMENT.items():
        assert loaded.fields[field].value == value
        assert loaded.fields[field].origin == "factory"
    write_value(user_path(root, NAME), {"holdout_months": 8})
    loaded = load_config(root, NAME)
    assert loaded.fields["holdout_months"].value == 8
    assert loaded.fields["holdout_months"].origin == "user"
    assert loaded.fields["price_scale"].origin == "factory"
    assert loaded.model.source_symbol == "ALPHA$N"


def test_factory_backed_instrument_refusals(tmp_path):
    root = make_root(tmp_path, user={"holdout_months": 0})
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field="holdout_months",
    )
    root = make_root(tmp_path / "unknown", user={"bogus": 1})
    expect_error(
        load_config,
        root,
        NAME,
        code="config_unknown_field",
        file=USER_FILE,
        field="bogus",
    )
    factory = {key: value for key, value in INSTRUMENT.items() if key != "tick_size"}
    root = make_root(tmp_path / "factory", factory=factory)
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=FACTORY_FILE,
        field="tick_size",
    )


def test_user_only_instrument_marks_every_field_as_user(tmp_path):
    root = make_root(tmp_path, factory=None, user=INSTRUMENT)
    before = snapshot(root)
    loaded = load_config(root, NAME)
    assert snapshot(root) == before
    assert set(loaded.fields) == set(InstrumentSheet.model_fields)
    for field, value in INSTRUMENT.items():
        assert loaded.fields[field] == type(loaded.fields[field])(value, "user")


@pytest.mark.parametrize("field", sorted(INSTRUMENT))
def test_user_only_instrument_requires_every_field(tmp_path, field):
    data = {key: value for key, value in INSTRUMENT.items() if key != field}
    root = make_root(tmp_path, factory=None, user=data)
    error = expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field=field,
    )
    assert field in error.message


def test_user_only_instrument_refuses_invalid_unknown_and_malformed(tmp_path):
    data = dict(INSTRUMENT, clock_offset_minutes=2000)
    root = make_root(tmp_path, factory=None, user=data)
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field="clock_offset_minutes",
    )
    data = dict(INSTRUMENT, extra=1)
    root = make_root(tmp_path / "unknown", factory=None, user=data)
    expect_error(
        load_config,
        root,
        NAME,
        code="config_unknown_field",
        file=USER_FILE,
        field="extra",
    )
    root = make_root(tmp_path / "malformed", factory=None, user=b'{"source_folder":')
    expect_error(
        load_config, root, NAME, code="config_invalid_json", file=USER_FILE, field=None
    )


@pytest.mark.parametrize(
    "name",
    [
        "instruments/",
        "instruments/Alpha",
        "instruments/alpha/extra",
        "instruments/../alpha",
        "instruments/alpha\n",
        "instruments/a-b",
        "instruments/a b",
        "instruments/alpha\\beta",
        "instruments/.",
        "instruments/..",
    ],
)
def test_invalid_instrument_names_are_config_not_found_without_touching(tmp_path, name):
    root = make_root(tmp_path, user={"holdout_months": 8})
    before = snapshot(root)
    expect_error(load_config, root, name, code="config_not_found")
    expect_error(set_value, root, name, "holdout_months", 9, code="config_not_found")
    expect_error(reset_value, root, name, "holdout_months", code="config_not_found")
    expect_error(reset_config, root, name, code="config_not_found")
    assert snapshot(root) == before


def test_missing_instrument_is_instrument_not_found_without_creating(tmp_path):
    root = tmp_path / "project"
    (root / "configs" / "defaults").mkdir(parents=True)
    before = snapshot(root)
    error = expect_error(load_config, root, NAME, code="instrument_not_found")
    assert "alpha" in error.message
    expect_error(
        set_value, root, NAME, "holdout_months", 8, code="instrument_not_found"
    )
    expect_error(reset_value, root, NAME, "holdout_months", code="instrument_not_found")
    expect_error(reset_config, root, NAME, code="instrument_not_found")
    assert snapshot(root) == before
    assert not (root / "configs" / "instruments").exists()


def test_reset_field_without_factory_value_is_refused(tmp_path):
    content = b'{\n  "source_folder": "ALPHA_N",\n  "source_symbol": "ALPHA$N"\n}\n'
    root = make_root(tmp_path, factory=None, user=content)
    error = expect_error(
        reset_value,
        root,
        NAME,
        "holdout_months",
        code="config_invalid_value",
        file=USER_FILE,
        field="holdout_months",
    )
    assert "no factory value" in error.hint.lower()
    assert "set" in error.hint.lower()
    assert user_path(root, NAME).read_bytes() == content


def test_reset_whole_user_only_instrument_deletes_and_returns_empty(tmp_path):
    root = make_root(tmp_path, factory=None, user=INSTRUMENT)
    loaded = reset_config(root, NAME)
    assert loaded.name == NAME
    assert loaded.fields == {}
    assert not user_path(root, NAME).exists()
    assert not factory_path(root, NAME).exists()
    root = make_root(tmp_path / "malformed", factory=None, user=b'{"source_folder":')
    loaded = reset_config(root, NAME)
    assert loaded.name == NAME
    assert loaded.fields == {}
    assert not user_path(root, NAME).exists()
    expect_error(load_config, root, NAME, code="instrument_not_found")


def test_set_creates_instrument_folder_only_when_valid(tmp_path):
    root = make_root(tmp_path, user=None)
    assert not (root / "configs" / "instruments").exists()
    before = snapshot(root)
    expect_error(
        set_value,
        root,
        NAME,
        "holdout_months",
        0,
        code="config_invalid_value",
        file=USER_FILE,
        field="holdout_months",
    )
    expect_error(
        set_value,
        root,
        NAME,
        "bogus",
        8,
        code="config_unknown_field",
        file=USER_FILE,
        field="bogus",
    )
    assert snapshot(root) == before
    assert not (root / "configs" / "instruments").exists()
    loaded = set_value(root, NAME, "holdout_months", 8)
    path = user_path(root, NAME)
    assert path.read_text(encoding="utf-8") == '{\n  "holdout_months": 8\n}\n'
    assert loaded.fields["holdout_months"].value == 8
    assert loaded.fields["holdout_months"].origin == "user"
    assert loaded.fields["tick_size"].origin == "factory"


def test_set_on_user_only_instrument_keeps_all_fields(tmp_path):
    content = json.dumps(INSTRUMENT)
    root = make_root(tmp_path, factory=None, user=content)
    expect_error(
        set_value,
        root,
        NAME,
        "holdout_months",
        0,
        code="config_invalid_value",
        file=USER_FILE,
        field="holdout_months",
    )
    assert user_path(root, NAME).read_text(encoding="utf-8") == content
    loaded = set_value(root, NAME, "holdout_months", 8)
    data = json.loads(user_path(root, NAME).read_text(encoding="utf-8"))
    assert set(data) == set(INSTRUMENT)
    assert data["holdout_months"] == 8
    assert loaded.fields["holdout_months"].value == 8
    assert loaded.fields["holdout_months"].origin == "user"
    assert all(entry.origin == "user" for entry in loaded.fields.values())
