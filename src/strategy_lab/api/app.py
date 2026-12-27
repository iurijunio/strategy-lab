from collections.abc import Collection
from pathlib import Path

from fastapi import FastAPI

from strategy_lab.api import configs, device, health, searches
from strategy_lab.api.errors import install_error_handlers
from strategy_lab.api.json_body import install_json_body
from strategy_lab.api.protection import install_protection

API_PREFIX = "/api/v1"


def create_app(
    root: Path,
    *,
    allowed_origins: Collection[str] = (),
    src_root: Path | None = None,
) -> FastAPI:
    app = FastAPI(
        title="strategy-lab API",
        version=health.package_version(),
        docs_url=None,
        redoc_url=None,
        swagger_ui_oauth2_redirect_url=None,
        redirect_slashes=False,
    )
    app.state.root = Path(root)
    app.state.allowed_origins = tuple(allowed_origins)
    app.state.code_state = health.CodeState(src_root)
    install_json_body(app)
    install_protection(app, app.state.allowed_origins)
    install_error_handlers(app)
    app.include_router(health.router, prefix=API_PREFIX)
    app.include_router(device.router, prefix=API_PREFIX)
    app.include_router(configs.router, prefix=API_PREFIX)
    app.include_router(searches.router, prefix=API_PREFIX)
    return app
