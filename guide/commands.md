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
| `slab doctor` | checks SQLite, the data folder and safe concurrent writing on this device |
| `slab candles import <instrument>` | imports the missing source candles and reports how many were added or corrected |
| `slab candles list` | shows, per instrument, candle count, first and last candle, holdout months, cut date and any error |
| `slab candles verify <instrument>` | rereads every stored file under the import lock and checks count and signature |
| `slab candles delete <instrument>` | deletes the stored candles of one instrument from the project; the source never changes |
| `slab search plan <strategy> <instrument>` | shows search rounds, their options and combination counts without running |

## Config

Configuration names include `device`, `import`, `search`, `instruments/<name>` and `strategies/<name>`. `set` and `reset` accept a dotted path for nested values; lists and ranges are written as JSON. A range is replaced whole, other keys merge, and resetting a key returns it to factory.

- `slab config set strategies/channel_breakout instruments.win.channel_period.M1 '{"from":5,"to":2000,"step":"10%","test_zero":false}'`
- `slab config reset strategies/channel_breakout instruments.win.channel_period.M1`
- `slab config set instruments/win timeframes '["M1","M5"]'`

`slab config create strategies/<strategy> --instrument <asset> --from <origin>` refuses an asset without a sheet (`instrument_not_found`), an origin without ranges (`config_invalid_value`) and a destination that already has ranges (`config_invalid_value`). Success adds a `warning` field to the answer:

```json
{"name": "strategies/channel_breakout", "fields": {"instruments": {"value": {"alpha": {"size": {"default": {"from": 5, "to": 400, "step": "10%", "test_zero": false}}}}}}, "warning": "Ranges in points come from the origin instrument and need review for the new instrument."}
```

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

A round fixes timeframe, direction, stop type, target type and exit mode. `removed` lists combinations blocked by option locks, each with its reason and how many rounds it removed. Every round shows the allowed values of each gene in order: strategy parameters, `stop`, `target` and `window_start`.

```json
{"strategy": "channel_breakout", "instrument": "win", "total_rounds": 182, "total_combinations": 1961511552, "rounds": [{"key": "M1:long:points:stop_multiple:opposite_signal", "timeframe": "M1", "direction": "long", "stop_type": "points", "target_type": "stop_multiple", "exit_mode": "opposite_signal", "options": {"channel_period": [5, 6], "offset_ticks": [0, 1], "min_width_points": [0, 150], "stop": [100, 125], "target": [0.5, 1.0], "window_start": ["09:00", "09:30"]}, "combinations": 18802368}], "removed": [{"combination": {"direction": "long", "exit_mode": "reverse"}, "reason": "Exit mode 'reverse' requires direction 'both'.", "rounds_removed": 26}]}
```

A configuration problem returns `config_invalid_value` with the `file`, `field` and a hint. A missing instrument sheet returns `instrument_not_found`; a missing strategy returns `strategy_not_found`.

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
| `strategy_invalid` | the strategy declares a parameter with a name reserved for search genes | rename the parameter so it does not use `stop`, `target` or `window_start` |
| `sqlite_unsupported` | this SQLite version can corrupt data | run through `uv run`, which brings a fixed version |
| `wal_unavailable` | the data folder does not support safe concurrent writing, or the database stayed locked for too long | move `data_path` to a local disk; on Android, to the Linux home; close other programs using the database |
| `data_path_unusable` | the data folder cannot be created or written, or a stored candle folder is a link | fix the permission, change `data_path`, or remove the link and import again |
| `import_running` | another import is running on this device | wait for it to finish and run the command again |
| `device_clock_behind` | the device date is on or before the last stored candle day | fix the device date and time, or, if the candles were imported with a wrong clock, delete them and import again |
| `source_not_found` | the source path, instrument folder or Parquet files were not found | check `source_path` in `configs/import.json` and the source files |
| `source_busy` | the source was being updated or changed during the copy | wait for the source update to finish and import again |
| `source_invalid` | source files or candles are invalid, or stored candles use other instrument settings | fix the source candles; if settings changed, delete the stored candles and import again |
| `source_missing_candles` | the source no longer contains stored candles inside the import window | restore the missing source candles before importing again |
| `candles_not_found` | no stored candles exist for that instrument | import the candles for the instrument first |
| `candles_corrupted` | a stored candle file is missing, unreadable or differs from the catalog | delete the stored candle files and import the candles again |
| `candles_in_use` | one or more tasks pin candles of this instrument | delete the listed tasks first and run the command again |
| `holdout_unavailable` | stored history does not reach before the holdout cut | import older candles or use fewer holdout months |
| `schema_unsupported` | the database was created by a newer version of the program | use the newer version of the program and do not delete the database |
| `schema_invalid` | the database file is damaged, has a negative version or misses a table of its version | restore the database from a backup, or move the damaged file aside and import the candles again |
| `task_not_found` | no task exists with that id | list the jobs and use an existing task id |
| `round_file_not_found` | a stored round file is missing | run the round again to store its files |
| `round_file_corrupted` | a stored round file is truncated, foreign or has the wrong layout | delete the round files and run the round again |
| `round_format_unsupported` | the stored round uses another format version | use the program version that wrote the round |
| `internal_error` | unexpected failure | report the command and the full answer |
