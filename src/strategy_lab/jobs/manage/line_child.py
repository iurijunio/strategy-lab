import os
import sys
import threading


def _stdin_watch_fd():
    watch_fd = os.dup(0)
    devnull = os.open(os.devnull, os.O_RDONLY)
    try:
        os.dup2(devnull, 0)
    finally:
        os.close(devnull)
    return watch_fd


def _watch_stdin(watch_fd):
    try:
        while os.read(watch_fd, 1):
            pass
    except BaseException:
        pass
    os._exit(1)


if __name__ == "__main__":
    _watch_fd = _stdin_watch_fd()
    threading.Thread(
        target=_watch_stdin,
        args=(_watch_fd,),
        daemon=True,
    ).start()

import json
import traceback
from pathlib import Path

from strategy_lab.errors import SlabError


def _run(root, task_id, line_id):
    from strategy_lab.jobs.manage.line import compute_line

    return compute_line(Path(root), int(task_id), line_id)


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 3:
        print("line_child expects three arguments", file=sys.stderr)
        return 2
    root, task_id, line_id = args
    try:
        result = _run(root, task_id, line_id)
    except SlabError as exc:
        payload = {"ok": False, "error": exc.to_dict()}
    except BaseException:
        traceback.print_exc()
        return 1
    else:
        payload = {"ok": True, "result": result}
    try:
        text = json.dumps(payload, ensure_ascii=True, allow_nan=False)
    except (TypeError, ValueError):
        traceback.print_exc()
        return 1
    sys.stdout.write(text + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
