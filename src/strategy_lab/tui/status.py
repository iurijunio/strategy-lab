from dataclasses import dataclass
from typing import Any

from textual.content import Content

from strategy_lab.tui import texts, theme


@dataclass(frozen=True)
class Status:
    api: str = "connecting"
    platform: str | None = None
    worker: str | None = None
    problem: str | None = None
    worker_failed: bool = False
    tasks: list[dict[str, Any]] | None = None

    @property
    def is_old(self) -> bool:
        return self.api != "connecting" and self.tasks is None

    @property
    def can_retry(self) -> bool:
        return self.worker_failed or self.api in ("offline", "failed")


def status_line(status: Status) -> Content:
    platform = texts.PLATFORMS.get(status.platform, status.platform)
    worker = texts.WORKER_STATES.get(status.worker, status.worker)
    return Content.assemble(
        (texts.APP_NAME, "bold"),
        *_item(texts.DEVICE, platform, None),
        *_item(texts.API, texts.API_STATES[status.api], theme.API_COLORS[status.api]),
        *_item(texts.WORKER, worker, theme.WORKER_COLORS.get(status.worker)),
    )


def _item(name: str, value: str | None, color: str | None) -> list[tuple[str, str]]:
    return [
        (f"   {name}: ", theme.MUTED),
        (value or texts.UNKNOWN, color or theme.MUTED),
    ]
