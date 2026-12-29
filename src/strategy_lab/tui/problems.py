from strategy_lab.tui import texts
from strategy_lab.tui.api.client import ApiOffline, ApiRefusal, ApiUnexpected
from strategy_lab.tui.api.session import ApiNotReady


def problem_text(error: Exception) -> str:
    if isinstance(error, ApiRefusal | ApiNotReady):
        if (
            isinstance(error, ApiRefusal)
            and error.code == "task_state_invalid"
            and error.details.get("state") == "join_running"
        ):
            return texts.JOIN_RUNNING
        return texts.error_text(error.code, error.message)
    if isinstance(error, ApiOffline | ApiUnexpected):
        return texts.API_OFFLINE
    return texts.unexpected_text(error)
