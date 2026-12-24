import math
from numbers import Real

STOP_GENE = "stop"
TARGET_GENE = "target"
WINDOW_START_GENE = "window_start"
RESERVED_GENE_NAMES = (STOP_GENE, TARGET_GENE, WINDOW_START_GENE)


def decode_position(value, count):
    if type(count) is not int or count < 1:
        raise ValueError("count must be an integer one or more")
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError("gene value must be a number")
    number = float(value)
    if math.isnan(number):
        raise ValueError("gene value must not be NaN")
    if number == math.inf:
        return count - 1
    if number == -math.inf:
        return 0
    return max(0, min(int(number * count), count - 1))


def decode_solution(genes, solution):
    values = tuple(solution)
    if len(values) != len(genes):
        raise ValueError("solution must match the round genes")
    return tuple(
        decode_position(value, len(gene.values)) for gene, value in zip(genes, values)
    )
