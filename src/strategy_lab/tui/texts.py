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

EMPTY = "-"
LOADING = "Carregando..."
DIRECTIONS = {"long": "compra", "short": "venda", "both": "ambas"}

SELECTED_SEARCH = "Busca selecionada"
QUEUE = "Fila"
BEST_LINES = "Melhores linhas (ainda não validadas)"
NO_SELECTION = "Nenhuma busca selecionada."
NO_SEARCH = "Nenhuma busca ainda."
NO_LINES = "Nenhuma linha nas rodadas terminadas."
QUEUE_COLUMNS = ("Nº", "Ativo", "Estado", "Rodadas", "Tempos")
BEST_COLUMNS = (
    "Tempo",
    "Direção",
    "FR mediano",
    "Melhor FR",
    "Operações",
    "Lucro",
    "Queda máx.",
)
ROUNDS_DONE = "Rodadas prontas"
CURRENT_ROUND = "Rodada atual"
TESTS = "Testes"
FINDS = "Achados"
ELAPSED = "Tempo"
TASK_STATES = {
    "queued": "na fila",
    "running": "rodando",
    "paused": "pausada",
    "done": "pronta",
    "failed": "falhou",
    "cancelled": "cancelada",
}
STORED_ONLY = "guardada"
PENDING = {"pause": "pausando", "cancel": "cancelando"}
ACTIONS = {
    "start": "Iniciar",
    "pause": "Pausar",
    "resume": "Retomar",
    "cancel": "Cancelar",
    "delete": "Excluir",
}
ACTION_RUNNING = {
    "start": "Iniciando...",
    "pause": "Pausando...",
    "resume": "Retomando...",
    "cancel": "Cancelando...",
    "delete": "Excluindo...",
}
PAUSE_WAITS = "A busca pausa quando a rodada atual terminar."
QUESTIONS = {
    "cancel": "Cancelar a busca #{id}?",
    "delete": "Excluir a busca #{id} e todos os resultados dela?",
}
YES = "Sim"
NO = "Não"
YES_KEY = "Sim (s)"
NO_KEY = "Não (n)"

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
    "code_changed": (
        "O código mudou desde o começo desta busca. Peça uma busca nova no lugar dela."
    ),
    "memory_limit": "A memória passou do limite configurado para o aparelho.",
    "query_memory_limit": "A consulta das linhas passou do limite de memória.",
    "round_file_corrupted": "Um arquivo de resultados desta busca está danificado.",
    "round_file_not_found": "Falta um arquivo de resultados desta busca.",
    "schema_invalid": "O banco de dados tem uma busca com dados danificados.",
    "schema_unsupported": "O banco de dados é de uma versão mais nova do projeto.",
    "wal_unavailable": "O banco de dados está ocupado ou não pode ser aberto.",
    "task_not_found": "Esta busca não existe mais.",
    "task_state_invalid": "A busca não aceita essa ação no estado em que está agora.",
    "worker_crashed": "O worker caiu durante a busca. Retomar refaz só a rodada atual.",
    "worker_interrupted": (
        "O worker foi fechado durante a busca. Retomar refaz só a rodada atual."
    ),
    "worker_start_failed": (
        "O worker não abriu. Veja worker.log, na pasta de dados, e tente de novo."
    ),
}


def error_text(code: str, message: str) -> str:
    return ERRORS.get(code) or message or code


def unexpected_text(error: Exception) -> str:
    return f"{UNEXPECTED} ({type(error).__name__}: {error})"
