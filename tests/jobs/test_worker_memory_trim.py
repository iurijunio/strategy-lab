from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.platform import hardware
from job_support import make_project, make_task
from strategy_lab.storage.queue.tasks import get_task


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


def test_round_finishes_when_memory_trim_fails(tmp_path, monkeypatch):
    project = make_project(tmp_path, name="trim")
    task = make_task(project)
    calls = []

    def fail_trim():
        calls.append(True)
        raise RuntimeError("trim failed")

    monkeypatch.setattr(hardware, "trim_process_memory", fail_trim, raising=False)
    run_worker(project.root, stream=Quiet())
    assert get_task(project.data_path, task.id).state == "done"
    assert calls
