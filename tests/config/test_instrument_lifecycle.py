import json
from pathlib import Path

import pytest

import strategy_lab.instruments as instrument_ops
from strategy_lab.config.instruments import is_valid_new_instrument_name
from strategy_lab.config.paths import user_path
from strategy_lab.errors import SlabError
from strategy_lab.storage.candles.catalog import CatalogEntry, replace_months
from strategy_lab.storage.candles import maintenance

SHEET = {
    "source_folder": "WDO_N",
    "source_symbol": "WDO$N",
    "price_scale": 1,
    "tick_size": 5,
    "point_value": 0.1,
    "currency": "BRL",
    "timezone": "America/Sao_Paulo",
    "clock_offset_minutes": 0,
    "brokerage": 0.5,
    "fees": 0.1,
    "slippage_ticks": 1,
    "holdout_months": 6,
    "timeframes": ["M1", "M5"],
    "trading_days": ["mon", "tue", "wed", "thu", "fri"],
    "first_entry_time": "09:00",
    "last_entry_time": "18:00",
    "forced_close_time": "18:00",
    "stop_points": {"default": {"from": 100, "to": 1400, "step": "25%"}},
}


def snapshot(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file() and path.name not in {".device.lock", "import.lock"}
    }


def make_candles(root: Path, instrument: str = "wdo") -> Path:
    data_path = root / "data"
    data_path.mkdir(exist_ok=True)
    folder = data_path / "candles" / instrument / "2026-01"
    folder.mkdir(parents=True)
    (folder / "v1.parquet").write_bytes(b"candle")
    entry = CatalogEntry(
        instrument=instrument,
        month="2026-01",
        version=1,
        relative_path=f"candles/{instrument}/2026-01/v1.parquet",
        candle_format_version=1,
        signature="sig",
        candle_count=123,
        first_ts=0,
        last_ts=1,
        price_scale=1,
        timezone="UTC",
        clock_offset_minutes=0,
        origin="test",
        imported_at="2026-01-01T00:00:00+00:00",
    )
    replace_months(data_path, instrument, [entry])
    return data_path


def create_wdo(root: Path, name: str = "wdo") -> dict:
    return instrument_ops.create_instrument(root, name, SHEET, "win")


def test_new_name_rule_accepts_64_and_refuses_reserved_and_longer():
    assert is_valid_new_instrument_name("a" * 64)
    assert is_valid_new_instrument_name("con_")
    assert is_valid_new_instrument_name("win")
    assert not is_valid_new_instrument_name("a" * 65)
    for name in (
        "con",
        "prn",
        "aux",
        "nul",
        "com1",
        "com9",
        "lpt1",
        "lpt9",
        "bad-name",
        "Upper",
        "",
    ):
        assert not is_valid_new_instrument_name(name)


def test_create_and_delete_restore_configs_and_data(factory_root):
    defaults = {
        path.relative_to(factory_root).as_posix(): path.read_bytes()
        for path in sorted((factory_root / "configs" / "defaults").rglob("*"))
        if path.is_file()
    }
    before = snapshot(factory_root)
    created = create_wdo(factory_root)
    assert created["instrument"] == "wdo"
    assert created["origin"] == "user"
    assert created["strategies"] == ["strategies/channel_breakout"]
    assert created["warnings"]
    assert user_path(factory_root, "instruments/wdo").is_file()
    assert user_path(factory_root, "strategies/channel_breakout").is_file()
    removed = instrument_ops.delete_instrument(factory_root, "wdo")
    assert removed == {
        "instrument": "wdo",
        "deleted_candles": 0,
        "deleted_months": 0,
        "strategies": ["strategies/channel_breakout"],
        "sheet_deleted": True,
    }
    assert snapshot(factory_root) == before
    assert not (factory_root / "data").exists()
    after_defaults = {
        path.relative_to(factory_root).as_posix(): path.read_bytes()
        for path in sorted((factory_root / "configs" / "defaults").rglob("*"))
        if path.is_file()
    }
    assert after_defaults == defaults


def test_create_rolls_back_written_files_on_failure(factory_root, monkeypatch):
    path = user_path(factory_root, "strategies/channel_breakout")
    path.parent.mkdir(parents=True, exist_ok=True)
    original = b'{"exit_modes": ["reverse"]}'
    path.write_bytes(original)
    real_write = instrument_ops.atomic_write
    calls = {"count": 0}

    def failing_write(target, data, *, file):
        calls["count"] += 1
        if calls["count"] == 2:
            raise SlabError("internal_error", "disk full", "retry")
        return real_write(target, data, file=file)

    monkeypatch.setattr(instrument_ops, "atomic_write", failing_write)
    with pytest.raises(SlabError) as info:
        create_wdo(factory_root)
    assert info.value.code == "internal_error"
    assert not user_path(factory_root, "instruments/wdo").exists()
    assert path.read_bytes() == original


def test_create_accepts_64_character_name(factory_root):
    name = "a" * 64
    created = create_wdo(factory_root, name)
    assert created["instrument"] == name
    assert user_path(factory_root, f"instruments/{name}").is_file()


def test_delete_stops_at_each_step_and_repeat_finishes(factory_root, monkeypatch):
    for step in ("candles", "ranges", "sheet"):
        root = factory_root / step
        import shutil

        shutil.copytree(
            factory_root / "configs" / "defaults",
            root / "configs" / "defaults",
        )
        create_wdo(root)
        make_candles(root)
        strategy_file = user_path(root, "strategies/channel_breakout")
        sheet_file = user_path(root, "instruments/wdo")

        def fail(*args, **kwargs):
            raise SlabError("internal_error", "stopped", "retry")

        if step == "candles":
            monkeypatch.setattr(maintenance, "delete_candles", fail)
        elif step == "ranges":
            monkeypatch.setattr(instrument_ops, "_remove_strategy_ranges", fail)
        else:
            monkeypatch.setattr(instrument_ops, "_delete_sheet", fail)
        with pytest.raises(SlabError) as info:
            instrument_ops.delete_instrument(root, "wdo")
        assert info.value.code == "internal_error"
        calls = {
            "candles": (
                (root / "data" / "candles" / "wdo").exists(),
                strategy_file.is_file(),
                sheet_file.is_file(),
            ),
            "ranges": (
                (root / "data" / "candles" / "wdo").exists(),
                strategy_file.is_file(),
                sheet_file.is_file(),
            ),
            "sheet": (
                (root / "data" / "candles" / "wdo").exists(),
                strategy_file.is_file(),
                sheet_file.is_file(),
            ),
        }[step]
        expected = {
            "candles": (True, True, True),
            "ranges": (False, True, True),
            "sheet": (False, False, True),
        }[step]
        assert calls == expected
        monkeypatch.undo()
        removed = instrument_ops.delete_instrument(root, "wdo")
        assert removed["sheet_deleted"] is True
        assert not sheet_file.exists()
        assert not strategy_file.exists()
        assert not (root / "data" / "candles" / "wdo").exists()


def test_delete_never_touches_source_folder(factory_root):
    create_wdo(factory_root)
    source_file = factory_root / "data" / "source" / "WDO_N" / "2026.parquet"
    source_file.parent.mkdir(parents=True)
    source_file.write_bytes(b"source")
    instrument_ops.delete_instrument(factory_root, "wdo")
    assert source_file.read_bytes() == b"source"


def test_delete_without_candles_is_fine(factory_root):
    create_wdo(factory_root)
    removed = instrument_ops.delete_instrument(factory_root, "wdo")
    assert removed["deleted_candles"] == 0
    assert removed["deleted_months"] == 0
    assert not (factory_root / "data").exists()
