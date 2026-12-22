from types import CodeType, ModuleType

from numba.core.ccallback import CFunc
from numba.core.dispatcher import Dispatcher

_CONTAINERS = (tuple, list, set, frozenset)


def reachable(root: Dispatcher) -> tuple[list[Dispatcher], list[CFunc]]:
    dispatchers: list[Dispatcher] = []
    callbacks: list[CFunc] = []
    seen_dispatchers: set[int] = set()
    seen_callbacks: set[int] = set()
    seen_containers: set[int] = set()
    modules: dict[int, tuple[ModuleType, set[str]]] = {}
    all_names: set[str] = set()
    pending_dispatchers = [root]
    pending_values: list[object] = []
    while True:
        while pending_dispatchers:
            current = pending_dispatchers.pop()
            if id(current) in seen_dispatchers:
                continue
            seen_dispatchers.add(id(current))
            dispatchers.append(current)
            func = current.py_func
            names = _code_names(func.__code__)
            all_names.update(names)
            namespace = func.__globals__
            pending_values.extend(
                namespace[name] for name in sorted(names) if name in namespace
            )
            for cell in func.__closure__ or ():
                try:
                    pending_values.append(cell.cell_contents)
                except ValueError:
                    continue
            pending_values.extend(func.__defaults__ or ())
            pending_values.extend((func.__kwdefaults__ or {}).values())
        while pending_values:
            value = pending_values.pop()
            if isinstance(value, Dispatcher):
                pending_dispatchers.append(value)
            elif isinstance(value, CFunc):
                _add_callback(value, callbacks, seen_callbacks)
            elif isinstance(value, ModuleType):
                if id(value) not in modules:
                    modules[id(value)] = (value, set())
            elif isinstance(value, _CONTAINERS):
                if id(value) in seen_containers:
                    continue
                seen_containers.add(id(value))
                pending_values.extend(value)
            elif isinstance(value, dict):
                if id(value) in seen_containers:
                    continue
                seen_containers.add(id(value))
                pending_values.extend(value.keys())
                pending_values.extend(value.values())
        progressed = False
        for module, tried in modules.values():
            for name in sorted(all_names - tried):
                tried.add(name)
                item = _module_value(module, name)
                if item is not None:
                    pending_values.append(item)
                    progressed = True
        if not pending_dispatchers and not pending_values and not progressed:
            return dispatchers, callbacks


def _module_value(module: ModuleType, name: str) -> object:
    try:
        return getattr(module, name, None)
    except Exception:
        return None


def _add_callback(callback: CFunc, callbacks: list[CFunc], seen: set[int]) -> None:
    if id(callback) not in seen:
        seen.add(id(callback))
        callbacks.append(callback)


def _code_names(code: CodeType) -> set[str]:
    names = set(code.co_names) | set(code.co_freevars)
    for const in code.co_consts:
        if isinstance(const, CodeType):
            names |= _code_names(const)
    return names
