"""Styles shared by the generated desktop views and DECUI Studio IDE themes."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QPalette
from PySide6.QtWidgets import QWidget

_UI_DIR = Path(__file__).resolve().parent.as_posix()


def _input_controls_qss(
    *,
    variant: str,
    radius: int,
    hover_border: str,
    focus_border: str,
    sep: str,
    btn_hover: str,
    btn_pressed: str,
    disabled_bg: str,
    disabled_border: str,
    disabled_fg: str,
    popup_bg: str,
    popup_fg: str,
    popup_border: str,
    item_hover_bg: str,
    sel_bg: str,
    sel_fg: str,
) -> str:
    """Build QComboBox, QAbstractSpinBox, and QDate(Time)Edit dropdown/arrow QSS."""
    inner_radius = max(1, radius - 1)
    return f"""
QComboBox, QAbstractSpinBox {{
    padding-right: 26px;
}}
QComboBox:hover, QAbstractSpinBox:hover {{
    border-color: {hover_border};
}}
QComboBox:on, QDateEdit:on, QDateTimeEdit:on {{
    border-color: {focus_border};
}}
QComboBox:disabled, QAbstractSpinBox:disabled {{
    background: {disabled_bg};
    border-color: {disabled_border};
    color: {disabled_fg};
}}
QComboBox::drop-down, QDateEdit::drop-down, QDateTimeEdit::drop-down {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 24px;
    border: none;
    border-left: 1px solid {sep};
    border-top-right-radius: {inner_radius}px;
    border-bottom-right-radius: {inner_radius}px;
    background: transparent;
}}
QComboBox::drop-down:hover, QDateEdit::drop-down:hover, QDateTimeEdit::drop-down:hover {{
    background: {btn_hover};
}}
QComboBox::drop-down:on, QComboBox::drop-down:pressed,
QDateEdit::drop-down:on, QDateEdit::drop-down:pressed,
QDateTimeEdit::drop-down:on, QDateTimeEdit::drop-down:pressed {{
    background: {btn_pressed};
}}
QComboBox::drop-down:disabled, QDateEdit::drop-down:disabled, QDateTimeEdit::drop-down:disabled {{
    background: transparent;
}}
QComboBox::down-arrow, QDateEdit::down-arrow, QDateTimeEdit::down-arrow {{
    image: url({_UI_DIR}/arrow_down_{variant}.svg);
    width: 12px;
    height: 12px;
}}
QComboBox::down-arrow:hover, QComboBox::down-arrow:on,
QDateEdit::down-arrow:hover, QDateEdit::down-arrow:on,
QDateTimeEdit::down-arrow:hover, QDateTimeEdit::down-arrow:on {{
    image: url({_UI_DIR}/arrow_down_{variant}_hover.svg);
}}
QComboBox::down-arrow:disabled, QDateEdit::down-arrow:disabled, QDateTimeEdit::down-arrow:disabled {{
    image: url({_UI_DIR}/arrow_down_{variant}_disabled.svg);
}}
QComboBox QAbstractItemView {{
    background: {popup_bg};
    color: {popup_fg};
    border: 1px solid {popup_border};
    border-radius: {radius}px;
    padding: 3px;
    outline: 0;
    selection-background-color: {sel_bg};
    selection-color: {sel_fg};
}}
QComboBox QAbstractItemView::item {{
    min-height: 24px;
    padding: 3px 8px;
    border-radius: 4px;
}}
QComboBox QAbstractItemView::item:hover {{
    background: {item_hover_bg};
}}
QAbstractSpinBox::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 22px;
    border: none;
    border-left: 1px solid {sep};
    border-bottom: 1px solid {sep};
    border-top-right-radius: {inner_radius}px;
    background: transparent;
}}
QAbstractSpinBox::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 22px;
    border: none;
    border-left: 1px solid {sep};
    border-bottom-right-radius: {inner_radius}px;
    background: transparent;
}}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{
    background: {btn_hover};
}}
QAbstractSpinBox::up-button:pressed, QAbstractSpinBox::down-button:pressed {{
    background: {btn_pressed};
}}
QAbstractSpinBox::up-button:disabled, QAbstractSpinBox::up-button:off,
QAbstractSpinBox::down-button:disabled, QAbstractSpinBox::down-button:off {{
    background: transparent;
}}
QAbstractSpinBox::up-arrow {{
    image: url({_UI_DIR}/arrow_up_{variant}.svg);
    width: 10px;
    height: 10px;
}}
QAbstractSpinBox::up-arrow:hover {{
    image: url({_UI_DIR}/arrow_up_{variant}_hover.svg);
}}
QAbstractSpinBox::up-arrow:disabled, QAbstractSpinBox::up-arrow:off {{
    image: url({_UI_DIR}/arrow_up_{variant}_disabled.svg);
}}
QAbstractSpinBox::down-arrow {{
    image: url({_UI_DIR}/arrow_down_{variant}.svg);
    width: 10px;
    height: 10px;
}}
QAbstractSpinBox::down-arrow:hover {{
    image: url({_UI_DIR}/arrow_down_{variant}_hover.svg);
}}
QAbstractSpinBox::down-arrow:disabled, QAbstractSpinBox::down-arrow:off {{
    image: url({_UI_DIR}/arrow_down_{variant}_disabled.svg);
}}
"""


_LIGHT_CONTROLS_QSS = _input_controls_qss(
    variant="light",
    radius=6,
    hover_border="#7b9ecf",
    focus_border="#2563ae",
    sep="#e2e8f2",
    btn_hover="#ebf2fd",
    btn_pressed="#dce9fa",
    disabled_bg="#eef1f6",
    disabled_border="#dce3ed",
    disabled_fg="#65748a",
    popup_bg="#ffffff",
    popup_fg="#172b46",
    popup_border="#cbd6e6",
    item_hover_bg="#ebf2fd",
    sel_bg="#d6e8ff",
    sel_fg="#142945",
)

_DARK_CONTROLS_QSS = _input_controls_qss(
    variant="dark",
    radius=5,
    hover_border="#6b7078",
    focus_border="#3574f0",
    sep="#323438",
    btn_hover="#323438",
    btn_pressed="#2e3035",
    disabled_bg="#26282e",
    disabled_border="#393b40",
    disabled_fg="#6f737a",
    popup_bg="#2b2d30",
    popup_fg="#dfe1e5",
    popup_border="#43454a",
    item_hover_bg="#323438",
    sel_bg="#2e436e",
    sel_fg="#ffffff",
)

DESKTOP_STYLE = """
QMainWindow, QDialog, QScrollArea > QWidget > QWidget {
    background: #f5f7fb;
    color: #172b46;
}
QMainWindow QWidget, QDialog QWidget { color: #172b46; }
QLabel[heading="true"] { font-size: 22px; font-weight: 700; }
QLabel[sectionTitle="true"] { font-size: 13px; font-weight: 700; color: #243c5d; }
QLabel[muted="true"] { color: #566577; font-size: 12px; }
QLabel[badge="true"] {
    background: #e8f0fc;
    color: #194d90;
    border: 1px solid #c3d6f2;
    border-radius: 10px;
    padding: 2px 9px;
    font-size: 12px;
    font-weight: 600;
}
QLabel[badgeKind="doc"] {
    background: #e6f4f1;
    color: #126155;
    border: 1px solid #b8dfd8;
    border-radius: 10px;
    padding: 2px 9px;
    font-size: 12px;
    font-weight: 600;
}
QGroupBox {
    background: #ffffff;
    border: 1px solid #d6dfec;
    border-radius: 8px;
    margin-top: 14px;
    padding: 14px 10px 10px 10px;
    font-weight: 600;
    color: #243c5d;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
}
QFrame[panel="true"], QWidget[card="true"] {
    background: #ffffff;
    border: 1px solid #d6dfec;
    border-radius: 8px;
}
QFrame[stepChip="true"] {
    background: #ffffff;
    border: 1px solid #cbd6e6;
    border-radius: 7px;
}
QLabel[statusPill="ok"] {
    background: #e6f4f1;
    color: #126155;
    border: 1px solid #b8dfd8;
    border-radius: 9px;
    padding: 1px 8px;
    font-size: 11px;
    font-weight: 600;
}
QLabel[statusPill="warn"] {
    background: #fff6de;
    color: #7c580b;
    border: 1px solid #e5c77e;
    border-radius: 9px;
    padding: 1px 8px;
    font-size: 11px;
    font-weight: 600;
}
QLabel[statusPill="off"] {
    background: #eaf0f8;
    color: #566577;
    border: 1px solid #cbd6e6;
    border-radius: 9px;
    padding: 1px 8px;
    font-size: 11px;
}
QFrame[banner="true"] {
    background: #edf4ff;
    border: 1px solid #c3d6f2;
    border-radius: 8px;
}
QFrame[divider="true"] {
    background: #d6dfec;
}
QPushButton {
    background: #ffffff;
    border: 1px solid #cbd6e6;
    border-radius: 7px;
    padding: 6px 12px;
    min-height: 19px;
}
QPushButton[compact="true"] { padding-left: 6px; padding-right: 6px; }
QPushButton[tool="true"] {
    background: #f5f7fb;
    border: 1px solid #d6dfec;
    padding: 5px 7px;
}
QPushButton[saveDirty="true"] {
    background: #ebf2fd;
    border: 1px solid #2563ae;
    color: #163761;
    font-weight: 600;
}
QPushButton[navActive="true"] {
    background: #e6effc;
    border: 1px solid #7b9ecf;
    color: #163761;
    font-weight: 600;
}
QPushButton[danger="true"]:hover {
    background: #fdecec;
    border-color: #e07c7c;
    color: #9e2222;
}
QPushButton:hover { background: #ebf2fd; border-color: #7b9ecf; }
QPushButton:pressed { background: #dce9fa; }
QPushButton:focus { border-color: #2563ae; }
QPushButton[primary="true"] {
    background: #225da6;
    border-color: #225da6;
    color: white;
    font-weight: 600;
}
QPushButton[primary="true"]:hover { background: #194d90; }
QPushButton[primary="true"]:pressed { background: #153c70; }
QPushButton[primary="true"]:focus { border-color: #0b2649; }
QPushButton:disabled { background: #eef1f6; border-color: #dce3ed; color: #65748a; }
QTabWidget::pane {
    border: 1px solid #d6dfec;
    border-radius: 6px;
    background: #f5f7fb;
}
QTabBar::tab {
    background: #eaf0f8;
    color: #4a5d75;
    border: none;
    border-bottom: 2px solid transparent;
    padding: 7px 12px;
    margin-right: 2px;
    border-top-left-radius: 5px;
    border-top-right-radius: 5px;
}
QTabBar::tab:hover { color: #172b46; background: #dfe8f5; }
QTabBar::tab:selected {
    color: #163761;
    background: #ffffff;
    border-bottom: 2px solid #225da6;
    font-weight: 600;
}
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QAbstractSpinBox {
    background: white;
    border: 1px solid #cbd6e6;
    border-radius: 6px;
    min-height: 24px;
    padding: 4px 6px;
}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus, QAbstractSpinBox:focus {
    border-color: #2563ae;
}
QLineEdit:read-only, QPlainTextEdit:read-only, QTextEdit:read-only, QAbstractSpinBox:read-only {
    background: #edf2f9;
}
QTableView, QTableWidget {
    background: #ffffff;
    alternate-background-color: #f5f8fd;
    border: 1px solid #d6dfec;
    border-radius: 6px;
    selection-background-color: #d6e8ff;
    selection-color: #142945;
}
QLabel#emptyResults {
    background: #ffffff;
    border: 1px solid #d6dfec;
    border-radius: 6px;
    font-size: 14px;
    padding: 16px;
}
QLabel#reportNotice {
    background: #fff6de;
    color: #5a430e;
    border: 1px solid #e5c77e;
    border-radius: 6px;
    padding: 8px 12px;
}
QLabel#infoNotice {
    background: #eaf2fd;
    color: #163761;
    border: 1px solid #cbd6e6;
    border-radius: 6px;
    padding: 8px 12px;
}
QHeaderView::section {
    background: #eaf0f8;
    color: #243c5d;
    border: 0;
    border-bottom: 1px solid #d6dfec;
    padding: 7px 8px;
    font-weight: 600;
}
QTreeWidget#navigation {
    background: #eaf0f8;
    border: none;
    border-right: 1px solid #d6dfec;
    padding: 8px 6px;
    selection-background-color: #ccdef5;
    selection-color: #163761;
}
QTreeWidget#navigation::item { min-height: 32px; padding: 3px 4px; }
QStatusBar { background: #eaf0f8; border-top: 1px solid #d6dfec; }
QSplitter::handle { background: #d6dfec; }
QSplitter::handle:horizontal { width: 3px; }
QSplitter::handle:vertical { height: 3px; }
QSplitter::handle:hover { background: #7b9ecf; }
""" + _LIGHT_CONTROLS_QSS

# PyCharm New UI Dark / Darcula palette
PYCHARM_DARK_STYLE = """
QMainWindow, QDialog, QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget {
    background: #2b2d30;
    color: #dfe1e5;
}
QMainWindow QWidget, QDialog QWidget {
    color: #dfe1e5;
}
QLabel {
    background: transparent;
}
QLabel[heading="true"] {
    font-size: 20px;
    font-weight: 700;
    color: #f0f1f4;
}
QLabel[sectionTitle="true"] {
    font-size: 13px;
    font-weight: 700;
    color: #dfe1e5;
}
QLabel[muted="true"] {
    color: #9da0a8;
    font-size: 12px;
}
QLabel[badge="true"] {
    background: #263550;
    color: #8cb4ff;
    border: 1px solid #355285;
    border-radius: 10px;
    padding: 2px 9px;
    font-size: 12px;
    font-weight: 600;
}
QLabel[badgeKind="doc"] {
    background: #1d3935;
    color: #6ee7b7;
    border: 1px solid #2b5c54;
    border-radius: 10px;
    padding: 2px 9px;
    font-size: 12px;
    font-weight: 600;
}
QGroupBox {
    background: #2b2d30;
    border: 1px solid #393b40;
    border-radius: 8px;
    margin-top: 12px;
    padding: 12px 10px 10px 10px;
    font-weight: 600;
    color: #ced0d6;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
}
QFrame[panel="true"], QWidget[card="true"] {
    background: #25272b;
    border: 1px solid #393b40;
    border-radius: 8px;
}
QFrame[stepChip="true"] {
    background: #262930;
    border: 1px solid #393b40;
    border-radius: 7px;
}
QLabel[statusPill="ok"] {
    background: #1d3935;
    color: #6ee7b7;
    border: 1px solid #2b5c54;
    border-radius: 9px;
    padding: 1px 8px;
    font-size: 11px;
    font-weight: 600;
}
QLabel[statusPill="warn"] {
    background: #3c331c;
    color: #f2cf7e;
    border: 1px solid #755b26;
    border-radius: 9px;
    padding: 1px 8px;
    font-size: 11px;
    font-weight: 600;
}
QLabel[statusPill="off"] {
    background: #26282e;
    color: #9da0a8;
    border: 1px solid #393b40;
    border-radius: 9px;
    padding: 1px 8px;
    font-size: 11px;
}
QFrame[banner="true"] {
    background: #232c3d;
    border: 1px solid #344a70;
    border-radius: 8px;
}
QFrame[divider="true"] {
    background: #393b40;
}
QPushButton {
    background: #393b40;
    color: #dfe1e5;
    border: 1px solid #4e5157;
    border-radius: 6px;
    padding: 6px 12px;
    min-height: 19px;
}
QPushButton[compact="true"] {
    padding-left: 6px;
    padding-right: 6px;
}
QPushButton[tool="true"] {
    background: #323438;
    border: 1px solid #43454a;
    padding: 5px 7px;
}
QPushButton[saveDirty="true"] {
    background: #283b5e;
    border: 1px solid #467ff2;
    color: #ffffff;
    font-weight: 600;
}
QPushButton[navActive="true"] {
    background: #2e436e;
    border: 1px solid #467ff2;
    color: #ffffff;
    font-weight: 600;
}
QPushButton[danger="true"]:hover {
    background: #4d292c;
    border-color: #a94442;
    color: #f9b4b4;
}
QPushButton:hover {
    background: #43454a;
    border-color: #6b7078;
}
QPushButton:pressed {
    background: #2e3035;
}
QPushButton:focus {
    border-color: #3574f0;
}
QPushButton[primary="true"] {
    background: #3574f0;
    border-color: #3574f0;
    color: #ffffff;
    font-weight: 600;
}
QPushButton[primary="true"]:hover {
    background: #467ff2;
    border-color: #467ff2;
}
QPushButton[primary="true"]:pressed {
    background: #2b5fc7;
}
QPushButton:disabled {
    background: #2b2d30;
    border-color: #393b40;
    color: #6f737a;
}
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QAbstractSpinBox {
    background: #1e1f22;
    color: #bcbec4;
    border: 1px solid #43454a;
    border-radius: 5px;
    min-height: 24px;
    padding: 4px 6px;
    selection-background-color: #214283;
    selection-color: #ffffff;
}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus, QAbstractSpinBox:focus {
    border-color: #3574f0;
}
QLineEdit:read-only, QPlainTextEdit:read-only, QAbstractSpinBox:read-only {
    background: #26282e;
    color: #9da0a8;
}
QCheckBox {
    spacing: 6px;
    color: #dfe1e5;
}
QCheckBox::indicator {
    width: 15px;
    height: 15px;
    border-radius: 3px;
    border: 1px solid #5a5d63;
    background: #1e1f22;
}
QCheckBox::indicator:checked {
    background: #3574f0;
    border-color: #3574f0;
}
QTabWidget::pane {
    border: 1px solid #393b40;
    border-radius: 4px;
    background: #2b2d30;
}
QTabBar::tab {
    background: #2b2d30;
    color: #9da0a8;
    border: none;
    border-bottom: 2px solid transparent;
    padding: 7px 14px;
    margin-right: 2px;
}
QTabBar::tab:hover {
    color: #dfe1e5;
    background: #323438;
}
QTabBar::tab:selected {
    color: #ffffff;
    background: #2b2d30;
    border-bottom: 2px solid #3574f0;
    font-weight: 600;
}
QListWidget, QTreeWidget, QTableView, QTableWidget {
    background: #1e1f22;
    alternate-background-color: #232529;
    color: #dfe1e5;
    border: 1px solid #393b40;
    border-radius: 5px;
    gridline-color: #323438;
    selection-background-color: #2e436e;
    selection-color: #ffffff;
    outline: 0;
}
QListWidget::item, QTreeWidget::item {
    padding: 3px 6px;
}
QListWidget::item:hover, QTreeWidget::item:hover {
    background: #2b2d30;
}
QListWidget::item:selected, QTreeWidget::item:selected {
    background: #2e436e;
    color: #ffffff;
}
QHeaderView::section {
    background: #2b2d30;
    color: #ced0d6;
    border: 0;
    border-right: 1px solid #393b40;
    border-bottom: 1px solid #393b40;
    padding: 6px 8px;
    font-weight: 600;
}
QMenu {
    background: #2b2d30;
    color: #dfe1e5;
    border: 1px solid #43454a;
    padding: 4px 0;
}
QMenu::item {
    padding: 6px 24px 6px 14px;
}
QMenu::item:selected {
    background: #2e436e;
    color: #ffffff;
}
QMenu::separator {
    height: 1px;
    background: #393b40;
    margin: 4px 8px;
}
QLabel#emptyResults {
    background: #1e1f22;
    color: #9da0a8;
    border: 1px solid #393b40;
    border-radius: 6px;
    font-size: 14px;
    padding: 16px;
}
QLabel#reportNotice {
    background: #3c331c;
    color: #f2cf7e;
    border: 1px solid #755b26;
    border-radius: 6px;
    padding: 8px 12px;
}
QLabel#infoNotice {
    background: #232c3d;
    color: #9fc2ff;
    border: 1px solid #344a70;
    border-radius: 6px;
    padding: 8px 12px;
}
QTreeWidget#navigation {
    background: #25272b;
    border: none;
    border-right: 1px solid #393b40;
    padding: 8px 6px;
    selection-background-color: #2e436e;
    selection-color: #ffffff;
}
QTreeWidget#navigation::item { min-height: 32px; }
QStatusBar {
    background: #2b2d30;
    color: #9da0a8;
    border-top: 1px solid #393b40;
}
QStatusBar QLabel {
    color: #9da0a8;
    padding: 0 6px;
}
QSplitter::handle {
    background: #393b40;
}
QSplitter::handle:horizontal { width: 3px; }
QSplitter::handle:vertical { height: 3px; }
QSplitter::handle:hover { background: #3574f0; }
QToolTip {
    background: #2b2d30;
    color: #dfe1e5;
    border: 1px solid #4e5157;
    padding: 4px 6px;
}
QScrollBar:vertical {
    background: #1e1f22;
    width: 10px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #43454a;
    border-radius: 4px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: #5a5d63;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QScrollBar:horizontal {
    background: #1e1f22;
    height: 10px;
    margin: 0;
}
QScrollBar::handle:horizontal {
    background: #43454a;
    border-radius: 4px;
    min-width: 24px;
}
QScrollBar::handle:horizontal:hover {
    background: #5a5d63;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0;
}
""" + _DARK_CONTROLS_QSS


def resolve_theme(theme: str | None = None, *, default: str = "light") -> str:
    """Resolve 'light', 'dark', or 'system' into a concrete theme ('light' or 'dark')."""
    candidate = default if theme is None else str(theme).strip().lower()
    if candidate in ("light", "dark"):
        return candidate
    if candidate == "system":
        app = QGuiApplication.instance()
        if isinstance(app, QGuiApplication):
            hints = app.styleHints()
            if hasattr(hints, "colorScheme") and hints.colorScheme() == Qt.ColorScheme.Dark:
                return "dark"
        return "light"
    raise ValueError(f"Неизвестная тема оформления: {theme!r}. Ожидается 'light', 'dark' или 'system'.")


def theme_palette(theme: str = "light", base: QPalette | None = None) -> QPalette:
    """Return a QPalette matching 'light' or 'dark' desktop theme."""
    resolved = resolve_theme(theme)
    pal = QPalette(base) if base is not None else QPalette()
    if resolved == "dark":
        pal.setColor(QPalette.ColorRole.Window, QColor("#2b2d30"))
        pal.setColor(QPalette.ColorRole.WindowText, QColor("#dfe1e5"))
        pal.setColor(QPalette.ColorRole.Base, QColor("#1e1f22"))
        pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#232529"))
        pal.setColor(QPalette.ColorRole.Text, QColor("#dfe1e5"))
        pal.setColor(QPalette.ColorRole.Button, QColor("#393b40"))
        pal.setColor(QPalette.ColorRole.ButtonText, QColor("#dfe1e5"))
        pal.setColor(QPalette.ColorRole.Mid, QColor("#4e5157"))
        pal.setColor(QPalette.ColorRole.Highlight, QColor("#2e436e"))
        pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    else:
        pal.setColor(QPalette.ColorRole.Window, QColor("#f5f7fb"))
        pal.setColor(QPalette.ColorRole.WindowText, QColor("#172b46"))
        pal.setColor(QPalette.ColorRole.Base, QColor("#ffffff"))
        pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#f5f8fd"))
        pal.setColor(QPalette.ColorRole.Text, QColor("#172b46"))
        pal.setColor(QPalette.ColorRole.Button, QColor("#ffffff"))
        pal.setColor(QPalette.ColorRole.ButtonText, QColor("#172b46"))
        pal.setColor(QPalette.ColorRole.Mid, QColor("#cbd6e6"))
        pal.setColor(QPalette.ColorRole.Highlight, QColor("#d6e8ff"))
        pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#142945"))
    return pal


def desktop_stylesheet(theme: str = "light") -> str:
    """Return the QSS stylesheet for generated desktop applications ('light' or 'dark')."""
    return PYCHARM_DARK_STYLE if resolve_theme(theme) == "dark" else DESKTOP_STYLE


def apply_desktop_theme(widget: QWidget, theme: str = "light") -> str:
    """Apply 'light', 'dark', or 'system' theme to a desktop window/widget."""
    resolved = resolve_theme(theme)
    widget.setPalette(theme_palette(resolved, widget.palette()))
    widget.setStyleSheet(desktop_stylesheet(resolved))
    return resolved


def studio_stylesheet(theme: str = "dark") -> str:
    """Return the QSS stylesheet for DECUI Studio ('dark' PyCharm or 'light')."""
    return PYCHARM_DARK_STYLE if theme == "dark" else DESKTOP_STYLE
