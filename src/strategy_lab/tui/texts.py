APP_NAME = "slab"

AREAS = {
    "dashboard": "Painel",
    "new_search": "Nova busca",
    "lines": "Linhas",
}
AREA_PENDING = "Esta área ainda não está pronta."
MENU_TITLE = "Menu"

DEVICE = "Aparelho"
API = "API"
WORKER = "Worker"
UNKNOWN = "sem informação"

PLATFORMS = {"windows": "Windows", "linux": "Linux"}
API_STATES = {
    "connecting": "abrindo",
    "ready": "ok",
    "offline": "sem resposta, dados antigos",
    "failed": "não abriu",
}
WORKER_STATES = {
    "stopped": "parado",
    "starting": "abrindo",
    "running": "rodando",
}

RETRY = "Tentar de novo"
QUIT = "Sair"
QUIT_HELP = "Para sair do painel, use Ctrl+Q."

API_OFFLINE = "A API parou de responder. O painel continua tentando reconectar."
UNEXPECTED = "O painel teve um erro inesperado ao falar com a API."
RESTART_REQUIRED = "O código do projeto mudou. Reinicie a API para usar a versão nova."

ERRORS = {
    "api_port_in_use": (
        "A porta da API está ocupada por outro programa. "
        "Feche esse programa ou mude a porta em configs/api.json."
    ),
    "api_start_failed": "A API não abriu. Veja o motivo em api.log, na pasta de dados.",
    "api_start_timeout": "A API demorou demais para abrir.",
    "internal_error": "A API teve um erro inesperado. Veja api.log, na pasta de dados.",
}


def error_text(code: str, message: str) -> str:
    return ERRORS.get(code) or message or code


def unexpected_text(error: Exception) -> str:
    return f"{UNEXPECTED} ({type(error).__name__}: {error})"
