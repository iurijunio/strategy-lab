from dataclasses import dataclass


@dataclass(frozen=True)
class ImportResult:
    instrument: str
    added: int
    corrected: int
    months_written: tuple[str, ...]
    total: int
    first_ts: int | None
    last_ts: int | None
