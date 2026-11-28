"""Styles shared by the generated desktop views and DECUI Studio IDE themes."""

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
    margin-top: 12px;
    padding: 12px 10px 10px 10px;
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
    padding: 5px 8px;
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
QLineEdit, QPlainTextEdit, QComboBox, QAbstractSpinBox {
    background: white;
    border: 1px solid #cbd6e6;
    border-radius: 6px;
    min-height: 24px;
    padding: 4px 6px;
}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QAbstractSpinBox:focus {
    border-color: #2563ae;
}
QLineEdit:read-only, QPlainTextEdit:read-only, QAbstractSpinBox:read-only {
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
QTreeWidget#navigation::item { min-height: 32px; }
QStatusBar { background: #eaf0f8; border-top: 1px solid #d6dfec; }
QSplitter::handle { background: #d6dfec; }
"""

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
    padding: 5px 8px;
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
QComboBox::drop-down {
    border: none;
    width: 22px;
}
QComboBox QAbstractItemView {
    background: #2b2d30;
    color: #dfe1e5;
    border: 1px solid #43454a;
    selection-background-color: #2e436e;
    selection-color: #ffffff;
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
"""


def studio_stylesheet(theme: str = "dark") -> str:
    """Return the QSS stylesheet for DECUI Studio ('dark' PyCharm or 'light')."""
    return PYCHARM_DARK_STYLE if theme == "dark" else DESKTOP_STYLE
