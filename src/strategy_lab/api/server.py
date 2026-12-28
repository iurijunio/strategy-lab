import json
import os
import signal
import socket
import sys
from pathlib import Path

import uvicorn

from strategy_lab.api.app import create_app
from strategy_lab.config.load import load_config
from strategy_lab.errors import SlabError
from strategy_lab.platform.bounded_log import (
    LOG_LIMIT_BYTES,
    BoundedLogStream,
)
from strategy_lab.platform.data_path import prepare_data_path, resolve_data_path

API_LOG_NAME = "api.log"
API_LOG_BACKUP_NAME = "api.log.1"


def _bind_socket(host: str, port: int) -> socket.socket:
    last_error: OSError | None = None
    try:
        candidates = socket.getaddrinfo(
            host, port, 0, socket.SOCK_STREAM, 0, socket.AI_PASSIVE
        )
    except OSError as exc:
        candidates = []
        last_error = exc
    ordered = sorted(candidates, key=lambda item: item[0] != socket.AF_INET)
    for family, socktype, proto, _, address in ordered:
        sock = socket.socket(family, socktype, proto)
        try:
            if os.name == "nt":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(address)
            return sock
        except OSError as exc:
            last_error = exc
            sock.close()
    reason = ""
    if last_error is not None:
        reason = last_error.strerror or str(last_error)
    raise SlabError(
        "api_port_in_use",
        f"API cannot listen on {host}:{port}: {reason}.",
        "Stop the program using this port or change port in configs/api.json; reopen the API after changing it.",
    )


def _api_data_path(root: Path) -> Path:
    device = load_config(root, "device").model
    return prepare_data_path(resolve_data_path(root, device.data_path))


def _error_payload(exc: Exception) -> dict:
    if isinstance(exc, SlabError):
        return exc.to_dict()
    detail = str(exc) or type(exc).__name__
    return SlabError(
        "internal_error",
        f"Unexpected internal error: {detail}.",
        "Report this problem with the command you ran.",
    ).to_dict()


def run_logged_api(root: Path, *, src_root: Path | None = None) -> int:
    root_path = Path(root).absolute()
    try:
        data_path = _api_data_path(root_path)
        log_path = data_path / API_LOG_NAME
        stream = BoundedLogStream(
            log_path,
            data_path / API_LOG_BACKUP_NAME,
            LOG_LIMIT_BYTES,
        )
    except (SlabError, OSError) as exc:
        if sys.stderr is not None:
            payload = json.dumps(_error_payload(exc), ensure_ascii=True)
            sys.stderr.write(payload + "\n")
            sys.stderr.flush()
        return 1
    previous_out, previous_err = sys.stdout, sys.stderr
    sys.stdout = stream
    sys.stderr = stream
    code = 0
    try:
        run_api(root_path, src_root=src_root)
    except Exception as exc:
        payload = json.dumps(_error_payload(exc), ensure_ascii=True)
        stream.write(payload + "\n")
        code = 1
    finally:
        stream.flush()
        sys.stdout = previous_out
        sys.stderr = previous_err
        stream.close()
    return code


def run_api(root: Path, *, src_root: Path | None = None) -> None:
    loaded = load_config(root, "api")
    host = loaded.model.host
    port = loaded.model.port
    app = create_app(
        root,
        allowed_origins=loaded.model.allowed_origins,
        src_root=src_root,
    )
    sock = _bind_socket(host, port)
    config = uvicorn.Config(
        app,
        host=host,
        port=port,
        log_level="info",
        access_log=False,
    )
    server = uvicorn.Server(config)
    previous = None
    if os.name == "nt":
        previous = signal.signal(signal.SIGBREAK, signal.default_int_handler)
    try:
        server.run(sockets=[sock])
    except KeyboardInterrupt:
        pass
    finally:
        if previous is not None:
            signal.signal(signal.SIGBREAK, previous)
        sock.close()
