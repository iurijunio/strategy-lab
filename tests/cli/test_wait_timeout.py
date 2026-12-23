import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "jobs"))

from job_support import make_project, make_task

from strategy_lab.storage.queue.tasks import get_task


def test_negative_timeout_is_usage_error(run, tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    code, out, err = run(
        ["jobs", "wait", str(task.id), "--timeout", "-1"], project.root
    )
    assert (code, out) == (2, "")
    payload = json.loads(err)
    assert payload["code"] == "usage_error"
    assert payload["message"] and payload["hint"]
    assert get_task(project.data_path, task.id).state == "queued"
