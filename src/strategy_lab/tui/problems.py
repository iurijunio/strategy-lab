from strategy_lab.tui import texts
from strategy_lab.tui.api.client import ApiOffline, ApiRefusal, ApiUnexpected
from strategy_lab.tui.api.session import ApiNotReady


def problem_text(error: Exception) -> str:
    if isinstance(error, ApiRefusal | ApiNotReady):
        return texts.error_text(error.code, error.message)
    if isinstance(error, ApiOffline | ApiUnexpected):
        return texts.API_OFFLINE
    return texts.unexpected_text(error)
