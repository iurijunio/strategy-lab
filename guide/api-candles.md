# API candles

This page covers candle listing, import, verification, deletion and operations. All routes live under `/api/v1`. Values are JSON without rounding.

## List candles

`GET /api/v1/candles` lists every instrument with a sheet or stored rows, sorted by name. It reads only the catalog, never every candle file, and creates no file.

```json
{
  "instruments": [{
    "instrument": "win",
    "count": 796735,
    "first_candle": "2021-03-16T09:00:00",
    "last_candle": "2026-12-21T18:31:00",
    "holdout_months": 6,
    "cut": "2026-06-21T00:00:00",
    "error": null
  }]
}
```

- `instrument` is text; `count` is an integer.
- `first_candle`, `last_candle` and `cut` are local timestamps as `YYYY-MM-DDTHH:MM:SS`, or `null`.
- `holdout_months` is an integer, or `null` when the sheet is missing or broken.
- An instrument without stored candles has `count` 0 and null dates.
- `error` is `null` or the general error object (`code`, `message`, `hint`, plus optional fields). One bad instrument never breaks the list.

## Import and verify

`POST /api/v1/candles/{instrument}/import` imports candles. The body is optional: `{"all": true}` rereads every source year, and `{}` reads the recent window. Send `Content-Type: application/json` and `X-Slab-Client: 1`.

`POST /api/v1/candles/{instrument}/verify` checks every stored file. Send the same headers and body `{}`.

Both answer `202` at once with an operation:

```json
{"id": "op-3", "type": "import", "instrument": "win", "state": "running", "result": null, "error": null}
```

- `type` is `import` or `verify`.
- `state` is `running`, `done` or `failed`.
- `result` is `null` until `done`; `error` is `null` unless `failed`, then it uses the general error object.
- Import result: `added`, `corrected`, `months_written` (list of `YYYY-MM`), `total`, `first_candle`, `last_candle`.
- Verify result: `count`, `months`, `first_candle`, `last_candle`, `signature`.
- An unknown or invalid instrument gives `404` `instrument_not_found` at the request, before creating an operation.
- One operation at a time per instrument. A second request for the same instrument while one runs gives `409` `import_running` at the request.
- When the import lock is held by a CLI import, the operation starts and ends `failed` with `error.code` `import_running`.
- Every known failure ends `failed` with its stable code. An unexpected exception ends `failed` with `internal_error` and is logged.
- Closing the API waits for the running operation to finish. A killed process leaves only untracked temporary files, which the next import cleans.
- Restarting the API clears operations; the stored candles remain.

## Get operation

`GET /api/v1/operations/{operation_id}` returns the operation. Consult it every 1 second.

- Unknown or malformed ids give `404` `operation_not_found`.
- The last 50 finished operations are kept; running operations are never dropped.

## Delete candles

`DELETE /api/v1/candles/{instrument}` needs `X-Slab-Client: 1` and no body.

```json
{"instrument": "win", "deleted_candles": 796735, "deleted_months": 70}
```

- `deleted_candles` and `deleted_months` are integers.
- Nothing stored gives `404` `candles_not_found`, the same code as the CLI.
- Any search pinning these candles gives `409` `candles_in_use`.
- A running operation for the instrument gives `409` `import_running`.
- Links are never followed out of the data folder, and the source is never changed.

## Error statuses

| Status | Codes |
|---|---|
| `404` | `instrument_not_found`, `operation_not_found`, `candles_not_found`, `source_not_found` |
| `409` | `candles_in_use`, `import_running`, `source_busy`, `source_missing_candles`, `device_clock_behind` |
| `422` | `source_invalid` |
| `500` | `candles_corrupted`, `holdout_unavailable`, `internal_error` |

Codes inside an operation object keep the same meaning but the HTTP answer is `200` or `202`.
