import importlib.metadata
import sys
from pathlib import Path
import threading

from fastapi import APIRouter, Request

from strategy_lab.api.models import HealthResponse
from strategy_lab.jobs.prepare.signature import SRC_ROOT, code_signature


class CodeState:
    def __init__(self, src_root: Path | None = None) -> None:
        self.src_root = SRC_ROOT if src_root is None else Path(src_root)
        self._lock = threading.Lock()
        self._state = self._scan()
        self.baseline = code_signature(self.src_root)
        self._current = self.baseline

    def _scan(self) -> tuple[tuple[str, int | None, int | None], ...]:
        root = self.src_root
        entries = []
        for path in sorted(root.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            relative = path.relative_to(root).as_posix()
            try:
                info = path.stat()
            except OSError:
                entries.append((relative, None, None))
                continue
            entries.append((relative, info.st_mtime_ns, info.st_size))
        return tuple(entries)

    def restart_required(self) -> bool:
        with self._lock:
            state = self._scan()
            if state != self._state:
                try:
                    self._current = code_signature(self.src_root)
                except OSError:
                    return True
                self._state = state
            return self._current != self.baseline


def package_version() -> str:
    return importlib.metadata.version("strategy-lab")


def platform_name() -> str:
    return "windows" if sys.platform.startswith("win") else "linux"


router = APIRouter()


@router.get("/health", response_model=HealthResponse)
def health(request: Request) -> HealthResponse:
    state = request.app.state.code_state
    return HealthResponse(
        status="ok",
        version=package_version(),
        platform=platform_name(),
        restart_required=state.restart_required(),
    )
