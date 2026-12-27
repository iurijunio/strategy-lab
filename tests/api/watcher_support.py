from queue_support import INSTRUMENT, STRATEGY_NAME, make_project

from strategy_lab.api.queue_watcher import QueueWatcher
from strategy_lab.storage.queue.tasks import create_task


class FakeClock:
    def __init__(self):
        self.value = 0.0

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


class FakeWorker:
    def __init__(self, *, alive=True, result=None):
        self.alive = alive
        self.result = result
        self.stopped = False

    def is_alive(self):
        return self.alive

    def exit_result(self):
        return self.result

    def stop(self):
        self.stopped = True
        self.alive = False


class FakeOpener:
    def __init__(self, factory):
        self.factory = factory
        self.calls = []
        self.workers = []

    def __call__(self, root):
        worker = self.factory(len(self.calls), root)
        self.workers.append(worker)
        self.calls.append(root)
        return worker


def add_task(project, *, requested=True):
    return create_task(
        project.data_path,
        "search",
        STRATEGY_NAME,
        INSTRUMENT,
        run_requested=requested,
    )


def make_watcher(project, opener, clock, **kwargs):
    return QueueWatcher(project.root, opener=opener, clock=clock, **kwargs)


def alive_factory(index, root):
    return FakeWorker(alive=True, result=None)


def fail_last(opener, watcher):
    opener.workers[-1].alive = False
    watcher.check()


def make_project_and_task(tmp_path, *, requested=True):
    project = make_project(tmp_path, candles=False, marker=False)
    add_task(project, requested=requested)
    return project
