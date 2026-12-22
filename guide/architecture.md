# Architecture

## Folders

| Path | Holds |
|---|---|
| `src/trading_core/` | calculation core, movable to another project |
| `src/strategy_lab/cli/` | `slab` commands |
| `src/strategy_lab/config/` | reading, checking and saving configuration |
| `src/strategy_lab/importing/` | source snapshot, copy, validation and import steps |
| `src/strategy_lab/storage/` | SQLite database, catalog, checked reading and candle maintenance |
| `src/strategy_lab/platform/` | everything that depends on the operating system |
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

## Stored candle layout

- `data/slab.db`: SQLite database in WAL mode with one `candle_files` row per stored month file. A row holds instrument, month, version, relative path, format version, signature, candle count, first and last timestamps, price scale, timezone, clock offset, origin and import time.
- `data/candles/<instrument>/<YYYY-MM>/v<version>.parquet`: one Parquet file per instrument, month and version. Columns are `ts`, `open`, `high`, `low`, `close` and `volume`; prices are integers in the instrument scale. A written file is never changed; a correction writes a new version file.
- The signature is computed from the sorted candles, not from the file bytes, so rewriting the same candles does not create a new version.
- `data/import.lock`: process lock that serializes import, verify and delete.

`slab candles delete` removes the catalog rows for the instrument in one transaction, then removes `data_path/candles/<instrument>` without following links out of the data folder.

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
