# Architecture

## Folders

| Path | Holds |
|---|---|
| `src/trading_core/` | calculation core, movable to another project |
| `src/strategy_lab/cli/` | `slab` commands |
| `src/strategy_lab/config/` | reading, checking and saving configuration |
| `src/strategy_lab/importing/` | source snapshot, copy, validation and import steps |
| `src/strategy_lab/storage/` | SQLite database, candle catalog and maintenance, candle pins and queue tables |
| `src/strategy_lab/mining/` | search planning, signal cache, round evaluation, near copies, new finds, pyribs search and round files |
| `src/strategy_lab/platform/` | everything that depends on the operating system: hardware memory and cores, memory and CPU usage, data path, file lock, links, SQLite, bounded logs and the Windows startup value |
| `src/strategy_lab/jobs/` | task preparation, worker lock and crash recovery, search rounds, screen and job management |
| `src/strategy_lab/api/` | HTTP API: app, protection, errors, strict JSON body check, health, device, configuration, strategy, plan, search, worker and job routes, the queue watcher, and the Windows startup command |
| `src/strategy_lab/api_entry.py` | `slab api` entry point and background API entry point, outside `cli/` and `api/` |
| `configs/defaults/` | factory values |
| `data/source/WIN_N/` | WIN one-minute candles, one Parquet file per year, versioned in git |
| `data/` (the rest) | databases and working files of each device, out of git |
| `scripts/check_cycles.py` | refuses import cycles |
| `tests/` | mirrors `src/`, plus the architecture tests |

The folders inside `trading_core` are `instruments`, `contracts`, `candles`, `engine`, `strategies` and `conformance`.

## Import rules

| Folder | May import |
|---|---|
| `instruments` | none |
| `contracts` | `instruments` |
| `candles` | `instruments` |
| `engine` | `instruments`, `contracts` |
| `strategies` | `engine`, `instruments`, `contracts` |
| `conformance` | `engine`, `instruments`, `contracts` |
| `strategy_lab` | all of `trading_core` |

`trading_core` never imports `strategy_lab`, opens a database, uses the network or reads project configuration. It receives ready values.

`cli/` and `api/` never import each other, directly, lazily, through `importlib` or through a third module. `api_entry.py` is the only allowed bridge. `tests/architecture/test_api_cli_imports.py` protects this rule; names built at run time are not covered.

## Reading the WIN candles

- Sort by `ts`. The rows of 2022 and 2023 are not stored in order.
- `ts` is the source's stored clock, which is the instrument timezone plus `clock_offset_minutes`, without a timezone. Prices are integers.
- Never change the files in `data/source/`.

## Candle import flow

1. `slab candles import <instrument>` loads the instrument sheet plus the `import` and `device` configurations.
2. It resolves `source_path` and `data_path` from the project root and prepares the data folder.
3. Under `data_path/import.lock`, it copies the needed source years to a temporary folder inside `data_path`, then reads and validates the candles.
4. Today on the instrument clock is excluded. The first import reads every year; later imports read from 30 days before the last stored candle, rounded to the start of that month. `--all` reads every year again. Source candles that vanished from months older than the reread window are noticed only with `--all`. The import is refused when the device clock is behind the stored candles.
5. Only changed months are written. Each file is read back and compared with the source.
6. Catalog changes for the instrument are swapped in one SQLite transaction. A failure before the swap keeps the old catalog and files valid.
7. The source folder is never written. Old versions are removed after the catalog points to the new ones. A file that cannot be removed at that moment is removed by the next import that passes source validation, during cleanup before new months are written.

`slab candles verify` and `slab candles delete` use the same `data_path/import.lock`.

## Market engine

The market engine is a library used by `slab worker` to run automatic searches. Its pieces live in four folders of `src/trading_core/`:

- `contracts/`: `params.py` (`ParamSpec`), `strategy.py` (`StrategyDeclaration`, `Strategy`), `values.py`, `trades.py` (`Trades`, `Trade`, `ExitReason`) and `errors.py`.
- `engine/`: `timeframe.py` (candle grouping), `rules.py` (round rules), `levels.py` (stop and target levels), `kernel.py` (market kernel), `run.py` (`compute_signals`, `execute`, `run_strategy`), `fast.py`, `fast_types.py` and `fast_kernel.py` (fast execution by jumps between signals), `regions.py`, `regions_grid.py`, `regions_inputs.py` and `regions_kernel.py` (day and time regions in one pass), `function_check.py` and `function_walk.py`.
- `strategies/`: `channel_breakout.py`, the first strategy (`channel_breakout`, "Rompimento de canal"), with a declaration that imports no Numba and a signal built on demand.
- `conformance/`: `compare.py` and `render.py`, which compare trades and report the first difference.

Signal and execution are separate. `compute_signals` calls the strategy once and returns booleans per one-minute candle. `execute` runs the market kernel, so one signal can serve many stops, targets and time windows. The plan and configuration paths read only `StrategyDeclaration`; `build_strategy()` loads Numba and compiles the signal for the worker and tests.

The signal check requires Numba `nopython` and `nogil`, and refuses `parallel`, `fastmath` and the disk cache. It also checks the functions the strategy calls. `run_strategy` does not call `check_signal` on purpose. Task preparation calls `check_signal(strategy)` before running anything and refuses a failing strategy with `strategy_invalid`.

Numba is pinned to 0.68.1. The disk cache stays off, because Numba does not invalidate cached code when a called function in another file changes (Numba issue #8851).

Reference trades live in `tests/reference/`: 84 cases and 204,596 trades over WIN one-minute candles from 2021-03-16 to 2025-12-31. The engine tests compare against them.

## Stored candle layout

- `data/slab.db`: SQLite database in WAL mode with one `candle_files` row per stored month file. A row holds instrument, month, version, relative path, format version, signature, candle count, first and last timestamps, price scale, timezone, clock offset, origin and import time.
- `data/candles/<instrument>/<YYYY-MM>/v<version>.parquet`: one Parquet file per instrument, month and version. Columns are `ts`, `open`, `high`, `low`, `close` and `volume`; prices are integers in the instrument scale. A written file is never changed; a correction writes a new version file.
- The signature is computed from the sorted candles, not from the file bytes, so rewriting the same candles does not create a new version.
- `data/import.lock`: process lock that serializes import, verify and delete.

`slab candles delete` removes the catalog rows for the instrument in one transaction, then removes `data_path/candles/<instrument>` without following links out of the data folder.

## Automatic search

- `slab search plan <strategy> <instrument>` shows rounds and combinations without running.
- `slab search start <strategy> <instrument>` queues a task, and `slab worker` runs queued tasks until the queue is empty.
- Each task pins its candle files, keeps a configuration copy and a code signature, and resumes only from finished rounds.
- Every round writes two Parquet files in the task result folder, under a timeframe subfolder. The result folder is `searches/<instrument>/<strategy>/<id 4 digits>_<YYYY-MM-DD>`, where the date is the start day in the instrument timezone. The file stem is `<direction>-<stop type>-<exit mode>`, or `<direction>-<stop type>-<target type>-<exit mode>` when the target type is not `stop_multiple`, plus `.regions.parquet` for good regions or `.lines.parquet` for final lines.
- Round files use format version 2. `weekday_mask` sets one bit per ISO weekday, with Monday as bit 0.
- `slab search results` and `slab search export` read finished rounds through in-memory DuckDB with a memory limit.

## API queue watcher

- `api/queue_watcher.py` checks the queue after each request that asks for a run and every 3 seconds inside the API process.
- It opens one worker only when a queued task has `run_requested`, `worker.lock` is free and its own opened worker has ended.
- Its own worker is tracked by process handle, not by the lock. A held lock never confirms the own worker.
- While no task queued at opening reaches `running`, `done` or `failed`, the state stays `starting` with `started_at` null; `paused` and `cancelled` from queued come from the user.
- A lock held by a poll or command only delays opening or the timeout decision to the next check.
- At or after 60 seconds without confirmation, a free lock stops the worker and counts as `worker_start_failed`; a held lock waits for the next check.
- A queued task cancelled, paused or deleted by the user while the worker opens is not a failed opening when the worker exits cleanly.
- Three openings in a row with no requested task leaving the queue stop tries and keep `last_error`; a new run request or `POST /worker` restarts the count.
- `api/worker.py` serves `GET /worker` and `POST /worker`; `api/jobs.py` serves the job routes and uses the same `jobs/manage` functions as the CLI.
- `storage/queue/task_refs.py` holds narrow task queries that do not read JSON, used by the watcher, crash recovery and delete.
- Closing the API stops the watcher and never stops the worker. Ctrl+C in the worker unmarks queued tasks; a crash or kill does not.

## Changing code

- Code, names, messages and commits in English. No comments and no docstrings.
- Code files have at most 500 lines; a test checks the size limit, comments and docstrings.
- No asset name, time or date written in `src/`. They belong in configuration.
- Every failure is a `SlabError` with a stable code and a hint.
- Write the test first and see it fail.
- A new command, field or error code must be added to this guide. `tests/test_guide.py` checks it.

Before finishing:

```sh
uv run pytest
uv run python scripts/check_cycles.py
```
