from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RoundLine:
    round_number: int
    tests: int
    find_count: int
    elapsed_seconds: float
    end_reason: str


@dataclass(frozen=True, slots=True)
class TaskScreen:
    task_id: int
    strategy: str
    instrument: str
    state: str
    result_folder: str
    folder_bytes: int
    memory_bytes: int
    memory_limit_mb: int
    current_round: int | None
    total_rounds: int | None
    current_tests: int
    tests_ceiling: int
    find_count: int
    min_fr: float
    elapsed_seconds: float
    estimate_seconds: float | None
    finished_rounds: tuple[RoundLine, ...]
    warnings: tuple[str, ...]
