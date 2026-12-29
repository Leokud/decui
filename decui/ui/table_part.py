"""Table part editor, row defaults, reference selection and clipboard import."""

from __future__ import annotations

import csv
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QPushButton,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from decui.csv_import import parse_tabular_rows
from decui.fields import BooleanField, Field, RefField

from .editors import (
    create_editor,
    get_editor_value,
    populate_ref_editor,
    set_editor_value,
    show_ui_error,
)

if TYPE_CHECKING:
    from decui.orm import Database


class TablePartWidget(QGroupBox):
    """Editable sub-table with auto-calculation and validation."""

    _CONVENTION_PRICE = "price"
    _CONVENTION_QTY = "quantity"
    _CONVENTION_AMOUNT = "amount"
    rows_changed = Signal()

    def __init__(
        self,
        table_part: Any,
        database: Database | None = None,
        parent: QWidget | None = None,
        *,
        entity_class: type | None = None,
        part_name: str = "",
        title_override: str | None = None,
        read_only: bool = False,
    ) -> None:
        super().__init__(title_override or table_part.verbose_name, parent)
        self._tp = table_part
        self._db = database
        self._entity_class = entity_class
        self._part_name = part_name
        self._read_only = read_only
        self._rows_data: list[dict[str, Any]] = []
        self._loading = False
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        self._table = QTableWidget()
        self._table.verticalHeader().setMinimumSectionSize(max(36, self._table.fontMetrics().height() + 16))
        col_names = list(self._tp.fields.keys())
        self._table.setColumnCount(len(col_names))
        self._table.setHorizontalHeaderLabels(
            [self._tp.fields[n].display_name for n in col_names]
        )
        hdr = self._table.horizontalHeader()
        hdr.setStretchLastSection(True)
        hdr.setMinimumSectionSize(80)
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)

        layout.addWidget(self._table)

        btn_layout = QHBoxLayout()
        self._add_button = QPushButton("+ Добавить строку")
        self._add_button.clicked.connect(self._add_row)
        self._add_button.setEnabled(self._can_add_rows())
        btn_layout.addWidget(self._add_button)
        self._paste_button: QPushButton | None = None
        if self._db is not None and self._paste_columns():
            self._paste_button = QPushButton("Вставить строки…")
            self._paste_button.clicked.connect(self._paste_rows_dialog)
            btn_layout.addWidget(self._paste_button)
        self._delete_button = QPushButton("- Удалить")
        self._delete_button.clicked.connect(self._delete_row)
        self._delete_button.setEnabled(self._can_remove_rows())
        btn_layout.addWidget(self._delete_button)
        btn_layout.addStretch()
        layout.addLayout(btn_layout)

    # ── Public ──

    def _column_editable(self, name: str) -> bool:
        if self._read_only:
            return False
        return self._entity_class is None or self._db is None or self._db.can_edit_field(
            self._entity_class, f"{self._part_name}.{name}",
        )

    def _column_readable(self, name: str) -> bool:
        return self._entity_class is None or self._db is None or self._db.can_read_field(
            self._entity_class, f"{self._part_name}.{name}",
        )

    def _can_add_rows(self) -> bool:
        return not self._read_only and any(
            not field.read_only and self._column_readable(name) and self._column_editable(name)
            for name, field in self._tp.fields.items()
        )

    def _can_remove_rows(self) -> bool:
        return not self._read_only and all(self._column_editable(name) for name in self._tp.fields)

    def load_rows(self, rows: list[dict[str, Any]]) -> None:
        self._loading = True
        self._rows_data = [dict(r) for r in rows]
        self._rebuild_table()
        self._add_button.setEnabled(self._can_add_rows())
        if self._paste_button is not None:
            self._paste_button.setEnabled(bool(self._paste_columns()))
        self._delete_button.setEnabled(self._can_remove_rows())
        self._loading = False

    def get_rows(self) -> list[dict[str, Any]]:
        self._read_table()
        return self._rows_data

    def focus_cell(self, row: int, name: str) -> QWidget | None:
        column = list(self._tp.fields).index(name)
        self._table.setCurrentCell(row, column)
        self._table.scrollTo(self._table.model().index(row, column))
        editor = self._table.cellWidget(row, column)
        if editor is not None and editor.isEnabled():
            editor.setFocus()
        else:
            self._table.setFocus()
        return editor

    def refresh_refs(self, db: Database) -> None:
        self._loading = True
        try:
            for col, field in enumerate(self._tp.fields.values()):
                if isinstance(field, RefField) and self._table.rowCount():
                    items = db.list(field.resolve_target(db.registry))
                    for row in range(self._table.rowCount()):
                        widget = self._table.cellWidget(row, col)
                        if isinstance(widget, QComboBox):
                            value = get_editor_value(widget, field, preserve_unavailable=True)
                            with QSignalBlocker(widget):
                                populate_ref_editor(widget, items, field.representation_field)
                                set_editor_value(widget, field, value, preserve_unavailable=True)
        finally:
            self._loading = False

    # ── Internals ──

    def _rebuild_table(self) -> None:
        col_names = list(self._tp.fields.keys())
        self._table.setRowCount(len(self._rows_data))
        for index, name in enumerate(col_names):
            self._table.setColumnHidden(index, not self._column_readable(name))
        ref_cache: dict[type, list[Any]] = {}
        if self._db is not None and self._rows_data:
            for field in self._tp.fields.values():
                if isinstance(field, RefField):
                    target_class = field.resolve_target(self._db.registry)
                    if target_class not in ref_cache:
                        ref_cache[target_class] = self._db.list(target_class)
        for row_idx, row_data in enumerate(self._rows_data):
            for col_idx, name in enumerate(col_names):
                field = self._tp.fields[name]
                editor = create_editor(field)
                editor.setEnabled(editor.isEnabled() and self._column_editable(name))
                value = row_data.get(name)
                if value is None:
                    value = field.get_default()
                if isinstance(field, RefField) and self._db is not None and isinstance(editor, QComboBox):
                    target_class = field.resolve_target(self._db.registry)
                    populate_ref_editor(editor, ref_cache.get(target_class, ()), field.representation_field)
                set_editor_value(editor, field, value, preserve_unavailable=True)

                if isinstance(field, BooleanField) and isinstance(editor, QCheckBox):
                    wrap = QWidget()
                    hl = QHBoxLayout(wrap)
                    hl.setContentsMargins(0, 0, 0, 0)
                    hl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    hl.addWidget(editor)
                    self._table.setCellWidget(row_idx, col_idx, wrap)
                else:
                    self._table.setCellWidget(row_idx, col_idx, editor)
            self._connect_row_signals(row_idx, col_names)
        self._table.resizeColumnsToContents()
        self._table.resizeRowsToContents()

    def _connect_row_signals(self, row_idx: int, col_names: list[str]) -> None:
        """Connect auto-fill and auto-calc signals for a table row."""
        editors: dict[str, QWidget] = {}
        for col_idx, name in enumerate(col_names):
            cw = self._table.cellWidget(row_idx, col_idx)
            if cw is not None:
                editors[name] = cw

        # Auto-fill target column from RefField (honoring field.auto_fill or convention price)
        for name, field in self._tp.fields.items():
            if not isinstance(field, RefField) or self._db is None:
                continue
            ref_editor = editors.get(name)
            if not isinstance(ref_editor, QComboBox):
                continue

            target_col = field.auto_fill or (self._CONVENTION_PRICE if self._CONVENTION_PRICE in editors else None)
            if not target_col or target_col not in editors:
                continue
            target_editor = editors[target_col]
            target_field = self._tp.fields[target_col]
            ref_editor.currentIndexChanged.connect(
                lambda idx, e=ref_editor, te=target_editor, tf=target_field, f=field, tn=target_col: (
                    self._on_ref_row_changed(e, te, tf, f, tn)
                )
            )

        # Auto-calc amount when quantity or price changes
        qty_editor = editors.get(self._CONVENTION_QTY)
        price_editor = editors.get(self._CONVENTION_PRICE)
        amt_editor = editors.get(self._CONVENTION_AMOUNT)
        if qty_editor and price_editor and amt_editor:
            for src in (qty_editor, price_editor):
                if hasattr(src, "valueChanged"):
                    src.valueChanged.connect(
                        lambda val, q=qty_editor, p=price_editor, a=amt_editor: (
                            self._auto_calc(q, p, a)
                        )
                    )

    def _on_ref_row_changed(
        self,
        combo: QWidget,
        target_editor: QWidget,
        target_field: Field,
        ref_field: RefField,
        target_col_name: str,
    ) -> None:
        if self._db is None or self._loading or not self._column_editable(target_col_name):
            return
        ref_id = get_editor_value(combo, ref_field)
        if ref_id is None:
            return
        target_class = ref_field.resolve_target(self._db.registry)
        obj = self._db.get(target_class, ref_id)
        if obj is None:
            return
        attr_name = ref_field.auto_fill or self._CONVENTION_PRICE
        val = getattr(obj, attr_name, None)
        if val is not None:
            set_editor_value(target_editor, target_field, val)

    def _auto_calc(
        self,
        qty_editor: QWidget,
        price_editor: QWidget,
        amt_editor: QWidget,
    ) -> None:
        """quantity x price = amount."""
        if self._loading or not self._column_editable(self._CONVENTION_AMOUNT):
            return
        from decimal import Decimal as PyDec

        qty = get_editor_value(qty_editor, self._tp.fields[self._CONVENTION_QTY])
        price = get_editor_value(price_editor, self._tp.fields[self._CONVENTION_PRICE])
        if qty is not None and price is not None:
            amount = PyDec(str(qty)) * PyDec(str(price))
            set_editor_value(amt_editor, self._tp.fields[self._CONVENTION_AMOUNT], amount)

    def _read_table(self) -> None:
        col_names = list(self._tp.fields.keys())
        for row_idx in range(self._table.rowCount()):
            if row_idx >= len(self._rows_data):
                self._rows_data.append({})
            row_data = self._rows_data[row_idx]
            for col_idx, name in enumerate(col_names):
                field = self._tp.fields[name]
                widget = self._table.cellWidget(row_idx, col_idx)
                if widget is not None and self._column_editable(name):
                    row_data[name] = get_editor_value(widget, field, preserve_unavailable=True)

    def _paste_columns(self) -> list[tuple[str, Field]]:
        return [
            (name, field) for name, field in self._tp.fields.items()
            if not field.read_only and self._column_readable(name) and self._column_editable(name)
        ]

    def _paste_rows_dialog(self) -> None:
        columns = ", ".join(field.display_name for _, field in self._paste_columns())
        text, accepted = QInputDialog.getMultiLineText(
            self, "Вставить строки", f"Вставьте ячейки без заголовков. Порядок колонок: {columns}",
        )
        if accepted:
            try:
                self._paste_rows(text)
            except (ValueError, csv.Error) as exc:
                show_ui_error(self, "Вставка строк", exc, warning=True)

    def _paste_rows(self, text: str) -> None:
        if self._db is None or not self.isEnabled():
            return
        columns = self._paste_columns()
        if not columns:
            return
        pasted = parse_tabular_rows(text, columns, self._db)
        if not pasted:
            return
        additions = [self._new_row_defaults() | values for values in pasted]
        self._read_table()
        start = len(self._rows_data)
        self._rows_data.extend(additions)
        self._loading = True
        self._rebuild_table()
        self._loading = False
        names = list(self._tp.fields)
        calculated = (self._CONVENTION_QTY, self._CONVENTION_PRICE, self._CONVENTION_AMOUNT)
        if all(name in names for name in calculated):
            for index, values in enumerate(pasted, start=start):
                if self._CONVENTION_AMOUNT not in values:
                    qty, price, amount = (self._table.cellWidget(index, names.index(name)) for name in calculated)
                    if qty is not None and price is not None and amount is not None:
                        self._auto_calc(qty, price, amount)
        self.focus_cell(start, columns[0][0])
        self.rows_changed.emit()

    def _new_row_defaults(self) -> dict[str, Any]:
        return {
            name: field.get_default()
            for name, field in self._tp.fields.items() if field.default is not None
        }

    def _add_row(self) -> None:
        if not self._can_add_rows():
            return
        self._read_table()
        self._rows_data.append(self._new_row_defaults())
        self._loading = True
        self._rebuild_table()
        self._loading = False
        row_idx = len(self._rows_data) - 1
        target_col = next(
            (
                name for name, field in self._tp.fields.items()
                if not field.read_only and self._column_readable(name) and self._column_editable(name)
            ),
            next(iter(self._tp.fields), None),
        )
        if target_col is not None and row_idx >= 0:
            self.focus_cell(row_idx, target_col)
        self.rows_changed.emit()

    def _find_active_row(self) -> int:
        current = self._table.currentRow()
        if 0 <= current < len(self._rows_data):
            return current
        focus = QApplication.focusWidget()
        if focus is not None:
            for r in range(self._table.rowCount()):
                for c in range(self._table.columnCount()):
                    cw = self._table.cellWidget(r, c)
                    if cw is not None and (cw is focus or cw.isAncestorOf(focus)):
                        return r
        return -1

    def _delete_row(self) -> None:
        if not self._can_remove_rows():
            return
        current = self._find_active_row()
        if 0 <= current < len(self._rows_data):
            self._read_table()
            del self._rows_data[current]
            self._loading = True
            self._rebuild_table()
            self._loading = False
            self.rows_changed.emit()
