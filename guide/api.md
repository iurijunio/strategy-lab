# API

The HTTP API is the only interface of the frontend. This page covers device, configuration, search plan, search creation, worker and queue routes. For result lines, one opened line, families and attempts, see [API results](api-results.md). For instruments and candle files, see [API data](api-data.md). For stored candles, import, verify and operations, see [API candles](api-candles.md).

## Open the API

```sh
uv run slab api
```

- The API reads `configs/api.json` when it opens: `host`, `port` and `allowed_origins`. A change applies only after the API is reopened. See [configuration](configuration.md) for the fields.
- Default address: `http://127.0.0.1:8765/api/v1`. The frontend keeps a list of devices, each with a name and an address.
- `slab api` runs in the foreground. Ctrl+C closes it cleanly. A busy port or a second API fails with `api_port_in_use` as JSON.
- Closing the API stops its queue watcher and never stops a running worker. A search keeps running and finishes after the API closes.
- The OpenAPI description stays at `GET /openapi.json`, outside `/api/v1`. The `/docs`, `/redoc` and `/docs/oauth2-redirect` pages are disabled and answer `404` with `route_not_found`.
- `host` must stay `127.0.0.1` on the PC. On the tablet, set it to `0.0.0.0` to answer the home network.
- Automatic start with Windows is set by `slab api startup on`, `off` and `status`; there is no HTTP route for it.

## Requests, origins and headers

- Everything is JSON and UTF-8. Field names and error codes are English; the frontend writes the text for the user.
- Changing methods are `POST`, `PATCH`, `PUT` and `DELETE`. Every changing request needs `X-Slab-Client: 1`.
- `POST` and `PATCH` need `Content-Type: application/json`. Without a body, send `{}`. Only the [candle file upload](api-data.md) takes raw Parquet instead.
- `DELETE` takes no body.
- Base URL: `http://127.0.0.1:8765/api/v1` by default. Use the port from `configs/api.json` if it differs.
- Pages must be opened from `http://localhost` or `http://127.0.0.1` on any port. A page from `file://` or from another origin is refused with `403` and `origin_refused`.
- To allow another page origin, add its exact origin to `allowed_origins` in `configs/api.json` and reopen the API. An origin is `http://` or `https://`, a host and an optional port, with no path and no wildcard. For example: `https://frontend.example` or `http://localhost:3000`.
- The API address must be `localhost` or an IP address (`127.0.0.1`, `[::1]`), with or without a port. A site or machine name in the `Host` header is refused with `403` and `origin_refused`.
- Preflight (`OPTIONS` with `Access-Control-Request-Method`) answers `200` with `Access-Control-Allow-Origin` equal to the request origin, `Access-Control-Allow-Methods: GET, POST, PATCH, DELETE` and `Access-Control-Allow-Headers: Content-Type, X-Slab-Client`. There is no wildcard and no credentials.
- An answer to a request with an accepted `Origin` carries `Access-Control-Allow-Origin` equal to that origin and `Vary: Origin`. A refused origin carries no CORS headers, so the browser rejects the page request.
- A present `Origin` header is accepted only if it is `http://localhost`, `http://127.0.0.1` or listed in `allowed_origins`. `null`, look-alike names and multiple `Origin` headers are refused.
- `POST /api/v1/searches` and `POST /api/v1/searches/plan` read the configuration under the configuration lock and wait up to 2 seconds before `device_config_busy`.

## Errors

Every error is JSON with `code`, `message` and `hint`:

```json
{"code": "task_not_found", "message": "Task 9 does not exist.", "hint": "List the jobs and use an existing task id."}
```

- Decide by `code`. `message` and `hint` are text and may change. No answer from the address means the device is offline.
- Extra fields appear when they help find the problem: `field`, `file`, `line` and others such as `task_id` or `state`.
- A page from an accepted origin can read the JSON body of error answers, including `403`, `404` and `409`.
- Main status codes:

| Status | Codes |
|---|---|
| `400` | `usage_error`, `config_unknown_field`, `config_invalid_value`, `config_invalid_json`, `config_duplicate_field`, `strategy_invalid` |
| `403` | `origin_refused` for a refused `Host` or `Origin`, or a changing request without `X-Slab-Client` |
| `404` | `route_not_found`, `task_not_found`, `config_not_found`, `instrument_not_found`, `strategy_not_found` |
| `405` | `method_not_allowed` |
| `409` | `task_state_invalid`, `code_changed`, `device_config_busy` |
| `500` | `internal_error`, `schema_invalid`, `schema_unsupported`, `wal_unavailable`, `sqlite_unsupported`, `data_path_unusable` |

Codes in [the error code table](commands.md#error-codes) that are not listed here belong to CLI commands, server startup or the routes of the other API pages. A missing `X-Slab-Client` on a changing request is `403` with `origin_refused`. A missing or wrong `Content-Type` on `POST` or `PATCH` is `400` with `usage_error`.

## Device and worker

| Route | Answer |
|---|---|
| `GET /api/v1/health` | `status` (`"ok"`), `version` (text), `platform` (`"windows"` or `"linux"`), `restart_required` (boolean) |
| `GET /api/v1/device` | `data_path` (text), `available_cores` (integer), `total_memory_mb` (integer), `device` (mapping of field name to `{value, origin}`) |
| `GET /api/v1/usage` | `project` (`memory_mb`, `cpu_percent`) and `device` (`memory_mb`, `total_memory_mb`, `cpu_percent`) |
| `GET /api/v1/worker` | worker state |
| `POST /api/v1/worker` | worker state; marks every queued task to run and checks the queue |

- `GET /api/v1/health`, `GET /api/v1/device`, `GET /api/v1/configs`, `GET /api/v1/config`, `GET /api/v1/config/schema`, `GET /api/v1/strategies`, `GET /api/v1/usage`, `GET /api/v1/worker` and `GET /openapi.json` never create or change files.
- `GET /api/v1/jobs` and `GET /api/v1/jobs/{task_id}` first recover a task left `running` without a live worker: it becomes `failed` with `failure_code: "worker_crashed"`, or `cancelled` when a cancel was pending. That recovery changes the database.
- In `usage`, `project` adds up the processes of this project's Python: API, worker, panel and `slab` commands. Both `cpu_percent` values use the whole device as 100%. They cover the time since the previous reading, so the first one is `null`, as is a value the system does not give. Readings less than 1 second apart repeat the last answer.
- `device` values come from `configs/device.json` and `configs/defaults/device.json`; `origin` is `user` or `factory`.
- `restart_required` is `true` when source files on disk changed after the API opened. Show a warning.

Worker state has three fields. `state` is `stopped`, `starting` or `running`:

```json
{"state": "running", "started_at": "2026-12-26T14:00:00+00:00", "last_error": null}
```

- `started_at`: UTC time of the worker opened by this API, with `+00:00`; `null` in `stopped` and `starting`, and for a worker opened by another process.
- `last_error`: `null` or `{"code": "...", "message": "..."}` from the last failed opening. A worker already running is not an error. It returns to `null` when a worker opens. A worker lock that cannot be read appears as `stopped` with `last_error` `internal_error`.
- `POST /api/v1/worker` marks all `queued` tasks with `run_requested: true` and opens the worker if it is closed. With nothing queued it returns the current state and opens nothing.
- The API also opens the worker by itself for a queued task with `run_requested: true`: right after a run request and every 3 seconds while it is open. It retries three openings in a row without a queued task leaving the queue, then stops and keeps the reason in `last_error`. A new run request or `POST /api/v1/worker` restarts the count.
- If the worker cannot open, the search stays queued and the response still is `200`; the reason appears in `worker.last_error` from `POST /searches`, `POST /worker`, resume or `GET /worker`. With `stopped`, `last_error` filled and queued tasks, show "Tentar de novo" (`POST /api/v1/worker`).

## Configuration

| Route | Answer |
|---|---|
| `GET /api/v1/configs` | `{"configs": [{"name", "factory_file", "user_file", "user_file_exists"}]}` |
| `GET /api/v1/config?name=<name>` | configuration values and field metadata |
| `GET /api/v1/config/schema?name=<name>` | JSON Schema object for the form |
| `PATCH /api/v1/config?name=<name>` | same as `GET /config`; changes one or more fields |
| `POST /api/v1/config/reset?name=<name>` | same as `GET /config`; resets one or more fields or the whole file |

- Configuration names: `device`, `import`, `search`, `api`, `instruments/<asset>` and `strategies/<strategy>`.
- `GET /api/v1/configs`: `factory_file` is text or `null`; `user_file` is text; `user_file_exists` is boolean.
- `GET /api/v1/config`, `PATCH` and reset answer:

```json
{"name": "instruments/win", "fields": {"timeframes": {"value": ["M5"], "origin": "user", "description": "...", "example": ["M1", "M5"]}}}
```

- Every field has `value`, `origin` (`user` or `factory`), `description` (text) and `example` (any JSON value, or `null`).
- `GET /api/v1/config/schema` returns a JSON Schema object with `title`, `type`, `properties`, `required`, `additionalProperties` and nested `$defs` when needed.
- `name` must appear once. A missing or repeated `name` is `400` with `usage_error` and `field: "name"`. An unknown configuration is `404`.
- `PATCH` body:

```json
{"changes": {"timeframes": ["M5", "M15"], "slippage_ticks": 2}}
```

- Keys of `changes` are top-level field names; each value replaces that whole field. A range has `from`, `to` and `step` (a number or a percentage text such as `"25%"`); parameter ranges also have `test_zero`. All fields enter together or none enter.
- `{"changes": {}}` changes nothing. An unknown field is `400` with `config_unknown_field`; an invalid value is `400` with `config_invalid_value` and `field`. Extra body keys are `400` with `usage_error`.
- On `strategies/<strategy>`, all assets live in `instruments`; send the whole `instruments` field to change one asset.
- `POST /api/v1/config/reset` with `{}` resets the whole file and deletes the user file when it exists. A configuration without a factory file is deleted this way; its fields come back empty and later reads answer `404`.
- With `{"fields": ["timeframes"]}` it resets only those fields. An empty or `null` `fields`, wrong types and extra keys are `400` with `usage_error`.
- A change in `api` applies only after the API is reopened.

## Strategies, plan and searches

| Route | Answer |
|---|---|
| `GET /api/v1/strategies` | `{"strategies": [{"name", "label", "instruments", "parameters", "parameter_labels"}]}` |
| `POST /api/v1/searches/plan` | search plan; writes nothing |
| `POST /api/v1/searches` | creates a queued task |

- `GET /api/v1/strategies`: `instruments` is the sorted list of assets with ready ranges; `parameters` is the list of parameter names in declared order. `label` is the strategy name to show on a screen, and `parameter_labels` maps each parameter name to its label; labels are in Portuguese. A strategy with broken configuration stays in the list with `instruments: []` and an `error` code; `error` is absent on healthy strategies. Other strategies stay listed.
- `POST /api/v1/searches/plan` and `POST /api/v1/searches` take:

```json
{
  "strategy": "channel_breakout",
  "instrument": "win",
  "changes": {"instruments/win": {"timeframes": ["M5"]}, "search": {"directions": ["long", "both"]}},
  "run": true
}
```

- `strategy` and `instrument` are required. `changes` is optional and defaults to `{}`. `run` is optional and defaults to `true`.
- `run` means "Iniciar busca": the task is stored and the worker opens if needed. `run: false` is "só colocar na fila": the task is stored and stays `queued` with `run_requested: false`. `POST /api/v1/searches/plan` ignores `run`.
- Changes in the request apply only to this plan or search; they never change saved configuration files. The screen opens with `GET /config` for `instruments/<asset>`, `strategies/<strategy>` and `search`, and sends only what the user changed.
- Accepted keys in `changes`: `instruments/<asset>` accepts `timeframes`, `trading_days`, `first_entry_time`, `last_entry_time`, `forced_close_time`, `stop_points`; `strategies/<strategy>` accepts all fields; `search` accepts all fields except `family_min_equal_trades`.
- A field that exists but is not accepted here is `400` with `config_invalid_value` and `field`. An unknown field name is `400` with `config_unknown_field`. A malformed body, wrong type, missing `strategy` or `instrument`, non-object `changes` or unknown body key is `400` with `usage_error`. An unknown strategy or instrument is `404` with `strategy_not_found` or `instrument_not_found`; a malformed name is `404` with `config_not_found`. A refused request creates no task.

Plan answer:

```json
{
  "strategy": "channel_breakout",
  "instrument": "win",
  "total_rounds": 10,
  "total_combinations": 106142400,
  "rounds": [{
    "key": "M5:long:points:stop_multiple:opposite_signal",
    "timeframe": "M5",
    "direction": "long",
    "stop_type": "points",
    "target_type": "stop_multiple",
    "exit_mode": "opposite_signal",
    "options": {"channel_period": [5, 6, 7], "stop": [100, 125], "target": [0.5, 1.0], "window_start": ["09:00", "09:30"]},
    "combinations": 10614240
  }],
  "removed": [{"combination": {"direction": "long", "exit_mode": "reverse"}, "reason": "Exit mode 'reverse' requires direction 'both'.", "rounds_removed": 2}],
  "warnings": [{"code": "window_time_adjusted", "message": "..."}]
}
```

- `rounds` items also have `timeframe`, `direction`, `stop_type`, `target_type`, `exit_mode`, `options` (each gene to its full ordered value list) and `combinations` (integer).
- `removed` items have `combination` (object), `reason` (text) and `rounds_removed` (integer). `warnings` items have `code` and `message` (text). Both lists are empty when there is nothing to show.

Search creation answer:

```json
{"id": 2, "state": "queued", "total_rounds": 10, "warnings": [], "worker": {"state": "starting", "started_at": null, "last_error": null}}
```

- `worker` has the same fields as `GET /api/v1/worker`; `state` can be `starting`, `running` or `stopped`. With `run: false` it shows the current state without opening anything.
- If the worker cannot open, the task stays queued and `worker.last_error` carries the reason; sometimes it appears a few seconds later in `GET /api/v1/worker`.

## Queue

| Route | Answer |
|---|---|
| `GET /api/v1/jobs` | `{"tasks": [...]}` in id order |
| `GET /api/v1/jobs/{task_id}` | one task plus `request`, `rounds` and `families` |
| `POST /api/v1/jobs/{task_id}/pause` | asks the task to pause |
| `POST /api/v1/jobs/{task_id}/resume` | queues a paused or failed task and opens the worker |
| `POST /api/v1/jobs/{task_id}/cancel` | cancels the task |
| `DELETE /api/v1/jobs/{task_id}` | deletes the task, its pins and result folder |

A task item in `GET /api/v1/jobs`:

```json
{
  "id": 1,
  "type": "search",
  "strategy": "channel_breakout",
  "instrument": "win",
  "timeframes": ["M5"],
  "state": "running",
  "pending_request": null,
  "run_requested": true,
  "created_at": "2026-12-24T16:43:06.609698+00:00",
  "started_at": "2026-12-24T16:43:47.965759+00:00",
  "finished_at": null,
  "failure_code": null,
  "failure_message": null,
  "total_rounds": 14,
  "rounds_done": 3,
  "current_round": 4,
  "current_tests": 41200,
  "max_tests_per_round": 100000,
  "find_count": 512,
  "elapsed_seconds": 260.4
}
```

- `type` is always `search` in this version. `state`: `queued`, `running`, `paused`, `done`, `failed` or `cancelled`.
- `pending_request` is `pause` or `cancel` while a request on a running task has not taken effect, otherwise `null`.
- `run_requested` matters in `queued`: `true` starts automatically; `false` is only stored and can be started with `POST /api/v1/worker`. A worker that is already running picks both. A request made by the CLI has `false`.
- `timeframes` is the list from the click-time configuration or the prepared copy; `max_tests_per_round` is an integer from the same place; each is `null` when unavailable.
- `created_at`, `started_at`, `finished_at` are UTC with `+00:00` or `null`. `failure_code` and `failure_message` are `null` or text from the error that stopped the task.
- `current_round`, `current_tests` and `find_count` belong to the current round and are `null` when the task is not `running`. At the start of a task `current_round` can be `null` for a few seconds; at the start of a round `current_tests` and `find_count` are `0`.
- `elapsed_seconds` sums finished rounds and the current round, starts at `0` and may include stopped time for an interrupted round.
- Poll `GET /api/v1/jobs` every 3 seconds for lists. Poll `GET /api/v1/jobs/{task_id}` every 1 second while the task is `queued` or `running`.

`GET /api/v1/jobs/{task_id}` adds:

- `request`: original request with `strategy`, `instrument` and `changes`, without `run`; `null` for searches from before this feature. Use it to prefill "Pedir de novo" or "Mudar".
- `rounds`: list of finished or current rounds. Each item has `round_number`, `round_key`, `state` (`running`, `done` or `interrupted`), `started_at`, `finished_at`, `tests`, `find_count`, `end_reason`, `elapsed_seconds` and `summary` (object or `null`). A stored `running` round of a task that is not `running` is shown as `interrupted`. `summary` is `null` until the round finishes.
- `families`: one item per timeframe of the search. `state` is `waiting`, `queued`, `running`, `ready`, `failed` or `missing`. `count` and `min_equal_trades` have a value only in `ready`; `failure_code` and `failure_message` only in `failed`.

Pause, resume and cancel answer:

```json
{"id": 1, "state": "running", "pending": true, "pending_request": "pause"}
```

- `state` is the state after the call; `pending` is boolean; `pending_request` is `pause`, `cancel` or `null`.
- `POST /api/v1/jobs/{task_id}/pause` pauses a `queued` task at once; on a `running` task it records a pause request and waits for the current round to finish. A running task with a cancel pending refuses pause with `409` `task_state_invalid`.
- `POST /api/v1/jobs/{task_id}/resume` answers the same fields plus `worker`. It queues a `paused` or `failed` task, keeps finished rounds and marks it to run. A task whose code changed since its first start is refused with `409` `code_changed`.
- `POST /api/v1/jobs/{task_id}/cancel` cancels a `queued` or `paused` task at once and records a cancel request on a `running` task.
- Other states refuse these actions with `409` `task_state_invalid`. A missing task is `404` `task_not_found`.

`DELETE /api/v1/jobs/{task_id}` answers:

```json
{"id": 1, "deleted": true, "folder_removed": true, "attempts_kept": true}
```

- All four values are `deleted`, `folder_removed` and `attempts_kept` booleans with `id` integer.
- It refuses a running task, or one with a family join running, with `409` `task_state_invalid`. It removes the recorded result folder, then its empty parent folders up to `data/searches`, without following links; non-empty folders stay. Attempt rows stay in the database. A task with damaged JSON can still be deleted.

## Follow a search

1. Send `POST /api/v1/searches` with `run: true`. The answer has `id`, `state: "queued"` and `worker.state` `starting`, `running` or `stopped`.
2. Poll `GET /api/v1/jobs/{task_id}` every second. `state` changes from `queued` to `running`, then `current_round`, `current_tests` and `find_count` change as the worker works. Finished rounds appear in `rounds` as they complete, while the search is still running.
3. To pause, send `POST /api/v1/jobs/{task_id}/pause` with `{}`. The answer has `pending: true` and `pending_request: "pause"`; the task becomes `paused` after the current round, with `current_round`, `current_tests` and `find_count` back to `null`. If the pause was requested during the last round, the search ends `done`, not `paused`. Send `POST /api/v1/jobs/{task_id}/resume` to continue from the next round; the worker opens again if it had closed.
4. To cancel, send `POST /api/v1/jobs/{task_id}/cancel` with `{}`. A running task answers `pending: true` and `pending_request: "cancel"` and becomes `cancelled`; its partial round is shown as `interrupted`.
5. `run: false` stores the task as `queued` with `run_requested: false` and does not open the worker. `POST /api/v1/worker` marks it to run and opens the worker.
6. If the API closes, the worker keeps running while it has work. Open the API again and poll `GET /api/v1/jobs/{task_id}`: the task is there with its final state and rounds. Deleting the task removes its result folder; attempt rows stay.

## JavaScript example

This example ran in Chrome from a localhost page, in a module script or async function. Change the port if `configs/api.json` uses another one.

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

const configs = await slab("GET", "/configs");
const plan = await slab("POST", "/searches/plan", {
  strategy: "channel_breakout",
  instrument: "win",
});
console.log(configs.configs.map((item) => item.name), plan.total_rounds);
```

A page opened from `localhost` or an allowed origin can also read the JSON body of a failed call:

```js
try {
  await slab("POST", "/searches", { strategy: "channel_breakout", instrument: "missing" });
} catch (error) {
  console.log(String(error.message));
}
```
