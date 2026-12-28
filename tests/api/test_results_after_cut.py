from datetime import datetime
import shutil

from api_results_support import client_for_project

from strategy_lab.storage.queue.tasks import get_task


def _months_after_cut(data_path, instrument, task_id):
    task = get_task(data_path, task_id)
    cut = datetime.fromisoformat(task.holdout_cut).date()
    changed = []
    for path in sorted((data_path / "candles" / instrument).glob("*/v*.parquet")):
        first_day = datetime.fromisoformat(path.parent.name + "-01").date()
        if first_day >= cut:
            changed.append(path)
    return changed


def test_after_cut_month_changes_do_not_change_answers_through_http(
    tmp_path, api_multi
):
    copy_root = tmp_path / "changed"
    shutil.copytree(api_multi.root, copy_root)
    lines_url = f"/api/v1/searches/{api_multi.task_id}/lines"
    line_id = api_multi.lines[0]["id"]
    opened_url = f"{lines_url}/{line_id}"
    with client_for_project(copy_root) as client:
        before_lines = client.get(lines_url, params={"page_size": "200"})
        assert before_lines.status_code == 200
        before_opened = client.get(opened_url)
        assert before_opened.status_code == 200
        changed = _months_after_cut(copy_root / "data", "alpha", api_multi.task_id)
        assert changed
        for path in changed:
            path.write_bytes(b"changed after the holdout cut")
        after_lines = client.get(lines_url, params={"page_size": "200"})
        assert after_lines.status_code == 200
        after_opened = client.get(opened_url)
        assert after_opened.status_code == 200
        assert after_lines.json() == before_lines.json()
        assert after_opened.json() == before_opened.json()
