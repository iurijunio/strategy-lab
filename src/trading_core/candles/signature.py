import hashlib
import struct

import numpy as np

from trading_core.candles.model import Candles, FIELDS


def signature(candles: Candles) -> str:
    order = np.argsort(candles.ts, kind="stable")
    digest = hashlib.sha256()
    digest.update(struct.pack("<Q", len(candles)))
    for name in FIELDS:
        values = getattr(candles, name)[order]
        if name == "ts":
            values = values.astype("datetime64[us]")
        canonical = np.ascontiguousarray(values).astype("<i8")
        digest.update(canonical.tobytes(order="C"))
    return digest.hexdigest()
