import math

import numpy as np

from strategy_lab.errors import SlabError
from trading_core.engine.regions_inputs import market_from_rules

EXIT_REASONS = ("stop", "target", "signal", "close_time")
RELATIVE_TOLERANCE = 1e-9


def _price(value, scale):
    return float(int(value)) / scale


def _level(value, scale):
    if int(value) == 0:
        return None
    return _price(value, scale)


def trade_rows(trades, scale):
    entry_times = np.datetime_as_string(trades.entry_ts, unit="s")
    exit_times = np.datetime_as_string(trades.exit_ts, unit="s")
    rows = []
    for index in range(len(trades)):
        reason_index = int(trades.exit_reason[index])
        if reason_index < 0 or reason_index >= len(EXIT_REASONS):
            raise SlabError(
                "internal_error",
                "The line calculation returned an unknown exit reason.",
                "Report this problem with the command you ran.",
            )
        side = int(trades.side[index])
        rows.append(
            {
                "number": index + 1,
                "side": "long" if side == 1 else "short",
                "entry_time": str(entry_times[index]),
                "exit_time": str(exit_times[index]),
                "entry_price": _price(trades.entry_price[index], scale),
                "exit_price": _price(trades.exit_price[index], scale),
                "stop_price": _level(trades.stop_price[index], scale),
                "target_price": _level(trades.target_price[index], scale),
                "exit_reason": EXIT_REASONS[reason_index],
                "ambiguous": bool(trades.ambiguous[index]),
                "gross": float(trades.gross[index]),
                "costs": float(trades.costs[index]),
                "net": float(trades.net[index]),
                "mae": float(int(trades.mae[index])) / scale,
                "mfe": float(int(trades.mfe[index])) / scale,
            }
        )
    return rows


def _equity(rows):
    equity = []
    total = 0.0
    peak = 0.0
    max_drawdown = 0.0
    for row in rows:
        total += row["net"]
        if total > peak:
            peak = total
        drawdown = peak - total
        if drawdown > max_drawdown:
            max_drawdown = drawdown
        equity.append(
            {
                "time": row["exit_time"],
                "net_total": total,
                "drawdown": drawdown,
            }
        )
    return equity, total, max_drawdown


def stored_numbers(line):
    return {
        "trades": int(line["trades"]),
        "net": float(line["net"]),
        "drawdown": float(line["drawdown"]),
        "best_fr": float(line["best_fr"]),
    }


def same_numbers(stored, recomputed):
    if recomputed["trades"] != stored["trades"]:
        return False
    for name in ("net", "drawdown", "best_fr"):
        left = float(stored[name])
        right = float(recomputed[name])
        if not math.isfinite(left) or not math.isfinite(right):
            return False
        if not math.isclose(left, right, rel_tol=RELATIVE_TOLERANCE, abs_tol=0.0):
            return False
    return True


def trade_payload(trades, line, *, code_changed, sheet, rules):
    scale = float(sheet.price_scale)
    rows = trade_rows(trades, scale)
    equity, net, maximum = _equity(rows)
    market = market_from_rules(sheet, rules)
    drawdown = maximum if maximum != 0.0 else market.tick_money
    recomputed = {
        "trades": len(rows),
        "net": net,
        "drawdown": drawdown,
        "best_fr": net / drawdown,
    }
    stored = stored_numbers(line)
    check = {
        "result": "equal" if same_numbers(stored, recomputed) else "different",
        "code_changed": bool(code_changed),
        "stored": stored,
        "recomputed": recomputed,
    }
    return rows, equity, check
