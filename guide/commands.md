# Commands

Run every command from the project folder with `uv run`, for example `uv run slab doctor`.

## Answers

- Success: one JSON object on stdout, exit code 0.
- Failure: one JSON object on stderr. Exit code 2 for `usage_error`, 1 for the others.
- `--help` is the only plain text output.

A failure always has `code`, `message` and `hint`. It also has `file`, `field` and `line` when they apply:

```json
{"code": "config_unknown_field", "message": "Unknown field 'cores' in 'configs/device.json'.", "hint": "Allowed fields: max_parallel_jobs, max_memory_mb, data_path.", "file": "configs/device.json", "field": "cores"}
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
| `slab doctor` | checks SQLite, the data folder and safe concurrent writing on this device |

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
| `sqlite_unsupported` | this SQLite version can corrupt data | run through `uv run`, which brings a fixed version |
| `wal_unavailable` | the data folder does not support safe concurrent writing | move `data_path` to a local disk; on Android, to the Linux home |
| `data_path_unusable` | the data folder cannot be created or written | fix the permission or change `data_path` |
| `import_running` | another import is running on this device | wait for it to finish and run the command again |
| `source_not_found` | the source path, instrument folder or Parquet files were not found | check `source_path` in `configs/import.json` and the source files |
| `source_busy` | the source was being updated or changed during the copy | wait for the source update to finish and import again |
| `source_invalid` | source files or candles are invalid, or stored candles use other instrument settings | fix the source candles; if settings changed, delete the stored candles and import again |
| `source_missing_candles` | the source no longer contains stored candles inside the import window | restore the missing source candles before importing again |
| `candles_not_found` | no stored candles exist for that instrument | import the candles for the instrument first |
| `candles_corrupted` | a stored candle file is missing, unreadable or differs from the catalog | delete the stored candle files and import the candles again |
| `holdout_unavailable` | stored history does not reach before the holdout cut | import older candles or use fewer holdout months |
| `schema_unsupported` | the database was created by a newer version of the program | use the newer version of the program and do not delete the database |
| `internal_error` | unexpected failure | report the command and the full answer |
