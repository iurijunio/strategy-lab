# Commands

Run every command from the project folder with `uv run`, for example `uv run slab doctor`.

## Answers

- Success: one JSON object on stdout, exit code 0.
- Failure: one JSON object on stderr. Exit code 2 for `usage_error`, 1 for the others.
- `--help` is the only plain text output.

A failure always has `code`, `message` and `hint`. It also has `file`, `field` and `line` when they apply:

```json
{"code": "config_unknown_field", "message": "Unknown field 'threads' in 'configs/device.json'.", "hint": "Allowed fields: max_parallel_jobs, max_memory_mb, data_path, cores, signal_cache_mb.", "file": "configs/device.json", "field": "threads"}
```

Decide by `code`, which is stable. The text of `message` and `hint` may change.

## List

| Command | Does |
|---|---|
| `slab config list` | lists the configuration files |
| `slab config show <name>` | shows each value, its origin (`user` or `factory`), description and example |
| `slab config set <name> <field> <value>` | saves one value in the user file |
| `slab config reset <name> <field>` | returns one value to factory |
| `slab config reset <name>` | deletes the user file, so everything returns to factory |
| `slab config schema <name>` | shows the JSON Schema of the file |
| `slab config create strategies/<strategy> --instrument <asset> --from <asset>` | copies the origin ranges into the user file for a new asset and warns that values in points need review |
| `slab doctor` | creates `configs/device.json` when missing, checks SQLite, the data folder and safe concurrent writing, and shows the device hardware and values in use |
| `slab candles import <instrument>` | imports the missing source candles and reports how many were added or corrected |
| `slab candles list` | shows, per instrument, candle count, first and last candle, holdout months, cut date and any error |
| `slab candles verify <instrument>` | rereads every stored file under the import lock and checks count and signature |
| `slab candles delete <instrument>` | deletes the stored candles of one instrument from the project; the source never changes |
| `slab search plan <strategy> <instrument>` | shows search rounds, their options and combination counts without running |
| `slab search start <strategy> <instrument>` | checks strategy, instrument, configuration and plan, then queues a search task |
| `slab search results <task>` | shows the final list in pages; `--text` prints a table |
| `slab search export <task> <file>` | writes the final list as CSV, one round or all |
| `slab search line <task> <line id>` | recomputes one line in another process and shows its trades and equity |
| `slab jobs list` | lists tasks in queue order with rounds and progress; `--text` prints a table |
| `slab jobs show <task>` | shows one task, its rounds and progress; `--text` prints a table |
| `slab jobs pause <task>` | pauses a queued task or asks a running task to pause |
| `slab jobs resume <task>` | resumes a paused or failed task from its last finished round |
| `slab jobs cancel <task>` | cancels a queued or paused task or asks a running task to cancel |
| `slab jobs wait <task>` | waits until the task is done, failed, cancelled or paused |
| `slab jobs delete <task>` | deletes a task, its pins and its result folder; attempts stay |
| `slab attempts list` | lists attempt rows in pages with filters and totals |
| `slab attempts delete` | deletes attempt rows by id or filter after `--yes` confirmation |
| `slab worker` | runs queued tasks on this device, one worker per device, until the queue is empty |
| `slab api` | starts the HTTP API in the foreground and answers on `/api/v1` |
| `slab api startup on` | turns on starting the API when the user logs on to Windows |
| `slab api startup off` | turns off starting the API when the user logs on to Windows |
| `slab api startup status` | shows whether the API starts with Windows and the stored command |

## Config

Configuration names include `device`, `import`, `search`, `instruments/<name>` and `strategies/<name>`. `set` and `reset` accept a dotted path for nested values; lists and ranges are written as JSON. A range is replaced whole, other keys merge, and resetting a key returns it to factory.

- `slab config set strategies/channel_breakout instruments.win.channel_period.M1 '{"from":5,"to":2000,"step":"10%","test_zero":false}'`
- `slab config reset strategies/channel_breakout instruments.win.channel_period.M1`
- `slab config set instruments/win timeframes '["M1","M5"]'` (bash, zsh or PowerShell 7)
- `slab config set instruments/win timeframes '[\"M1\",\"M5\"]'` (Windows PowerShell 5.1; the inner quotes must be escaped)

`slab config create strategies/<strategy> --instrument <asset> --from <origin>` refuses an asset without a sheet (`instrument_not_found`), an origin without ranges (`config_invalid_value`) and a destination that already has ranges (`config_invalid_value`). Success adds a `warning` field to the answer:

```json
{"name": "strategies/channel_breakout", "fields": {"instruments": {"value": {"alpha": {"size": {"default": {"from": 5, "to": 400, "step": "10%", "test_zero": false}}}}}}, "warning": "Ranges in points come from the origin instrument and need review for the new instrument."}
```

## Doctor

`slab doctor` creates `configs/device.json` when it is missing and checks SQLite, the data folder and safe concurrent writing. The answer shows:

- `available_cores`: cores available to the process.
- `total_memory_mb`: total RAM in megabytes, where 1 MB means `1024 * 1024` bytes.
- `device_created`: `true` only when this run created `configs/device.json`.
- `device`: every field of `device` in use, with `value` and `origin` (`user` or `factory`).

```json
{"status": "ok", "python": "3.13.18", "sqlite": "3.55.0", "data_path": "C:/project/data", "wal": "ok", "available_cores": 8, "total_memory_mb": 16384, "device_created": true, "device": {"max_parallel_jobs": {"value": 1, "origin": "factory"}, "max_memory_mb": {"value": 4096, "origin": "user"}, "data_path": {"value": "data", "origin": "factory"}, "cores": {"value": 5, "origin": "user"}, "signal_cache_mb": {"value": 128, "origin": "factory"}}}
```

An existing `configs/device.json` is never changed by `slab doctor`, byte for byte, even when it is broken, empty or partial. A broken file still fails with its configuration error.

## Candles

`slab candles import <instrument>` reads the instrument sheet, `import` and `device` configurations. A relative `source_path` starts at the project root. `--all` reads every source year again instead of only recent months. Source candles that vanished from months older than the reread window are noticed only with `--all`. When a task pins an old candle version, the import keeps that file and still writes a new version for the month. The import is refused with `device_clock_behind` when the device clock is behind the stored candles: when the last stored day is today or later. Timestamps are in the stored clock, as `YYYY-MM-DDTHH:MM:SS`.

```json
{"instrument": "alpha", "added": 3, "corrected": 0, "months_written": ["2024-01", "2024-02"], "total": 3, "first_candle": "2024-01-10T09:00:00", "last_candle": "2024-02-15T10:10:00"}
```

`slab candles list` reads only the catalog, never the candle files. It lists every instrument with a sheet or stored rows, sorted by name, and does not create the data folder or database. No stored candles means count `0`, null candle dates, null cut and no error. Short history gives null cut and error `holdout_unavailable`. A missing or broken sheet stays in its own item as an error code and does not hide the other instruments.

```json
{"instruments": [{"instrument": "alpha", "count": 3, "first_candle": "2024-01-10T09:00:00", "last_candle": "2024-02-15T10:10:00", "holdout_months": 6, "cut": null, "error": "holdout_unavailable"}]}
```

`slab candles verify <instrument>` holds the import lock, rereads every stored file through the checked reader and answers with the count, number of month files, period and signature of all candles together. Damage gives `candles_corrupted`; nothing stored gives `candles_not_found`.

```json
{"status": "ok", "instrument": "alpha", "count": 3, "months": 2, "first_candle": "2024-01-10T09:00:00", "last_candle": "2024-02-15T10:10:00", "signature": "1562579948e9e04f62314536d683a3875042794aceb09e0fa6538841c3ceb711"}
```

`slab candles delete <instrument>` holds the import lock, removes the catalog rows in one transaction, then removes `data_path/candles/<instrument>`. It works with damaged or missing files and with a broken or missing sheet. Nothing stored gives `candles_not_found`. When any task pins a candle file of the instrument, in any task state, the command changes nothing and fails with `candles_in_use`, listing the task ids; delete those tasks first. A file that cannot be removed gives `internal_error` naming the folder, and running delete again finishes the job. Links are never followed out of the data folder, and source files are never touched.

```json
{"instrument": "alpha", "deleted_candles": 3, "deleted_months": 2}
```

## Search

`slab search plan <strategy> <instrument>` checks the strategy, search and instrument configurations, builds every round and counts its combinations. It needs no stored candles and only informs: the combination count never blocks a search.

`slab search plan` and `slab search start` read the configuration under the configuration lock. They wait up to 2 seconds before `device_config_busy`. The `configs/instruments` folder must be writable; they may create its `.device.lock` file but write no configuration file.

A round fixes timeframe, direction, stop type, target type and exit mode. `removed` lists combinations blocked by option locks, each with its reason and how many rounds it removed. Every round shows the allowed values of each gene in order: strategy parameters, `stop`, `target` and `window_start`.

```json
{"strategy": "channel_breakout", "instrument": "win", "total_rounds": 182, "total_combinations": 1961511552, "rounds": [{"key": "M1:long:points:stop_multiple:opposite_signal", "timeframe": "M1", "direction": "long", "stop_type": "points", "target_type": "stop_multiple", "exit_mode": "opposite_signal", "options": {"channel_period": [5, 6], "offset_ticks": [0, 1], "min_width_points": [0, 150], "stop": [100, 125], "target": [0.5, 1.0], "window_start": ["09:00", "09:30"]}, "combinations": 18802368}], "removed": [{"combination": {"direction": "long", "exit_mode": "reverse"}, "reason": "Exit mode 'reverse' requires direction 'both'.", "rounds_removed": 26}], "warnings": []}
```

A configuration problem returns `config_invalid_value` with the `file`, `field` and a hint. A missing instrument sheet returns `instrument_not_found`; a missing strategy returns `strategy_not_found`. The plan also refuses `last_entry_time` less than one step after `first_entry_time`, `forced_close_time` earlier than `last_entry_time`, and `min_weekdays` above the instrument `trading_days` count. When `last_entry_time` or `forced_close_time` is off the `time_step_minutes` grid from `first_entry_time`, the plan rounds it down and returns `warnings` naming the field, the configured time, the effective time and the step; `slab search start` returns the same `warnings`.

## Search tasks

`slab search start <strategy> <instrument>` checks the configurations and plan before storing anything. It writes the queued task with its request and the configuration of the moment of the queue. Code signature, pinned candles and the prepared configuration copy come from the first worker start, which uses the stored click configuration. A second request for the same pair is a new task id, starting from zero. The answer has the task id and says `slab worker` runs it.

On first start a task records `result_folder` as `searches/<instrument>/<strategy>/<id 4 digits>_<YYYY-MM-DD>`, using the start day in the instrument timezone. Ids above 9999 simply use more digits. Resume keeps the recorded folder even on a later day. Each round writes two files under `<result_folder>/<timeframe>/`: `<direction>-<stop type>-<exit mode>.regions.parquet` and `.lines.parquet`, named `both-percent-reverse` for example. The target type is omitted only for `stop_multiple`; any other target type appears between the stop type and exit mode.

```json
{"status": "ok", "id": 1, "strategy": "channel_breakout", "instrument": "win", "state": "queued", "total_rounds": 182, "warnings": [], "run": "slab worker", "message": "Task queued; run 'slab worker' to execute it."}
```

`slab search results <task>` reads the rounded final lists from finished round files. It works as soon as one round is finished and says how many rounds are finished out of the total. The list is ordered by median FR descending, then round number, then line order inside the round, so pages never repeat or skip a line. Options: `--round <n>` filters one finished round, `--sweep` keeps only lines marked for the sweep, `--page <n>` (default 1), `--page-size <n>` (default 20). The default answer is JSON; `--text` prints a table sized to the terminal, with narrow terminals using key/value rows. Errors stay JSON on stderr with `--text`.

Each line has a fixed `id` written as `<round>-<line_index>`, `family_id` (`null` until families are ready), plus `round`, `round_key`, `timeframe`, `direction`, `stop_type`, `target_type`, `exit_mode`, `parameters`, `stop`, `target`, `window` (`start`, `end`, `close` as `HH:MM`), `weekdays`, `trades`, `net` (net profit), `drawdown`, `best_fr`, `median_fr`, `members`, `good_marker`, `to_scan` and `reason`. A line index starts at zero.

```json
{"status": "ok", "task_id": 1, "strategy": "channel_breakout", "instrument": "win", "rounds_finished": 2, "rounds_total": 2, "round": null, "sweep_only": false, "total_lines": 1, "page": 1, "page_size": 20, "total_pages": 1, "lines": [{"id": "1-0", "family_id": null, "round": 1, "round_key": "M1:long:points:stop_multiple:no_signal_exit", "timeframe": "M1", "direction": "long", "stop_type": "points", "target_type": "stop_multiple", "exit_mode": "no_signal_exit", "parameters": {"channel_period": 5}, "stop": 100, "target": 2.0, "window": {"start": "09:00", "end": "10:30", "close": "10:30"}, "weekdays": ["mon", "tue", "wed", "thu", "fri"], "trades": 520, "net": 45.0, "drawdown": 10.0, "best_fr": 4.5, "median_fr": 4.5, "members": 1, "good_marker": false, "to_scan": false, "reason": "best_fr_below_seed_min"}]}
```

A missing, damaged or unsupported round file fails with `round_file_not_found`, `round_file_corrupted` or `round_format_unsupported`; the message and fields name the round number and key (`round` and `round_key` in the error JSON). A query or export that runs out of memory fails with `query_memory_limit`, naming the round when known. An unfinished `--round` fails with `round_not_finished`.

`slab search export <task> <file>` writes the same lines, order and filters as `results` with `--round` and `--sweep`. It checks the task and the round selection before the destination, and checks the destination before reading any round file or writing anything. It streams to a temporary file in the destination folder, syncs and replaces the destination. An existing file is refused with `export_file_exists`; `--replace` overwrites it. Write failures give `export_failed`. A destination inside `data_path` (also by `..`, a link or a junction, with any letter case) is refused with `export_failed`, with or without `--replace`. A directory destination and a missing parent folder are also refused with `export_failed`; the parent folder is never created. UTF-8, `\n` line endings, `.` decimal separator, full precision numbers. CSV columns: `round, round_key, median_fr, best_fr, parameters, stop, target, window_start, window_end, window_close, weekdays, trades, net, drawdown, members, good_marker, to_scan, reason`. `parameters` is compact JSON; `weekdays` uses `;`; booleans are `true`/`false`; a missing reason is empty. An export interrupted by a killed process may leave a hidden `.tmp` file in the destination folder; it is not cleaned automatically.

```json
{"status": "ok", "task_id": 1, "strategy": "channel_breakout", "instrument": "win", "file": "list.csv", "lines": 1, "round": null, "sweep_only": false, "replaced": false, "rounds_finished": 2, "rounds_total": 2}
```

`slab search line <task> <line id>` recomputes one line in another process with the task's pinned configuration and candles before the holdout cut. Parameters, stop, target, window and weekdays come from the line. It answers with `line`, `check`, `trades` and `equity`. `check` compares the stored and recomputed trades, net, drawdown and best FR with a relative tolerance of 1e-9. It also reports `code_changed` when the code differs from the task's signature. A malformed or unknown id fails with `line_not_found`; an unfinished round fails with `round_not_finished`. A calculation that runs too long fails with `wait_timeout`, and a child failure fails with `internal_error`.

## Jobs

`slab jobs list` answers every task in id order with its rounds and progress; `slab jobs show <task>` adds the round rows. Both accept `--text` for a terminal table; errors stay JSON. A fresh project with no task answers an empty list without creating the database. `slab jobs list`, `show`, `pause`, `cancel`, `resume`, `wait` and `delete` first recover a task left `running` without a live worker: it is marked `failed` (`worker_crashed`, or `cancelled` when a cancel was pending); a live worker is not disturbed. `list` and `show` test `worker.lock` only when some task is `running`, with one attempt and no wait; other commands retry briefly. Other commands do not recover tasks, except `slab worker`, which recovers when it opens. A running round reports its stored progress (`current_round`, `current_tests`, `find_count`); a finished round is listed under `rounds`. A stored round in state `running` is shown as `running` only while the task itself is `running`; for a cancelled, failed, paused, done or queued task it is shown as `interrupted`, with its partial tests and finds kept in the round entry. For a task that is not `running`, `current_round`, `current_tests` and `find_count` are `null` (shown as `-` in `--text`).

The round entry and summary give `end_reason`: `limit`, `no_new_find`, `every_combination_tested` or `only_repeats`.

```json
{"tasks": [{"id": 1, "type": "search", "strategy": "channel_breakout", "instrument": "win", "state": "queued", "pending_request": null, "created_at": "2026-12-23T10:00:00+00:00", "started_at": null, "finished_at": null, "failure_code": null, "failure_message": null, "total_rounds": 182, "result_folder": null, "rounds_done": 0, "current_round": null, "current_tests": null, "find_count": null}]}
```

```json
{"status": "ok", "id": 1, "type": "search", "strategy": "channel_breakout", "instrument": "win", "state": "done", "pending_request": null, "created_at": "2026-12-23T10:00:00+00:00", "started_at": "2026-12-23T10:00:01+00:00", "finished_at": "2026-12-23T10:05:00+00:00", "failure_code": null, "failure_message": null, "total_rounds": 1, "result_folder": "searches/win/channel_breakout/0001_2026-12-23", "rounds_done": 1, "current_round": null, "current_tests": null, "find_count": null, "rounds": [{"round_number": 1, "round_key": "M1:long:points:stop_multiple:no_signal_exit", "state": "done", "started_at": "2026-12-23T10:00:01+00:00", "finished_at": "2026-12-23T10:05:00+00:00", "tests": 6, "find_count": 0, "end_reason": "limit", "elapsed_seconds": 2.5, "summary": {"round_key": "M1:long:points:stop_multiple:no_signal_exit", "end_reason": "limit", "tests": 6, "discarded_tests": 0, "tests_with_good_region": 0, "good_region_count": 0, "stored_region_count": 0, "lines": 0, "lines_to_scan": 0, "elapsed_seconds": 2.5, "last_find_test": null, "find_count": 0, "regions_evaluated": 30, "tests_without_acceptable_region": 6, "sharpe_count": 0, "sharpe_mean": null, "sharpe_variance": null, "sharpe_best": null}}]}
```

`slab jobs pause <task>` pauses a `queued` task at once and records a pause request on a `running` task (`pending: true`). A `running` task that already has a cancel pending fails with `task_state_invalid` saying a cancel is pending; the cancel stays. `slab jobs cancel <task>` cancels `queued` and `paused` tasks at once and records a cancel request on a `running` task. If the state changes between read and write, the command retries on the new state. Other states fail with `task_state_invalid` and the current state in the message and `state` field. The answer is:

```json
{"status": "ok", "id": 1, "state": "running", "pending": true, "pending_request": "cancel"}
```

`slab jobs resume <task>` queues a paused or failed task, keeping finished rounds; it fails with `code_changed` when the code differs from the task's first start and with `task_state_invalid` otherwise. `slab jobs wait <task>` returns with the state `done`, `failed`, `cancelled` or `paused` and exit code 0. `--timeout` is a non-negative number of seconds; timeout and negative time fail with `wait_timeout` and `usage_error`. A queued task keeps waiting; after 5 continuous seconds with no live worker, it writes one notice on stderr (`Task N is queued and no worker has taken the queue yet. Run 'slab worker' if you have not started it.`). A live worker or the task leaving `queued` restarts that count, and the notice is printed at most once. A `--timeout` shorter than 5 seconds fails with `wait_timeout` and says that no worker has taken the queue yet when that is the case. A worker crash ends the wait as `failed`.

```json
{"status": "ok", "id": 1, "state": "done", "pending_request": null, "failure_code": null, "failure_message": null}
```

`slab jobs delete <task>` deletes the task row, its candle pins and its result folder and returns:

```json
{"status": "ok", "id": 1, "deleted": true, "folder_removed": true, "attempts_kept": true}
```

The refusal for a `running` task is part of the same SQL statement that deletes, so a worker starting the task cannot leave missing results; it fails with `task_state_invalid` and `state: "running"`. Delete works when a task has damaged JSON in the database: it reads only the task id, state and recorded folder. Only the folder recorded in `result_folder` is removed. It must be inside `data_path` with the exact shape `searches/<instrument>/<strategy>/<id 4 digits>_<YYYY-MM-DD>`, with the task's id; `..`, absolute paths, backslashes, other shapes, another task id and links at any parent level are refused, and a link at the task folder is unlinked without following it. An old `tasks/<id>` path is refused and answers `folder_removed: false`. The task id and folder path are recorded in the same transaction that deletes the row, in `pending_task_folders`, only when the task has `result_folder` set; a task that never started never records a folder to remove, so losing the database and deleting a new task 1 keeps an existing old `data/tasks/1`. The row is deleted before the folder; worker start and later deletes only try recorded paths and clear the record once the folder is gone or was absent. A record with a null path or a path the shape check refuses removes nothing and stays in the table. A crash or locked file leaves the folder and its record for a later sweep. Folders never recorded, plain files, and folders seen with a missing, empty, recreated or corrupt database are never removed. Attempt rows stay after task deletion. A damaged task makes `slab jobs list` and `show` fail with `schema_invalid`, with `task_id` in the error.

## Attempts

`slab attempts list` pages attempt rows in id order with filters `--strategy`, `--instrument`, `--page` (default 1) and `--page-size` (default 20), plus matching `totals` across all pages (`tests`, `regions_evaluated`, `tests_without_acceptable_region`, `sharpe_count`). A fresh project answers an empty list without creating the database.

```json
{"attempts": [{"id": 1, "strategy": "channel_breakout", "instrument": "win", "attempt_date": "2026-12-23", "task_id": 1, "round_number": 1, "type": "search", "tests": 6, "regions_evaluated": 30, "tests_without_acceptable_region": 6, "sharpe_count": 0, "sharpe_mean": null, "sharpe_variance": null, "sharpe_best": null}], "total": 1, "total_pages": 1, "page": 1, "page_size": 20, "strategy": null, "instrument": null, "totals": {"tests": 6, "regions_evaluated": 30, "tests_without_acceptable_region": 6, "sharpe_count": 0}}
```

`slab attempts delete` needs `--id` or a filter (`--strategy`, `--instrument`); without any selection it fails with `usage_error`. Without `--yes` it deletes nothing and fails with `confirmation_required`, `count` and `effect` (later statistics underestimate how many attempts were made). With `--yes` it deletes the matching rows and answers:

```json
{"status": "ok", "deleted": 1, "effect": "Later statistics will underestimate how many attempts were made."}
```

A deleted attempt row never returns, including after resuming the task: finished rounds are not run again and the attempt is written only when a round finishes.

## Worker

`slab worker` runs queued tasks in arrival order until the queue is empty and nothing is running. New tasks queued while it runs are taken too. It holds `worker.lock` inside `data_path`; on opening it tries the lock for up to 1 second, and a second worker on the same data folder ends with `worker_running`. After it releases the lock, it looks at the queue again: a queued task makes it take the lock and continue, and a lock held by another process ends it with success. When it opens, it moves tasks left `running` by a dead worker to `failed` (`worker_crashed`), or to `cancelled` when a cancel was pending, removes recorded pending task folders and round temporary files, and removes `slab-duckdb-*` folders directly inside the system temp folder whose last change is over 7 days old (links are never followed and failures are ignored). Those recovered tasks are listed in the answer under `recovered`, each with `id`, `state` (`failed` or `cancelled`) and `failure_code`; `recovered` is empty when there were none.

- Only when stderr is a terminal, it draws one block updated in place: task, strategy, instrument, state, result folder and size, memory used against `max_memory_mb`, current and total rounds, elapsed time and estimate, tests against the ceiling, new finds with the minimum FR, last rounds and warnings. Elapsed and estimate sum finished round times, so a pause does not count; without a finished round the estimate says `not available yet`.
- The answer on stdout is JSON. Warnings from failed imports and from rounded `last_entry_time` or `forced_close_time` appear there and on the screen, also when a task is resumed. Without stored candles, the failed import fails the task.
- The first start of a task imports candles if not yet imported on the instrument's local day, checks the strategy, pins candles and cut, then saves the configuration copy, code signature, total rounds and result folder. It uses the click-time configuration stored with the task; tasks from older versions read the saved files. A warning from a failed import goes on and the search uses stored candles. The import day is recorded in `data_path/import_days/<instrument>.txt`.
- While the import lock is held, the daily import and the pin wait up to 5 minutes and then the task fails with `import_running`. Pause, cancel and Ctrl+C are answered during the wait, and other running tasks keep running. Tasks waiting for their preparation turn are blocked while one preparation runs; pause, cancel and Ctrl+C are answered during that wait too.
- After pinning, a task fails with `source_invalid` when its pinned candles have a different `price_scale`, `timezone` or `clock_offset_minutes` from the task's instrument configuration, naming the fields and both values. A changed `tick_size` is allowed. The failed task keeps its pins, so delete the task, delete the stored candles and import again.
- A round is recorded only after its two files and the SQLite record. Resuming a paused or failed task keeps finished rounds and redoes only the interrupted one; there is no new import or configuration.
- A task above `max_memory_mb` makes the task started last fail with `memory_limit` and release its memory. If the process is still above with nothing running, the worker stops with `memory_limit` and leaves queued tasks queued.
- Ctrl+C stops coordinators at the next batch, fails running tasks with `worker_interrupted` and unmarks queued tasks (`run_requested` becomes false) so the API does not reopen what was closed. A crash or kill does not unmark queued tasks.

```json
{"status": "ok", "tasks": [{"id": 1, "state": "done", "failure_code": null, "failure_message": null}], "warnings": [{"task_id": 1, "code": "source_not_found", "message": "Source folder was not found."}], "recovered": []}
```

## API

`slab api` starts the HTTP API in the foreground, using the `api` configuration: `host`, `port` and `allowed_origins`. A configuration change applies only after the API is reopened. Ctrl+C closes it cleanly. A busy port or a second API fails with `api_port_in_use` as JSON. Closing the API stops the queue watcher and never stops the worker it opened.

- Base path: `/api/v1`. The OpenAPI description stays at `/openapi.json`, outside the base path. The `/docs`, `/redoc` and `/docs/oauth2-redirect` pages are disabled and answer `404` with `route_not_found`.
- `GET /api/v1/health` returns `status`, `version`, `platform` and `restart_required`. `restart_required` is `true` when source code on disk differs from the code when the API opened.
- `GET /api/v1/device` returns `data_path`, `available_cores`, `total_memory_mb` and `device` values with `value` and `origin`. It never creates or changes files.
- `GET /api/v1/configs` lists configuration files with `name`, `factory_file`, `user_file` and `user_file_exists`. It never creates or changes files.
- `GET /api/v1/config?name=<name>` returns `name` and `fields`, each field with `value`, `origin` (`user` or `factory`), `description` and `example`. `GET /api/v1/config/schema?name=<name>` returns the JSON Schema of that configuration.
- `PATCH /api/v1/config?name=<name>` takes `{"changes": {...}}`, replaces each top-level field whole, and saves every field or none. `{"changes": {}}` changes nothing.
- `POST /api/v1/config/reset?name=<name>` with `{}` returns the whole file to factory values. When the configuration has no factory file, it deletes the user file. With `{"fields": [...]}` it returns only those fields. An empty or null `fields` is refused with `usage_error`. A repeated key in the body or a repeated `name` in the query is refused with `usage_error`.
- `GET /api/v1/strategies` lists declared strategies with `name`, `instruments` (assets with ready ranges in that strategy, sorted) and `parameters` in declared order. A strategy with a broken configuration stays in the list with empty `instruments` and an `error` code; the other strategies stay listed.
- `POST /api/v1/searches/plan` returns the same plan as `slab search plan` for body `{"strategy", "instrument", "changes", "run"}`. `changes` is optional and holds configuration sections in the same shape as `PATCH /config`; the plan ignores `run`, writes no task and takes the configuration lock.
- `POST /api/v1/searches` creates a queued task. `run` defaults to `true` and is stored as `run_requested`; `false` only queues it. The answer has `id`, `state`, `total_rounds`, `warnings` and `worker` with `state`, `started_at` and `last_error`.
- `GET /api/v1/worker` and `POST /api/v1/worker` answer the worker state: `state` is `stopped`, `starting` or `running`; `started_at` is filled only when this API opened the worker and a task queued at the opening reached `running`, `done` or `failed`; `last_error` is `null` or `{code, message}` from the last failed opening. `POST /worker` marks every queued task to run and checks the queue; `started_at` is `null` in `stopped`, `starting` and for a worker opened by another process. `last_error` returns to `null` when a worker opens. A missing task leaves it queued and answers `200` with `worker.last_error`.
- The API queue watcher runs inside the API process. It checks right after `POST /searches` with `run: true`, resume and `POST /worker`, and every 3 seconds with no frontend open. It opens one worker when a queued task has `run_requested`, `worker.lock` is free and the worker this API opened has ended. A held lock never proves the worker started; while no task that was queued at the opening reaches `running`, `done` or `failed`, the state stays `starting` with `started_at` null. `paused` and `cancelled` from `queued` come from the user and do not confirm the worker. A lock held by a poll or command only delays opening or the timeout decision to the next check. At or after 60 seconds without confirmation, a free lock stops the worker and records `worker_start_failed`; a held lock waits for the next check. A queued task cancelled, paused or deleted by the user while the worker opens is not a failed opening when the worker exits cleanly. Three openings in a row without a requested task leaving the queue stop tries and keep the reason in `last_error`; a new run request or `POST /worker` restarts the count. `worker_running` is never an error. Database and other errors never stop the watcher; it retries at the next check. A request stored before the API opens runs when the API opens.
- `GET /api/v1/jobs` returns `{"tasks": [...]}` with `id`, `type`, `strategy`, `instrument`, `timeframes`, `state`, `pending_request`, `run_requested`, `created_at`, `started_at`, `finished_at`, `failure_code`, `failure_message`, `total_rounds`, `rounds_done`, `current_round`, `current_tests`, `max_tests_per_round`, `find_count` and `elapsed_seconds`. `timeframes` and `max_tests_per_round` come from the click-time configuration, or the prepared copy in older tasks, and are `null` when neither exists. `elapsed_seconds` sums finished rounds and the current round, starting at `0`.
- `GET /api/v1/jobs/{id}` returns the same item with `request` (`null` only in searches from before this feature), `rounds` and `families`. Each family item has `timeframe`, `state`, `count`, `min_equal_trades`, `failure_code` and `failure_message`; today every family is `missing` with `null` values. Listing stops with `schema_invalid` naming the damaged task in `task_id`.
- `POST /api/v1/jobs/{id}/pause`, `/resume` and `/cancel` return `id`, `state`, `pending` and `pending_request`; resume also returns `worker` and marks the task to run. `DELETE /api/v1/jobs/{id}` returns `id`, `deleted`, `folder_removed` and `attempts_kept`; it works when the task has damaged JSON, refuses a running task with `task_state_invalid`, removes only the recorded folder and keeps attempts.
- For both `POST` routes, a malformed body, wrong types, missing `strategy` or `instrument`, a non-object `changes` or an unknown body key gives `400` with `usage_error`. A configuration field that exists but is not accepted in a search gives `config_invalid_value` with `field`; an unknown field name gives `config_unknown_field`. A well-formed unknown strategy or instrument gives `404` with `strategy_not_found` or `instrument_not_found`; a malformed name gives `404` with `config_not_found`. A refused request creates no task.
- The Host header must be `localhost` or an IP address, with or without port; IPv6 addresses use brackets.
- A present Origin must be `http://localhost` or `http://127.0.0.1` on any port, or be listed in `allowed_origins`. `null` and look-alike names are refused.
- Requests that change data (`POST`, `PATCH`, `PUT`, `DELETE`) need `X-Slab-Client: 1`. `POST` and `PATCH` also need `Content-Type: application/json`.
- JSON bodies are refused with `usage_error` for repeated keys, non-standard constants, a UTF-8 BOM, invalid UTF-8 and nesting deeper than 64 levels.
- Preflight answers accepted origins for GET, POST, PATCH and DELETE and the headers Content-Type and X-Slab-Client. No wildcard and no credentials.
- Refused host, origin or missing client header gives `403` with `origin_refused`. Errors use the same JSON shape as commands, with the HTTP status taken from the code. Unknown routes give `route_not_found`, wrong methods `method_not_allowed`, invalid input `usage_error`, and unexpected failures `internal_error` without a traceback in the response.

### Startup with Windows

`slab api startup on` stores one value named `strategy-lab-api` in `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`. The value starts the API without a window: the absolute path of `pythonw.exe` from the project environment, `-m strategy_lab.api_entry` and the absolute project root, quoted when needed. Windows starts it in another folder, so the root is always passed on the command line. A Run command may have at most 260 UTF-16 code units, so characters outside the basic range count as two; a longer command fails with `startup_failed`, writes nothing and keeps any existing value. The hint says to move the project to a shorter path.

```json
{"status": "ok", "state": "on", "enabled": true, "changed": true, "command": "C:\\project\\.venv\\Scripts\\pythonw.exe -m strategy_lab.api_entry C:\\project", "value_name": "strategy-lab-api", "location": "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run", "applies_at_next_logon": true}
```

- Turning on or off never starts or stops a running API. The change applies at the next logon.
- Running `on` twice changes nothing when the stored command already matches this project (`changed: false`). The same project with different letter case or forward slashes counts as matching and is not rewritten. After moving the project, run `on` again to replace the old command.
- `slab api startup off` removes the value when it points to another folder, is a foreign command or is broken, because the value name belongs to this project and a stale value would still run. It never touches other values. Turning off when already off succeeds with `removed: false`.
- `slab api startup status` returns `state` as `on`, `off`, `other_folder` (command using `-m strategy_lab.api_entry` from another folder), `foreign` (another command) or `broken` (not plain text `REG_SZ`, or above the 260 UTF-16 code unit limit). Only `on` has `enabled: true` and `points_to_project: true`. It also shows `command`, `value_name`, `location` and `applies_at_next_logon`. It works even when `pythonw.exe` is missing in the current environment.

```json
{"status": "ok", "state": "other_folder", "enabled": false, "points_to_project": false, "command": "C:\\old\\pythonw.exe -m strategy_lab.api_entry C:\\old", "value_name": "strategy-lab-api", "location": "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run", "applies_at_next_logon": true}
```

When the API runs without a window, its output and startup errors go to `data_path/api.log`. While no other process holds the log, it rotates at about 1 MB to `data_path/api.log.1`, replacing the previous backup. Requests are not logged; `access_log` stays off. If another process holds the log and rotation fails, the API keeps appending without losing lines and the file can grow until rotation succeeds. If the project folder is missing, run `slab api` in a terminal to see the error. If the data folder is unusable before the log opens, nothing is recorded; run `slab doctor` to see `data_path_unusable`. On systems other than Windows, all three actions fail with `startup_unsupported`.

## Error codes

| Code | Meaning | What to do |
|---|---|---|
| `usage_error` | unknown command or wrong arguments | run `slab --help` |
| `config_not_found` | no configuration with that name, or its factory file is missing | run `slab config list`; restore `configs/defaults/` from git if a file is missing |
| `config_invalid_json` | the file is not valid JSON | fix the reported line, or run `slab config reset <name>` |
| `config_unknown_field` | the field does not exist | use one of the fields in `hint` |
| `config_duplicate_field` | the same field appears twice | keep only one |
| `config_invalid_value` | wrong type or out of range | run `slab config schema <name>` for the accepted values |
| `instrument_not_found` | no factory or user sheet exists for that instrument | run `slab config list`; create `configs/instruments/<name>.json` with every field |
| `strategy_not_found` | no strategy module or factory configuration exists for that strategy | check the strategy name and that its module exists in `trading_core.strategies` |
| `strategy_invalid` | the strategy declares a parameter with a name reserved for search genes, the strategy module has no callable `build_strategy`, the full strategy does not match its declaration, or its signal fails the nopython, nogil, no parallel, no fastmath, no disk cache, no Python callbacks check | rename the parameter so it does not use `stop`, `target` or `window_start`, build the strategy from its declaration, or fix the signal to pass that check |
| `sqlite_unsupported` | this SQLite version can corrupt data | run through `uv run`, which brings a fixed version |
| `wal_unavailable` | the data folder does not support safe concurrent writing, or the database stayed locked for too long | move `data_path` to a local disk; on Android, to the Linux home; close other programs using the database |
| `data_path_unusable` | the data folder cannot be created or written, or a stored candle folder is a link | fix the permission, change `data_path`, or remove the link and import again |
| `device_config_busy` | another process held the configuration lock too long | wait for it to finish and run the command again |
| `import_running` | another import is running on this device; a search task waits up to 5 minutes for it | wait for it to finish and run the command again |
| `device_clock_behind` | the device date is on or before the last stored candle day | fix the device date and time, or, if the candles were imported with a wrong clock, delete them and import again |
| `source_not_found` | the source path, instrument folder or Parquet files were not found | check `source_path` in `configs/import.json` and the source files |
| `source_busy` | the source was being updated or changed during the copy | wait for the source update to finish and import again |
| `source_invalid` | source files or candles are invalid, or stored or pinned candles use other instrument settings | fix the source candles; if settings changed, delete the tasks that use the candles, delete the stored candles and import again |
| `source_missing_candles` | the source no longer contains stored candles inside the import window | restore the missing source candles before importing again |
| `candles_not_found` | no stored candles exist for that instrument | import the candles for the instrument first |
| `candles_corrupted` | a stored candle file is missing, unreadable or differs from the catalog | delete the stored candle files and import the candles again |
| `candles_in_use` | one or more tasks pin candles of this instrument | delete the listed tasks first and run the command again |
| `holdout_unavailable` | stored history does not reach before the holdout cut | import older candles or use fewer holdout months |
| `schema_unsupported` | the database was created by a newer version of the program | use the newer version of the program and do not delete the database |
| `schema_invalid` | the database file is damaged, a table or column is missing, or a task holds invalid JSON (the error carries `task_id` for a damaged task) | restore the database from a backup, delete the damaged task or move the damaged file aside and import the candles again |
| `task_not_found` | no task exists with that id | list the jobs and use an existing task id |
| `line_not_found` | the line id is malformed or no line with it exists in the task | use a line id from `slab search results` |
| `round_file_not_found` | a stored round file is missing | run the round again to store its files |
| `round_file_corrupted` | a stored round file is truncated, foreign or has the wrong layout | delete the round files and run the round again |
| `round_format_unsupported` | the stored round uses another format version | use the program version that wrote the round |
| `worker_running` | another worker holds `worker.lock` for this data folder | wait for it to finish and run `slab worker` again |
| `worker_start_failed` | the detached worker process could not be started, did not take `worker.lock` in 60 seconds, or ended without taking a queued task | check that the project and data folders are writable and the Python environment works; use `POST /worker` to retry |
| `worker_crashed` | a task was left running when its worker process ended | resume the task to redo only the interrupted round |
| `worker_interrupted` | the worker was stopped by Ctrl+C | start the worker again and resume the failed task |
| `code_changed` | the code signature differs from the one saved when the task started | start a new task; results from different code versions are not mixed |
| `task_state_invalid` | the task is not in a state that allows the action | wait for it to finish or choose a paused or failed task |
| `query_memory_limit` | the results or export query ran out of memory | close other programs, narrow the query with `--round` or `--sweep`, or free space in the system temp folder |
| `memory_limit` | process memory passed `max_memory_mb` | raise `max_memory_mb` in `configs/device.json` or run fewer tasks |
| `wait_timeout` | `slab jobs wait --timeout` finished before the task stopped, or opening a line in `slab search line` took too long; for a queued task with no worker, the hint says no worker has taken the queue yet | start `slab worker` or increase `--timeout` |
| `round_not_finished` | the requested `--round` has not finished yet | wait for the round or omit `--round` |
| `confirmation_required` | `slab attempts delete` was called without `--yes`; nothing was deleted | repeat the same command with `--yes`; `count` and `effect` describe the deletion |
| `export_file_exists` | `slab search export` destination already exists | choose another file or pass `--replace` |
| `export_failed` | the CSV destination could not be written | check that the destination folder exists and is writable |
| `internal_error` | unexpected failure | report the command and the full answer |
| `origin_refused` | API refused the request host, origin or missing `X-Slab-Client` header | use localhost or an IP address, an allowed origin, and send `X-Slab-Client: 1` |
| `route_not_found` | no API route exists with that path | use a path under `/api/v1` or `/openapi.json` |
| `method_not_allowed` | the API route does not accept that method | use an allowed HTTP method for that route |
| `api_port_in_use` | the API could not listen on the configured host and port | stop the other program or API, or change `port` in `configs/api.json`, then reopen the API |
| `startup_unsupported` | automatic API startup was used outside Windows | run the command on a Windows PC |
| `startup_failed` | the Windows startup value could not be read, written or removed, the command exceeds 260 UTF-16 code units, or `pythonw.exe` was not found | check the registry permissions, move the project to a shorter path, or run the command through the project environment |
