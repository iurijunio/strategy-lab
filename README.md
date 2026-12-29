# strategy-lab

Platform to mine and validate day trade strategies. It is a backend with a command line program, `slab`, that answers in JSON, so a person or an agent can operate it the same way.

## Status

Working today: configuration files, the device check, candle import (`slab candles`), the market engine library in `src/trading_core/`, and the automatic search. `slab search start` queues a search, `slab worker` runs queued tasks, and `slab search results` and `slab search export` show or export the final list. There is no sweep yet; the API serves health, device, configuration, strategies, search plan, search creation, the worker state and the queue routes, and its watcher opens the worker for requests marked to run. `slab tui` opens a terminal panel to create, follow and control searches and to read their lines.

## Install

Requires [uv](https://docs.astral.sh/uv/). It downloads the right Python by itself.

```sh
git clone https://github.com/iurijunio/strategy-lab.git
cd strategy-lab
uv sync --locked
uv run slab doctor
```

`slab doctor` must answer with `"status": "ok"`.

On Android with Linux in proot, clone inside the Linux home, never in `/sdcard`, and run `export UV_LINK_MODE=copy` before `uv sync`.

## First import

The WIN sheet and its source candles come with the project, so the first import needs no configuration:

```sh
uv run slab candles import win
uv run slab candles list
uv run slab candles verify win
```

To read another source folder on this device, run `uv run slab config set import source_path <folder>`; relative paths start at the project root.

The import reads every year on the first run, writes one Parquet file per month under `data/candles/` and stores the catalog in `data/slab.db`. The source folder is never changed.

## Guide

Agents: read the page that matches the task before acting.

| Task | Page |
|---|---|
| Run a command, read an answer or handle an error | [guide/commands.md](guide/commands.md) |
| Change a limit or any other value | [guide/configuration.md](guide/configuration.md) |
| Call the HTTP API or build the frontend | [guide/api.md](guide/api.md) |
| Read result lines, one line or attempts through the API | [guide/api-results.md](guide/api-results.md) |
| List, create, change and delete instruments through the API | [guide/api-data.md](guide/api-data.md) |
| List, import, verify and delete candles through the API | [guide/api-candles.md](guide/api-candles.md) |
| Find where something lives or change code | [guide/architecture.md](guide/architecture.md) |
