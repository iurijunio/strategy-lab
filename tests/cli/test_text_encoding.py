import io
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "jobs"))

from job_support import make_project, result_folder
from results_support import (
    TWO_ROUNDS,
    rewrite_parquet,
    run_small_search,
)

from strategy_lab.cli.main import main
from strategy_lab.mining.files.round_files import round_paths
from strategy_lab.storage.database import (
    open_database,
    write_transaction,
)
from strategy_lab.storage.queue.rounds import list_rounds

CONTROL = "\n\t\r\x00\x1b\x1f\x7f\x85\x9b"
STRATEGY = f"策略😀{CONTROL}name"
INSTRUMENT = f"inst{CONTROL}β"
REASON = f"reáson{CONTROL}"


@pytest.fixture(scope="module")
def text_project(tmp_path_factory):
    base = tmp_path_factory.mktemp("text")
    project = make_project(base, strategy=TWO_ROUNDS)
    task = run_small_search(project)
    with open_database(project.data_path) as connection:
        with write_transaction(connection) as transaction:
            transaction.execute(
                "UPDATE tasks SET strategy = ?, instrument = ? WHERE id = ?",
                (STRATEGY, INSTRUMENT, task.id),
            )
    for row in list_rounds(project.data_path, task.id):
        _, lines_path = round_paths(
            project.data_path / result_folder(project, task.id), row.round_key
        )
        rewrite_parquet(
            lines_path,
            "SELECT * REPLACE (CAST(? AS VARCHAR) AS reason) FROM read_parquet(?)",
            [REASON, str(lines_path)],
        )
    return project.root, task.id


def invoke(root, argv, *, encoding, width=48, redirected=None):
    import os

    os.environ["COLUMNS"] = str(width)
    if redirected is not None:
        stream = open(redirected, "w", encoding=encoding, errors="strict", newline="")
        buffer = None
    else:
        buffer = io.BytesIO()
        stream = io.TextIOWrapper(
            buffer, encoding=encoding, errors="strict", newline=""
        )
    old = sys.stdout
    sys.stdout = stream
    try:
        code = main(argv, root)
        stream.flush()
    finally:
        sys.stdout = old
    if redirected is not None:
        stream.close()
        return code, Path(redirected).read_text(encoding=encoding)
    return code, buffer.getvalue().decode(encoding)


def assert_no_control(text, width):
    for line in text.splitlines():
        assert all(
            ord(char) >= 32 and not (0x7F <= ord(char) <= 0x9F) for char in line
        ), repr(line)
        assert len(line) <= width, repr(line)


@pytest.mark.parametrize("encoding", ["cp1252", "ascii"])
def test_text_tables_replace_unencodable_and_control_characters(text_project, encoding):
    root, task_id = text_project
    for argv in (
        ["jobs", "list", "--text"],
        ["jobs", "show", str(task_id), "--text"],
        ["search", "results", str(task_id), "--text"],
    ):
        code, output = invoke(root, argv, encoding=encoding, width=48)
        assert code == 0
        assert output.strip()
        assert not output.lstrip().startswith("{")
        assert "?" in output
        for bad in (CONTROL[:-1], "策略", "😀"):
            assert bad not in output
        assert_no_control(output, 48)


@pytest.mark.parametrize("encoding", ["ascii", "cp1252"])
def test_text_output_redirected_to_file_uses_its_encoding(
    text_project, tmp_path, encoding
):
    root, task_id = text_project
    target = tmp_path / f"out-{encoding}.txt"
    code, output = invoke(
        root,
        ["jobs", "list", "--text"],
        encoding=encoding,
        width=60,
        redirected=target,
    )
    assert code == 0
    assert output.strip() and not output.lstrip().startswith("{")
    assert "?" in output
    assert_no_control(output, 60)
    raw = target.read_bytes()
    raw.decode(encoding, errors="strict")


def test_text_control_characters_do_not_break_results_rows(text_project):
    root, task_id = text_project
    code, output = invoke(
        root,
        ["search", "results", str(task_id), "--page-size", "100", "--text"],
        encoding="ascii",
        width=120,
    )
    assert code == 0
    assert "round" in output.lower()
    assert_no_control(output, 120)
    assert "reáson" not in output
    assert "reason" in output.lower()
