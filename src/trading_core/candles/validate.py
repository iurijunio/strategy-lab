import numpy as np

from trading_core.candles.errors import SourceCandleError
from trading_core.instruments.model import Instrument

FIELDS = ("symbol", "ts", "open", "high", "low", "close", "volume")
PRICES = ("open", "high", "low", "close")


def _examples(
    arrays: dict[str, np.ndarray], mask: np.ndarray, note: str | None
) -> list[str]:
    examples = []
    for index in np.flatnonzero(mask)[:5]:
        parts = [
            f"ts={str(arrays['ts'][index])}",
            f"symbol={arrays['symbol'][index]!r}",
            f"open={arrays['open'][index]}",
            f"high={arrays['high'][index]}",
            f"low={arrays['low'][index]}",
            f"close={arrays['close'][index]}",
            f"volume={arrays['volume'][index]}",
        ]
        if note is not None:
            parts.append(note)
        examples.append(" ".join(parts))
    return examples


def _raise(
    kind: str,
    arrays: dict[str, np.ndarray],
    mask: np.ndarray,
    note: str | None = None,
) -> None:
    raise SourceCandleError(kind, int(mask.sum()), _examples(arrays, mask, note))


def validate_rows(
    instrument: Instrument,
    arrays: dict[str, np.ndarray],
    nulls: dict[str, np.ndarray],
) -> None:
    length = len(arrays["ts"])
    for field in FIELDS:
        if nulls[field].any():
            _raise("null_field", arrays, nulls[field], f"field={field} is null")

    wrong_symbol = np.fromiter(
        (value != instrument.source_symbol for value in arrays["symbol"]),
        dtype=bool,
        count=length,
    )
    if wrong_symbol.any():
        _raise(
            "wrong_symbol",
            arrays,
            wrong_symbol,
            f"expected={instrument.source_symbol!r}",
        )

    if length > 1:
        repeated = np.zeros(length, dtype=bool)
        same = arrays["ts"][1:] == arrays["ts"][:-1]
        repeated[1:] |= same
        repeated[:-1] |= same
        if repeated.any():
            _raise("repeated_ts", arrays, repeated)

    minute = arrays["ts"].astype("datetime64[m]").astype("datetime64[us]")
    not_full_minute = arrays["ts"] != minute
    if not_full_minute.any():
        _raise("not_full_minute", arrays, not_full_minute)

    non_positive = np.zeros(length, dtype=bool)
    for name in PRICES:
        non_positive |= arrays[name] <= 0
    if non_positive.any():
        _raise("price_not_positive", arrays, non_positive)

    tick = instrument.tick_in_stored_units
    off_tick = np.zeros(length, dtype=bool)
    for name in PRICES:
        off_tick |= (arrays[name] % tick) != 0
    if off_tick.any():
        _raise("price_not_on_tick", arrays, off_tick, f"tick={tick}")

    high = arrays["high"]
    low = arrays["low"]
    open_ = arrays["open"]
    close = arrays["close"]
    bad_range = (
        (high < open_) | (high < close) | (high < low) | (low > open_) | (low > close)
    )
    if bad_range.any():
        _raise("inconsistent_high_low", arrays, bad_range)

    negative_volume = arrays["volume"] < 0
    if negative_volume.any():
        _raise("negative_volume", arrays, negative_volume)
