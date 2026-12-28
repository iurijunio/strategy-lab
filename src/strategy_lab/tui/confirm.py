from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Static

from strategy_lab.tui import texts


class Confirm(ModalScreen[bool]):
    AUTO_FOCUS = "#no"
    BINDINGS = [
        ("s", "answer(True)", texts.YES),
        ("n,escape", "answer(False)", texts.NO),
        ("left", "app.focus_previous"),
        ("right", "app.focus_next"),
    ]

    def __init__(self, question: str) -> None:
        super().__init__()
        self._question = question

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm"):
            yield Static(self._question, id="question", markup=False)
            with Horizontal(id="answers"):
                yield Button(texts.YES_KEY, id="yes", variant="error", compact=True)
                yield Button(texts.NO_KEY, id="no", compact=True)

    def action_answer(self, answer: bool) -> None:
        self.dismiss(answer)

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")
