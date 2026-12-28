# API data

This page covers the instrument routes. All routes live under `/api/v1`. Values are JSON without rounding.

## List instruments

`GET /api/v1/instruments` lists factory and user instruments. A broken sheet or strategy file fills `error` on the item and never breaks the list.

```json
{
  "instruments": [{
    "instrument": "win",
    "origin": "factory",
    "searches": [1, 2],
    "error": null
  }]
}
```

- `instrument` is text; `origin` is `factory` or `user`.
- `searches` lists ids of tasks using the instrument, in any state.
- `error` is `null` or the error code from the instrument sheet or a strategy configuration.
- The route never creates or changes files.

## Create instrument

`POST /api/v1/instruments` needs `X-Slab-Client: 1` and `Content-Type: application/json`.

```json
{
  "instrument": "wdo",
  "sheet": {"source_folder": "WDO_N", "source_symbol": "WDO$N", "price_scale": 10, "tick_size": 0.5, "point_value": 10, "currency": "BRL", "timezone": "America/Sao_Paulo", "clock_offset_minutes": 0, "brokerage": 0.5, "fees": 0.5, "slippage_ticks": 1, "holdout_months": 6, "timeframes": ["M1", "M5"], "trading_days": ["mon", "tue", "wed", "thu", "fri"], "first_entry_time": "09:00", "last_entry_time": "18:00", "forced_close_time": "18:00", "stop_points": {"default": {"from": 4, "to": 50, "step": "25%"}}},
  "ranges_from": "win"
}
```

The answer is `201`:

```json
{
  "instrument": "wdo",
  "origin": "user",
  "strategies": ["strategies/channel_breakout"],
  "warnings": ["Ranges in points were copied from the origin instrument; review the values for the new instrument."]
}
```

- `sheet` uses every `InstrumentSheet` field. Every field enters or nothing is written.
- `configs/instruments/<name>.json` receives the sheet.
- Each strategy with ranges for `ranges_from` receives a copy for the new name in its user file.
- `strategies` lists changed strategy configuration names.
- `warnings` asks the user to review values in points.
- Names use lowercase letters, digits and underscore, up to 64 characters.
- Windows reserved names are refused: `con`, `prn`, `aux`, `nul`, `com1` to `com9` and `lpt1` to `lpt9`.
- A new sheet cannot share `source_folder` with another instrument, ignoring case.
- An existing instrument gives `409` `instrument_exists`.
- Leftover ranges for the name in a strategy give `400` `config_invalid_value` with `instruments.<name>`.
- A bad origin name gives `400` `config_invalid_value`; a missing origin gives `404` `instrument_not_found`.
- A failure halfway leaves nothing half created.

Change a created instrument with `PATCH /api/v1/config?name=instruments/<name>`.

## Delete instrument

`DELETE /api/v1/instruments/{name}` needs `X-Slab-Client: 1`.

```json
{
  "instrument": "wdo",
  "deleted_candles": 123,
  "deleted_months": 1,
  "strategies": ["strategies/channel_breakout"],
  "sheet_deleted": true
}
```

- `deleted_candles` and `deleted_months` are integers; `strategies` lists changed configuration names.
- `sheet_deleted` is `true` when the sheet was removed.
- A factory instrument gives `409` `instrument_is_factory`.
- Any existing search gives `409` `instrument_in_use`, with `searches` listing task ids.
- An unknown name gives `404` `instrument_not_found`.
- Order: candles, then ranges in user strategy files, then the sheet last.
- A strategy file that becomes empty after removing ranges is deleted.
- `configs/defaults` and the source folder are never changed.
- Repeating the request finishes a delete that stopped halfway.
- Attempts stay in the database.
- No stored candles for the instrument is fine.
