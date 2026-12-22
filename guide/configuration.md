# Configuration

Limits and choices live in JSON files, never in code.

## How it works

- `configs/defaults/` holds the factory values. Do not edit it to change a value on your device.
- `configs/<name>.json` holds only what the user changed. It wins over the factory value.
- Deleting a line or the whole user file returns those values to factory.
- The user file can be edited by hand or with `slab config`. Both go through the same checks.
- One invalid value refuses the whole file, before anything runs. A refused `set` leaves the file untouched.

## Change a value

```sh
uv run slab config show device
uv run slab config set device max_parallel_jobs 4
uv run slab config reset device max_parallel_jobs
```

Agents: values belong to the user. Change one only when the user asks, and confirm the result with `slab config show`.

## `device`

Limits of the machine. `configs/device.json` stays out of git, because each device has its own.

| Field | Factory | Accepts |
|---|---|---|
| `max_parallel_jobs` | 1 | integer, 1 or more: jobs running at the same time |
| `max_memory_mb` | 1024 | integer, 1 or more: memory available to the program, in megabytes |
| `data_path` | `data` | non-empty text: folder for candles and databases; a relative path starts at the project root |

On Linux, `data_path` is refused inside `/sdcard` and `/storage`, because Android shared folders do not guarantee file locks.

## `import`

Origin folder of the candles. `configs/import.json` stays out of git, because each device points to its own source. The program does not check that the folder exists.

| Field | Factory | Accepts |
|---|---|---|
| `source_path` | `data/source` | text: folder with the source candles; a relative path starts at the project root; no null character |

## `instruments/<name>`

Sheet of an asset. The name uses lowercase letters, digits and `_`. `configs/instruments/` stays out of git, because each device may have its own sheets.

- A factory sheet in `configs/defaults/instruments/<name>.json` supplies the fields the user sheet does not change.
- Without a factory sheet, `configs/instruments/<name>.json` must contain every field, and every field has origin `user`.
- Resetting a field without a factory value is refused; use `slab config set` to change it.
- Resetting the whole sheet deletes a user-only sheet.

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

Add an instrument by hand by creating its user sheet with every field, for example `configs/instruments/alpha.json`:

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
