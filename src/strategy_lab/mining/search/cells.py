from dataclasses import dataclass
from math import prod

from strategy_lab.mining.planning.genes import STOP_GENE, TARGET_GENE, WINDOW_START_GENE


def _check_main_parameters(param_names, main_parameters):
    if main_parameters is None:
        main_parameters = ()
    items = tuple(main_parameters)
    valid = (
        len(items) == 2
        and len(set(items)) == 2
        and all(name in param_names for name in items)
    )
    if not valid:
        names = ", ".join(param_names)
        raise ValueError(
            "main_parameters must contain two different strategy parameters "
            f"from: {names}"
        )
    return items


@dataclass(frozen=True, slots=True)
class CellLayout:
    dims: tuple[int, ...]
    value_counts: tuple[int, ...]

    @classmethod
    def for_round(
        cls,
        round_item,
        search,
        param_names,
        *,
        main_parameters=(),
    ):
        names = tuple(param_names)
        params = set(names)
        unknown = None
        main = None
        if len(names) > search.max_split_parameters:
            main = set(_check_main_parameters(names, main_parameters))
        dims = []
        counts = []
        for gene in round_item.genes:
            count = len(gene.values)
            if count < 1:
                raise ValueError(f"gene '{gene.name}' has no values")
            if gene.name == WINDOW_START_GENE:
                cells = count
            elif gene.name == STOP_GENE:
                cells = min(search.stop_bins, count)
            elif gene.name == TARGET_GENE:
                cells = min(search.target_bins, count)
            elif gene.name in params:
                split = main is None or gene.name in main
                cells = min(search.parameter_bins, count) if split else 1
            else:
                unknown = gene.name
                cells = 1
            dims.append(int(cells))
            counts.append(int(count))
        if unknown is not None:
            raise ValueError(f"round has unknown gene '{unknown}'")
        return cls(dims=tuple(dims), value_counts=tuple(counts))

    @property
    def cells(self):
        return int(prod(self.dims))

    @property
    def measure_dim(self):
        return len(self.dims)

    def measure(self, positions):
        items = tuple(positions)
        if len(items) != len(self.dims):
            raise ValueError("positions must match the round genes")
        result = []
        for position, cells, count in zip(items, self.dims, self.value_counts):
            if type(position) is not int:
                raise ValueError("gene position must be an integer")
            if position < 0 or position >= count:
                raise ValueError("gene position is out of range")
            if cells == count:
                cell = position
            else:
                cell = min(position * cells // count, cells - 1)
            result.append(int(cell))
        return tuple(result)

    def measures(self, positions):
        return tuple(float(value) for value in self.measure(positions))
