class ContractError(Exception):
    def __init__(
        self,
        reason: str,
        message: str,
        *,
        strategy: str | None = None,
        field: str | None = None,
    ) -> None:
        self.reason = reason
        self.strategy = strategy
        self.field = field
        parts = []
        if strategy is not None:
            parts.append(f"strategy '{strategy}'")
        if field is not None:
            parts.append(f"field '{field}'")
        if parts:
            message = f"{', '.join(parts)}: {message}"
        super().__init__(message)
