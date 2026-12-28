from dataclasses import dataclass
from typing import Any

from textual.content import Content

from strategy_lab.tui import formats, texts, theme

MB_PER_GB = 1024


@dataclass(frozen=True)
class Status:
    api: str = "connecting"
    platform: str | None = None
    worker: str | None = None
    problem: str | None = None
    worker_failed: bool = False
    tasks: list[dict[str, Any]] | None = None
    usage: dict[str, Any] | None = None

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


def usage_line(usage: dict[str, Any] | None) -> Content:
    if usage is None:
        return Content("")
    project, device = usage["project"], usage["device"]
    project_memory = device_memory = texts.EMPTY
    if project["memory_mb"] is not None:
        project_memory = f"{formats.number(project['memory_mb'])} MB"
    if device["memory_mb"] is not None:
        used = formats.number(device["memory_mb"] / MB_PER_GB, 1)
        total = formats.number(device["total_memory_mb"] / MB_PER_GB, 1)
        device_memory = f"{used}/{total} GB"
    return Content.assemble(
        (f"{texts.PROJECT_USAGE}: ", theme.MUTED),
        f"{project_memory}, {_cpu(project)}",
        (f"   {texts.DEVICE_USAGE}: ", theme.MUTED),
        f"{device_memory}, {_cpu(device)}",
    )


def _cpu(part: dict[str, Any]) -> str:
    percent = part["cpu_percent"]
    sign = "" if percent is None else "%"
    return f"{texts.CPU} {formats.number(percent, 1)}{sign}"


def _item(name: str, value: str | None, color: str | None) -> list[tuple[str, str]]:
    return [
        (f"   {name}: ", theme.MUTED),
        (value or texts.UNKNOWN, color or theme.MUTED),
    ]
