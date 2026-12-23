import re

from job_support import make_project, make_task

from strategy_lab.jobs.worker.loop import run_worker


class Capture:
    def __init__(self):
        self.parts = []

    def isatty(self):
        return True

    def write(self, text):
        self.parts.append(text)

    def flush(self):
        pass

    def text(self):
        return "".join(self.parts)


def test_screen_changes_with_configuration_values(tmp_path):
    first = make_project(tmp_path, name="first")
    second = make_project(
        tmp_path,
        name="second",
        search={"max_tests_per_round": 77, "seed_min_fr": 7.5},
        strategy={"exit_modes": ["no_signal_exit", "opposite_signal"]},
        device={"max_memory_mb": 2048},
    )
    first_task = make_task(first)
    second_task = make_task(second)
    first_stream = Capture()
    second_stream = Capture()
    run_worker(first.root, stream=first_stream, width=120, signature="sig")
    run_worker(second.root, stream=second_stream, width=120, signature="sig")
    first_text = first_stream.text()
    second_text = second_stream.text()
    assert "min FR 5.0" in first_text
    assert "tests: 6/50" in first_text
    assert "round: 1/1" in first_text
    assert "/4096 MB" in first_text
    assert f"Task {first_task.id}" in first_text
    assert "min FR 7.5" in second_text
    assert "tests: 6/77" in second_text
    assert "round: 2/2" in second_text
    assert "/2048 MB" in second_text
    assert f"Task {second_task.id}" in second_text
    assert first_text != second_text


def test_screen_fits_narrow_terminal_with_two_tasks(tmp_path):
    project = make_project(tmp_path)
    first = make_task(project)
    second = make_task(project)
    stream = Capture()
    answer = run_worker(project.root, stream=stream, width=36, signature="sig")
    assert [item["state"] for item in answer["tasks"]] == ["done", "done"]
    raw = stream.text()
    assert "\x1b[" in raw
    clean = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", raw)
    lines = [line for line in clean.splitlines() if line]
    assert all(len(line) <= 36 for line in lines)
    assert any(str(first.id) in line for line in lines)
    assert any(str(second.id) in line for line in lines)
    assert any("channel_breakout" in line for line in lines)
    assert any("memory" in line for line in lines)
    assert any("estimate" in line or "elapsed" in line for line in lines)
