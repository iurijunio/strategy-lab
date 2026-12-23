from pathlib import Path
import threading

from strategy_lab.jobs.screen.model import RoundLine, TaskScreen


class TaskRuntime:
    def __init__(self, task_id: int, strategy: str, instrument: str):
        self.task_id = task_id
        self.strategy = strategy
        self.instrument = instrument
        self.lock = threading.RLock()
        self.state = "queued"
        self.started_order = 0
        self.result_folder = ""
        self.total_rounds: int | None = None
        self.current_round: int | None = None
        self.current_tests = 0
        self.tests_ceiling = 0
        self.find_count = 0
        self.min_fr = 0.0
        self.finished_rounds: list[RoundLine] = []
        self.round_started: float | None = None
        self.warnings: list[tuple[str, str]] = []
        self.memory_failure = threading.Event()
        self.memory_failure_bytes = 0

    def update(self, **fields) -> None:
        with self.lock:
            for name, value in fields.items():
                setattr(self, name, value)

    def add_warning(self, code: str, message: str) -> None:
        with self.lock:
            self.warnings.append((code, message))

    def add_finished_round(self, line: RoundLine) -> None:
        with self.lock:
            self.finished_rounds.append(line)
            self.round_started = None

    def stop_round(self) -> None:
        with self.lock:
            self.round_started = None

    def warning_entries(self) -> list[tuple[str, str]]:
        with self.lock:
            return list(self.warnings)

    def snapshot(
        self,
        *,
        now: float,
        folder_bytes: int,
        memory_bytes: int,
        memory_limit_mb: int,
    ) -> TaskScreen:
        with self.lock:
            finished = tuple(self.finished_rounds)
            current_elapsed = (
                0.0
                if self.round_started is None
                else max(0.0, now - self.round_started)
            )
            finished_elapsed = sum(line.elapsed_seconds for line in finished)
            elapsed = finished_elapsed + current_elapsed
            estimate = None
            if finished:
                average = finished_elapsed / len(finished)
                total = (
                    len(finished)
                    if self.total_rounds is None
                    else int(self.total_rounds)
                )
                remaining = max(0, total - len(finished))
                estimate = max(0.0, average * remaining - current_elapsed)
            return TaskScreen(
                task_id=self.task_id,
                strategy=self.strategy,
                instrument=self.instrument,
                state=self.state,
                result_folder=self.result_folder,
                folder_bytes=int(folder_bytes),
                memory_bytes=int(memory_bytes),
                memory_limit_mb=int(memory_limit_mb),
                current_round=self.current_round,
                total_rounds=self.total_rounds,
                current_tests=self.current_tests,
                tests_ceiling=self.tests_ceiling,
                find_count=self.find_count,
                min_fr=self.min_fr,
                elapsed_seconds=elapsed,
                estimate_seconds=estimate,
                finished_rounds=finished,
                warnings=tuple(f"{code}: {message}" for code, message in self.warnings),
            )
