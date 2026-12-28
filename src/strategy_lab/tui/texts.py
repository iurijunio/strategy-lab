APP_NAME = "slab"

AREAS = {
    "dashboard": "Painel",
    "new_search": "Nova busca",
    "lines": "Linhas",
}
MENU_TITLE = "Menu"

DEVICE = "Aparelho"
API = "API"
WORKER = "Worker"
PROJECT_USAGE = "strategy-lab"
DEVICE_USAGE = "Sistema"
CPU = "CPU"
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

CHOOSE = "Escolha"
SEARCH_FIELDS = {
    "strategy": "Estratégia",
    "instrument": "Ativo",
    "timeframes": "Tempos gráficos",
    "directions": "Direções",
}
RANGES = "Faixas dos parâmetros (só para esta busca)"
RANGE_COLUMNS = ("Parâmetro", "Vale para", "De", "Até", "Passo", "Testar zero")
OTHER_TIMEFRAMES = "outros"
START_SEARCH = "Iniciar busca"
STORE_SEARCH = "Só colocar na fila"
PLANNING = "Calculando o plano..."
CREATING = "Criando a busca..."
PLAN_ROUNDS = "Rodadas"
PLAN_COMBINATIONS = "Combinações"
WARNING = "Aviso"
PLAN_WARNINGS = {
    "window_time_adjusted": (
        "Um horário salvo não encaixa no passo de horário. "
        "A busca usa o horário anterior que encaixa."
    ),
}
NO_CHOICES = "Nenhuma estratégia ou ativo disponível."
NO_RANGES = (
    "Esta estratégia ainda não tem faixas para este ativo. "
    "Cadastre as faixas na configuração antes de iniciar."
)
FIELD_PROBLEMS = {
    "range": (
        "Faixa recusada no campo marcado. De e Até são números, e Até não pode ser "
        "menor que De. O passo é um número maior que zero ou uma porcentagem, como 10%. "
        "Use vírgula nos decimais e nenhum ponto."
    ),
    "timeframes": "Marque pelo menos um tempo gráfico aceito pelo ativo.",
    "directions": "Marque pelo menos uma direção.",
}

NOT_VALIDATED = "Resultados ainda não validados: faltam varredura, WFA e holdout."
CHOOSE_SEARCH = "Escolha uma busca na área Painel."
NO_FILTERED_LINES = "Nenhuma linha passa nestes filtros."
PAGE = "Página"
NEXT_PAGE = "Próxima página"
PREVIOUS_PAGE = "Página anterior"
FILTERS = "Filtros"
RELOAD = "Atualizar"
ANY = "todos"
TIME_EXAMPLE = "hh:mm"
WEEKDAYS = {"mon": "seg", "tue": "ter", "wed": "qua", "thu": "qui", "fri": "sex"}
LINE_FILTERS = {
    "timeframe": "Tempo",
    "direction": "Direção",
    "start_from": "Entrada de",
    "end_until": "Entrada até",
    "min_fr": "FR mínimo",
    "min_trades": "Operações mín.",
    "min_net": "Lucro mínimo",
    "sweep": "Só varredura",
    "sort": "Ordenar por",
    "ascending": "Menor primeiro",
    "weekdays": "Dias",
}
FILTER_PROBLEM = (
    "Filtro recusado no campo marcado. Horário tem dois dígitos na hora e nos minutos. "
    "Números usam vírgula nos decimais e nenhum ponto."
)
LINE_COLUMNS = {
    "timeframe": "Tempo",
    "direction": "Direção",
    "median_fr": "FR mediano",
    "best_fr": "Melhor FR",
    "trades": "Operações",
    "net": "Lucro",
    "drawdown": "Queda máx.",
    "stop": "Stop",
    "target": "Alvo",
    "window.start": "Primeira entrada",
    "window.end": "Última entrada",
    "weekdays": "Dias",
    "stop_type": "Tipo de stop",
    "exit_mode": "Saída",
    "round": "Rodada",
    "members": "Quase-cópias",
}
SWEEP = "Vai para a varredura"
STOP_TYPES = {"points": "pontos", "percent": "porcentagem"}
STOP_UNITS = {"points": "pontos", "percent": "%"}
EXIT_MODES = {
    "opposite_signal": "sinal contrário fecha",
    "no_signal_exit": "sinal não fecha",
    "reverse": "vira a mão",
    "own_exit": "saída própria",
}
LINE_REASONS = {"best_fr_below_seed_min": "melhor FR abaixo do mínimo"}

BACK = "Voltar"
OPENED_LINE = "Linha {line} da busca #{task}"
ENTRIES = "Entradas"
FORCED_CLOSE = "Fechamento forçado"
TIMES_THE_STOP = "o stop"
CALCULATING = "Calculando as operações. Leva alguns segundos; Esc volta antes do fim."
NO_TRADES = "Nenhuma operação nesta linha."
LINE_DIFFERENT = "O cálculo refeito deu diferente do gravado."
LINE_CODE_CHANGED = "O código do projeto mudou depois desta busca."
STORED = "gravado"
RECOMPUTED = "refeito"
TRADE_COLUMNS = (
    "Nº",
    "Lado",
    "Entrada",
    "Saída",
    "Preço entrada",
    "Preço saída",
    "Motivo",
    "Resultado",
    "Stop",
    "Alvo",
    "Bruto",
    "Custos",
    "MAE",
    "MFE",
    "Ambígua",
)
EXIT_REASONS = {
    "stop": "stop",
    "target": "alvo",
    "signal": "sinal",
    "close_time": "horário",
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
    "code_changed": (
        "O código mudou desde o começo desta busca. Peça uma busca nova no lugar dela."
    ),
    "config_duplicate_field": "Um campo aparece duas vezes na configuração.",
    "config_invalid_json": "Um arquivo de configuração está danificado.",
    "config_invalid_value": "A API recusou um valor da configuração.",
    "config_not_found": "Falta um arquivo de configuração.",
    "config_unknown_field": "A configuração tem um campo que a API não conhece.",
    "candles_not_found": "Faltam os candles usados nesta busca.",
    "line_not_found": "Esta linha não existe mais nesta busca.",
    "memory_limit": "A memória passou do limite configurado para o aparelho.",
    "query_memory_limit": "A consulta das linhas passou do limite de memória.",
    "round_file_corrupted": "Um arquivo de resultados desta busca está danificado.",
    "round_file_not_found": "Falta um arquivo de resultados desta busca.",
    "round_not_finished": "A rodada desta linha ainda não terminou.",
    "schema_invalid": "O banco de dados tem uma busca com dados danificados.",
    "schema_unsupported": "O banco de dados é de uma versão mais nova do projeto.",
    "wait_timeout": "O cálculo demorou demais. Feche programas pesados e tente de novo.",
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
