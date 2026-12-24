import numba
import numpy as np
from numba.typed import Dict

from strategy_lab.mining.regions.near_copies import _group
from strategy_lab.mining.regions.region_batch import hash_extend, hash_start


def test_hash_collision_does_not_group_masks_differing_in_two_bits():
    genes = np.zeros((2, 1), dtype=np.int64)
    starts = np.array([540, 540], dtype=np.int64)
    masks = np.array([6, 3], dtype=np.int64)
    order = np.array([0, 1], dtype=np.int64)
    leader_of = np.empty(2, dtype=np.int64)
    table = Dict.empty(key_type=numba.int64, value_type=numba.int64)
    key = hash_start(starts[0], masks[0])
    key = hash_extend(key, genes[0, 0] // 5)
    table[key] = 1
    _group(genes, starts, masks, order, 2, leader_of, table)
    assert leader_of.tolist() == [0, 1]
