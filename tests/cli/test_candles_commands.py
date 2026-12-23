from datetime import datetime
from pathlib import Path

import pytest

from strategy_lab.errors import SlabError
from strategy_lab.storage.candles import maintenance as storage_candles
from strategy_lab.storage.candles.catalog import list_entries
from strategy_lab.storage.candles.reader import read_all_candles_without_cut
from trading_core.candles.signature import signature


def test_import_answers_and_writes_months(run, env):
    root = env.make_project()
    env.write_two_months(root)
    source = root / "data" / "source"
    before = env.hash_tree(source)
    payload = env.ok(run, ["candles", "import", "alpha"], root)
    assert payload == {
        "instrument": "alpha",
        "added": 3,
        "corrected": 0,
        "months_written": ["2024-01", "2024-02"],
        "total": 3,
        "first_candle": "2024-01-10T09:00:00",
        "last_candle": "2024-02-15T10:10:00",
    }
    assert (root / "data/candles/alpha/2024-01/v1.parquet").is_file()
    assert (root / "data/candles/alpha/2024-02/v1.parquet").is_file()
    again = env.ok(run, ["candles", "import", "alpha"], root)
    assert again["added"] == again["corrected"] == 0
    assert again["months_written"] == [] and again["total"] == 3
    assert again["first_candle"] == "2024-01-10T09:00:00"
    assert again["last_candle"] == "2024-02-15T10:10:00"
    full = env.ok(run, ["candles", "import", "alpha", "--all"], root)
    assert full == again
    assert env.hash_tree(source) == before


def test_import_errors_before_touching_folders(run, env):
    root = env.make_project()
    env.fail(run, ["candles", "import", "missing"], root, "instrument_not_found")
    env.fail(run, ["candles", "import", "Bad"], root, "config_not_found")
    assert not (root / "data").exists()


def test_list_without_stored_candles_creates_nothing(run, env):
    root = env.make_project()
    env.add_sheet(root, "beta", env.beta_sheet)
    payload = env.ok(run, ["candles", "list"], root)
    assert payload == {
        "instruments": [
            env.list_item("alpha", months=6),
            env.list_item("beta", months=6),
        ]
    }
    assert not (root / "data").exists()
    (root / "data").mkdir()
    env.ok(run, ["candles", "list"], root)
    assert not (root / "data" / "slab.db").exists()


def test_list_cut_short_history_and_broken_sheet(run, env):
    root = env.make_project()
    env.add_sheet(root, "beta", env.beta_sheet)
    env.write_source(root, "ALPHA_P", 2024, [env.row(datetime(2024, 1, 10, 9, 0))])
    beta_old = env.row(datetime(2023, 6, 1, 9, 0), "BETA$P")
    beta_new = env.row(datetime(2024, 2, 15, 10, 10), "BETA$P")
    env.write_source(root, "BETA_P", 2023, [beta_old])
    env.write_source(root, "BETA_P", 2024, [beta_new])
    env.ok(run, ["candles", "import", "alpha"], root)
    env.ok(run, ["candles", "import", "beta"], root)
    (root / "data/candles/beta/2024-02/v1.parquet").write_bytes(b"damaged")
    broken = root / "configs/instruments/gamma.json"
    broken.parent.mkdir(parents=True, exist_ok=True)
    broken.write_text("{", encoding="utf-8")
    payload = env.ok(run, ["candles", "list"], root)
    assert payload == {
        "instruments": [
            env.list_item(
                "alpha",
                1,
                "2024-01-10T09:00:00",
                "2024-01-10T09:00:00",
                months=6,
                error="holdout_unavailable",
            ),
            env.list_item(
                "beta",
                2,
                "2023-06-01T09:00:00",
                "2024-02-15T10:10:00",
                months=6,
                cut="2023-08-15T00:00:00",
            ),
            env.list_item("gamma", error="config_invalid_json"),
        ]
    }
    (root / "configs/defaults/instruments/alpha.json").unlink()
    payload = env.ok(run, ["candles", "list"], root)
    assert payload["instruments"][0] == env.list_item(
        "alpha",
        1,
        "2024-01-10T09:00:00",
        "2024-01-10T09:00:00",
        error="instrument_not_found",
    )
    assert [item["instrument"] for item in payload["instruments"]] == [
        "alpha",
        "beta",
        "gamma",
    ]


def test_verify_answers_and_errors(run, tmp_path, env):
    root = env.make_project()
    env.import_two_months(run, root)
    data = root / "data"
    candles = read_all_candles_without_cut(data, "alpha")
    payload = env.ok(run, ["candles", "verify", "alpha"], root)
    assert payload == {
        "status": "ok",
        "instrument": "alpha",
        "count": 3,
        "months": 2,
        "first_candle": "2024-01-10T09:00:00",
        "last_candle": "2024-02-15T10:10:00",
        "signature": signature(candles),
    }
    stored = data / "candles/alpha/2024-01/v1.parquet"
    stored.write_bytes(b"damaged")
    env.fail(run, ["candles", "verify", "alpha"], root, "candles_corrupted")
    stored.unlink()
    env.fail(run, ["candles", "verify", "alpha"], root, "candles_corrupted")
    fresh = env.make_project("fresh")
    env.fail(run, ["candles", "verify", "alpha"], fresh, "candles_not_found")
    assert not (fresh / "data").exists()


def test_verify_and_delete_use_the_import_lock(run, env, monkeypatch):
    root = env.make_project()
    env.import_two_months(run, root)

    def locked(path):
        raise SlabError("import_running", "busy", "wait")

    monkeypatch.setattr(storage_candles, "file_lock", locked)
    env.fail(run, ["candles", "verify", "alpha"], root, "import_running")
    env.fail(run, ["candles", "delete", "alpha"], root, "import_running")
    assert (root / "data/candles/alpha").exists()


def test_invalid_instrument_names_and_delete_path_safety(run, env):
    root = env.make_project()
    target = root / "data" / "alpha" / "keep.txt"
    target.parent.mkdir(parents=True)
    target.write_text("keep", encoding="utf-8")
    commands = [
        ["candles", "import", "../alpha"],
        ["candles", "verify", "../alpha"],
        ["candles", "delete", "../alpha"],
    ]
    for command in commands:
        env.fail(run, command, root, "config_not_found")
    assert target.read_text(encoding="utf-8") == "keep"
    env.fail(run, ["candles", "delete", "alpha"], root, "candles_not_found")


def test_delete_removes_only_instrument_and_keeps_source(run, env):
    root = env.make_project()
    env.add_sheet(root, "beta", env.beta_sheet)
    env.import_two_months(run, root)
    beta_rows = [env.row(datetime(2024, 1, 20, 9, 0), "BETA$P")]
    env.write_source(root, "BETA_P", 2024, beta_rows)
    env.ok(run, ["candles", "import", "beta"], root)
    source_before = env.hash_tree(root / "data" / "source")
    beta_entries = list_entries(root / "data", "beta")
    beta_files = env.hash_tree(root / "data/candles/beta")
    payload = env.ok(run, ["candles", "delete", "alpha"], root)
    assert payload == env.delete_answer("alpha", 3, 2)
    assert list_entries(root / "data", "alpha") == []
    assert not (root / "data/candles/alpha").exists()
    assert list_entries(root / "data", "beta") == beta_entries
    assert env.hash_tree(root / "data/candles/beta") == beta_files
    assert env.hash_tree(root / "data" / "source") == source_before
    env.fail(run, ["candles", "delete", "alpha"], root, "candles_not_found")


@pytest.mark.parametrize("sheet_state", ["missing", "broken"])
def test_delete_works_with_damaged_files_and_bad_sheet(run, env, sheet_state):
    root = env.make_project()
    env.import_two_months(run, root)
    (root / "data/candles/alpha/2024-01/v1.parquet").unlink()
    (root / "data/candles/alpha/2024-02/v1.parquet").write_bytes(b"damaged")
    (root / "configs/defaults/instruments/alpha.json").unlink()
    if sheet_state == "broken":
        broken = root / "configs/instruments/alpha.json"
        broken.parent.mkdir(parents=True, exist_ok=True)
        broken.write_text("{", encoding="utf-8")
    payload = env.ok(run, ["candles", "delete", "alpha"], root)
    assert payload == env.delete_answer("alpha", 3, 2)
    assert not (root / "data/candles/alpha").exists()


def test_delete_nothing_stored_creates_nothing(run, env):
    root = env.make_project()
    env.fail(run, ["candles", "delete", "alpha"], root, "candles_not_found")
    assert not (root / "data").exists()
    (root / "data").mkdir()
    env.fail(run, ["candles", "delete", "alpha"], root, "candles_not_found")
    assert list((root / "data").iterdir()) == []


def test_delete_failure_reports_folder_and_rerun_finishes(run, env, monkeypatch):
    root = env.make_project()
    env.import_two_months(run, root)
    target = root / "data/candles/alpha/2024-01/v1.parquet"
    original_unlink = Path.unlink
    state = {"failed": False}

    def deny_once(self, *args, **kwargs):
        if self == target and not state["failed"]:
            state["failed"] = True
            raise PermissionError("busy")
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", deny_once)
    payload = env.fail(run, ["candles", "delete", "alpha"], root, "internal_error")
    assert "candles/alpha" in payload["message"]
    assert list_entries(root / "data", "alpha") == []
    assert target.exists()
    finished = env.ok(run, ["candles", "delete", "alpha"], root)
    assert finished == env.delete_answer("alpha", 0, 0)
    assert not (root / "data/candles/alpha").exists()
    env.fail(run, ["candles", "delete", "alpha"], root, "candles_not_found")


def test_delete_refuses_linked_candles_folder_before_any_change(
    run, tmp_path, env, make_link
):
    root = env.make_project()
    env.import_two_months(run, root)
    outside = tmp_path / "outside"
    (root / "data/candles").rename(outside)
    make_link(root / "data/candles", outside)
    before = env.hash_tree(outside)
    env.fail(run, ["candles", "delete", "alpha"], root, "internal_error")
    assert len(list_entries(root / "data", "alpha")) == 2
    assert env.hash_tree(outside) == before


@pytest.mark.parametrize("link_kind", ["child", "folder"])
def test_delete_never_follows_link_out_of_data(
    run, tmp_path, env, make_link, link_kind
):
    root = env.make_project()
    env.import_two_months(run, root)
    outside = tmp_path / "outside"
    outside.mkdir()
    keep = outside / "keep.txt"
    keep.write_text("keep", encoding="utf-8")
    alpha = root / "data/candles/alpha"
    if link_kind == "child":
        make_link(alpha / "escape", outside)
    else:
        for path in sorted(alpha.rglob("*"), reverse=True):
            path.unlink() if path.is_file() else path.rmdir()
        alpha.rmdir()
        make_link(alpha, outside)
    payload = env.ok(run, ["candles", "delete", "alpha"], root)
    assert payload == env.delete_answer("alpha", 3, 2)
    assert keep.read_text(encoding="utf-8") == "keep"
    assert not Path(alpha).exists()
    assert list_entries(root / "data", "alpha") == []
