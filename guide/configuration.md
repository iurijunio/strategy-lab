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
