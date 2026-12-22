from collections import namedtuple
from types import ModuleType

import numpy as np
import pytest
from numba import njit, objmode

from trading_core.contracts.errors import ContractError
from trading_core.contracts.params import ParamSpec
from trading_core.contracts.strategy import Strategy
from trading_core.engine.function_check import check_signal


def make_strategy(signal):
    param = ParamSpec(
        name="period",
        label="Periodo",
        kind="signal",
        type="int",
        min=1,
        max=100,
        default=1,
        step=1,
        step_mode="fixed",
    )
    return Strategy(
        name="container_signal",
        label="Sinal",
        params=(param,),
        warmup=lambda values: 1,
        signal=signal,
    )


def expect_refusal(signal, reason, name):
    with pytest.raises(ContractError) as exc:
        check_signal(make_strategy(signal))
    error = exc.value
    assert error.reason == reason
    assert error.field == "signal"
    assert name in str(error)
    return error


@njit(nogil=True, parallel=True)
def secret_parallel(open):
    return open > 0


@njit(nogil=True, fastmath={"nsz"})
def secret_fastmath(open):
    return open > 0


@njit(nogil=True)
def secret_objmode(open):
    with objmode():
        extra = len([1, 2, 3])
    return open > 0


@njit(nogil=True)
def good_helper(open):
    return open > 0


def closure_signal(box):
    @njit(nogil=True)
    def signal(open, high, low, close, volume, tick, point, period):
        return box[0](open), (open < low)

    return signal


tuple_parallel = (secret_parallel,)
tuple_fastmath = (secret_fastmath,)
nested_objmode = ((secret_objmode,),)
Pair = namedtuple("Pair", "first second")
named_parallel = Pair(secret_parallel, good_helper)
named_fastmath = Pair(secret_fastmath, good_helper)
valid_named = Pair(good_helper, good_helper)
list_parallel = [secret_parallel]
dict_fastmath = {"bad": secret_fastmath}
set_parallel = {secret_parallel}
frozen_fastmath = frozenset({secret_fastmath})
valid_tuple = (good_helper, good_helper)
valid_nested = ((good_helper,), valid_named)
numeric_tuple = (1, 2, 3)
big_data = np.arange(200_000, dtype=np.int64)


@njit(nogil=True)
def signal_global_parallel(open, high, low, close, volume, tick, point, period):
    return tuple_parallel[0](open), (open < low)


@njit(nogil=True)
def signal_global_fastmath(open, high, low, close, volume, tick, point, period):
    return tuple_fastmath[0](open), (open < low)


@njit(nogil=True)
def signal_nested_objmode(open, high, low, close, volume, tick, point, period):
    return nested_objmode[0][0](open), (open < low)


@njit(nogil=True)
def signal_named_parallel(open, high, low, close, volume, tick, point, period):
    return named_parallel.first(open), (open < low)


@njit(nogil=True)
def signal_named_fastmath(open, high, low, close, volume, tick, point, period):
    return named_fastmath.first(open), (open < low)


@njit(nogil=True)
def signal_list(open, high, low, close, volume, tick, point, period):
    return list_parallel[0](open), (open < low)


@njit(nogil=True)
def signal_dict(open, high, low, close, volume, tick, point, period):
    return dict_fastmath["bad"](open), (open < low)


@njit(nogil=True)
def signal_set(open, high, low, close, volume, tick, point, period):
    for helper in set_parallel:
        return helper(open), (open < low)
    return (open > high), (open < low)


@njit(nogil=True)
def signal_frozenset(open, high, low, close, volume, tick, point, period):
    for helper in frozen_fastmath:
        return helper(open), (open < low)
    return (open > high), (open < low)


@njit(nogil=True)
def signal_valid_tuple(open, high, low, close, volume, tick, point, period):
    return valid_tuple[0](open) & valid_tuple[1](open), (open < low)


@njit(nogil=True)
def signal_valid_nested(open, high, low, close, volume, tick, point, period):
    return valid_nested[0][0](open) & valid_nested[1].first(open), (open < low)


@njit(nogil=True)
def signal_numeric_tuple(open, high, low, close, volume, tick, point, period):
    return (open > numeric_tuple[period % 3]), (open < low)


@njit(nogil=True)
def signal_big_array(open, high, low, close, volume, tick, point, period):
    return (open > big_data[0]), (open < low)


@njit(nogil=True)
def default_argument_helper(open, guards=(secret_parallel,)):
    return guards[0](open)


@njit(nogil=True)
def signal_default_argument(open, high, low, close, volume, tick, point, period):
    return default_argument_helper(open), (open < low)


return_guards = (secret_parallel,)


@njit(nogil=True)
def pick_helper(open):
    return return_guards[0]


@njit(nogil=True)
def signal_returned_helper(open, high, low, close, volume, tick, point, period):
    return pick_helper(open)(open), (open < low)


helper_module = ModuleType("container_helper_module")
helper_module.run_secret = secret_parallel
module_box = (helper_module,)


@njit(nogil=True)
def signal_module_box(open, high, low, close, volume, tick, point, period):
    return module_box[0].run_secret(open), (open < low)


def make_lazy_module(helper):
    module = ModuleType("lazy_helper_module")

    def resolve(name):
        if name == "run_lazy":
            return helper
        raise AttributeError(name)

    module.__getattr__ = resolve
    return module


lazy_bad = make_lazy_module(secret_parallel)
lazy_good = make_lazy_module(good_helper)


@njit(nogil=True)
def signal_lazy_module(open, high, low, close, volume, tick, point, period):
    return lazy_bad.run_lazy(open), (open < low)


@njit(nogil=True)
def signal_valid_lazy_module(open, high, low, close, volume, tick, point, period):
    return lazy_good.run_lazy(open), (open < low)


self_ref = []
self_ref.append(self_ref)


@njit(nogil=True)
def signal_self_ref(open, high, low, close, volume, tick, point, period):
    if period < 0:
        return self_ref[0], (open < low)
    return (open > high), (open < low)


@pytest.mark.parametrize(
    "signal,reason,name",
    [
        (signal_global_parallel, "called_parallel", "secret_parallel"),
        (signal_global_fastmath, "called_fastmath", "secret_fastmath"),
        (signal_nested_objmode, "called_object_mode", "secret_objmode"),
        (signal_named_parallel, "called_parallel", "secret_parallel"),
        (signal_named_fastmath, "called_fastmath", "secret_fastmath"),
        (signal_list, "called_parallel", "secret_parallel"),
        (signal_dict, "called_fastmath", "secret_fastmath"),
        (signal_set, "called_parallel", "secret_parallel"),
        (signal_frozenset, "called_fastmath", "secret_fastmath"),
        (signal_default_argument, "called_parallel", "secret_parallel"),
        (signal_returned_helper, "called_parallel", "secret_parallel"),
        (signal_module_box, "called_parallel", "secret_parallel"),
        (signal_lazy_module, "called_parallel", "secret_parallel"),
    ],
)
def test_helper_hidden_in_container_refused(signal, reason, name):
    expect_refusal(signal, reason, name)


def test_helper_hidden_in_closure_tuple_refused():
    expect_refusal(
        closure_signal((secret_parallel,)), "called_parallel", "secret_parallel"
    )


def test_valid_tuples_accepted():
    check_signal(make_strategy(signal_valid_tuple))
    check_signal(make_strategy(signal_valid_nested))
    check_signal(make_strategy(signal_numeric_tuple))


def test_valid_lazy_module_accepted():
    check_signal(make_strategy(signal_valid_lazy_module))


def test_large_array_not_walked():
    check_signal(make_strategy(signal_big_array))


def test_self_referencing_container_terminates():
    with pytest.raises(ContractError) as exc:
        check_signal(make_strategy(signal_self_ref))
    assert exc.value.reason == "compile_failed"
