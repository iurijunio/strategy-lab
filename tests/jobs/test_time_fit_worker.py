from job_support import make_project, make_task, result_folder, tree_hashes

from strategy_lab.jobs.prepare.setup import prepare_task
from strategy_lab.jobs.state.resume import resume_task
from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.storage.queue.tasks import change_state, get_task


class Capture:
    def __init__(self, terminal=True):
        self.terminal = terminal
        self.parts = []

    def isatty(self):
        return self.terminal

    def write(self, text):
        self.parts.append(text)

    def flush(self):
        pass

    def text(self):
        return "".join(self.parts)


def warning_texts(answer):
    return [item["message"] for item in answer["warnings"]]


def test_worker_rounds_down_and_keeps_configured_copy(tmp_path):
    project = make_project(
        tmp_path,
        sheet={"last_entry_time": "10:50", "forced_close_time": "11:10"},
    )
    task = make_task(project)
    stream = Capture(terminal=True)
    answer = run_worker(project.root, stream=stream, width=240, signature="sig")
    final = get_task(project.data_path, task.id)
    assert final.state == "done"
    assert len(answer["warnings"]) == 2
    messages = warning_texts(answer)
    assert all(item["task_id"] == task.id for item in answer["warnings"])
    assert "last_entry_time" in messages[0]
    assert "10:50" in messages[0]
    assert "10:30" in messages[0]
    assert "30" in messages[0]
    assert "forced_close_time" in messages[1]
    assert "11:10" in messages[1]
    assert "11:00" in messages[1]
    assert "30" in messages[1]
    assert "warning" in stream.text().lower()
    assert "10:50" in stream.text()
    assert "10:30" in stream.text()
    assert final.configuration["instrument"]["last_entry_time"] == "10:50"
    assert final.configuration["instrument"]["forced_close_time"] == "11:10"


def test_misaligned_round_equals_hand_aligned_round(tmp_path):
    misaligned = make_project(
        tmp_path,
        name="misaligned",
        sheet={"last_entry_time": "10:50", "forced_close_time": "11:10"},
    )
    aligned = make_project(
        tmp_path,
        name="aligned",
        sheet={"last_entry_time": "10:30", "forced_close_time": "11:00"},
    )
    misaligned_task = make_task(misaligned)
    aligned_task = make_task(aligned)
    misaligned_answer = run_worker(
        misaligned.root, stream=Capture(terminal=False), signature="sig"
    )
    aligned_answer = run_worker(
        aligned.root, stream=Capture(terminal=False), signature="sig"
    )
    assert misaligned_answer["tasks"][0]["state"] == "done"
    assert aligned_answer["tasks"][0]["state"] == "done"
    assert len(misaligned_answer["warnings"]) == 2
    assert aligned_answer["warnings"] == []
    misaligned_folder = misaligned.data_path / result_folder(
        misaligned, misaligned_task.id
    )
    aligned_folder = aligned.data_path / result_folder(aligned, aligned_task.id)
    assert tree_hashes(misaligned_folder)
    assert tree_hashes(misaligned_folder) == tree_hashes(aligned_folder)


def test_worker_warns_again_after_resume(tmp_path):
    project = make_project(
        tmp_path,
        sheet={"last_entry_time": "10:50", "forced_close_time": "11:10"},
    )
    task = make_task(project)
    assert change_state(project.data_path, task.id, "queued", "running")
    first_warnings = []
    setup = prepare_task(
        project.root,
        project.data_path,
        task.id,
        "sig",
        checkpoint=lambda: None,
        on_warning=first_warnings.append,
    )
    assert len(setup.warnings) == 2
    assert [item.code for item in first_warnings] == [
        item.code for item in setup.warnings
    ]
    assert change_state(
        project.data_path,
        task.id,
        "running",
        "failed",
        failure_code="worker_crashed",
        failure_message="crashed",
    )
    assert resume_task(project.data_path, task.id, "sig").state == "queued"
    stream = Capture(terminal=True)
    answer = run_worker(project.root, stream=stream, width=240, signature="sig")
    assert answer["tasks"][0]["state"] == "done"
    assert len(answer["warnings"]) == 2
    messages = warning_texts(answer)
    assert "last_entry_time" in messages[0]
    assert "10:50" in messages[0]
    assert "10:30" in messages[0]
    assert "forced_close_time" in messages[1]
    assert "11:10" in messages[1]
    assert "11:00" in messages[1]
    assert "10:50" in stream.text()
    final = get_task(project.data_path, task.id)
    assert final.configuration["instrument"]["last_entry_time"] == "10:50"
    assert final.configuration["instrument"]["forced_close_time"] == "11:10"
