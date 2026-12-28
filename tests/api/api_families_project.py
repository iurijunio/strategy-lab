import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

from api_families_document import build_family_document

JOBS_TESTS = Path(__file__).resolve().parents[1] / "jobs"
if str(JOBS_TESTS) not in sys.path:
    sys.path.insert(0, str(JOBS_TESTS))

from line_support import (
    Quiet,
    feb_candle,
    hand_month,
    line_settings_for,
    make_task_project,
    make_task_project_for_hand,
    stored_row,
    write_line_round,
)

from strategy_lab.config.paths import project_root
from strategy_lab.mining.families.family_file import write_family_file
from strategy_lab.mining.files.line_reader import read_round_lines
from strategy_lab.storage.queue.family_joins import (
    claim_join,
    mark_join_failed,
    mark_join_ready,
    requeue_family_joins,
)
from strategy_lab.storage.queue.rounds import record_round_result, start_round
from strategy_lab.storage.queue.tasks import change_state, update_task

SUMMARY = {
    "end_reason": "limit",
    "tests": 1,
    "discarded_tests": 0,
    "tests_with_good_region": 1,
    "good_region_count": 1,
    "stored_region_count": 1,
    "lines": 1,
    "lines_to_scan": 1,
    "elapsed_seconds": 0.0,
    "last_find_test": None,
    "find_count": 0,
    "regions_evaluated": 1,
    "tests_without_acceptable_region": 0,
    "sharpe_count": 0,
    "sharpe_mean": None,
    "sharpe_variance": None,
    "sharpe_best": None,
}
SPECIAL_ROWS = {
    "M1:long:points:stop_multiple:no_signal_exit": (1, 600, 690, 20, 30.0, 3.0),
    "M1:long:points:stop_multiple:opposite_signal": (3, 600, 660, 40, 12.0, 4.0),
}
FR_CYCLE = [2.0, 3.0, 3.0, 1.0, 5.0, 2.0, 4.0, 6.0]
MASK_CYCLE = [1, 3, 2]


def _row(mask, start, end, trades, net, drawdown, days):
    weekday_trades = [0] * len(days)
    weekday_net = [0.0] * len(days)
    active = [index for index, day in enumerate(days) if mask & (1 << (day - 1))]
    weekday_trades[active[0]] = trades
    weekday_net[active[0]] = net
    return stored_row(
        trades=trades,
        net=net,
        drawdown=drawdown,
        fr=net / drawdown,
        weekday_mask=mask,
        weekday_trades=weekday_trades,
        weekday_net=weekday_net,
        start=start,
        end=end,
        close=720,
    )


def _row_for(index, key, days):
    if key in SPECIAL_ROWS:
        return _row(*SPECIAL_ROWS[key], days)
    fr = FR_CYCLE[(index - 1) % len(FR_CYCLE)]
    mask = MASK_CYCLE[(index - 1) % len(MASK_CYCLE)]
    start = 600 if index % 2 == 0 else 540
    end = 660 if index % 3 == 0 else 690
    return _row(mask, start, end, 20 + index, fr * 2, 2.0, days)


def _set_join(data_path, task_id, timeframe, state, line_count, family_count):
    if state == "missing":
        return
    if state == "waiting":
        update_task(data_path, task_id, family_timeframes=(timeframe,))
        return
    outcome = requeue_family_joins(
        data_path,
        task_id,
        [timeframe],
        min_equal_trades=0.7,
    )
    assert outcome == "queued"
    if state == "queued":
        return
    assert claim_join(data_path, task_id, timeframe) is not None
    if state == "running":
        return
    if state == "ready":
        assert mark_join_ready(
            data_path,
            task_id,
            timeframe,
            line_count=line_count,
            family_count=family_count,
            min_equal_trades=0.7,
        )
        return
    assert state == "failed"
    assert mark_join_failed(
        data_path,
        task_id,
        timeframe,
        "recompute_mismatch",
        "numbers differ",
    )


def _copy_search_defaults(root):
    source = project_root() / "configs" / "defaults" / "search.json"
    shutil.copyfile(source, root / "configs" / "defaults" / "search.json")


def make_family_project(
    tmp_path,
    monkeypatch,
    *,
    states=None,
    finish_task=True,
    name="family-project",
):
    states = {"M1": "ready", "M5": "ready"} if states is None else dict(states)
    root, data_path, task, folder, _, job = make_task_project(
        tmp_path,
        monkeypatch,
        [("2025-01", hand_month()), ("2025-02", feb_candle())],
        sheet_data={
            "timeframes": ["M1", "M5"],
            "trading_days": ["mon", "tue"],
            "first_entry_time": "09:00",
            "last_entry_time": "12:00",
            "forced_close_time": "12:00",
        },
        strategy_data={"exit_modes": ["no_signal_exit", "opposite_signal"]},
        search_data={
            "directions": ["long", "short"],
            "stop_types": ["points", "percent"],
            "stop_percent": {"from": 2.0, "to": 2.0, "step": 1.0},
        },
        name=name,
    )
    from strategy_lab import strategies as strategy_registry
    import strategy_lab.jobs.manage.results as results_module

    monkeypatch.setattr(
        results_module,
        "get_declaration",
        strategy_registry.get_declaration,
    )
    _copy_search_defaults(root)
    days = (1, 2)
    lines_by_id = {}
    ids_by_tf = {"M1": [], "M5": []}
    for number, item in enumerate(job.plan.rounds, start=1):
        start_round(data_path, task.id, number, item.key)
        record_round_result(
            data_path,
            task.id,
            number,
            {"round_key": item.key, **SUMMARY},
            attempt_date="2025-01-10",
        )
        write_line_round(
            folder,
            item,
            days,
            [_row_for(number, item.key, days)],
            line_settings_for(job),
        )
        stored = read_round_lines(folder, number, item.key)
        assert len(stored) == 1
        line = stored[0]
        lines_by_id[line["id"]] = line
        ids_by_tf[item.timeframe].append(line["id"])
    update_task(data_path, task.id, total_rounds=len(job.plan.rounds))
    if finish_task:
        assert change_state(data_path, task.id, "queued", "running")
        assert change_state(data_path, task.id, "running", "done")
    groups = {
        timeframe: [[ids[0], ids[1]]] + [[line_id] for line_id in ids[2:]]
        for timeframe, ids in ids_by_tf.items()
    }
    docs = {
        timeframe: build_family_document(timeframe, groups[timeframe], lines_by_id)
        for timeframe in ("M1", "M5")
    }
    for timeframe, document in docs.items():
        write_family_file(folder, timeframe, document)
    phase = {
        "missing": 0,
        "waiting": 0,
        "failed": 1,
        "ready": 1,
        "queued": 2,
        "running": 2,
    }
    ordered = sorted(states.items(), key=lambda pair: phase[pair[1]])
    for timeframe, state in ordered:
        document = docs[timeframe]
        _set_join(
            data_path,
            task.id,
            timeframe,
            state,
            document["line_count"],
            len(document["families"]),
        )
    return SimpleNamespace(
        root=root,
        data_path=data_path,
        task_id=task.id,
        folder=folder,
        job=job,
        lines_by_id=lines_by_id,
        lines=list(lines_by_id.values()),
        ids_by_tf=ids_by_tf,
        docs=docs,
        states=states,
    )
