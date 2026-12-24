import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "jobs"))

from job_support import make_project, make_task

from strategy_lab.jobs.worker.loop import run_worker
from strategy_lab.storage.queue.tasks import create_task

ROOT = Path(__file__).resolve().parents[2]
TWO_ROUNDS = {"exit_modes": ["no_signal_exit", "opposite_signal"]}
CHILD = r"""
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
argv = sys.argv[2:]
from strategy_lab.cli.main import main
code = main(argv, root)
modules = sys.modules
ribs = sorted(
    name for name in modules if name == "ribs" or name.startswith("ribs.")
)
compiled = []
if "numba" in modules:
    from numba.core.dispatcher import Dispatcher
    for module_name, module in list(modules.items()):
        if module is None:
            continue
        try:
            values = list(vars(module).values())
        except TypeError:
            continue
        for value in values:
            if isinstance(value, Dispatcher) and getattr(value, "signatures", None):
                name = getattr(getattr(value, "py_func", value), "__name__", "?")
                compiled.append(f"{module_name}:{name}")
print("FASTCHECK:" + json.dumps({"code": code, "ribs": ribs, "compiled": compiled}))
"""


class Quiet:
    def isatty(self):
        return False

    def write(self, text):
        pass

    def flush(self):
        pass


def run_fresh(root, *args):
    result = subprocess.run(
        [sys.executable, "-c", CHILD, str(root), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    marker = [
        line for line in result.stdout.splitlines() if line.startswith("FASTCHECK:")
    ]
    assert marker, result.stdout
    return json.loads(marker[-1][len("FASTCHECK:") :]), result


def test_fast_commands_never_import_ribs_or_compile_numba(tmp_path):
    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    done = make_task(project)
    assert (
        run_worker(project.root, stream=Quiet(), signature="sig")["tasks"][0]["state"]
        == "done"
    )
    extra = [
        create_task(project.data_path, "search", "channel_breakout", "alpha")
        for _ in range(3)
    ]
    export_target = tmp_path / "export.csv"
    commands = [
        (["search", "start", "channel_breakout", "alpha"], 0),
        (["search", "results", str(done.id)], 0),
        (["search", "export", str(done.id), str(export_target)], 0),
        (["jobs", "list"], 0),
        (["jobs", "show", str(done.id)], 0),
        (["jobs", "pause", str(extra[0].id)], 0),
        (["jobs", "resume", str(extra[0].id)], 0),
        (["jobs", "cancel", str(extra[0].id)], 0),
        (["jobs", "wait", str(done.id), "--timeout", "1"], 0),
        (["jobs", "delete", str(extra[1].id)], 0),
        (["attempts", "list"], 0),
        (["attempts", "delete", "--strategy", "channel_breakout"], 1),
        (["attempts", "delete", "--strategy", "channel_breakout", "--yes"], 0),
        (["jobs", "delete", str(done.id)], 0),
    ]
    for argv, expected_code in commands:
        check, result = run_fresh(project.root, *argv)
        assert check["code"] == expected_code, (argv, result.stdout, result.stderr)
        assert check["ribs"] == [], argv
        assert check["compiled"] == [], argv
