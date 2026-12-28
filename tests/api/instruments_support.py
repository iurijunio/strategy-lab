import json
from pathlib import Path

WRITE_HEADERS = {"X-Slab-Client": "1", "Content-Type": "application/json"}
SHEET = {
    "source_folder": "WDO_N",
    "source_symbol": "WDO$N",
    "price_scale": 1,
    "tick_size": 5,
    "point_value": 0.1,
    "currency": "BRL",
    "timezone": "America/Sao_Paulo",
    "clock_offset_minutes": 0,
    "brokerage": 0.5,
    "fees": 0.1,
    "slippage_ticks": 1,
    "holdout_months": 6,
    "timeframes": ["M1", "M5"],
    "trading_days": ["mon", "tue", "wed", "thu", "fri"],
    "first_entry_time": "09:00",
    "last_entry_time": "18:00",
    "forced_close_time": "18:00",
    "stop_points": {"default": {"from": 100, "to": 1400, "step": "25%"}},
}


def create_payload(name="wdo", sheet=None, ranges_from="win"):
    data = dict(SHEET if sheet is None else sheet)
    return {"instrument": name, "sheet": data, "ranges_from": ranges_from}


def post_instrument(client, name="wdo", sheet=None, ranges_from="win"):
    return client.post(
        "/api/v1/instruments",
        json=create_payload(name, sheet, ranges_from),
        headers=WRITE_HEADERS,
    )


def files_snapshot(root, *, ignore=(".device.lock", "import.lock")):
    result = {}
    for path in sorted(Path(root).rglob("*")):
        if path.is_file() and path.name not in ignore:
            result[path.relative_to(root).as_posix()] = path.read_bytes()
    return result


def win_ranges(root):
    data = json.loads(
        (
            Path(root) / "configs" / "defaults" / "strategies" / "channel_breakout.json"
        ).read_text(encoding="utf-8")
    )
    return data["instruments"]["win"]
