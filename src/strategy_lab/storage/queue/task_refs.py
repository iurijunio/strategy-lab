from pathlib import Path

from strategy_lab.storage.database import open_database


def list_task_refs(data_path: Path) -> list[tuple[int, str, bool]]:
    with open_database(data_path) as connection:
        rows = connection.execute(
            "SELECT id, state, run_requested FROM tasks ORDER BY id"
        ).fetchall()
    return [(int(row[0]), str(row[1]), bool(row[2])) for row in rows]


def list_running_refs(data_path: Path) -> list[tuple[int, str, str | None]]:
    with open_database(data_path) as connection:
        rows = connection.execute(
            "SELECT id, state, pending_request FROM tasks "
            "WHERE state = 'running' ORDER BY id"
        ).fetchall()
    return [(int(row[0]), str(row[1]), row[2]) for row in rows]


def task_ids_for_instrument(data_path: Path, instrument: str) -> list[int]:
    with open_database(data_path) as connection:
        rows = connection.execute(
            "SELECT id FROM tasks WHERE instrument = ? ORDER BY id",
            (instrument,),
        ).fetchall()
    return [int(row[0]) for row in rows]


def task_result_folder(data_path: Path, task_id: int) -> tuple[bool, str | None]:
    with open_database(data_path) as connection:
        row = connection.execute(
            "SELECT result_folder FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()
    if row is None:
        return False, None
    return True, row[0]


def list_join_refs(data_path: Path) -> list[tuple[int, str, str]]:
    with open_database(data_path) as connection:
        rows = connection.execute(
            "SELECT task_id, timeframe, state FROM family_joins "
            "ORDER BY task_id, timeframe"
        ).fetchall()
    return [(int(row[0]), str(row[1]), str(row[2])) for row in rows]


def list_running_join_refs(data_path: Path) -> list[tuple[int, str]]:
    with open_database(data_path) as connection:
        rows = connection.execute(
            "SELECT task_id, timeframe FROM family_joins "
            "WHERE state = 'running' ORDER BY task_id, timeframe"
        ).fetchall()
    return [(int(row[0]), str(row[1])) for row in rows]
