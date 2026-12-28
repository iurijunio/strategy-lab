import json
import shutil
from pathlib import Path

import pytest

from strategy_lab.config.paths import project_root
from trading_core.contracts.params import ParamSpec
from trading_core.contracts.strategy import Strategy


def write_json(path: Path, value) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def defaults_root(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    shutil.copytree(
        project_root() / "configs" / "defaults", root / "configs" / "defaults"
    )
    return root


def make_strategy(name: str, count: int, *, own_exit: bool = False) -> Strategy:
    params = tuple(
        ParamSpec(
            name=f"p{index}",
            label=f"Param {index}",
            kind="signal",
            type="int",
            min=0,
            max=None,
            default=1,
            step=1,
            step_mode="fixed",
        )
        for index in range(1, count + 1)
    )
    return Strategy(
        name=name,
        label=name,
        params=params,
        warmup=lambda values: 0,
        signal=lambda *args: None,
        own_exit=own_exit,
    )


def register_strategies(monkeypatch, *strategies) -> None:
    import strategy_lab.strategies as registry

    table = {strategy.name: strategy for strategy in strategies}

    def get(name: str) -> Strategy:
        if name in table:
            return table[name]
        raise registry.strategy_not_found(name)

    monkeypatch.setattr(registry, "get_strategy", get)
    monkeypatch.setattr(registry, "get_declaration", get)


def range_dict(from_, to, step, *, test_zero=None) -> dict:
    item = {"from": from_, "to": to, "step": step}
    if test_zero is not None:
        item["test_zero"] = test_zero
    return item


@pytest.fixture
def root_copied(tmp_path):
    return defaults_root(tmp_path)
