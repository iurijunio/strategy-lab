# Architecture

## Folders

| Path | Holds |
|---|---|
| `src/trading_core/` | calculation core, movable to another project |
| `src/strategy_lab/cli/` | `slab` commands |
| `src/strategy_lab/config/` | reading, checking and saving configuration |
| `src/strategy_lab/platform/` | everything that depends on the operating system |
| `configs/defaults/` | factory values |
| `data/source/WIN_N/` | WIN one-minute candles, one Parquet file per year, versioned in git |
| `data/` (the rest) | databases and working files of each device, out of git |
| `scripts/check_cycles.py` | refuses import cycles |
| `tests/` | mirrors `src/`, plus the architecture tests |

The folders inside `trading_core` are still empty: `instruments`, `contracts`, `candles`, `engine`, `strategies` and `conformance`.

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
- `ts` is the exchange local time, without a timezone. Prices are integers.
- Never change the files in `data/source/`.

## Changing code

- Code, names, messages and commits in English. No comments and no docstrings.
- No asset name, time or date written in `src/`. They belong in configuration.
- Every failure is a `SlabError` with a stable code and a hint.
- Write the test first and see it fail.
- A new command, field or error code must be added to this guide. `tests/test_guide.py` checks it.

Before finishing:

```sh
uv run pytest
uv run python scripts/check_cycles.py
```
