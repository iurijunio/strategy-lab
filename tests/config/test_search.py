import json
from pathlib import Path

import pytest

from strategy_lab.config.load import load_config
from strategy_lab.config.paths import factory_path, project_root, user_path
from strategy_lab.config.store import reset_value, set_value
from strategy_lab.errors import SlabError

NAME = "search"
FACTORY_FILE = "configs/defaults/search.json"
USER_FILE = "configs/search.json"
FACTORY = {
    "directions": ["long", "short", "both"],
    "stop_types": ["points", "percent"],
    "stop_percent": {"from": 0.08, "to": 1.0, "step": "25%"},
    "target_types": ["stop_multiple"],
    "target_multiple": {"from": 0.5, "to": 6.0, "step": 0.5},
    "time_step_minutes": 30,
    "min_weekdays": 2,
    "max_tests_per_round": 100000,
    "max_tests_without_new": 50000,
    "batch_size": 216,
    "stop_bins": 3,
    "target_bins": 3,
    "parameter_bins": 2,
    "max_split_parameters": 3,
    "good_region_min_trades": 400,
    "good_region_min_fr": 2.0,
    "near_copy_max_steps": 2,
    "good_marker_min_members": 3,
    "seed_min_fr": 5.0,
    "family_min_equal_trades": 0.7,
}


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, str):
        path.write_text(value, encoding="utf-8")
    else:
        path.write_text(json.dumps(value), encoding="utf-8")


def make_root(tmp_path, factory=FACTORY, user=None) -> Path:
    root = tmp_path / "project"
    (root / "configs" / "defaults").mkdir(parents=True, exist_ok=True)
    if factory is not None:
        write_json(factory_path(root, NAME), factory)
    if user is not None:
        write_json(user_path(root, NAME), user)
    return root


def expect_error(func, *args, code, file, field):
    with pytest.raises(SlabError) as info:
        func(*args)
    error = info.value
    assert (error.code, error.file, error.field) == (code, file, field)
    assert error.message and error.hint
    return error


def test_real_factory_search_matches_spec(factory_root):
    loaded = load_config(factory_root, NAME)
    model = loaded.model
    for field in (
        "directions",
        "stop_types",
        "target_types",
        "time_step_minutes",
        "min_weekdays",
        "max_tests_per_round",
        "max_tests_without_new",
        "batch_size",
        "stop_bins",
        "target_bins",
        "parameter_bins",
        "max_split_parameters",
        "good_region_min_trades",
        "good_region_min_fr",
        "near_copy_max_steps",
        "good_marker_min_members",
        "seed_min_fr",
        "family_min_equal_trades",
    ):
        assert getattr(model, field) == FACTORY[field]
    assert model.family_min_equal_trades == 0.7
    assert (
        model.stop_percent.from_,
        model.stop_percent.to,
        model.stop_percent.step,
    ) == (0.08, 1.0, "25%")
    assert (
        model.target_multiple.from_,
        model.target_multiple.to,
        model.target_multiple.step,
    ) == (0.5, 6.0, 0.5)
    assert not hasattr(model.stop_percent, "test_zero")
    assert not hasattr(model.target_multiple, "test_zero")
    assert all(entry.origin == "factory" for entry in loaded.fields.values())


def test_user_override_and_missing_user(tmp_path):
    root = make_root(tmp_path, user={"batch_size": 64})
    loaded = load_config(root, NAME)
    assert loaded.model.batch_size == 64
    assert loaded.fields["batch_size"].origin == "user"
    assert loaded.model.seed_min_fr == 5.0
    assert loaded.fields["seed_min_fr"].origin == "factory"
    assert load_config(make_root(tmp_path / "empty"), NAME).model.batch_size == 216


def test_search_range_replaced_whole(tmp_path):
    replacement = {"from": 0.1, "to": 0.5, "step": "25%"}
    root = make_root(tmp_path, user={"stop_percent": replacement})
    loaded = load_config(root, NAME)
    assert (loaded.model.stop_percent.from_, loaded.model.stop_percent.to) == (0.1, 0.5)
    missing = {"from": 0.1, "to": 0.5}
    root = make_root(tmp_path / "missing", user={"stop_percent": missing})
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field="stop_percent.step",
    )


@pytest.mark.parametrize("field", ["stop_percent", "target_multiple"])
def test_test_zero_refused_in_search_ranges(tmp_path, field):
    replacement = {"from": 0.5, "to": 2, "step": 0.5, "test_zero": False}
    root = make_root(tmp_path, user={field: replacement})
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field=f"{field}.test_zero",
    )


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("stop_percent", {"from": 2.0, "to": 1.0, "step": "10%"}, "stop_percent.from"),
        ("stop_percent", {"from": 0.0, "to": 1.0, "step": 0.1}, "stop_percent.from"),
        ("stop_percent", {"from": 0.08, "to": 1.0, "step": 0}, "stop_percent.step"),
        ("stop_percent", {"from": 0.08, "to": 1.0, "step": -1}, "stop_percent.step"),
        ("stop_percent", {"from": 0.08, "to": 1.0, "step": "0%"}, "stop_percent.step"),
        ("stop_percent", {"from": 0.08, "to": 1.0, "step": "10"}, "stop_percent.step"),
        ("stop_percent", {"from": "0.08", "to": 1.0, "step": 0.1}, "stop_percent.from"),
        ("stop_percent", {"from": 0.08, "to": 1.0, "step": True}, "stop_percent.step"),
        (
            "target_multiple",
            {"from": 0, "to": 6, "step": "10%"},
            "target_multiple.from",
        ),
        (
            "target_multiple",
            {"from": 6, "to": 0.5, "step": 0.5},
            "target_multiple.from",
        ),
        (
            "target_multiple",
            {"from": 0.5, "to": 6, "step": "abc"},
            "target_multiple.step",
        ),
    ],
)
def test_bad_search_ranges_refused(tmp_path, field, value, expected):
    root = make_root(tmp_path, user={field: value})
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field=expected,
    )


@pytest.mark.parametrize(
    ("field", "values"),
    [
        ("directions", [[], ["sideways"], ["long", "long"], "long"]),
        ("stop_types", [[], ["trailing"], ["points", "points"], "points"]),
        (
            "target_types",
            [[], ["bogus"], ["stop_multiple", "stop_multiple"], "stop_multiple"],
        ),
    ],
)
def test_known_list_values_only(tmp_path, field, values):
    for index, value in enumerate(values):
        root = make_root(tmp_path / f"{field}{index}", user={field: value})
        expect_error(
            load_config,
            root,
            NAME,
            code="config_invalid_value",
            file=USER_FILE,
            field=field,
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("time_step_minutes", 0),
        ("time_step_minutes", -1),
        ("time_step_minutes", 1.5),
        ("time_step_minutes", True),
        ("time_step_minutes", "30"),
        ("min_weekdays", 0),
        ("min_weekdays", 8),
        ("min_weekdays", True),
        ("max_tests_per_round", 0),
        ("max_tests_per_round", -1),
        ("max_tests_without_new", -1),
        ("max_tests_without_new", True),
        ("batch_size", 0),
        ("batch_size", True),
        ("stop_bins", 0),
        ("target_bins", 0),
        ("parameter_bins", 0),
        ("max_split_parameters", -1),
        ("max_split_parameters", True),
        ("good_region_min_trades", 0),
        ("good_region_min_fr", 0),
        ("good_region_min_fr", -1),
        ("good_region_min_fr", "2"),
        ("good_region_min_fr", True),
        ("near_copy_max_steps", -1),
        ("near_copy_max_steps", True),
        ("good_marker_min_members", 0),
        ("good_marker_min_members", True),
        ("seed_min_fr", 0),
        ("seed_min_fr", -1),
        ("seed_min_fr", "5"),
        ("seed_min_fr", True),
        ("family_min_equal_trades", 0),
        ("family_min_equal_trades", -0.1),
        ("family_min_equal_trades", 1.1),
        ("family_min_equal_trades", "0.7"),
        ("family_min_equal_trades", True),
    ],
)
def test_search_scalar_limits_refused(tmp_path, field, value):
    root = make_root(tmp_path, user={field: value})
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field=field,
    )


@pytest.mark.parametrize(
    ("text", "field"),
    [
        ('{"seed_min_fr": 1e999}', "seed_min_fr"),
        ('{"good_region_min_fr": 1e999}', "good_region_min_fr"),
        ('{"batch_size": 9223372036854775808}', "batch_size"),
        ('{"max_tests_per_round": 9223372036854775808}', "max_tests_per_round"),
        (
            '{"target_multiple": {"from": 1, "to": 1e999, "step": 1}}',
            "target_multiple.to",
        ),
        (
            '{"target_multiple": {"from": 1e999, "to": 1e999, "step": 1}}',
            "target_multiple.from",
        ),
        (
            '{"target_multiple": {"from": 1, "to": 2, "step": 1e999}}',
            "target_multiple.step",
        ),
        (
            '{"stop_percent": {"from": 1, "to": 2, "step": "' + "9" * 400 + '%"}}',
            "stop_percent.step",
        ),
    ],
)
def test_numbers_beyond_engine_limit_refused(tmp_path, text, field):
    root = make_root(tmp_path, user=text)
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field=field,
    )


def test_largest_engine_number_accepted(tmp_path):
    root = make_root(tmp_path, user={"max_tests_per_round": 2**63 - 1})
    assert load_config(root, NAME).model.max_tests_per_round == 2**63 - 1


def test_search_valid_boundaries(tmp_path):
    user = {
        "max_tests_without_new": 0,
        "max_split_parameters": 0,
        "near_copy_max_steps": 0,
        "family_min_equal_trades": 1,
    }
    loaded = load_config(make_root(tmp_path, user=user), NAME)
    assert loaded.model.max_tests_without_new == 0
    assert loaded.model.max_split_parameters == 0
    assert loaded.model.near_copy_max_steps == 0
    assert loaded.model.family_min_equal_trades == 1
    loaded = load_config(
        make_root(tmp_path / "small", user={"family_min_equal_trades": 0.0001}), NAME
    )
    assert loaded.model.family_min_equal_trades == 0.0001


def test_pinned_search_without_family_limit_uses_factory(tmp_path):
    from strategy_lab.config.models import SearchConfig

    old = {
        key: value for key, value in FACTORY.items() if key != "family_min_equal_trades"
    }
    model = SearchConfig.model_validate(old)
    assert model.family_min_equal_trades == 0.7
    root = make_root(
        tmp_path,
        factory=old,
        user={},
    )
    loaded = load_config(root, NAME)
    assert loaded.model.family_min_equal_trades == 0.7
    assert loaded.fields["family_min_equal_trades"].origin == "factory"


def test_search_unknown_and_missing_fields(tmp_path):
    root = make_root(tmp_path, user={"bogus": 1})
    expect_error(
        load_config,
        root,
        NAME,
        code="config_unknown_field",
        file=USER_FILE,
        field="bogus",
    )
    factory = {key: value for key, value in FACTORY.items() if key != "batch_size"}
    root = make_root(tmp_path / "factory", factory=factory)
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=FACTORY_FILE,
        field="batch_size",
    )


def test_bad_factory_search_range_points_to_factory(tmp_path):
    factory = json.loads(json.dumps(FACTORY))
    factory["stop_percent"]["from"] = 5
    root = make_root(tmp_path, factory=factory)
    expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=FACTORY_FILE,
        field="stop_percent.from",
    )


def test_seed_min_fr_below_good_region_min_fr_is_refused(tmp_path):
    root = make_root(tmp_path, user={"seed_min_fr": 1.5})
    error = expect_error(
        load_config,
        root,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field="seed_min_fr",
    )
    assert "seed_min_fr" in error.message and "good_region_min_fr" in error.message
    assert "seed_min_fr" in error.hint and "good_region_min_fr" in error.hint
    raised_good = make_root(tmp_path / "raised good", user={"good_region_min_fr": 5.5})
    expect_error(
        load_config,
        raised_good,
        NAME,
        code="config_invalid_value",
        file=USER_FILE,
        field="seed_min_fr",
    )
    factory = json.loads(json.dumps(FACTORY))
    factory["seed_min_fr"] = 1.5
    expect_error(
        load_config,
        make_root(tmp_path / "bad factory", factory=factory),
        NAME,
        code="config_invalid_value",
        file=FACTORY_FILE,
        field="seed_min_fr",
    )


def test_equal_seed_and_good_region_min_fr_is_accepted(tmp_path):
    loaded = load_config(
        make_root(tmp_path, user={"seed_min_fr": 2.0}),
        NAME,
    )
    assert loaded.model.seed_min_fr == 2.0
    assert loaded.model.good_region_min_fr == 2.0


def test_config_set_and_reset_validate_seed_and_good_pair(tmp_path):
    root = make_root(tmp_path)
    expect_error(
        set_value,
        root,
        NAME,
        "good_region_min_fr",
        6.0,
        code="config_invalid_value",
        file=USER_FILE,
        field="seed_min_fr",
    )
    assert not user_path(root, NAME).exists()
    loaded = set_value(root, NAME, "seed_min_fr", 2.0)
    assert loaded.model.seed_min_fr == 2.0
    expect_error(
        set_value,
        root,
        NAME,
        "seed_min_fr",
        1.5,
        code="config_invalid_value",
        file=USER_FILE,
        field="seed_min_fr",
    )
    loaded = set_value(root, NAME, "seed_min_fr", 6.0)
    assert loaded.model.seed_min_fr == 6.0
    loaded = set_value(root, NAME, "good_region_min_fr", 5.5)
    assert loaded.model.good_region_min_fr == 5.5
    expect_error(
        reset_value,
        root,
        NAME,
        "seed_min_fr",
        code="config_invalid_value",
        file=USER_FILE,
        field="seed_min_fr",
    )
    loaded = reset_value(root, NAME, "good_region_min_fr")
    assert loaded.model.good_region_min_fr == 2.0
    loaded = reset_value(root, NAME, "seed_min_fr")
    assert loaded.model.seed_min_fr == 5.0
    other = make_root(
        tmp_path / "reset good", user={"seed_min_fr": 1.5, "good_region_min_fr": 1.0}
    )
    expect_error(
        reset_value,
        other,
        NAME,
        "good_region_min_fr",
        code="config_invalid_value",
        file=USER_FILE,
        field="seed_min_fr",
    )
