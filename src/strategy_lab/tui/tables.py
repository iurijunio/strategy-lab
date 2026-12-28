from collections.abc import Mapping, Sequence

from rich.text import Text
from textual.widgets import DataTable


def current_key(table: DataTable) -> str | None:
    if not table.is_valid_row_index(table.cursor_row):
        return None
    return table.ordered_rows[table.cursor_row].key.value


def fill_table(
    table: DataTable, rows: Mapping[str, Sequence[Text]], start: str | None = None
) -> None:
    keys = list(rows)
    if [row.key.value for row in table.ordered_rows] == keys:
        _update_cells(table, rows)
        return
    selected = current_key(table)
    old_row, old_scroll = table.cursor_row, table.scroll_y
    table.clear()
    for key, cells in rows.items():
        table.add_row(*cells, key=key)
    if not keys:
        return
    if selected is None:
        table.move_cursor(row=keys.index(start) if start in rows else 0)
        return
    row = keys.index(selected) if selected in rows else min(old_row, len(keys) - 1)
    table.move_cursor(row=row, scroll=False)
    scroll = max(0, old_scroll + row - old_row)
    table.call_after_refresh(table.scroll_to, y=scroll, animate=False)


def _update_cells(table: DataTable, rows: Mapping[str, Sequence[Text]]) -> None:
    for key, cells in rows.items():
        for column, cell in zip(table.ordered_columns, cells, strict=True):
            if table.get_cell(key, column.key) != cell:
                table.update_cell(key, column.key, cell, update_width=True)
