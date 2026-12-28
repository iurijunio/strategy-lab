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
- Order: candles, ranges in user strategy files, uploaded files, then the sheet last.
- Uploaded files under `source_folder` are removed, including empty year folders and the empty source folder. Hand-placed files never change.
- Uploaded files stay when another instrument sheet uses the same `source_folder`, ignoring case, or cannot be read.
- A strategy file that becomes empty after removing ranges is deleted. If you saved ranges of other instruments too, the file stays; `POST /config/reset` restores the factory values.
- The import day of the instrument in `data_path/import_days/` is removed too.
- `configs/defaults` and the source folder's hand-placed files are never changed.
- Repeating the request finishes a delete that stopped halfway.
- Attempts stay in the database.
- No stored candles for the instrument is fine.

## Uploaded candle files

Uploaded files live inside the instrument source folder as `year=<YYYY>/upload-<name>.parquet`.
The `upload-` prefix marks what the API created. Listing and deleting only see those files; files placed by hand are never listed, changed or deleted.
An uploaded file that spans years is split into one part per year.

### List uploaded files

`GET /api/v1/instruments/{instrument}/files` lists uploaded files for factory and user instruments. A damaged part fills `error` on its item and never breaks the list. Only Parquet metadata and the `ts` column are read.

```json
{
  "instrument": "wdo",
  "files": [{
    "file": "dados",
    "candles": 2,
    "first_candle": "2025-12-31T23:59:00",
    "last_candle": "2026-01-01T00:00:00",
    "size_bytes": 1234,
    "error": null
  }]
}
```

- `file` is the name without extension; `candles` and `size_bytes` are integers.
- `first_candle` and `last_candle` use the instrument clock, as `YYYY-MM-DDTHH:MM:SS`.
- `size_bytes` sums the stored parts of that name.
- `error` is `null` or the error code `source_invalid` when a part cannot be read. A damaged item has `null` candles and candle dates.
- An unknown instrument gives `404` `instrument_not_found`.
- The route never creates or changes files.

### Send a file

`POST /api/v1/instruments/{instrument}/files` sends one Parquet file as raw body bytes, with `X-Slab-Client: 1` and `Content-Type: application/vnd.apache.parquet`. `name` in the query names the file; repeated or missing `name` is `400` `usage_error`.

```json
{
  "instrument": "wdo",
  "file": "dados",
  "candles": 2,
  "first_candle": "2025-12-31T23:59:00",
  "last_candle": "2026-01-01T00:00:00",
  "size_bytes": 1234
}
```

- The answer is `201`. `size_bytes` is the sum of the stored parts.
- `name` uses lowercase letters, digits, underscore and hyphen, up to 64 characters. An optional `.parquet` ending is dropped.
- The body is streamed to a temporary folder under `data_path` with a limit of 512 MB; above it gives `413` `file_too_large`.
- An interrupted upload or any failure leaves nothing behind. A leftover from a killed process is removed at the next upload.
- The file is checked before entering with the source reader: columns, symbol, prices, order and repeated minutes. It cannot repeat minutes already in the instrument source folder, hand-placed files included. A refusal gives `422` `source_invalid` with a message and changes nothing.
- A name already sent to that instrument gives `409` `file_exists`.
- A `.novo` or `.velho` sibling source folder gives `409` `source_busy`. Links and junctions in the source path are refused with `422` `source_invalid`.
- Publishing uses `import.lock` and atomic moves; a failure halfway removes the parts already moved.
- An import running at that moment gives `409` `import_running`; send the file again after it ends.
- An instrument deleted during the upload gives `404` `instrument_not_found`; a sheet changed during it gives `409` `source_busy`. Nothing is stored.
- The route does not import candles.
- Factory instruments accept files too. An unknown instrument gives `404` `instrument_not_found`.

### Delete uploaded file

`DELETE /api/v1/instruments/{instrument}/files/{file}` needs `X-Slab-Client: 1`. It removes every part of that name, then empty year folders and the empty source folder.

```json
{"instrument": "wdo", "file": "dados", "deleted": true}
```

- Imported candles stay untouched.
- An unknown or malformed name gives `404` `file_not_found`. The `.parquet` ending is optional.
- Repeating after a partial delete works. Hand-placed files are never touched.
- An unknown instrument gives `404` `instrument_not_found`.
