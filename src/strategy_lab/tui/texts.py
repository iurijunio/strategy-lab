APP_NAME = "slab"

AREAS = {
    "dashboard": "Painel",
    "new_search": "Nova busca",
    "lines": "Linhas",
    "families": "Famílias",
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
    "offline": "sem resposta",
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
BEST_LINES = "Melhores linhas"
NO_SELECTION = "Nenhuma busca selecionada."
NO_SEARCH = "Nenhuma busca."
NO_LINES = "Nenhuma linha encontrada."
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
    "start": "Iniciando a busca #{id}...",
    "pause": "Pausando a busca #{id}...",
    "resume": "Retomando a busca #{id}...",
    "cancel": "Cancelando a busca #{id}...",
    "delete": "Excluindo a busca #{id}...",
}
ACTION_FAILED = "#{id}: {problem}"
JOIN_RUNNING = (
    "Não excluída: a busca estava agrupando as famílias. "
    "Tente de novo em alguns minutos."
)
PAUSE_WAITS = "A busca pausa no fim da rodada atual."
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
RANGES = "Faixas dos parâmetros"
RANGE_COLUMNS = ("Parâmetro", "Vale para", "De", "Até", "Passo", "Testar zero")
OTHER_TIMEFRAMES = "outros"
START_SEARCH = "Iniciar busca"
STORE_SEARCH = "Adicionar à fila"
PLANNING = "Calculando o plano..."
CREATING = "Criando a busca..."
PLAN_ROUNDS = "Rodadas"
PLAN_COMBINATIONS = "Combinações"
WARNING = "Aviso"
PLAN_WARNINGS = {
    "window_time_adjusted": "Horário ajustado ao passo configurado.",
}
NO_CHOICES = "Nenhuma estratégia ou ativo disponível."
NO_RANGES = "Estratégia sem faixas configuradas para este ativo."
FIELD_PROBLEMS = {
    "range": "Faixa inválida. Exemplo: De 5, Até 400, Passo 10% ou 0,5.",
    "timeframes": "Selecione ao menos um tempo gráfico aceito pelo ativo.",
    "directions": "Selecione ao menos uma direção.",
}

CHOOSE_SEARCH = "Selecione uma busca no Painel."
NO_FILTERED_LINES = "Nenhuma linha com estes filtros."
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
    "sweep": "Para a varredura",
    "sort": "Ordenar por",
    "ascending": "Menor primeiro",
    "weekdays": "Dias",
}
FILTER_PROBLEM = "Filtro inválido. Horário no formato hh:mm e decimais com vírgula."
LINE_COLUMNS = {
    "timeframe": "Tempo",
    "direction": "Direção",
    "median_fr": "FR med.",
    "best_fr": "FR máx.",
    "trades": "Operações",
    "net": "Lucro",
    "drawdown": "Queda máx.",
    "stop": "Stop",
    "target": "Alvo",
    "window.start": "1ª entrada",
    "window.end": "Últ. entrada",
    "weekdays": "Dias",
    "stop_type": "Tipo de stop",
    "exit_mode": "Saída",
    "round": "Rodada",
    "members": "Quase-cópias",
}
FAMILY_COLUMNS = {
    "family": "Família",
    "timeframe": "Tempo",
    "lines": "Linhas",
    "median_fr": "FR med.",
    "best_fr": "FR máx.",
    "direction": "Direção",
    "stop": "Stop",
    "target": "Alvo",
    "window": "Horário",
    "weekdays": "Dias",
    "exit": "Saída",
}
FAMILY_SUMMARY_TITLES = {
    "windows": "Horários",
    "weekday_groups": "Grupos de dias",
    "stop_types": "Tipos de stop",
    "exits": "Saídas",
    "rounds": "Rodadas",
}
STOP_CELL_UNITS = {"points": "pts", "percent": "%"}
WINDOW_COUNT = "{count} horários"
WEEKDAY_GROUP_COUNT = "{count} grupos"
NO_FAMILIES = "Nenhuma família encontrada."
FAMILIES_GROUPING = "Famílias ainda sendo agrupadas."
GROUPING_STATES = {
    "waiting": "aguardando",
    "queued": "na fila",
    "running": "agrupando",
    "failed": "falhou",
    "missing": "não agrupada",
}
NEXT_SORT = "Próxima ordenação"
INVERT_ORDER = "Inverter a ordem"
OPENED_FAMILY = "Família {family} da busca #{task}"
SWEEP = "Para a varredura"
STOP_TYPES = {"points": "pontos", "percent": "porcentagem"}
STOP_UNITS = {"points": "pontos", "percent": "%"}
EXIT_MODES = {
    "opposite_signal": "sinal contrário",
    "no_signal_exit": "stop, alvo ou horário",
    "reverse": "reversão",
    "own_exit": "saída própria",
}
LINE_REASONS = {"best_fr_below_seed_min": "melhor FR abaixo do mínimo"}

BACK = "Voltar"
OPENED_LINE = "Linha {line} da busca #{task}"
ENTRIES = "Entradas"
FORCED_CLOSE = "Fechamento forçado"
TIMES_THE_STOP = "o stop"
CALCULATING = "Calculando operações..."
NO_TRADES = "Nenhuma operação."
LINE_DIFFERENT = "Resultado recalculado diferente do gravado."
LINE_CODE_CHANGED = "Código alterado depois da busca."
STORED = "gravado"
RECOMPUTED = "recalculado"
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
QUIT_HELP = "Sair: Ctrl+Q."

API_OFFLINE = "API sem resposta. Reconectando..."
UNEXPECTED = "Erro inesperado."
RESTART_REQUIRED = "Código alterado. Reinicie a API."

ERRORS = {
    "api_port_in_use": "Porta da API em uso. Altere a porta em configs/api.json.",
    "api_start_failed": "A API não abriu. Detalhes em api.log.",
    "api_start_timeout": "Tempo esgotado ao abrir a API.",
    "internal_error": "Erro interno da API. Detalhes em api.log.",
    "code_changed": "Código alterado desde o início da busca. Crie uma nova busca.",
    "config_duplicate_field": "Campo repetido na configuração.",
    "config_invalid_json": "Arquivo de configuração danificado.",
    "config_invalid_value": "Valor inválido na configuração.",
    "config_not_found": "Arquivo de configuração não encontrado.",
    "config_unknown_field": "Campo desconhecido na configuração.",
    "candles_not_found": "Candles da busca não encontrados.",
    "line_not_found": "Linha não encontrada.",
    "family_not_found": "Família não encontrada.",
    "family_file_not_found": "Arquivo de famílias não encontrado.",
    "family_file_corrupted": "Arquivo de famílias danificado.",
    "family_format_unsupported": "Formato de arquivo de famílias não suportado.",
    "memory_limit": "Limite de memória do aparelho atingido.",
    "query_memory_limit": "Limite de memória da consulta atingido.",
    "round_file_corrupted": "Arquivo de resultados danificado.",
    "round_file_not_found": "Arquivo de resultados não encontrado.",
    "round_not_finished": "Rodada não terminada.",
    "schema_invalid": "Dados danificados no banco de dados.",
    "schema_unsupported": "Banco de dados de uma versão mais nova.",
    "wait_timeout": "Tempo de cálculo esgotado. Tente de novo.",
    "wal_unavailable": "Banco de dados indisponível.",
    "task_not_found": "Busca não encontrada.",
    "task_state_invalid": "Ação indisponível no estado atual da busca.",
    "worker_crashed": "O worker parou durante a busca. Retome para continuar.",
    "worker_interrupted": "O worker foi encerrado durante a busca. Retome para continuar.",
    "worker_start_failed": "O worker não abriu. Detalhes em worker.log.",
}


def error_text(code: str, message: str) -> str:
    return ERRORS.get(code) or message or code


def unexpected_text(error: Exception) -> str:
    return f"{UNEXPECTED} ({type(error).__name__}: {error})"
