class SourceCandleError(Exception):
    def __init__(self, kind: str, total: int, examples: list[str]) -> None:
        self.kind = kind
        self.total = total
        self.examples = tuple(examples[:5])
        detail = "; ".join(self.examples)
        super().__init__(f"{kind}: {total} invalid candles ({detail})")


class CandleFileError(Exception):
    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)
