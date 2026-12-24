import json


def test_worker_empty_queue_answers_json_and_creates_device_file(project, run):
    code, out, err = run(["worker"], project)
    assert code == 0 and err == ""
    assert json.loads(out) == {
        "status": "ok",
        "tasks": [],
        "warnings": [],
        "recovered": [],
    }
    assert (project / "configs/device.json").is_file()
    assert (project / "configs/instruments/.device.lock").is_file()
    assert (project / "data/worker.lock").is_file()
    assert json.loads(out)["tasks"] == []
