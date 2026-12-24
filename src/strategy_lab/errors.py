from typing import Any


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
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.file = file
        self.field = field
        self.line = line
        self.details = details

    def to_dict(self) -> dict[str, Any]:
        details = {"file": self.file, "field": self.field, "line": self.line}
        present = {key: value for key, value in details.items() if value is not None}
        payload: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "hint": self.hint,
            **present,
        }
        if self.details:
            for key, value in self.details.items():
                if key not in payload:
                    payload[key] = value
        return payload
