import shutil
from itertools import product

import pytest

from strategy_lab.config.load import load_config
from strategy_lab.config.paths import project_root
from strategy_lab.mining.search.cells import CellLayout
from strategy_lab.mining.planning.genes import decode_position, decode_solution
from strategy_lab.mining.search.guided import round_seed
from strategy_lab.mining.planning.plan import search_plan
from strategy_lab.mining.planning.rounds import Gene, Round
from strategy_lab import strategies as registry


def defaults_root(tmp_path):
    root = tmp_path / "project"
    shutil.copytree(
        project_root() / "configs" / "defaults", root / "configs" / "defaults"
    )
    return root


def search_config(root, **changes):
    model = load_config(root, "search").model
    return model.model_copy(update=changes)


def make_round(
    *,
    params=None,
    stop=(1, 2, 3, 4, 5),
    target=(0.5, 1.0),
    starts=("09:00", "09:30", "10:00"),
):
    genes = []
    for name, values in params or []:
        genes.append(Gene(name, tuple(values)))
    genes.append(Gene("stop", tuple(stop)))
    genes.append(Gene("target", tuple(target)))
    genes.append(Gene("window_start", tuple(starts)))
    total = 1
    for gene in genes:
        total *= len(gene.values)
    return Round(
        timeframe="M5",
        direction="long",
        stop_type="points",
        target_type="stop_multiple",
        exit_mode="opposite_signal",
        key="M5:long:points:stop_multiple:opposite_signal",
        genes=tuple(genes),
        combinations=total,
    )


def test_decode_position_handles_borders_and_outside_values():
    assert decode_position(0.0, 5) == 0
    assert decode_position(1.0, 5) == 4
    assert decode_position(-0.25, 5) == 0
    assert decode_position(-100.0, 5) == 0
    assert decode_position(1.5, 5) == 4
    assert decode_position(100.0, 5) == 4
    assert decode_position(0.5, 4) == 2
    assert decode_position(0.5, 1) == 0
    assert decode_position(-0.5, 1) == 0
    assert decode_position(3.0, 1) == 0


def test_decode_solution_maps_each_gene_to_its_list():
    genes = (
        Gene("level", (100, 102, 104)),
        Gene("stop", (10,)),
        Gene("window_start", ("09:00", "09:30")),
    )
    assert decode_solution(genes, (0.0, 0.8, 0.0)) == (0, 0, 0)
    assert decode_solution(genes, (0.999, 0.3, 0.5)) == (2, 0, 1)
    assert decode_solution(genes, (-1.0, -1.0, 2.0)) == (0, 0, 1)


def test_cell_counts_for_three_parameters_with_single_value(tmp_path):
    root = defaults_root(tmp_path)
    search = search_config(root)
    round_item = make_round(
        params=[
            ("p1", (1, 2, 3, 4)),
            ("p2", (7,)),
            ("p3", (1, 2)),
        ]
    )
    layout = CellLayout.for_round(
        round_item, search, ("p1", "p2", "p3"), main_parameters=()
    )
    assert layout.dims == (2, 1, 2, 3, 2, 3)
    assert layout.cells == 2 * 1 * 2 * 3 * 2 * 3


def test_cell_counts_for_one_parameter(tmp_path):
    root = defaults_root(tmp_path)
    search = search_config(root)
    round_item = make_round(params=[("p1", (1, 2, 3))])
    layout = CellLayout.for_round(round_item, search, ("p1",), main_parameters=())
    assert layout.dims == (2, 3, 2, 3)
    assert layout.cells == 36


def test_cell_counts_above_max_split_use_only_two_main_parameters(tmp_path):
    root = defaults_root(tmp_path)
    search = search_config(root, max_split_parameters=3)
    round_item = make_round(
        params=[
            ("p1", (1, 2, 3)),
            ("p2", (1, 2, 3)),
            ("p3", (1, 2, 3)),
            ("p4", (1, 2, 3)),
        ]
    )
    layout = CellLayout.for_round(
        round_item,
        search,
        ("p1", "p2", "p3", "p4"),
        main_parameters=("p2", "p4"),
    )
    assert layout.dims == (1, 2, 1, 2, 3, 2, 3)
    assert layout.cells == 1 * 2 * 1 * 2 * 3 * 2 * 3


def test_above_max_split_requires_two_valid_main_parameters(tmp_path):
    root = defaults_root(tmp_path)
    search = search_config(root, max_split_parameters=3)
    round_item = make_round(params=[(f"p{index}", (1, 2)) for index in range(1, 5)])
    names = ("p1", "p2", "p3", "p4")
    for bad in ((), ("p1",), ("p1", "p2", "p3"), ("p1", "p1"), ("p1", "x")):
        with pytest.raises(ValueError):
            CellLayout.for_round(round_item, search, names, main_parameters=bad)


def test_fewer_values_than_bins_get_one_cell_per_value(tmp_path):
    root = defaults_root(tmp_path)
    search = search_config(root)
    round_item = make_round(
        params=[("p1", (1, 2))],
        stop=(10, 20),
        target=(1.0,),
    )
    layout = CellLayout.for_round(round_item, search, ("p1",), main_parameters=())
    assert layout.dims == (2, 2, 1, 3)
    assert layout.cells == 12


def test_measures_follow_position_not_numeric_value(tmp_path):
    root = defaults_root(tmp_path)
    search = search_config(root)
    round_item = make_round(
        params=[("p1", (1, 100000, 3, 4))],
        stop=(10, 20, 30, 40, 50),
        target=(0.5, 1.0),
        starts=("09:00", "09:30", "10:00"),
    )
    layout = CellLayout.for_round(round_item, search, ("p1",), main_parameters=())
    assert layout.dims == (2, 3, 2, 3)
    low = layout.measure((0, 0, 0, 0))
    high = layout.measure((1, 0, 0, 0))
    top = layout.measure((2, 0, 0, 0))
    assert low == (0, 0, 0, 0)
    assert high == (0, 0, 0, 0)
    assert top == (1, 0, 0, 0)
    assert layout.measure((3, 4, 1, 2)) == (1, 2, 1, 2)


def test_measure_positions_fill_every_cell_dimension(tmp_path):
    root = defaults_root(tmp_path)
    search = search_config(root)
    round_item = make_round(params=[("p1", (1, 2, 3, 4, 5))])
    layout = CellLayout.for_round(round_item, search, ("p1",), main_parameters=())
    seen = set()
    counts = [len(gene.values) for gene in round_item.genes]
    for positions in product(*(range(count) for count in counts)):
        measure = layout.measure(positions)
        assert len(measure) == len(round_item.genes)
        for value, cell in zip(measure, layout.dims):
            assert 0 <= value < cell
        seen.add(measure)
    assert len(seen) == layout.cells


def test_factory_win_round_has_1296_cells(tmp_path):
    root = defaults_root(tmp_path)
    plan = search_plan(root, "channel_breakout", "win")
    search = search_config(root)
    strategy = registry.get_strategy("channel_breakout")
    param_names = tuple(param.name for param in strategy.params)
    counts = set()
    for round_item in plan.rounds:
        layout = CellLayout.for_round(
            round_item, search, param_names, main_parameters=()
        )
        counts.add(layout.cells)
    assert counts == {1296}


def test_round_seed_is_stable_and_components_differ():
    first = round_seed("M5:long:points:stop_multiple:opposite_signal", "archive")
    second = round_seed("M5:long:points:stop_multiple:opposite_signal", "archive")
    assert first == second
    assert isinstance(first, int)
    assert first >= 0
    labels = ("archive", "initial", "emitter:0", "emitter:1", "emitter:5")
    seeds = {
        round_seed("M5:long:points:stop_multiple:opposite_signal", label)
        for label in labels
    }
    assert len(seeds) == len(labels)
    other = round_seed("M5:short:points:stop_multiple:opposite_signal", "archive")
    assert other != first
