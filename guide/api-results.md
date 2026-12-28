# API results

This page covers the result list, one opened line and the attempt count. All routes live under `/api/v1`. Values are JSON without rounding. Example numbers are illustrative.

The result list is not validated yet. Sweep, WFA and holdout are still pending. Show this warning on the screen.

## List lines

`GET /api/v1/searches/{task_id}/lines` returns the lines of a search in pages. Finished rounds appear while the search still runs.

All filters are optional and combine with AND:

| Filter | Example | Keeps |
|---|---|---|
| `round` | `10` | lines of that round. An unfinished round gives `409` `round_not_finished`. |
| `timeframe` | `M5,M15` | chosen timeframes. |
| `direction` | `long` | exactly `long`, `short` or `both`. `long` does not include `both`. |
| `weekdays` | `tue,wed` | weekday groups that contain every chosen day. |
| `start_from` | `10:00` | `window.start` at that time or later. |
| `end_until` | `17:00` | `window.end` at that time or earlier. The close time does not count. |
| `min_fr` | `5` | `best_fr` equal or greater. |
| `min_trades` | `400` | `trades` equal or greater. |
| `min_net` | `3000` | `net` equal or greater. |
| `sweep` | `true` | only lines marked for the sweep. |
| `sort` | `net` | sort column. Default `median_fr`. |
| `order` | `desc` | `asc` or `desc`. Default `desc`. |
| `page`, `page_size` | `1`, `50` | page from 1 and 1 to 200 items. Defaults `1` and `20`. |

Sort columns: `round`, `timeframe`, `direction`, `stop_type`, `exit_mode`, `stop`, `target`, `window.start`, `window.end`, `weekdays`, `trades`, `net`, `drawdown`, `best_fr`, `median_fr`, `members` and `parameters.<name>`.

- `timeframe` sorts by minutes, so `M5` comes before `M15`. `weekdays` compares Monday to Sunday.
- `stop` puts points before percent, then compares the value.
- Equal values tie by round number, then by the line index inside the round.
- `page_size` above 200, unknown or repeated parameters, and bad values give `400` `usage_error` with `field`.
- A page after the last one gives `200` with `lines: []`.
- A missing task gives `404` `task_not_found`.

Response:

```json
{
  "task_id": 1,
  "strategy": "channel_breakout",
  "instrument": "win",
  "rounds_finished": 14,
  "rounds_total": 14,
  "total_lines": 23802,
  "page": 1,
  "page_size": 50,
  "total_pages": 477,
  "lines": [{
    "id": "10-532",
    "family_id": null,
    "round": 10,
    "round_key": "M5:both:points:stop_multiple:no_signal_exit",
    "timeframe": "M5",
    "direction": "both",
    "stop_type": "points",
    "target_type": "stop_multiple",
    "exit_mode": "no_signal_exit",
    "parameters": {"channel_period": 338, "offset_ticks": 4, "min_width_points": 300},
    "stop": 305,
    "target": 1.5,
    "window": {"start": "14:00", "end": "18:00", "close": "18:00"},
    "weekdays": ["mon", "tue", "wed", "thu", "fri"],
    "trades": 418,
    "net": 4202.28,
    "drawdown": 449.56,
    "best_fr": 9.35,
    "median_fr": 9.35,
    "members": 1,
    "good_marker": false,
    "to_scan": true,
    "reason": null
  }]
}
```

- `id` is fixed. Treat it as text for `GET /lines/{line_id}`.
- `family_id` is `null` until the families block is ready.
- `stop` is in points or in % according to `stop_type`. `target` is a multiple of the stop.
- `window`: `start` and `end` are the first and last entry times. `close` is the forced close.
- `members`: near-identical copies grouped by the search. `median_fr` is their median FR.
- `good_marker`: many good copies around the line.
- `to_scan`: goes to the sweep. When `false`, `reason` explains why.
- `reason` is `null` or a reason code.

## Open one line

`GET /api/v1/searches/{task_id}/lines/{line_id}` recomputes one line in a child process from the task configuration and pinned candles, without the holdout.

```json
{
  "line": {"id": "10-532", "...": "same fields as the list item"},
  "check": {
    "result": "equal",
    "code_changed": false,
    "stored": {"trades": 418, "net": 4202.28, "drawdown": 449.56, "best_fr": 9.35},
    "recomputed": {"trades": 418, "net": 4202.28, "drawdown": 449.56, "best_fr": 9.35}
  },
  "trades": [{
    "number": 1,
    "side": "long",
    "entry_time": "2021-03-18T14:05:00",
    "exit_time": "2021-03-18T14:37:00",
    "entry_price": 114250.0,
    "exit_price": 114705.0,
    "stop_price": 113945.0,
    "target_price": 114705.0,
    "exit_reason": "target",
    "ambiguous": false,
    "gross": 91.0,
    "costs": 1.54,
    "net": 89.46,
    "mae": -100.0,
    "mfe": 455.0
  }],
  "equity": [{"time": "2021-03-18T14:37:00", "net_total": 89.46, "drawdown": 0.0}]
}
```

- `check.result`: `equal` or `different`. When `different`, show a warning with both numbers.
- `code_changed`: the program changed after the search. With `equal`, the numbers are still right.
- Trades are in exit order, one contract each. `exit_reason`: `stop`, `target`, `signal` or `close_time`.
- `stop_price` and `target_price` are the levels at exit, or `null` when absent.
- `mae` is zero or negative; `mfe` is zero or positive. `ambiguous`: stop and target both fitted in the minute.
- `equity` has one point per trade, in exit order. `drawdown` is the drop from the highest value, positive.
- A malformed or missing line id gives `404` `line_not_found`.
- A missing task gives `404` `task_not_found`.
- An unfinished round gives `409` `round_not_finished`.
- A stored round file missing or damaged gives `404` `round_file_not_found` or `500` `round_file_corrupted`.
- A query out of memory gives `500` `query_memory_limit`.
- A calculation over the timeout gives `500` `wait_timeout`.
- Opening a line takes a few seconds. Other routes, including `GET /health`, keep answering while it runs.
- Line openings run one at a time; a client that disconnects during one does not cancel it, which ends in about 4 s, is bounded by the 120 s timeout, and leaves no process.

## Families

`GET /api/v1/searches/{task_id}/families` lists families in pages, in the line list frame with `total_families` and `families`. Only timeframes whose join state is `ready` appear.

Filters follow the line list and a family appears when at least one of its lines passes all of them. `sweep` is accepted and changes nothing here. Family numbers, ranges and windows are always of the whole family. `sort` accepts `timeframe`, `lines`, `best_fr` and `median_fr`; default `median_fr`, `desc`. Ties keep formation order in both directions.

```json
{
  "id": "M5-7",
  "timeframe": "M5",
  "rounds": [8, 10],
  "directions": ["both"],
  "stop_types": ["points", "percent"],
  "target_types": ["stop_multiple"],
  "exit_modes": ["no_signal_exit", "opposite_signal"],
  "lines": 13,
  "best_fr": 9.35,
  "median_fr": 6.1,
  "ranges_to_test": {
    "parameters": {"channel_period": {"min": 279, "max": 400}},
    "stop": {"points": {"min": 245, "max": 380}},
    "target": {"min": 1.5, "max": 3.0}
  },
  "windows": [{"start": "14:00", "end": "18:00", "close": "18:00"}],
  "weekday_groups": [["mon", "tue", "wed", "thu", "fri"]],
  "cover_line": {"id": "10-532", "...": "full line item"}
}
```

- `cover_line` represents the family in the list; the other lines still count. `lines` is the number of lines. Equal `min` and `max` mean the value does not vary; `stop` lists only present stop types.
- Family ids can change after a redo; line ids never change.
- `family_id` on any line has a value only when its timeframe join is `ready` and the line goes to the sweep; otherwise it is `null`.

`GET /api/v1/searches/{task_id}/families/{family_id}/lines` returns one family's lines with the line list filters, sorting, pages and frame. A malformed or unknown id, or a timeframe whose join is not `ready`, gives `404` `family_not_found`.

`POST /api/v1/searches/{task_id}/families` redoes every finished timeframe. It answers `id`, `families` (as in `GET /api/v1/jobs/{task_id}`) and `worker` (as in `GET /api/v1/worker`). Old families disappear until the new join is ready. It refuses with `409` `task_state_invalid` while the task or one of its joins is `queued` or `running`, or when no timeframe has finished.

- Missing family file: `404` `family_file_not_found`. Damaged or unknown version: `500` `family_file_corrupted` or `500` `family_format_unsupported`.

## List attempts

`GET /api/v1/attempts` accepts optional `strategy`, `instrument`, `page` and `page_size`. Defaults are page `1` and size `20`. Maximum size is 200.

```json
{
  "attempts": [{
    "id": 1,
    "strategy": "channel_breakout",
    "instrument": "win",
    "attempt_date": "2026-12-24",
    "task_id": 1,
    "round_number": 1,
    "type": "search",
    "tests": 100000,
    "regions_evaluated": 28404670,
    "tests_without_acceptable_region": 43683,
    "sharpe_count": 56317,
    "sharpe_mean": 0.414381,
    "sharpe_variance": 0.171902,
    "sharpe_best": 1.64122
  }],
  "total": 14,
  "total_pages": 1,
  "page": 1,
  "page_size": 20,
  "strategy": null,
  "instrument": null,
  "totals": {
    "tests": 1400000,
    "regions_evaluated": 633797847,
    "tests_without_acceptable_region": 475890,
    "sharpe_count": 924110
  }
}
```

- `strategy` and `instrument` echo the filters or come `null`.
- `totals` sums every matching row, not only the current page.
- `sharpe_mean`, `sharpe_variance` and `sharpe_best` are `null` when no Sharpe was stored.
- Unknown or repeated parameters and bad pages give `400` `usage_error` with `field`.
- A page after the last one gives `200` with `attempts: []`.
- With no database yet, the answer is empty with totals zero and creates no file.

## Delete attempts

`POST /api/v1/attempts/delete` needs `X-Slab-Client: 1` and `Content-Type: application/json`. Send one selector: `id`, `strategy`, `instrument`, or both `strategy` and `instrument`. An empty selector or an empty filter value gives `400` `usage_error`. `id` combined with `strategy` or `instrument` deletes only rows matching all of them.

```json
{"strategy": "channel_breakout", "instrument": "win", "confirm": true}
```

- Without `confirm: true`, the answer is `409`:

```json
{
  "code": "confirmation_required",
  "message": "14 attempt rows would be deleted.",
  "hint": "Send the same request with confirm set to true.",
  "count": 14,
  "effect": "Later statistics will underestimate how many attempts were made."
}
```

- Show `count` and `effect` in the confirmation screen. Explain that deleting attempts weakens the luck correction.
- With `confirm: true`, the answer is:

```json
{"deleted": 14, "effect": "Later statistics will underestimate how many attempts were made."}
```

- Deleting with no matching rows answers `409` `confirmation_required` with `count: 0` without confirm, and `200` with `deleted: 0` with confirm.
- A missing or wrong `X-Slab-Client` header, a refused origin or a refused host gives `403` `origin_refused` and changes nothing.
- A wrong type, an unknown field, bad JSON or a huge `id` gives `400` `usage_error`.

## JavaScript example

```js
const base = "http://127.0.0.1:8765/api/v1";

async function slab(method, path, body) {
  const headers = method === "GET" ? {} : { "X-Slab-Client": "1" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(base + path, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const payload = await response.json();
  if (!response.ok) throw new Error(`${payload.code}: ${payload.message}`);
  return payload;
}

const page = await slab("GET", "/searches/1/lines?timeframe=M5&sort=net&page_size=50");
const opened = await slab("GET", `/searches/1/lines/${page.lines[0].id}`);
const attempts = await slab("GET", "/attempts?strategy=channel_breakout");

try {
  await slab("POST", "/attempts/delete", { strategy: "channel_breakout" });
} catch (error) {
  console.log(String(error.message));
}
const removed = await slab("POST", "/attempts/delete", {
  strategy: "channel_breakout",
  confirm: true,
});
console.log(opened.check.result, attempts.total, removed.deleted);
```
