import hashlib

HEADERS = {"X-Slab-Client": "1"}
PLAN_PATH = "/api/v1/searches/plan"
CREATE_PATH = "/api/v1/searches"
SEARCH_PATHS = (PLAN_PATH, CREATE_PATH)
M5_ONLY = {"instruments/win": {"timeframes": ["M5"]}}
CHANGES = {
    "instruments/win": {"timeframes": ["M5"]},
    "search": {"directions": ["long", "both"]},
}
BODY_ERROR_CASES = [
    ({}, "strategy"),
    ({"strategy": "channel_breakout"}, "instrument"),
    ({"strategy": 1, "instrument": "win"}, "strategy"),
    ({"strategy": "channel_breakout", "instrument": ["win"]}, "instrument"),
    ({"strategy": "channel_breakout", "instrument": "win", "run": "true"}, "run"),
    ({"strategy": "channel_breakout", "instrument": "win", "run": 1}, "run"),
    ({"strategy": "channel_breakout", "instrument": "win", "changes": []}, "changes"),
    ({"strategy": "channel_breakout", "instrument": "win", "changes": None}, "changes"),
    ({"strategy": "channel_breakout", "instrument": "win", "extra": 1}, "extra"),
]
CONFIG_ERROR_CASES = [
    (
        {"instruments/win": {"slippage_ticks": 2}},
        "config_invalid_value",
        "slippage_ticks",
    ),
    ({"instruments/win": {"threads": 2}}, "config_unknown_field", "threads"),
    ({"search": {"bogus": 1}}, "config_unknown_field", "bogus"),
    ({"device": {"cores": 2}}, "config_invalid_value", "device"),
    ({"bogus": {"field": 1}}, "config_unknown_field", "bogus"),
    ({"search": []}, "usage_error", None),
    (
        {"search": {"time_step_minutes": "30"}},
        "config_invalid_value",
        "time_step_minutes",
    ),
    (
        {"search": {"time_step_minutes": True}},
        "config_invalid_value",
        "time_step_minutes",
    ),
    (
        {
            "instruments/win": {
                "stop_points": {"default": {"from": "100", "to": 200, "step": 100}}
            }
        },
        "config_invalid_value",
        "stop_points.default.from",
    ),
]


def snapshot(root):
    files = {}
    if not root.exists():
        return files
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_file():
            files[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
        elif path.is_dir():
            files[relative] = "dir"
    return files


def config_bytes(root):
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted((root / "configs").rglob("*"))
        if path.is_file() and path.name != ".device.lock"
    }


def post_plan(client, body, headers=None):
    return client.post(
        PLAN_PATH,
        json=body,
        headers=HEADERS if headers is None else headers,
    )


def post_search(client, body, headers=None):
    return client.post(
        CREATE_PATH,
        json=body,
        headers=HEADERS if headers is None else headers,
    )


def raw_post(client, path, raw, headers):
    return client.post(
        path,
        content=raw,
        headers={"Content-Type": "application/json", **headers},
    )
