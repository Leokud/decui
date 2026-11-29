"""Python source editor with syntax highlighting, LSP intelligence, diagnostics, and search/replace."""

from __future__ import annotations

import builtins
import io
import keyword
import re
import tokenize
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, QStringListModel, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QResizeEvent,
    QShortcut,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
)
from PySide6.QtWidgets import (
    QCompleter,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTextEdit,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

if TYPE_CHECKING:
    from decui.studio_lsp import LspCompletionItem, StudioLspBridge

_BUILTINS = frozenset(dir(builtins)) | {"self", "cls"}
_TOKENS = re.compile(
    r"""(?P<comment>\#.*)|(?P<triple>'''|"{3})|(?P<string>'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*")"""
    r"|(?P<decorator>@[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)"
    r"|(?P<word>\b[^\W\d]\w*\b)|(?P<number>\b\d[\w.]*)"
)
_QUOTES = {1: "'''", 2: '"' * 3}
_BLOCK_START = {
    "async", "class", "def", "if", "elif", "else", "for", "while", "try",
    "except", "finally", "with", "match", "case",
}
_AUTO_PAIRS = {"(": ")", "[": "]", "{": "}", '"': '"', "'": "'"}
_OPEN_BRACKETS = {"(": ")", "[": "]", "{": "}"}
_CLOSE_BRACKETS = {")": "(", "]": "[", "}": "{"}


@dataclass(frozen=True)
class EditorDiagnostic:
    line: int  # 0-based
    col: int
    end_line: int
    end_col: int
    severity: int  # 1=Error, 2=Warning, 3=Info, 4=Hint
    message: str


def _starts_suite(prefix: str) -> bool:
    stripped = prefix.lstrip()
    start = re.match(r"[a-z]+\b", stripped)
    if start is None or start.group() not in _BLOCK_START:
        return False
    try:
        tokens = [
            token for token in tokenize.generate_tokens(io.StringIO(stripped).readline)
            if token.type not in {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.ENDMARKER}
        ]
    except (tokenize.TokenError, SyntaxError):
        return False
    return bool(tokens and tokens[-1].type == tokenize.OP and tokens[-1].string == ":")


class _PythonHighlighter(QSyntaxHighlighter):
    _LIGHT_STYLES = (
        ("keyword", "#7045a2", False, False),
        ("string", "#17653e", False, False),
        ("comment", "#566577", False, True),
        ("number", "#92431d", False, False),
        ("decorator", "#0e7490", False, False),
        ("defname", "#1d4ed8", True, False),
        ("selfvar", "#b45309", False, True),
        ("builtin", "#0f766e", False, False),
    )
    _DARK_STYLES = (
        ("keyword", "#cf8e6d", False, False),
        ("string", "#6aab73", False, False),
        ("comment", "#7a7e85", False, True),
        ("number", "#2aacb8", False, False),
        ("decorator", "#b3ae60", False, False),
        ("defname", "#56a8f5", True, False),
        ("selfvar", "#c77dbb", False, True),
        ("builtin", "#8888c6", False, False),
    )

    def __init__(self, editor: QPlainTextEdit, theme: str = "light") -> None:
        super().__init__(editor.document())
        self._formats: dict[str, QTextCharFormat] = {}
        self.set_theme(theme)

    def set_theme(self, theme: str) -> None:
        styles = self._DARK_STYLES if theme == "dark" else self._LIGHT_STYLES
        self._formats.clear()
        for name, color, bold, italic in styles:
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            if bold:
                fmt.setFontWeight(QFont.Weight.Bold)
            if italic:
                fmt.setFontItalic(True)
            self._formats[name] = fmt
        self.rehighlight()

    def highlightBlock(self, text: str) -> None:
        non_bmp = any(ord(character) > 0xFFFF for character in text)

        def paint(start: int, end: int, style: str) -> None:
            # Qt uses UTF-16 offsets, while Python's positions count Unicode characters.
            if non_bmp:
                offset = len(text[:start].encode("utf-16-le", errors="surrogatepass")) // 2
                length = len(text[start:end].encode("utf-16-le", errors="surrogatepass")) // 2
            else:
                offset, length = start, end - start
            self.setFormat(offset, length, self._formats[style])

        self.setCurrentBlockState(0)
        pos = 0
        state = self.previousBlockState()
        if state in _QUOTES:
            closing = text.find(_QUOTES[state])
            if closing < 0:
                paint(0, len(text), "string")
                self.setCurrentBlockState(state)
                return
            pos = closing + 3
            paint(0, pos, "string")

        prev_word = ""
        while match := _TOKENS.search(text, pos):
            start, pos = match.span()
            style = match.lastgroup
            if style == "triple":
                quote = match.group()
                closing = text.find(quote, pos)
                if closing < 0:
                    paint(start, len(text), "string")
                    self.setCurrentBlockState(1 if quote == "'''" else 2)
                    return
                pos = closing + 3
                paint(0, pos, "string") if start == 0 else paint(start, pos, "string")
                prev_word = ""
            elif style in {"string", "comment", "number", "decorator"}:
                paint(start, pos, style)
                prev_word = ""
            elif style == "word":
                word = match.group()
                if keyword.iskeyword(word):
                    paint(start, pos, "keyword")
                    prev_word = word
                elif prev_word in {"def", "class"}:
                    paint(start, pos, "defname")
                    prev_word = ""
                elif word in {"self", "cls"}:
                    paint(start, pos, "selfvar")
                    prev_word = ""
                elif word in _BUILTINS:
                    paint(start, pos, "builtin")
                    prev_word = ""
                else:
                    prev_word = ""


class _LineNumberArea(QWidget):
    """Left gutter rendering line numbers and diagnostic markers for PythonEditor."""

    def __init__(self, editor: PythonEditor) -> None:
        super().__init__(editor)
        self._editor = editor

    def sizeHint(self) -> QSize:
        return QSize(self._editor._gutter_width(), 0)

    def paintEvent(self, event: QPaintEvent) -> None:
        self._editor._paint_line_numbers(event)


class _EditorFindBar(QWidget):
    """Compact overlay search & replace bar opened via Ctrl+F / Ctrl+H inside PythonEditor."""

    def __init__(self, editor: PythonEditor) -> None:
        super().__init__(editor)
        self._editor = editor
        self.setObjectName("editorFindBar")
        self.setStyleSheet(
            "QWidget#editorFindBar { background: #ffffff; border: 1px solid #cbd6e6; border-radius: 6px; }"
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 4, 6, 4)
        root.setSpacing(4)

        find_row = QHBoxLayout()
        find_row.setContentsMargins(0, 0, 0, 0)
        find_row.setSpacing(4)
        self.query = QLineEdit()
        self.query.setPlaceholderText("Найти в коде…")
        self.query.setMinimumWidth(160)
        self.query.returnPressed.connect(lambda: self._editor.find_text(self.query.text()))
        self.status = QLabel("")
        self.status.setStyleSheet("color: #65748a; font-size: 11px; padding: 0 4px;")
        prev_btn = QPushButton("↑")
        prev_btn.setFixedSize(26, 24)
        prev_btn.setProperty("compact", True)
        prev_btn.setToolTip("Предыдущее (Shift+F3)")
        prev_btn.clicked.connect(lambda: self._editor.find_text(self.query.text(), backward=True))
        next_btn = QPushButton("↓")
        next_btn.setFixedSize(26, 24)
        next_btn.setProperty("compact", True)
        next_btn.setToolTip("Следующее (F3)")
        next_btn.clicked.connect(lambda: self._editor.find_text(self.query.text()))
        close_btn = QPushButton("×")
        close_btn.setFixedSize(24, 24)
        close_btn.setProperty("compact", True)
        close_btn.setToolTip("Закрыть (Esc)")
        close_btn.clicked.connect(self.dismiss)
        find_row.addWidget(self.query)
        find_row.addWidget(self.status)
        find_row.addWidget(prev_btn)
        find_row.addWidget(next_btn)
        find_row.addWidget(close_btn)
        root.addLayout(find_row)

        self.replace_row = QWidget()
        rep_layout = QHBoxLayout(self.replace_row)
        rep_layout.setContentsMargins(0, 0, 0, 0)
        rep_layout.setSpacing(4)
        self.replacement = QLineEdit()
        self.replacement.setPlaceholderText("Заменить на…")
        self.replacement.setMinimumWidth(160)
        self.replacement.returnPressed.connect(lambda: self._editor.replace_next(self.query.text(), self.replacement.text()))
        rep_one = QPushButton("Заменить")
        rep_one.setProperty("compact", True)
        rep_one.clicked.connect(lambda: self._editor.replace_next(self.query.text(), self.replacement.text()))
        rep_all = QPushButton("Все")
        rep_all.setProperty("compact", True)
        rep_all.clicked.connect(lambda: self._editor.replace_all(self.query.text(), self.replacement.text()))
        rep_layout.addWidget(self.replacement)
        rep_layout.addWidget(rep_one)
        rep_layout.addWidget(rep_all)
        self.replace_row.hide()
        root.addWidget(self.replace_row)

        esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        esc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        esc.activated.connect(self.dismiss)
        self.set_theme("light")
        self.adjustSize()
        self.hide()

    def set_theme(self, theme: str) -> None:
        if theme == "dark":
            self.setStyleSheet(
                "QWidget#editorFindBar { background: #2b2d30; border: 1px solid #43454a; border-radius: 6px; }"
            )
            self.status.setStyleSheet("color: #9da0a8; font-size: 11px; padding: 0 4px;")
        else:
            self.setStyleSheet(
                "QWidget#editorFindBar { background: #ffffff; border: 1px solid #cbd6e6; border-radius: 6px; }"
            )
            self.status.setStyleSheet("color: #65748a; font-size: 11px; padding: 0 4px;")

    def dismiss(self) -> None:
        self.hide()
        self._editor.setFocus()


class _SignaturePopup(QLabel):
    """Floating call-signature helper popup triggered by ``(``, ``,``, or ``Ctrl+P``."""

    def __init__(self, editor: PythonEditor) -> None:
        super().__init__(editor, Qt.WindowType.ToolTip)
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setWordWrap(True)
        self.setMaximumWidth(520)
        self.set_theme("light")
        self.hide()

    def set_theme(self, theme: str) -> None:
        if theme == "dark":
            self.setStyleSheet(
                "QLabel { background: #2b2d30; color: #dfe1e5; border: 1px solid #4e5157; "
                "border-radius: 6px; padding: 6px 10px; font-family: monospace; font-size: 12px; }"
            )
        else:
            self.setStyleSheet(
                "QLabel { background: #ffffff; color: #172b46; border: 1px solid #cbd6e6; "
                "border-radius: 6px; padding: 6px 10px; font-family: monospace; font-size: 12px; }"
            )


_DEFAULT_COMPLETIONS = (
    "self", "db", "Database", "Decimal", "ROUND_HALF_UP", "datetime", "date", "time",
    "before_save", "after_save", "before_delete", "after_delete", "on_validate",
    "prepare_copy", "get_movements", "get_ledger_entries", "configure_app",
    "on_open", "on_field_changed", "on_table_changed", "on_before_save", "build_extra", "build",
    "get_latest", "get_balance", "get_ledger_balance", "get_records", "set_record",
    "Movement", "LedgerEntry", "Column", "Report", "QueryReport", "DateParam",
    "RefParam", "ChoiceParam", "StringParam", "IntegerParam", "BooleanParam",
    "Form", "FormRow", "FormColumn", "FormGroup", "FormTabs", "FormTab",
    "FormField", "FormTable", "FormButton", "FormLabel", "FormDivider",
    "EntityForm", "form_for",
    "db.get", "db.list", "db.filter", "db.save", "db.delete", "db.post", "db.unpost",
    "enable_reminders", "define_role", "ValueError", "PermissionError",
)


class PythonEditor(QPlainTextEdit):
    """IDE code editor with syntax highlighting, LSP completion/hover/signature/goto-def, diagnostics, and find/replace."""

    cursor_location_changed = Signal(int, int)  # 1-based line, 1-based col

    def __init__(self) -> None:
        super().__init__()
        self.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance("    "))
        self.setMouseTracking(True)
        self._theme = "light"
        self._selection_stack: list[tuple[int, int]] = []
        self._navigating_selection = False
        self._highlighter = _PythonHighlighter(self, self._theme)
        self._line_numbers = _LineNumberArea(self)
        self._find_bar = _EditorFindBar(self)
        self._sig_popup = _SignaturePopup(self)
        self._error_line: int | None = None
        self._diagnostics: list[EditorDiagnostic] = []
        self._project_words: list[str] = []
        self._lsp_details: dict[str, str] = {}
        self._bridge: StudioLspBridge | None = None
        self._lsp_location: str = ""
        self._lsp_entity_getter: Callable[[], str] = lambda: ""
        self._last_comp_req: int = -1
        self._last_comp_base: str = ""
        self._last_comp_force: bool = False
        self._last_hover_req: int = -1
        self._last_hover_pos: QPoint = QPoint()
        self._last_sig_req: int = -1
        self._last_def_req: int = -1
        self._on_definition: Callable[[object], None] | None = None

        self._completion_model = QStringListModel(list(_DEFAULT_COMPLETIONS), self)
        self._completer = QCompleter(self._completion_model, self)
        self._completer.setWidget(self)
        self._completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.activated.connect(self._insert_completion)
        self._completer.highlighted.connect(self._show_completion_detail)

        self.blockCountChanged.connect(self._update_gutter_margins)
        self.updateRequest.connect(self._update_gutter_area)
        self.cursorPositionChanged.connect(self._on_cursor_moved)
        self._update_gutter_margins(0)
        self._highlight_current_line()

        find_shortcut = QShortcut(QKeySequence.StandardKey.Find, self)
        find_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        find_shortcut.activated.connect(self.open_find)
        replace_shortcut = QShortcut(QKeySequence("Ctrl+H"), self)
        replace_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        replace_shortcut.activated.connect(lambda: self.open_find(replace=True))
        pycharm_replace_shortcut = QShortcut(QKeySequence("Ctrl+R"), self)
        pycharm_replace_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        pycharm_replace_shortcut.activated.connect(lambda: self.open_find(replace=True))
        goto_shortcut = QShortcut(QKeySequence("Ctrl+G"), self)
        goto_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        goto_shortcut.activated.connect(self.go_to_line)
        comment_shortcut = QShortcut(QKeySequence("Ctrl+/"), self)
        comment_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        comment_shortcut.activated.connect(self.toggle_comment)
        dup_shortcut = QShortcut(QKeySequence("Ctrl+D"), self)
        dup_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        dup_shortcut.activated.connect(self.duplicate_line)
        del_shortcut = QShortcut(QKeySequence("Ctrl+Y"), self)
        del_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        del_shortcut.activated.connect(self.delete_line)
        move_up_shortcut = QShortcut(QKeySequence("Alt+Shift+Up"), self)
        move_up_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        move_up_shortcut.activated.connect(lambda: self.move_line(-1))
        move_down_shortcut = QShortcut(QKeySequence("Alt+Shift+Down"), self)
        move_down_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        move_down_shortcut.activated.connect(lambda: self.move_line(1))
        ext_sel_shortcut = QShortcut(QKeySequence("Ctrl+W"), self)
        ext_sel_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        ext_sel_shortcut.activated.connect(self.extend_selection)
        shrink_sel_shortcut = QShortcut(QKeySequence("Ctrl+Shift+W"), self)
        shrink_sel_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shrink_sel_shortcut.activated.connect(self.shrink_selection)
        reformat_shortcut = QShortcut(QKeySequence("Ctrl+Alt+L"), self)
        reformat_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        reformat_shortcut.activated.connect(self.reformat_code)
        complete_shortcut = QShortcut(QKeySequence("Ctrl+Space"), self)
        complete_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        complete_shortcut.activated.connect(lambda: self.trigger_completion(force=True))
        sig_shortcut = QShortcut(QKeySequence("Ctrl+Shift+Space"), self)
        sig_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        sig_shortcut.activated.connect(self.trigger_signature_help)
        param_shortcut = QShortcut(QKeySequence("Ctrl+P"), self)
        param_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        param_shortcut.activated.connect(self.trigger_signature_help)
        quick_doc_shortcut = QShortcut(QKeySequence("Ctrl+Q"), self)
        quick_doc_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        quick_doc_shortcut.activated.connect(self.trigger_quick_doc)
        def_shortcut = QShortcut(QKeySequence(Qt.Key.Key_F12), self)
        def_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        def_shortcut.activated.connect(self.go_to_definition)
        pycharm_def_shortcut = QShortcut(QKeySequence("Ctrl+B"), self)
        pycharm_def_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        pycharm_def_shortcut.activated.connect(self.go_to_definition)
        next_diag_shortcut = QShortcut(QKeySequence(Qt.Key.Key_F2), self)
        next_diag_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        next_diag_shortcut.activated.connect(lambda: self.jump_to_diagnostic(forward=True))
        prev_diag_shortcut = QShortcut(QKeySequence("Shift+F2"), self)
        prev_diag_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        prev_diag_shortcut.activated.connect(lambda: self.jump_to_diagnostic(forward=False))
        next_shortcut = QShortcut(QKeySequence(Qt.Key.Key_F3), self)
        next_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        next_shortcut.activated.connect(lambda: self.find_text(self._find_bar.query.text()))
        prev_shortcut = QShortcut(QKeySequence("Shift+F3"), self)
        prev_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        prev_shortcut.activated.connect(lambda: self.find_text(self._find_bar.query.text(), backward=True))

    def set_theme(self, theme: str) -> None:
        """Apply 'dark' (PyCharm Darcula) or 'light' color scheme to editor, gutter, and popups."""
        self._theme = "dark" if theme == "dark" else "light"
        self._highlighter.set_theme(self._theme)
        self._find_bar.set_theme(self._theme)
        self._sig_popup.set_theme(self._theme)
        if self._theme == "dark":
            self.setStyleSheet(
                "QPlainTextEdit { background: #1e1f22; color: #bcbec4; border: 1px solid #393b40; "
                "border-radius: 5px; selection-background-color: #214283; selection-color: #ffffff; }"
                "QPlainTextEdit:focus { border-color: #3574f0; }"
            )
            self._completer.popup().setStyleSheet(
                "QAbstractItemView { background: #2b2d30; color: #dfe1e5; border: 1px solid #43454a; "
                "selection-background-color: #2e436e; selection-color: #ffffff; }"
            )
        else:
            self.setStyleSheet("")
            self._completer.popup().setStyleSheet("")
        self._highlight_current_line()

    def bind_lsp(
        self,
        bridge: StudioLspBridge,
        location: str,
        entity_getter: Callable[[], str] | None = None,
        on_definition: Callable[[object], None] | None = None,
    ) -> None:
        """Connect this editor to a shared StudioLspBridge."""
        self._bridge = bridge
        self._lsp_location = location
        self._lsp_entity_getter = entity_getter or (lambda: "")
        self._on_definition = on_definition
        bridge.completion_ready.connect(self._on_lsp_completions)
        bridge.hover_ready.connect(self._on_lsp_hover)
        bridge.signature_ready.connect(self._on_lsp_signature)
        bridge.definition_ready.connect(self._on_lsp_definition)

    def _gutter_width(self) -> int:
        digits = max(2, len(str(max(1, self.blockCount()))))
        return 20 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_gutter_margins(self, _count: int) -> None:
        self.setViewportMargins(self._gutter_width(), 0, 0, 0)

    def _update_gutter_area(self, rect: QRect, dy: int) -> None:
        if dy:
            self._line_numbers.scroll(0, dy)
        else:
            self._line_numbers.update(0, rect.y(), self._line_numbers.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_gutter_margins(0)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        cr = self.contentsRect()
        self._line_numbers.setGeometry(QRect(cr.left(), cr.top(), self._gutter_width(), cr.height()))
        self._position_find_bar()

    def _position_find_bar(self) -> None:
        if self._find_bar.isVisible():
            self._find_bar.adjustSize()
            vp = self.viewport().geometry()
            x = max(vp.left() + 8, vp.right() - self._find_bar.width() - 10)
            self._find_bar.move(x, vp.top() + 8)

    def _paint_line_numbers(self, event: QPaintEvent) -> None:
        dark = self._theme == "dark"
        painter = QPainter(self._line_numbers)
        painter.fillRect(event.rect(), QColor("#1e1f22" if dark else "#f0f4fa"))
        painter.setPen(QColor("#2b2d30" if dark else "#d6dfec"))
        painter.drawLine(self._line_numbers.width() - 1, event.rect().top(),
                         self._line_numbers.width() - 1, event.rect().bottom())

        diag_by_line: dict[int, int] = {}
        for d in self._diagnostics:
            prev = diag_by_line.get(d.line)
            if prev is None or d.severity < prev:
                diag_by_line[d.line] = d.severity

        block = self.firstVisibleBlock()
        block_number = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        current_line = self.textCursor().blockNumber()
        line_height = self.fontMetrics().height()

        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                is_current = block_number == current_line
                if dark:
                    painter.setPen(QColor("#a1a3ab" if is_current else "#4b5059"))
                else:
                    painter.setPen(QColor("#172b46" if is_current else "#7d8da3"))
                font = painter.font()
                font.setBold(is_current)
                painter.setFont(font)
                painter.drawText(
                    0, top, self._line_numbers.width() - 7, line_height,
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    str(block_number + 1),
                )
                sev = diag_by_line.get(block_number)
                if sev is not None:
                    painter.save()
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                    painter.setPen(Qt.PenStyle.NoPen)
                    err_c = "#f75464" if dark else "#dc2626"
                    warn_c = "#e0bb65" if dark else "#d97706"
                    painter.setBrush(QColor(err_c if sev == 1 else warn_c))
                    cy = top + line_height // 2
                    painter.drawEllipse(4, cy - 3, 6, 6)
                    painter.restore()
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            block_number += 1

    def set_error_line(self, line: int | None) -> None:
        """Highlight 1-based line number as an error, or clear when None."""
        self._error_line = line
        self._highlight_current_line()

    def set_diagnostics(self, diagnostics: list[EditorDiagnostic]) -> None:
        """Replace live LSP diagnostics displayed in this editor."""
        self._diagnostics = list(diagnostics)
        self._highlight_current_line()

    def set_completion_words(self, words: list[str]) -> None:
        """Update autocomplete suggestions with project-specific symbols."""
        self._project_words = list(dict.fromkeys([*_DEFAULT_COMPLETIONS, *keyword.kwlist, *words]))
        self._completion_model.setStringList(self._project_words)

    def _on_cursor_moved(self) -> None:
        if not self._navigating_selection:
            self._selection_stack.clear()
        cursor = self.textCursor()
        self.cursor_location_changed.emit(cursor.blockNumber() + 1, cursor.positionInBlock() + 1)
        self._highlight_current_line()

    def _matching_bracket_positions(self) -> tuple[int, int] | None:
        doc = self.document()
        pos = self.textCursor().position()
        total = doc.characterCount() - 1
        for candidate in (pos, pos - 1):
            if candidate < 0 or candidate >= total:
                continue
            ch = doc.characterAt(candidate)
            if ch in _OPEN_BRACKETS:
                target = _OPEN_BRACKETS[ch]
                depth = 1
                idx = candidate + 1
                while idx < total:
                    c = doc.characterAt(idx)
                    if c == ch:
                        depth += 1
                    elif c == target:
                        depth -= 1
                        if depth == 0:
                            return candidate, idx
                    idx += 1
            elif ch in _CLOSE_BRACKETS:
                target = _CLOSE_BRACKETS[ch]
                depth = 1
                idx = candidate - 1
                while idx >= 0:
                    c = doc.characterAt(idx)
                    if c == ch:
                        depth += 1
                    elif c == target:
                        depth -= 1
                        if depth == 0:
                            return candidate, idx
                    idx -= 1
        return None

    def _highlight_current_line(self) -> None:
        dark = self._theme == "dark"
        selections: list[QTextEdit.ExtraSelection] = []
        selection = QTextEdit.ExtraSelection()
        selection.format.setBackground(QColor("#26282e" if dark else "#eef4fc"))
        selection.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        selection.cursor = self.textCursor()
        selection.cursor.clearSelection()
        selections.append(selection)
        if self._error_line is not None and self._error_line >= 1:
            block = self.document().findBlockByNumber(self._error_line - 1)
            if block.isValid():
                err_sel = QTextEdit.ExtraSelection()
                err_sel.format.setBackground(QColor("#402929" if dark else "#fde8e8"))
                err_sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
                err_sel.cursor = QTextCursor(block)
                err_sel.cursor.clearSelection()
                selections.append(err_sel)
        for diag in self._diagnostics:
            start_block = self.document().findBlockByNumber(max(0, diag.line))
            end_block = self.document().findBlockByNumber(max(0, diag.end_line))
            if not start_block.isValid():
                continue
            if not end_block.isValid():
                end_block = start_block
            d_sel = QTextEdit.ExtraSelection()
            d_sel.format.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
            err_c = "#f75464" if dark else "#dc2626"
            warn_c = "#e0bb65" if dark else "#d97706"
            d_sel.format.setUnderlineColor(QColor(err_c if diag.severity == 1 else warn_c))
            cur = QTextCursor(start_block)
            s_off = min(max(0, diag.col), len(start_block.text()))
            cur.setPosition(start_block.position() + s_off)
            e_off = min(max(0, diag.end_col), len(end_block.text()))
            e_pos = end_block.position() + e_off
            if e_pos <= cur.position():
                e_pos = min(start_block.position() + len(start_block.text()), cur.position() + 1)
            cur.setPosition(e_pos, QTextCursor.MoveMode.KeepAnchor)
            d_sel.cursor = cur
            selections.append(d_sel)
        brackets = self._matching_bracket_positions()
        if brackets is not None:
            for pos in brackets:
                b_sel = QTextEdit.ExtraSelection()
                b_sel.format.setBackground(QColor("#3b514d" if dark else "#dbeafe"))
                cur = self.textCursor()
                cur.setPosition(pos)
                cur.setPosition(pos + 1, QTextCursor.MoveMode.KeepAnchor)
                b_sel.cursor = cur
                selections.append(b_sel)
        self.setExtraSelections(selections)
        self._line_numbers.update()

    def open_find(self, *, replace: bool = False) -> None:
        """Show the inline search (and optional replace) bar."""
        selected = self.textCursor().selectedText()
        if selected and "\u2029" not in selected and len(selected) <= 120:
            self._find_bar.query.setText(selected)
        self._find_bar.status.setText("")
        self._find_bar.replace_row.setVisible(replace and not self.isReadOnly())
        self._find_bar.show()
        self._position_find_bar()
        self._find_bar.query.selectAll()
        self._find_bar.query.setFocus()

    def find_text(self, query: str, *, backward: bool = False) -> bool:
        """Find next or previous occurrence of query and highlight it."""
        if not query:
            self._find_bar.status.setText("")
            return False
        flags = QTextDocument.FindFlag.FindBackward if backward else QTextDocument.FindFlag(0)
        found = self.find(query, flags)
        if not found:
            cursor = self.textCursor()
            cursor.movePosition(
                QTextCursor.MoveOperation.End if backward else QTextCursor.MoveOperation.Start
            )
            self.setTextCursor(cursor)
            found = self.find(query, flags)
        self._find_bar.status.setText("" if found else "Не найдено")
        return found

    def replace_next(self, query: str, replacement: str) -> bool:
        """Replace current match (or find next) when editor is writable."""
        if self.isReadOnly() or not query:
            return False
        cursor = self.textCursor()
        if cursor.hasSelection() and cursor.selectedText().casefold() == query.casefold():
            cursor.insertText(replacement)
            self.find_text(query)
            return True
        return self.find_text(query)

    def replace_all(self, query: str, replacement: str) -> int:
        """Replace all occurrences of query in the document."""
        if self.isReadOnly() or not query:
            return 0
        text = self.toPlainText()
        count = text.count(query)
        if count:
            cursor = self.textCursor()
            cursor.beginEditBlock()
            cursor.select(QTextCursor.SelectionType.Document)
            cursor.insertText(text.replace(query, replacement))
            cursor.endEditBlock()
        self._find_bar.status.setText(f"Замен: {count}" if count else "Не найдено")
        return count

    def go_to_line(self, line_number: int | None = None, col_number: int = 1) -> None:
        """Move cursor to the requested 1-based line (and optional 1-based column) number."""
        total = max(1, self.blockCount())
        if line_number is None:
            current = self.textCursor().blockNumber() + 1
            num, accepted = QInputDialog.getInt(self, "Перейти к строке", f"Номер строки (1–{total}):", current, 1, total)
            if not accepted:
                return
            line_number = num
        block = self.document().findBlockByNumber(max(0, min(line_number - 1, total - 1)))
        if block.isValid():
            cursor = QTextCursor(block)
            offset = max(0, min(col_number - 1, len(block.text())))
            if offset:
                cursor.movePosition(QTextCursor.MoveOperation.Right, n=offset)
            self.setTextCursor(cursor)
            self.centerCursor()
            self.setFocus()

    def toggle_comment(self) -> None:
        """Toggle Python `# ` comments across the current line or selected block."""
        if self.isReadOnly():
            return
        cursor = self.textCursor()
        doc = self.document()
        start = doc.findBlock(cursor.selectionStart()).blockNumber()
        end_pos = cursor.selectionEnd()
        end_block = doc.findBlock(end_pos)
        if end_pos > end_block.position() or start == end_block.blockNumber():
            end = end_block.blockNumber()
        else:
            end = max(start, end_block.blockNumber() - 1)
        blocks = [doc.findBlockByNumber(n) for n in range(start, end + 1)]
        non_empty = [b.text() for b in blocks if b.text().strip()]
        uncomment = bool(non_empty) and all(t.lstrip().startswith("#") for t in non_empty)
        cursor.beginEditBlock()
        try:
            for block in blocks:
                text = block.text()
                if not text.strip():
                    continue
                lc = QTextCursor(block)
                indent_len = len(text) - len(text.lstrip(" \t"))
                lc.movePosition(QTextCursor.MoveOperation.Right, n=indent_len)
                if uncomment:
                    rest = text[indent_len:]
                    remove = 2 if rest.startswith("# ") else (1 if rest.startswith("#") else 0)
                    if remove:
                        lc.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, remove)
                        lc.removeSelectedText()
                else:
                    lc.insertText("# ")
        finally:
            cursor.endEditBlock()

    def _selected_block_range(self) -> tuple[int, int]:
        cursor = self.textCursor()
        doc = self.document()
        start = doc.findBlock(cursor.selectionStart()).blockNumber()
        end_pos = cursor.selectionEnd()
        end_block = doc.findBlock(end_pos)
        if end_pos > end_block.position() or start == end_block.blockNumber():
            end = end_block.blockNumber()
        else:
            end = max(start, end_block.blockNumber() - 1)
        return start, end

    def duplicate_line(self) -> None:
        """Duplicate the current line or selected lines (PyCharm Ctrl+D)."""
        if self.isReadOnly():
            return
        cursor = self.textCursor()
        doc = self.document()
        if cursor.hasSelection() and "\u2029" not in cursor.selectedText():
            text = cursor.selectedText()
            end_pos = cursor.selectionEnd()
            cursor.setPosition(end_pos)
            cursor.insertText(text)
            cursor.setPosition(end_pos)
            cursor.setPosition(end_pos + len(text), QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(cursor)
            return
        start, end = self._selected_block_range()
        lines = [doc.findBlockByNumber(n).text() for n in range(start, end + 1)]
        last_block = doc.findBlockByNumber(end)
        insert_cursor = QTextCursor(last_block)
        insert_cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        insert_cursor.beginEditBlock()
        insert_cursor.insertText("\n" + "\n".join(lines))
        insert_cursor.endEditBlock()
        self.setTextCursor(insert_cursor)

    def delete_line(self) -> None:
        """Delete the current line or all lines intersecting the selection (PyCharm Ctrl+Y)."""
        if self.isReadOnly():
            return
        doc = self.document()
        start, end = self._selected_block_range()
        first_block = doc.findBlockByNumber(start)
        last_block = doc.findBlockByNumber(end)
        cursor = QTextCursor(first_block)
        if last_block.next().isValid():
            cursor.setPosition(last_block.next().position(), QTextCursor.MoveMode.KeepAnchor)
        else:
            cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            if first_block.previous().isValid():
                cursor.setPosition(first_block.position() - 1)
                cursor.setPosition(last_block.position() + len(last_block.text()), QTextCursor.MoveMode.KeepAnchor)
        cursor.beginEditBlock()
        cursor.removeSelectedText()
        cursor.endEditBlock()
        self.setTextCursor(cursor)

    def move_line(self, delta: int) -> None:
        """Move current line or selected line block up/down (PyCharm Alt+Shift+Up/Down)."""
        if self.isReadOnly() or delta == 0:
            return
        doc = self.document()
        start, end = self._selected_block_range()
        total = doc.blockCount()
        step = -1 if delta < 0 else 1
        if (step < 0 and start == 0) or (step > 0 and end >= total - 1):
            return
        all_lines = [doc.findBlockByNumber(n).text() for n in range(total)]
        moving = all_lines[start:end + 1]
        del all_lines[start:end + 1]
        new_start = start + step
        all_lines[new_start:new_start] = moving
        col_offset = self.textCursor().positionInBlock()
        cursor = QTextCursor(doc)
        cursor.beginEditBlock()
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.insertText("\n".join(all_lines))
        cursor.endEditBlock()
        target_block = doc.findBlockByNumber(new_start)
        if target_block.isValid():
            c = QTextCursor(target_block)
            if start == end:
                c.movePosition(QTextCursor.MoveOperation.Right, n=min(col_offset, len(target_block.text())))
            else:
                end_block = doc.findBlockByNumber(new_start + len(moving) - 1)
                if end_block.isValid():
                    c.setPosition(end_block.position() + len(end_block.text()), QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(c)

    def extend_selection(self) -> None:
        """Expand selection incrementally: word -> full line -> document (PyCharm Ctrl+W)."""
        cursor = self.textCursor()
        cur_pair = (cursor.anchor(), cursor.position())
        start = cursor.selectionStart()
        end = cursor.selectionEnd()
        doc = self.document()
        total_len = max(0, doc.characterCount() - 1)
        next_cursor = QTextCursor(cursor)
        if not cursor.hasSelection():
            next_cursor.select(QTextCursor.SelectionType.WordUnderCursor)
        elif start > cursor.block().position() or end < cursor.block().position() + len(cursor.block().text()):
            b = doc.findBlock(start)
            e = doc.findBlock(end)
            next_cursor.setPosition(b.position())
            next_cursor.setPosition(e.position() + len(e.text()), QTextCursor.MoveMode.KeepAnchor)
        elif start > 0 or end < total_len:
            next_cursor.select(QTextCursor.SelectionType.Document)
        if (next_cursor.anchor(), next_cursor.position()) != cur_pair:
            self._selection_stack.append(cur_pair)
            self._navigating_selection = True
            try:
                self.setTextCursor(next_cursor)
            finally:
                self._navigating_selection = False

    def shrink_selection(self) -> None:
        """Restore the previous selection from Ctrl+W history (PyCharm Ctrl+Shift+W)."""
        if not self._selection_stack:
            return
        anchor, pos = self._selection_stack.pop()
        cursor = self.textCursor()
        cursor.setPosition(anchor)
        cursor.setPosition(pos, QTextCursor.MoveMode.KeepAnchor)
        self._navigating_selection = True
        try:
            self.setTextCursor(cursor)
        finally:
            self._navigating_selection = False

    def reformat_code(self) -> None:
        """Normalize trailing spaces, tabs to 4 spaces, and excess blank lines (PyCharm Ctrl+Alt+L)."""
        if self.isReadOnly():
            return
        raw_lines = self.toPlainText().splitlines()
        formatted: list[str] = []
        blank_run = 0
        for line in raw_lines:
            cleaned = line.rstrip().replace("\t", "    ")
            if not cleaned:
                blank_run += 1
                if blank_run <= 2:
                    formatted.append("")
            else:
                blank_run = 0
                formatted.append(cleaned)
        while formatted and not formatted[-1]:
            formatted.pop()
        new_text = "\n".join(formatted) + ("\n" if formatted else "")
        if new_text == self.toPlainText():
            return
        pos = self.textCursor().position()
        cursor = self.textCursor()
        cursor.beginEditBlock()
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.insertText(new_text)
        cursor.endEditBlock()
        cursor.setPosition(min(pos, max(0, self.document().characterCount() - 1)))
        self.setTextCursor(cursor)

    def jump_to_diagnostic(self, *, forward: bool = True) -> bool:
        """Jump to the next or previous diagnostic in this editor (PyCharm F2 / Shift+F2)."""
        if not self._diagnostics:
            return False
        ordered = sorted(self._diagnostics, key=lambda d: (d.line, d.col))
        cur = self.textCursor()
        pos_key = (cur.blockNumber(), cur.positionInBlock())
        target: EditorDiagnostic | None = None
        if forward:
            for d in ordered:
                if (d.line, d.col) > pos_key:
                    target = d
                    break
            if target is None:
                target = ordered[0]
        else:
            for d in reversed(ordered):
                if (d.line, d.col) < pos_key:
                    target = d
                    break
            if target is None:
                target = ordered[-1]
        self.go_to_line(target.line + 1, target.col + 1)
        g_pos = self.viewport().mapToGlobal(self.cursorRect().bottomLeft())
        QToolTip.showText(g_pos, target.message, self)
        return True

    def trigger_quick_doc(self) -> None:
        """Request LSP hover documentation at the current text cursor (PyCharm Ctrl+Q)."""
        cursor = self.textCursor()
        line_0 = cursor.blockNumber()
        col_0 = cursor.positionInBlock()
        g_pos = self.viewport().mapToGlobal(self.cursorRect().bottomLeft())
        matches = [
            d.message for d in self._diagnostics
            if d.line <= line_0 <= d.end_line
            and (line_0 > d.line or col_0 >= max(0, d.col - 1))
            and (line_0 < d.end_line or col_0 <= d.end_col + 1)
        ]
        if matches:
            QToolTip.showText(g_pos, "\n".join(matches), self)
            return
        if self._bridge is not None and self._bridge.is_ready:
            self._last_hover_pos = g_pos
            self._last_hover_req = self._bridge.request_hover(
                self._lsp_location, self._lsp_entity_getter(), line_0, col_0,
            )

    def _completion_prefix(self) -> str:
        cursor = self.textCursor()
        line = cursor.block().text()[:cursor.positionInBlock()]
        match = re.search(r"([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?)$", line)
        if match:
            return match.group(1)
        dot_match = re.search(r"([A-Za-z_]\w*\.)$", line)
        return dot_match.group(1) if dot_match else ""

    def _insert_completion(self, completion: str) -> None:
        prefix = self._completion_prefix()
        cursor = self.textCursor()
        if prefix:
            cursor.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.KeepAnchor, len(prefix))
        cursor.insertText(completion)
        self.setTextCursor(cursor)

    def _show_completion_detail(self, text: str) -> None:
        detail = self._lsp_details.get(text)
        if detail and self._completer.popup().isVisible():
            rect = self._completer.popup().geometry()
            QToolTip.showText(QPoint(rect.right() + 6, rect.top()), detail, self._completer.popup())

    def trigger_completion(self, *, force: bool = False) -> None:
        if self.isReadOnly():
            return
        prefix = self._completion_prefix()
        if not force and len(prefix) < 2 and not prefix.endswith("."):
            self._completer.popup().hide()
            return
        if self._bridge is not None and self._bridge.is_ready:
            cursor = self.textCursor()
            self._last_comp_base = prefix.rpartition(".")[0] if "." in prefix else ""
            self._last_comp_force = force
            self._last_comp_req = self._bridge.request_completion(
                self._lsp_location, self._lsp_entity_getter(),
                cursor.blockNumber(), cursor.positionInBlock(),
            )
        self._show_completion_popup(prefix)

    def _show_completion_popup(self, prefix: str) -> None:
        self._completer.setCompletionPrefix(prefix)
        if self._completer.completionCount() == 0:
            self._completer.popup().hide()
            return
        self._completer.popup().setCurrentIndex(self._completer.completionModel().index(0, 0))
        rect = self.cursorRect()
        rect.setWidth(max(240, self._completer.popup().sizeHintForColumn(0) + 28))
        self._completer.complete(rect)

    def _on_lsp_completions(self, req_id: int, items: list[LspCompletionItem]) -> None:
        if req_id != self._last_comp_req or not self.hasFocus():
            return
        base = self._last_comp_base
        lsp_words: list[str] = []
        self._lsp_details.clear()
        for item in sorted(items, key=lambda i: (i.sort_text or i.label).lower()):
            raw = item.insert_text or item.label
            word = f"{base}.{raw}" if base and "." not in raw else raw
            lsp_words.append(word)
            detail_parts = [p for p in (item.detail, item.documentation) if p]
            if detail_parts:
                self._lsp_details[word] = "\n".join(detail_parts)[:360]
        base_pool = self._project_words or list(_DEFAULT_COMPLETIONS)
        merged = list(dict.fromkeys([*lsp_words, *base_pool]))
        self._completion_model.setStringList(merged)
        prefix = self._completion_prefix()
        if self._last_comp_force or len(prefix) >= 2 or prefix.endswith("."):
            self._show_completion_popup(prefix)

    def trigger_signature_help(self) -> None:
        if self._bridge is None or not self._bridge.is_ready:
            return
        cursor = self.textCursor()
        self._last_sig_req = self._bridge.request_signature(
            self._lsp_location, self._lsp_entity_getter(),
            cursor.blockNumber(), cursor.positionInBlock(),
        )

    def _on_lsp_signature(self, req_id: int, payload: dict[str, Any]) -> None:
        if req_id != self._last_sig_req or not self.hasFocus():
            return
        signatures = payload.get("signatures") or []
        if not signatures:
            self._sig_popup.hide()
            return
        active_sig = int(payload.get("activeSignature", 0) or 0)
        sig = signatures[min(active_sig, len(signatures) - 1)]
        label = str(sig.get("label", ""))
        if not label:
            self._sig_popup.hide()
            return
        active_param = int(payload.get("activeParameter", sig.get("activeParameter", 0)) or 0)
        params = sig.get("parameters") or []
        import html as _html
        rendered = _html.escape(label)
        if 0 <= active_param < len(params):
            p_lbl = params[active_param].get("label", "")
            if isinstance(p_lbl, str) and p_lbl:
                esc_p = _html.escape(p_lbl)
                accent = "#6ea8fe" if self._theme == "dark" else "#1d4ed8"
                rendered = rendered.replace(esc_p, f"<b style='color:{accent}'>{esc_p}</b>", 1)
        self._sig_popup.setText(rendered)
        self._sig_popup.adjustSize()
        pos = self.viewport().mapToGlobal(self.cursorRect().topLeft())
        self._sig_popup.move(pos.x(), pos.y() - self._sig_popup.height() - 6)
        self._sig_popup.show()

    def go_to_definition(self) -> None:
        if self._bridge is None or not self._bridge.is_ready:
            return
        cursor = self.textCursor()
        self._last_def_req = self._bridge.request_definition(
            self._lsp_location, self._lsp_entity_getter(),
            cursor.blockNumber(), cursor.positionInBlock(),
        )

    def _on_lsp_definition(self, req_id: int, locations: list[Any]) -> None:
        if req_id != self._last_def_req or not locations:
            return
        target = locations[0]
        if self._on_definition is not None:
            self._on_definition(target)

    def _on_lsp_hover(self, req_id: int, text: str) -> None:
        if req_id != self._last_hover_req or not text:
            return
        QToolTip.showText(self._last_hover_pos, text[:800], self)

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ToolTip and hasattr(event, "pos"):
            help_ev = event  # type: ignore[assignment]
            vp_pos = self.viewport().mapFrom(self, help_ev.pos())  # type: ignore[attr-defined]
            cursor = self.cursorForPosition(vp_pos)
            line_0 = cursor.blockNumber()
            col_0 = cursor.positionInBlock()
            matches = [
                d.message for d in self._diagnostics
                if d.line <= line_0 <= d.end_line
                and (line_0 > d.line or col_0 >= max(0, d.col - 1))
                and (line_0 < d.end_line or col_0 <= d.end_col + 1)
            ]
            global_pos = help_ev.globalPos()  # type: ignore[attr-defined]
            if matches:
                QToolTip.showText(global_pos, "\n".join(matches), self)
                return True
            if self._bridge is not None and self._bridge.is_ready:
                self._last_hover_pos = global_pos
                self._last_hover_req = self._bridge.request_hover(
                    self._lsp_location, self._lsp_entity_getter(), line_0, col_0,
                )
        return super().event(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        super().mousePressEvent(event)
        if (event.modifiers() & Qt.KeyboardModifier.ControlModifier) and event.button() == Qt.MouseButton.LeftButton:
            self.go_to_definition()

    def _indent_selection(self, *, dedent: bool) -> None:
        cursor = self.textCursor()
        doc = self.document()
        start = doc.findBlock(cursor.selectionStart()).blockNumber()
        end_pos = cursor.selectionEnd()
        end_block = doc.findBlock(end_pos)
        if end_pos > end_block.position() or start == end_block.blockNumber():
            end = end_block.blockNumber()
        else:
            end = max(start, end_block.blockNumber() - 1)

        cursor.beginEditBlock()
        try:
            for block_num in range(start, end + 1):
                block = doc.findBlockByNumber(block_num)
                if not block.isValid():
                    continue
                line_cursor = QTextCursor(block)
                if dedent:
                    text = block.text()
                    remove = min(4, len(text) - len(text.lstrip(" ")))
                    if remove == 0 and text.startswith("\t"):
                        remove = 1
                    if remove > 0:
                        line_cursor.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, remove)
                        line_cursor.removeSelectedText()
                else:
                    line_cursor.insertText("    ")
        finally:
            cursor.endEditBlock()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self._completer.popup().isVisible():
            if event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return, Qt.Key.Key_Tab):
                completion = self._completer.currentCompletion()
                if completion:
                    self._insert_completion(completion)
                self._completer.popup().hide()
                return
            if event.key() == Qt.Key.Key_Escape:
                self._completer.popup().hide()
                return
        key = event.key()
        modifiers = event.modifiers()
        if not self.isReadOnly():
            if key == Qt.Key.Key_Escape:
                self._sig_popup.hide()
            if key == Qt.Key.Key_Backtab:
                self._indent_selection(dedent=True)
                return
            if key == Qt.Key.Key_Tab and modifiers in {Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier}:
                cursor = self.textCursor()
                if cursor.hasSelection():
                    self._indent_selection(dedent=False)
                else:
                    cursor.insertText(" " * (4 - cursor.positionInBlock() % 4))
                    self.setTextCursor(cursor)
                return
            if modifiers in {Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier, Qt.KeyboardModifier.ShiftModifier}:
                if key in {Qt.Key.Key_Enter, Qt.Key.Key_Return}:
                    self._sig_popup.hide()
                    cursor = self.textCursor()
                    if modifiers == Qt.KeyboardModifier.ShiftModifier:
                        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                    prefix = QTextCursor(cursor)
                    prefix.setPosition(cursor.selectionStart())
                    prefix.movePosition(QTextCursor.MoveOperation.StartOfBlock, QTextCursor.MoveMode.KeepAnchor)
                    before = prefix.selectedText()
                    indent = before[:len(before) - len(before.lstrip(" \t"))]
                    cursor.insertText("\n" + indent + ("    " if _starts_suite(before) else ""))
                    self.setTextCursor(cursor)
                    return
                typed = event.text()
                cursor = self.textCursor()
                if not cursor.hasSelection() and typed:
                    block_text = cursor.block().text()
                    pos_in = cursor.positionInBlock()
                    next_ch = block_text[pos_in] if pos_in < len(block_text) else ""
                    prev_ch = block_text[pos_in - 1] if pos_in > 0 else ""
                    if key == Qt.Key.Key_Backspace and prev_ch in _AUTO_PAIRS and next_ch == _AUTO_PAIRS[prev_ch]:
                        cursor.deletePreviousChar()
                        cursor.deleteChar()
                        self.setTextCursor(cursor)
                        return
                    if typed in _AUTO_PAIRS.values() and next_ch == typed:
                        cursor.movePosition(QTextCursor.MoveOperation.Right)
                        self.setTextCursor(cursor)
                        if typed == ")":
                            self._sig_popup.hide()
                        return
                    if typed in _AUTO_PAIRS and (not next_ch or next_ch.isspace() or next_ch in ")]},:"):
                        if typed not in ("'", '"') or not (prev_ch.isalnum() or prev_ch == "_"):
                            cursor.insertText(typed + _AUTO_PAIRS[typed])
                            cursor.movePosition(QTextCursor.MoveOperation.Left)
                            self.setTextCursor(cursor)
                            if typed == "(":
                                self.trigger_signature_help()
                            return
        super().keyPressEvent(event)
        if not self.isReadOnly() and event.text() and (event.text().isalnum() or event.text() in "._"):
            self.trigger_completion(force=False)
        elif not self.isReadOnly() and event.text() in ("(", ","):
            self.trigger_signature_help()
        elif not self.isReadOnly() and event.text() == ")":
            self._sig_popup.hide()
        elif self._completer.popup().isVisible() and event.key() == Qt.Key.Key_Backspace:
            self.trigger_completion(force=False)
        elif not event.text() and event.key() not in (Qt.Key.Key_Shift, Qt.Key.Key_Control, Qt.Key.Key_Alt):
            self._completer.popup().hide()
