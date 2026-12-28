# Configuration

Limits and choices live in JSON files, never in code.

## How it works

- `configs/defaults/` holds the factory values. Do not edit it to change a value on your device.
- `configs/<name>.json` holds only what the user changed. It wins over the factory value.
- Deleting a line or the whole user file returns those values to factory.
- The user file can be edited by hand or with `slab config`. Both go through the same checks.
- One invalid value refuses the whole file, before anything runs. A refused `set` leaves the file untouched.
- Overrides merge by key: changing one timeframe or parameter keeps the other factory values. A range is replaced whole, and lists are replaced whole.
- A dotted path selects a nested value, for example `instruments.win.channel_period.M1`. Lists and ranges are written as JSON on the command line. In bash, zsh or PowerShell 7, lists keep their JSON quotes: `'["M1","M5"]'`. In Windows PowerShell 5.1, escape the inner quotes: `'[\"M1\",\"M5\"]'`; the unescaped form reaches Python without the quotes and is refused.
- Memory values in megabytes always mean `1024 * 1024` bytes, in configuration fields, descriptions and messages.

## Change a value

```sh
uv run slab config show device
uv run slab config set device max_parallel_jobs 4
uv run slab config reset device max_parallel_jobs
uv run slab config set strategies/channel_breakout instruments.win.channel_period.M1 '{"from":5,"to":2000,"step":"10%","test_zero":false}'
uv run slab config reset strategies/channel_breakout instruments.win.channel_period.M1
uv run slab config create strategies/channel_breakout --instrument wdo --from win
```

Agents: values belong to the user. Change one only when the user asks, and confirm the result with `slab config show`.

## `device`

Limits of the machine. `configs/device.json` stays out of git, because each device has its own.

| Field | Factory | Accepts |
|---|---|---|
| `max_parallel_jobs` | 1 | integer, 1 or more: jobs running at the same time |
| `max_memory_mb` | 1024 | integer, 1 or more: memory available to the program, in megabytes (`1024 * 1024` bytes) |
| `data_path` | `data` | non-empty text: folder for candles and databases; a relative path starts at the project root |
| `cores` | 1 | integer, 1 or more: processor cores the automatic search may use |
| `signal_cache_mb` | 128 | integer, 0 or more: memory, in megabytes (`1024 * 1024` bytes), allowed for reusing computed signals |

On Linux, `data_path` is refused inside `/sdcard` and `/storage`, because Android shared folders do not guarantee file locks.

When `configs/device.json` is missing, `slab doctor` and `slab worker` create it with only `cores` and `max_memory_mb`, calculated for the device. Each field's fraction and minimum live in `configs/defaults/device_auto.json`, never in code:

- `cores_fraction`: factory `2/3`, fraction of the cores available to the process, rounded down.
- `memory_fraction`: factory `1/4`, fraction of the total RAM, rounded down and converted to megabytes.
- `min_cores`: factory 1, smallest written `cores`.
- `min_memory_mb`: factory 1024, smallest written `max_memory_mb`.

Creation is exclusive: two processes at once never overwrite each other, and a half-written file is never left. Every configuration write (set, reset, create and device creation) holds the lock file `configs/instruments/.device.lock`, inside the git-ignored `configs/instruments/` folder. A process that finds the lock held waits up to 2 seconds and fails with `device_config_busy` when it stays held. `slab search plan` and `slab search start` read the configuration under the same lock. They may create the lock file but write no configuration file. The `configs/instruments` folder must be writable. The temporary file is created in the target file's folder and replaced on success. Automatic creation never changes an existing `configs/device.json`, even when it is broken, empty or partial; the other fields keep coming from `configs/defaults/device.json`.

## `import`

Origin folder of the candles. `configs/import.json` stays out of git, because each device points to its own source. The program does not check that the folder exists.

| Field | Factory | Accepts |
|---|---|---|
| `source_path` | `data/source` | text: folder with the source candles; a relative path starts at the project root; no null character |

## `api`

Settings of the HTTP API started by `slab api`. `configs/api.json` stays out of git, because each device has its own. A change takes effect only after the API is reopened.

| Field | Factory | Accepts |
|---|---|---|
| `host` | `127.0.0.1` | `localhost` or an IP address: address the API listens on; use `0.0.0.0` to answer the home network |
| `port` | 8765 | integer from 1 to 65535: TCP port the API listens on |
| `allowed_origins` | none | list of origins allowed to call the API beyond `http://localhost` and `http://127.0.0.1` on any port; each is exact `http://` or `https://` plus host and optional port, without path or wildcard |

## `search`

General settings of the automatic search. `configs/search.json` stays out of git, because each device keeps only its changes.

A range has `from`, `to` and `step`. The step is a positive percentage text such as `"10%"`, relative to the previous value, or a plain positive number for a fixed step. Ranges of this file do not take `test_zero`. `from` must not be greater than `to`, and a relative step needs `from` above zero. No number may be greater than 9223372036854775807. `seed_min_fr` must be greater than or equal to `good_region_min_fr`; equal values are accepted.

| Field | Factory | Accepts |
|---|---|---|
| `directions` | `long`, `short`, `both` | list of known directions, without repeats |
| `stop_types` | `points`, `percent` | list of known stop types, without repeats |
| `stop_percent` | 0.08 to 1.0, step 25% | range of stop size as a percentage of price; values above zero |
| `target_types` | `stop_multiple` | list of known target types, without repeats |
| `target_multiple` | 0.5 to 6.0, step 0.5 | range of target size as a multiple of the stop; values above zero |
| `time_step_minutes` | 30 | integer, 1 or more: spacing between tested entry times, in minutes; `last_entry_time` and `forced_close_time` are rounded down to this step from `first_entry_time` |
| `min_weekdays` | 2 | integer from 1 to 7: smallest weekday group tested, in days; must not exceed the instrument `trading_days` count |
| `max_tests_per_round` | 100000 | integer, 1 or more: maximum distinct tests in one round |
| `max_tests_without_new` | 50000 | integer, 0 or more: consecutive tests without a new find that end the round; 0 disables it |
| `batch_size` | 216 | integer, 1 or more: tests per batch, equal on every device |
| `stop_bins` | 3 | integer, 1 or more: stop divisions of the search archive |
| `target_bins` | 3 | integer, 1 or more: target divisions of the search archive |
| `parameter_bins` | 2 | integer, 1 or more: divisions per parameter in the search archive |
| `max_split_parameters` | 3 | integer, 0 or more: at most this many parameters split the archive cells |
| `good_region_min_trades` | 400 | integer, 1 or more: minimum trades of a good region |
| `good_region_min_fr` | 2.0 | number above zero: minimum FR value to store a good region |
| `near_copy_max_steps` | 2 | integer, 0 or more: maximum distance in steps between near copies |
| `good_marker_min_members` | 3 | integer, 1 or more: members needed to mark a good cluster |
| `seed_min_fr` | 5.0 | number above zero: FR of the best member needed to send a line to the sweep; must be at least `good_region_min_fr` |
| `family_min_equal_trades` | 0.7 | number above zero and up to 1: minimum share of equal trades over the union for a line to join a family |

## `instruments/<name>`

Sheet of an asset. The name uses lowercase letters, digits and `_`. `configs/instruments/` stays out of git, because each device may have its own sheets.

- A factory sheet in `configs/defaults/instruments/<name>.json` supplies the fields the user sheet does not change.
- Without a factory sheet, `configs/instruments/<name>.json` must contain every required field, and every field has origin `user`.
- Resetting a field without a factory value is refused; use `slab config set` to change it.
- Resetting the whole sheet deletes a user-only sheet.
- The six automatic search fields are optional as a group: a sheet without them still imports candles. Giving some of them without the others is refused, naming the missing field.
- `timeframes` are written as `M` followed by minutes from 1 to 1440, without repeats.
- `trading_days` accepts `mon`, `tue`, `wed`, `thu`, `fri`, `sat` and `sun`, without repeats.
- Times use `HH:MM`. `last_entry_time` is later than `first_entry_time`; `forced_close_time` is not earlier than `last_entry_time`. `last_entry_time` and `forced_close_time` are rounded down to the last `first_entry_time` plus a multiple of `time_step_minutes` that fits, with a warning naming the field, the configured time, the effective time and the step. After rounding, `last_entry_time` must be at least one step after `first_entry_time`. `trading_days` needs at least `min_weekdays` days.
- A misaligned `last_entry_time` or `forced_close_time` is adjusted by `slab search plan`, `slab search start` and `slab worker`, not when the value is saved. The saved configuration copy keeps the configured times, and the effective times are recomputed from it.
- `stop_points` holds a `default` range and optional ranges per timeframe. Ranges take `from`, `to` and `step`, without `test_zero`. Values must be at least one tick. Fractional values are accepted when they are a multiple of `tick_size`.

| Field | Factory | Accepts |
|---|---|---|
| `source_folder` | `WIN_N` | single folder name of the asset in the source data |
| `source_symbol` | `WIN$N` | symbol expected inside the source files, not blank |
| `price_scale` | `1` | integer, 1 or more: stored price = price × scale |
| `tick_size` | `5` | number greater than zero; times `price_scale` must be an integer |
| `point_value` | `0.20` | number greater than zero: money per point per contract |
| `currency` | `BRL` | three uppercase letters |
| `timezone` | `America/Sao_Paulo` | known time zone name |
| `clock_offset_minutes` | `0` | integer between -1439 and 1439: minutes added to local time |
| `brokerage` | `0.50` | number zero or more: brokerage per contract on each side |
| `fees` | `0.27` | number zero or more: exchange fees per contract on each side |
| `slippage_ticks` | `1` | integer zero or more: ticks lost on each side |
| `holdout_months` | `6` | integer, 1 or more: calendar months kept out of mining |
| `timeframes` | `M1`, `M2`, `M3`, `M5`, `M7`, `M9`, `M10`, `M11`, `M13`, `M15`, `M17`, `M20`, `M30` | non-empty list of unique timeframes, `M` plus minutes from 1 to 1440 |
| `trading_days` | `mon` to `fri` | non-empty list of unique weekdays from `mon` to `sun` |
| `first_entry_time` | `09:00` | time in `HH:MM`: earliest entry window start |
| `last_entry_time` | `18:00` | time in `HH:MM`, later than `first_entry_time`: latest entry window end; rounded down to the step |
| `forced_close_time` | `18:00` | time in `HH:MM`, not earlier than `last_entry_time`: latest forced close; rounded down to the step |
| `stop_points` | 100 to 1400, step 25% | object with a `default` range and optional ranges per timeframe; `from`, `to` and a fixed step must be multiples of `tick_size` |

Add an instrument by hand by creating its user sheet with every required field, for example `configs/instruments/alpha.json`:

```json
{
  "source_folder": "ALPHA_N",
  "source_symbol": "ALPHA$N",
  "price_scale": 100,
  "tick_size": 0.5,
  "point_value": 2.5,
  "currency": "USD",
  "timezone": "UTC",
  "clock_offset_minutes": 360,
  "brokerage": 0.0,
  "fees": 0.25,
  "slippage_ticks": 1,
  "holdout_months": 6
}
```

## `strategies/<name>`

Ranges of a strategy. The factory file is `configs/defaults/strategies/<name>.json`; the user file is `configs/strategies/<name>.json` and stays out of git. Only strategy modules of `trading_core.strategies` can be configured; an unknown strategy gives `strategy_not_found`.

Each range has `from`, `to`, `step` and `test_zero`. The step is a positive percentage text such as `"10%"`, relative to the previous value, or a plain positive number for a fixed step. `from` must not be greater than `to`, and a relative step needs `from` above zero. No number may be greater than 9223372036854775807. `test_zero` defaults to false and tests the filter disabled with value zero; it is refused when the parameter minimum is above zero.

For each asset, every strategy parameter needs a `default` range. Optional keys written as `M` plus minutes add ranges for one timeframe. Values must stay between the parameter minimum and maximum; number types must match the parameter. The asset name uses lowercase letters, digits and `_`. Ranges are replaced whole; other keys merge, so changing one timeframe or parameter keeps the factory ranges.

`exit_modes` accepts `opposite_signal`, `no_signal_exit` and `reverse`, without repeats. `own_exit` is accepted only for a strategy that declares it. Ranges of this file replace list values whole.

```json
{
  "exit_modes": ["opposite_signal", "no_signal_exit", "reverse"],
  "instruments": {
    "alpha": {
      "size": {
        "default": {"from": 5, "to": 400, "step": "10%", "test_zero": false},
        "M1": {"from": 5, "to": 2000, "step": "10%", "test_zero": false}
      }
    }
  },
  "main_parameters": ["size"]
}
```

| Field | Factory | Accepts |
|---|---|---|
| `exit_modes` | `opposite_signal`, `no_signal_exit`, `reverse` | non-empty list of known exit modes, without repeats; `own_exit` only when the strategy declares it |
| `instruments` | ranges for the factory asset | mapping of asset name to every strategy parameter, each with a `default` range and optional timeframe ranges |
| `main_parameters` | none | optional list of strategy parameter names used when there are more parameters than `max_split_parameters` |

`slab config create strategies/<strategy> --instrument <asset> --from <origin>` copies the merged ranges of the origin asset into the user file for the new asset. It refuses an asset without a sheet, an origin without ranges, and a destination that already has ranges. The answer warns that values in points need review for the new instrument.
