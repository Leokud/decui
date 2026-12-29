"""Section and tab layout shared by Studio and generated entity forms."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFormLayout, QGroupBox, QTabWidget, QVBoxLayout, QWidget


class FieldLayout:
    """Place form rows into optional tabs and groups."""

    def __init__(self, panel: QWidget) -> None:
        self.root = QVBoxLayout(panel)
        self.root.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget(panel)
        self.pages: dict[str, QWidget] = {}
        self.groups: dict[tuple[str, str], QGroupBox] = {}
        self._layouts = {"": self.root}
        self._forms: dict[tuple[str, str], QFormLayout] = {}

    def _page_layout(self, tab: str) -> QVBoxLayout:
        if tab not in self._layouts:
            page = QWidget()
            self.pages[tab] = page
            layout = QVBoxLayout(page)
            layout.setAlignment(Qt.AlignmentFlag.AlignTop)
            self._layouts[tab] = layout
            self.tabs.addTab(page, tab.replace("&", "&&"))
        return self._layouts[tab]

    def add_to_tab(self, tab: str, widget: QWidget) -> None:
        self._page_layout(tab).addWidget(widget)

    def section(self, tab: str, group: str) -> QFormLayout:
        layout = self._page_layout(tab)
        key = (tab, group)
        if key not in self._forms:
            form = self._new_field_layout()
            self._forms[key] = form
            if group:
                box = QGroupBox(group.replace("&", "&&"))
                self.groups[key] = box
                box.setLayout(form)
                layout.addWidget(box)
            else:
                layout.addLayout(form)
        return self._forms[key]

    def finish(self) -> None:
        self.root.addWidget(self.tabs)
        self.tabs.setVisible(bool(self.pages))

    def set_visible_sections(self, sections: set[tuple[str, str]]) -> None:
        for key, box in self.groups.items():
            box.setVisible(key in sections)
        visible_tabs = {name for name, _ in sections if name}
        for name, page in self.pages.items():
            self.tabs.setTabVisible(self.tabs.indexOf(page), name in visible_tabs)
        self.tabs.setVisible(bool(visible_tabs))

    @staticmethod
    def _new_field_layout() -> QFormLayout:
        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        form.setVerticalSpacing(10)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        return form
