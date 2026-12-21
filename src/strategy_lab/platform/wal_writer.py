import sqlite3
import sys
import time
from pathlib import Path

GATE_TIMEOUT_SECONDS = 20.0
BUSY_TIMEOUT_MS = 30000


def main(argv: list[str]) -> int:
    db_path = Path(argv[0])
    gate_path = Path(argv[1])
    ready_path = Path(argv[2])
    writer = int(argv[3])
    rows = int(argv[4])
    try:
        conn = sqlite3.connect(
            db_path,
            timeout=BUSY_TIMEOUT_MS / 1000,
            isolation_level=None,
        )
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1
    try:
        conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        ready_path.write_text("ready", encoding="utf-8")
        if not _wait_for_gate(gate_path):
            print("gate timeout", file=sys.stderr)
            return 2
        for seq in range(rows):
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    "INSERT INTO writes (writer, seq) VALUES (?, ?)",
                    (writer, seq),
                )
                conn.execute("COMMIT")
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
            time.sleep(0.005)
        return 0
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        conn.close()


def _wait_for_gate(gate_path: Path) -> bool:
    deadline = time.monotonic() + GATE_TIMEOUT_SECONDS
    while not gate_path.exists():
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.005)
    return True


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
