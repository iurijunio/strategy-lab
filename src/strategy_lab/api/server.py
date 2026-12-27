import os
import signal
import socket
from pathlib import Path

import uvicorn

from strategy_lab.api.app import create_app
from strategy_lab.config.load import load_config
from strategy_lab.errors import SlabError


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
