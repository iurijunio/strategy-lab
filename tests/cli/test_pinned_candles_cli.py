from datetime import datetime

from strategy_lab.storage.candles.catalog import list_entries
from strategy_lab.storage.candles.pins import pin_task_candles, read_task_candles
from strategy_lab.storage.queue.tasks import create_task, delete_task


def write_history(env, root, volume_2023=1):
    env.write_source(
        root,
        "ALPHA_P",
        2023,
        [env.row(datetime(2023, 1, 10, 9, 0), volume=volume_2023)],
    )
    env.write_source(
        root,
        "ALPHA_P",
        2024,
        [env.row(datetime(2024, 2, 15, 9, 0), volume=1)],
    )


def test_cli_delete_refused_while_pinned_and_verify_ignores_pinned_old(run, env):
    root = env.make_project()
    data = root / "data"
    write_history(env, root)
    first = env.ok(run, ["candles", "import", "alpha"], root)
    assert first["added"] == 2
    task = create_task(data, "search", "strategy", "alpha")
    pinned = pin_task_candles(data, task.id, 6)
    assert pinned.cut == datetime(2023, 8, 15)
    write_history(env, root, volume_2023=5)
    corrected = env.ok(run, ["candles", "import", "alpha", "--all"], root)
    assert corrected["corrected"] == 1
    assert corrected["months_written"] == ["2023-01"]
    assert (data / "candles/alpha/2023-01/v1.parquet").is_file()
    assert (data / "candles/alpha/2023-01/v2.parquet").is_file()
    verify = env.ok(run, ["candles", "verify", "alpha"], root)
    assert verify["status"] == "ok"
    assert verify["months"] == 2
    assert verify["count"] == 2
    assert verify["first_candle"] == "2023-01-10T09:00:00"
    assert verify["last_candle"] == "2024-02-15T09:00:00"
    entries_before = list_entries(data, "alpha")
    files_before = env.hash_tree(data / "candles")
    payload = env.fail(run, ["candles", "delete", "alpha"], root, "candles_in_use")
    assert str(task.id) in payload["message"]
    assert "delete" in payload["hint"].lower()
    assert list_entries(data, "alpha") == entries_before
    assert env.hash_tree(data / "candles") == files_before
    assert delete_task(data, task.id) is True
    deleted = env.ok(run, ["candles", "delete", "alpha"], root)
    assert deleted == env.delete_answer("alpha", 2, 2)
    assert not (data / "candles/alpha").exists()


def test_changing_instrument_file_after_pin_keeps_pinned_metadata(run, env):
    root = env.make_project()
    data = root / "data"
    write_history(env, root)
    env.ok(run, ["candles", "import", "alpha"], root)
    task = create_task(data, "search", "strategy", "alpha")
    pinned = pin_task_candles(data, task.id, 6)
    before = read_task_candles(data, task.id)
    assert (
        before.price_scale,
        before.timezone,
        before.clock_offset_minutes,
    ) == (100, "UTC", -180)
    assert before.cut == pinned.cut == datetime(2023, 8, 15)
    env.write_json(
        root / "configs" / "instruments" / "alpha.json",
        {
            "price_scale": 10,
            "tick_size": 1,
            "timezone": "America/Sao_Paulo",
            "clock_offset_minutes": 120,
            "holdout_months": 1,
        },
    )
    after = read_task_candles(data, task.id)
    assert after.candles == before.candles
    assert after.signature == pinned.signature
    assert after.cut == before.cut
    assert (
        after.price_scale,
        after.timezone,
        after.clock_offset_minutes,
    ) == (100, "UTC", -180)
