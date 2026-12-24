import hashlib

import numpy as np

from strategy_lab.mining.search.cells import CellLayout

EMITTER_COUNT = 6
GAUSSIAN_COUNT = 4
SIGMA_MAIN = 0.02
SIGMA_OTHER = 0.12
ISO_SIGMA = 0.05
LINE_SIGMA = 0.2
SEED_MASK = (1 << 63) - 1


def round_seed(round_key, label):
    data = f"{round_key}\x00{label}".encode("utf-8")
    digest = hashlib.blake2b(data, digest_size=8).digest()
    return int.from_bytes(digest, "big") & SEED_MASK


def emitter_batches(batch_size):
    if type(batch_size) is not int or batch_size < 1:
        raise ValueError("batch_size must be an integer one or more")
    count = min(EMITTER_COUNT, batch_size)
    base, extra = divmod(batch_size, count)
    return tuple(base + (1 if index < extra else 0) for index in range(count))


def emitter_sigmas(round_item, param_names):
    params = set(param_names)
    return np.asarray(
        [
            SIGMA_MAIN if gene.name in params else SIGMA_OTHER
            for gene in round_item.genes
        ],
        dtype=np.float64,
    )


class GuidedSearch:
    def __init__(self, scheduler, archive, layout):
        self.scheduler = scheduler
        self.archive = archive
        self.layout = layout


def _make_emitters(archive, round_item, search, param_names):
    from ribs.emitters import GaussianEmitter, IsoLineEmitter

    genes = round_item.genes
    dim = len(genes)
    sizes = emitter_batches(search.batch_size)
    rng = np.random.default_rng(round_seed(round_item.key, "initial"))
    initials = rng.random((search.batch_size, dim))
    sigma = emitter_sigmas(round_item, param_names)
    bounds = [(0.0, 1.0)] * dim
    kinds = ["gaussian"] * GAUSSIAN_COUNT + ["isoline"] * (
        EMITTER_COUNT - GAUSSIAN_COUNT
    )
    emitters = []
    start = 0
    for index, size in enumerate(sizes):
        initial = initials[start : start + size]
        start += size
        seed = round_seed(round_item.key, f"emitter:{index}")
        if kinds[index] == "gaussian":
            emitters.append(
                GaussianEmitter(
                    archive,
                    sigma=sigma,
                    bounds=bounds,
                    initial_solutions=initial,
                    batch_size=size,
                    seed=seed,
                )
            )
        else:
            emitters.append(
                IsoLineEmitter(
                    archive,
                    iso_sigma=ISO_SIGMA,
                    line_sigma=LINE_SIGMA,
                    bounds=bounds,
                    initial_solutions=initial,
                    batch_size=size,
                    seed=seed,
                )
            )
    return emitters


def build_guided(prepared, search, *, main_parameters=()):
    from ribs.archives import GridArchive
    from ribs.schedulers import Scheduler

    round_item = prepared.round_item
    param_names = tuple(param.name for param in prepared.strategy.params)
    layout = CellLayout.for_round(
        round_item,
        search,
        param_names,
        main_parameters=main_parameters,
    )
    archive = GridArchive(
        solution_dim=len(round_item.genes),
        dims=list(layout.dims),
        ranges=[(0.0, float(size)) for size in layout.dims],
        seed=round_seed(round_item.key, "archive"),
    )
    emitters = _make_emitters(archive, round_item, search, param_names)
    scheduler = Scheduler(archive, emitters)
    return GuidedSearch(scheduler=scheduler, archive=archive, layout=layout)
