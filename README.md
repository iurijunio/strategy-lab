# strategy-lab

Platform to mine and validate day trade strategies. It is a backend with a command line program, `slab`, that answers in JSON, so a person or an agent can operate it the same way.

## Status

Working today: configuration files and the device check. Candle import is the next feature. There is no mining, validation or API yet.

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

## Guide

Agents: read the page that matches the task before acting.

| Task | Page |
|---|---|
| Run a command, read an answer or handle an error | [guide/commands.md](guide/commands.md) |
| Change a limit or any other value | [guide/configuration.md](guide/configuration.md) |
| Find where something lives or change code | [guide/architecture.md](guide/architecture.md) |
