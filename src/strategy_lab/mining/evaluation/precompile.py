from numba import types

from trading_core.engine import fast_kernel, regions_kernel
from trading_core.engine.function_check import check_signal


def _array(dtype, ndim=1):
    return types.Array(dtype, ndim, "C")


I1 = _array(types.int64)
I32_1 = _array(types.int32)
I2 = _array(types.int64, 2)
F1 = _array(types.float64)
F2 = _array(types.float64, 2)
B1 = _array(types.boolean)
B2 = _array(types.boolean, 2)
I = types.int64
F = types.float64
B = types.boolean


def _fast_run_signature():
    return (
        I1,
        I1,
        I1,
        I1,
        B1,
        I1,
        I1,
        I32_1,
        I32_1,
        I1,
        I1,
        I1,
        B,
        I,
        I,
        I1,
        I1,
        I1,
        I1,
        I1,
    )


def _regions_evaluate_signature():
    return (
        I1,
        I1,
        I1,
        I1,
        I1,
        I1,
        I1,
        I1,
        I1,
        I2,
        I,
        I,
        I,
        I,
        I1,
        I1,
        I1,
        I1,
        I,
        I,
        F,
        F,
        F,
        I,
        I,
        F,
        I,
        I2,
        F2,
        F2,
        F2,
        B2,
        I2,
        F2,
    )


def _regions_select_signature():
    return (
        I1,
        I1,
        I1,
        I1,
        I1,
        I1,
        I1,
        I1,
        I1,
        I2,
        I1,
        I,
        I,
        I,
        I1,
        I,
        F,
        F,
        F,
        I,
        I,
        F1,
        I1,
    )


def precompile_round(prepared):
    check_signal(prepared.strategy)
    fast_kernel.run.compile(_fast_run_signature())
    regions_kernel.evaluate.compile(_regions_evaluate_signature())
    regions_kernel.select.compile(_regions_select_signature())
