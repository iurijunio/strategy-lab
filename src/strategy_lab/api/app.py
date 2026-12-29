from collections.abc import Collection
from contextlib import asynccontextmanager
import time
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI

from strategy_lab.api import (
    attempts,
    candles,
    configs,
    device,
    files,
    health,
    instruments,
    jobs,
    results,
    searches,
    usage,
    worker,
)
from strategy_lab.api.errors import install_error_handlers
from strategy_lab.api.json_body import install_json_body
from strategy_lab.api.operations import OperationStore
from strategy_lab.api.protection import install_protection
from strategy_lab.api.queue_watcher import QueueWatcher
from strategy_lab.platform.usage import UsageMeter

API_PREFIX = "/api/v1"


def create_app(
    root: Path,
    *,
    allowed_origins: Collection[str] = (),
    src_root: Path | None = None,
    worker_opener: Callable[[Path], Any] | None = None,
    watcher_clock: Callable[[], float] | None = None,
    watcher_interval: float = 3.0,
) -> FastAPI:
    watcher = QueueWatcher(
        root,
        opener=worker_opener,
        clock=time.monotonic if watcher_clock is None else watcher_clock,
        interval=watcher_interval,
    )
    operations = OperationStore()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        watcher.start()
        try:
            yield
        finally:
            watcher.stop()
            operations.wait()

    app = FastAPI(
        title="strategy-lab API",
        version=health.package_version(),
        docs_url=None,
        redoc_url=None,
        swagger_ui_oauth2_redirect_url=None,
        redirect_slashes=False,
        lifespan=lifespan,
    )
    app.state.root = Path(root)
    app.state.allowed_origins = tuple(allowed_origins)
    app.state.code_state = health.CodeState(src_root)
    app.state.watcher = watcher
    app.state.operations = operations
    app.state.usage_meter = UsageMeter()
    install_json_body(app)
    install_protection(app, app.state.allowed_origins)
    install_error_handlers(app)
    app.include_router(health.router, prefix=API_PREFIX)
    app.include_router(device.router, prefix=API_PREFIX)
    app.include_router(usage.router, prefix=API_PREFIX)
    app.include_router(configs.router, prefix=API_PREFIX)
    app.include_router(instruments.router, prefix=API_PREFIX)
    app.include_router(files.router, prefix=API_PREFIX)
    app.include_router(candles.router, prefix=API_PREFIX)
    app.include_router(searches.router, prefix=API_PREFIX)
    app.include_router(results.router, prefix=API_PREFIX)
    app.include_router(attempts.router, prefix=API_PREFIX)
    app.include_router(worker.router, prefix=API_PREFIX)
    app.include_router(jobs.router, prefix=API_PREFIX)
    return app
