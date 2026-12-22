COLUMNS = {
    "case_id",
    "entry_ts",
    "exit_ts",
    "side",
    "entry_price",
    "exit_price",
    "contracts",
    "exit_reason",
    "gross",
    "costs",
    "net",
    "group_id",
    "mae",
    "mfe",
    "stop_price",
    "target_price",
}
EXIT_REASONS = {"stop", "target", "signal", "close_time", "limit", "protection"}
TOLERANCE = 0.000001


def check_trades(index, trades):
    errors = []
    instrument = index.get("instrument", {})
    point_value = float(instrument.get("point_value", 0))
    price_scale = float(instrument.get("price_scale", 1))
    per_side = float(instrument.get("brokerage", 0)) + float(instrument.get("fees", 0))
    for row in trades:
        cid = row.get("case_id")
        if set(row) != COLUMNS:
            errors.append(f"invalid columns {cid}")
            continue
        if row["side"] not in (1, -1):
            errors.append(f"invalid side {cid}")
        if row["exit_reason"] not in EXIT_REASONS:
            errors.append(f"invalid exit_reason {cid}")
        if not isinstance(row["contracts"], int) or row["contracts"] < 1:
            errors.append(f"invalid contracts {cid}")
        for price in ("entry_price", "exit_price"):
            if not isinstance(row[price], int) or row[price] <= 0:
                errors.append(f"invalid {price} {cid}")
        for level in ("stop_price", "target_price"):
            if row[level] is not None and (
                not isinstance(row[level], int) or row[level] <= 0
            ):
                errors.append(f"invalid {level} {cid}")
        if row["mae"] > 0 or row["mfe"] < 0:
            errors.append(f"invalid mae or mfe {cid}")
        if not isinstance(row["group_id"], int) or row["group_id"] < 0:
            errors.append(f"invalid group_id {cid}")
        expected_gross = (
            row["side"]
            * (row["exit_price"] - row["entry_price"])
            * point_value
            / price_scale
            * row["contracts"]
        )
        expected_costs = per_side * row["contracts"] * 2
        if abs(row["gross"] - expected_gross) > TOLERANCE:
            errors.append(f"gross differs from prices {cid}")
        if abs(row["costs"] - expected_costs) > TOLERANCE:
            errors.append(f"costs differ from instrument {cid}")
        if abs(row["net"] - (row["gross"] - row["costs"])) > TOLERANCE:
            errors.append(f"net differs from gross minus costs {cid}")
    return errors
