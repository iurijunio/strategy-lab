import pytest
from job_support import make_project, make_task

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage import control as control_module
from strategy_lab.jobs.manage.control import wait_job


def fake_time():
    state = {"now": 0.0}

    def clock():
        return state["now"]

    def sleep(seconds):
        state["now"] += seconds

    return state, clock, sleep


def test_wait_notice_printed_once_after_five_continuous_seconds_without_worker(
    tmp_path,
):
    project = make_project(tmp_path)
    task = make_task(project)
    state, clock, sleep = fake_time()
    notices = []
    times = []

    def notice(message):
        notices.append(message)
        times.append(state["now"])

    with pytest.raises(SlabError) as info:
        wait_job(
            project.root,
            task.id,
            timeout=6.0,
            on_notice=notice,
            clock=clock,
            sleep=sleep,
        )
    assert info.value.code == "wait_timeout"
    assert len(notices) == 1
    assert times[0] == pytest.approx(5.0, abs=0.06)
    assert "Task 1" in notices[0]
    assert "queued" in notices[0]
    assert "no worker has taken the queue yet" in notices[0]
    assert "slab worker" in notices[0]


def test_wait_timeout_before_five_seconds_says_no_worker_took_the_queue(tmp_path):
    project = make_project(tmp_path)
    task = make_task(project)
    _, clock, sleep = fake_time()
    notices = []
    with pytest.raises(SlabError) as info:
        wait_job(
            project.root,
            task.id,
            timeout=2.0,
            on_notice=notices.append,
            clock=clock,
            sleep=sleep,
        )
    assert info.value.code == "wait_timeout"
    assert notices == []
    combined = f"{info.value.message} {info.value.hint}".lower()
    assert "no worker" in combined
    assert "queue" in combined


def test_wait_notice_timer_resets_when_worker_takes_the_queue(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    task = make_task(project)
    state, clock, sleep = fake_time()

    def fake_recover(data_path):
        live = 3.0 <= state["now"] < 4.0
        return [], live

    monkeypatch.setattr(control_module, "recover_before_command", fake_recover)
    notices = []
    times = []

    def notice(message):
        notices.append(message)
        times.append(state["now"])

    with pytest.raises(SlabError) as info:
        wait_job(
            project.root,
            task.id,
            timeout=9.5,
            on_notice=notice,
            clock=clock,
            sleep=sleep,
        )
    assert info.value.code == "wait_timeout"
    assert len(notices) == 1
    assert times[0] == pytest.approx(9.0, abs=0.1)
    assert times[0] < 9.2


def test_wait_clock_is_read_after_recovery(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    task = make_task(project)
    state, clock, sleep = fake_time()
    calls = {"count": 0}

    def slow_first_recover(data_path):
        if calls["count"] == 0:
            state["now"] += 4.0
        calls["count"] += 1
        return [], False

    monkeypatch.setattr(control_module, "recover_before_command", slow_first_recover)
    notices = []
    times = []

    def notice(message):
        notices.append(message)
        times.append(state["now"])

    with pytest.raises(SlabError) as info:
        wait_job(
            project.root,
            task.id,
            timeout=10.0,
            on_notice=notice,
            clock=clock,
            sleep=sleep,
        )
    assert info.value.code == "wait_timeout"
    assert len(notices) == 1
    assert times[0] >= 8.9
