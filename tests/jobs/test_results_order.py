import pytest
from job_support import make_project, make_task
from results_support import TWO_ROUNDS, run_small_search

from strategy_lab.errors import SlabError
from strategy_lab.jobs.manage import results as results_module
from strategy_lab.jobs.manage.results import export_search_results


def test_export_checks_task_and_round_before_destination(tmp_path):
    project = make_project(tmp_path, strategy=TWO_ROUNDS)
    existing = tmp_path / "out.csv"
    existing.write_text("old", encoding="utf-8")
    with pytest.raises(SlabError) as info:
        export_search_results(project.root, 999, existing)
    assert info.value.code == "task_not_found"
    assert existing.read_text(encoding="utf-8") == "old"
    queued = make_task(project)
    with pytest.raises(SlabError) as info:
        export_search_results(project.root, queued.id, existing, round_number=1)
    assert info.value.code == "round_not_finished"
    assert existing.read_text(encoding="utf-8") == "old"


def test_export_validates_destination_before_reading_round_files(tmp_path, monkeypatch):
    project = make_project(tmp_path / "base", strategy=TWO_ROUNDS)
    task = run_small_search(project)
    existing = tmp_path / "out.csv"
    existing.write_text("old", encoding="utf-8")

    def forbidden(*args, **kwargs):
        raise AssertionError("round files were read before destination validation")

    monkeypatch.setattr(results_module, "_load_rounds", forbidden)
    with pytest.raises(SlabError) as info:
        export_search_results(project.root, task.id, existing)
    assert info.value.code == "export_file_exists"
    assert existing.read_text(encoding="utf-8") == "old"
    assert sorted(path.name for path in tmp_path.iterdir() if path.is_file()) == [
        "out.csv"
    ]
