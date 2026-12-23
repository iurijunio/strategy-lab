import os
import shutil


class TerminalScreen:
    def __init__(self, stream):
        self.stream = stream
        self._lines = 0

    @property
    def enabled(self) -> bool:
        isatty = getattr(self.stream, "isatty", None)
        return bool(isatty()) if isatty is not None else False

    @property
    def width(self) -> int:
        try:
            fileno = self.stream.fileno()
            if fileno is not None:
                columns = os.get_terminal_size(fileno).columns
                if columns > 0:
                    return columns
        except (AttributeError, OSError, TypeError, ValueError):
            pass
        columns = shutil.get_terminal_size((80, 24)).columns
        return columns if columns > 0 else 80

    def draw(self, text: str) -> None:
        if not self.enabled:
            return
        if not text:
            if self._lines:
                self.stream.write(f"\x1b[{self._lines}F\x1b[J")
                self.stream.flush()
                self._lines = 0
            return
        content = text.rstrip("\n")
        if self._lines:
            self.stream.write(f"\x1b[{self._lines}F\x1b[J")
        self.stream.write(content + "\n")
        self.stream.flush()
        self._lines = content.count("\n") + 1
