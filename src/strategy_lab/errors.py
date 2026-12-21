class SlabError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        hint: str,
        *,
        file: str | None = None,
        field: str | None = None,
        line: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.file = file
        self.field = field
        self.line = line

    def to_dict(self) -> dict[str, str | int]:
        details = {"file": self.file, "field": self.field, "line": self.line}
        present = {key: value for key, value in details.items() if value is not None}
        return {
            "code": self.code,
            "message": self.message,
            "hint": self.hint,
            **present,
        }
