import pytest

from family_support import (
    hand_month,
    line_settings_for,
    make_candle_day,
    make_task_project,
    start_done_round,
    stored_row,
    write_line_round,
)

from strategy_lab.errors import SlabError
from strategy_lab.mining.files.line_reader import read_round_lines
from strategy_lab.mining.files.round_files import round_paths

def build_round(tmp_path, monkeypatch):
    feb = make_candle_day("2025-02-10", [(540, 100, 100, 100, 100)])
    root, data_path, task, folder, round_item, job = make_task_project(
        tmp_path,
        monkeypatch,
        [("2025-01", hand_month()), ("2025-02", feb)],
        search_data={"seed_min_fr": 5.0},
    )
    start_done_round(data_path, task, round_item)
    rows = [
        stored_row(net=5.0, drawdown=1.0, fr=5.0, weekday_net=[5.0]),
        stored_row(
            start=545,
            net=1.0,
            drawdown=1.0,
            fr=1.0,
            weekday_net=[1.0],
        ),
    ]
    lines = write_line_round(
        folder,
        round_item,
        (1,),
        rows,
        line_settings_for(job),
    )
    assert len(lines) == 2
    return folder, round_item, lines

def test_read_round_lines_matches_read_line_and_filters_marked(tmp_path, monkeypatch):
    from strategy_lab.mining.files.line_reader import read_line

    folder, round_item, _ = build_round(tmp_path, monkeypatch)
    all_lines = read_round_lines(folder, 1, round_item.key)
    assert [item["id"] for item in all_lines] == ["1-0", "1-1"]
    for index in range(2):
        assert all_lines[index] == read_line(folder, 1, round_item.key, index)
    marked = read_round_lines(folder, 1, round_item.key, marked_only=True)
    assert [item["id"] for item in marked] == ["1-0"]
    assert marked[0]["to_scan"] is True

def test_read_round_lines_refuses_missing_file(tmp_path, monkeypatch):
    folder, round_item, _ = build_round(tmp_path, monkeypatch)
    _, lines_path = round_paths(folder, round_item.key)
    lines_path.unlink()
    with pytest.raises(SlabError) as info:
        read_round_lines(folder, 1, round_item.key)
    assert info.value.code == "round_file_not_found"
    assert info.value.file == str(lines_path)
