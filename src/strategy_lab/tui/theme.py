from textual.theme import Theme

PROFIT = "#3fb950"
LOSS = "#f85149"
RUNNING = "#58a6ff"
WARNING = "#d29922"
MUTED = "#8b949e"
LONG = "#39c5cf"
SHORT = "#db61a2"

API_COLORS = {
    "connecting": WARNING,
    "ready": PROFIT,
    "offline": LOSS,
    "failed": LOSS,
}
WORKER_COLORS = {
    "stopped": MUTED,
    "starting": WARNING,
    "running": RUNNING,
}
TASK_COLORS = {
    "queued": MUTED,
    "running": RUNNING,
    "paused": WARNING,
    "done": PROFIT,
    "failed": LOSS,
    "cancelled": MUTED,
}
DIRECTION_COLORS = {"long": LONG, "short": SHORT}
GROUPING_COLORS = {
    "ready": PROFIT,
    "running": RUNNING,
    "queued": MUTED,
    "waiting": MUTED,
    "failed": LOSS,
    "missing": WARNING,
}

THEME = Theme(
    name="slab",
    primary=RUNNING,
    secondary=LONG,
    accent=RUNNING,
    success=PROFIT,
    warning=WARNING,
    error=LOSS,
    foreground="#e6edf3",
    background="#0d1117",
    surface="#161b22",
    panel="#21262d",
    dark=True,
)
