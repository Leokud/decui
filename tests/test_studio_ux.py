"""Focused tests for Studio UX improvements (ER diagram, overview tree, diagnostics, quick nav)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QScrollArea

from decui.studio import StudioWindow, _ObjectPage
from decui.studio_lsp import MappedDiagnostic
from decui.studio_project import (
    StudioDiagnostic,
    StudioEntity,
    StudioField,
    StudioProject,
    StudioRegister,
    StudioRegisterMember,
    StudioReport,
    StudioSeed,
    StudioTablePart,
    invoice_template,
)
from decui.studio_tools import (
    DatabaseInspectorDialog,
    ProjectOverviewWidget,
    ProjectSearchDialog,
    search_project,
)


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    return app if isinstance(app, QApplication) else QApplication([])


def test_er_diagram_hover_self_loop_parallel_edges_and_png_export(tmp_path: Path) -> None:
    _ensure_qapp()
    navigated: list[tuple[str, str]] = []
    overview = ProjectOverviewWidget(
        lambda name, tab: navigated.append((name, tab)),
        lambda: None,
        lambda: None,
    )
    project = StudioProject(
        title="Связи",
        app_id="links_app",
        entities=[
            StudioEntity(
                name="Category",
                label="Категории",
                kind="Справочник",
                fields=[
                    StudioField("title", "Название"),
                    StudioField("parent", "Родитель", kind="Ref", target="Category"),
                ],
            ),
            StudioEntity(
                name="Order",
                label="Заказы",
                kind="Документ",
                fields=[
                    StudioField("primary_cat", "Основная", kind="Ref", target="Category"),
                    StudioField("extra_cat", "Доп.", kind="Ref", target="Category"),
                ],
            ),
        ],
        registers=[
            StudioRegister(
                name="Stock",
                kind="Накопление",
                members=[StudioRegisterMember("cat", "Категория", "Dimension", "Ref", target="Category")],
            ),
        ],
        reports=[
            StudioReport("OrdersReport", "Заказы", "Order", ["number"]),
        ],
    )
    overview.refresh(project)
    diagram = overview.diagram

    # Self-reference edge exists and renders without error
    assert any(src == dst == "Category" for src, dst, *_ in diagram._edges)
    # Parallel edges exist between Order and Category
    assert sum(1 for src, dst, *_ in diagram._edges if {src, dst} == {"Order", "Category"}) == 2

    # Hovering a card updates _hovered_key and tooltip; leaving clears it
    cat_box = next(box for box in diagram._boxes if box[1] == "Category")
    hover_event = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(cat_box[0].center()),
        QPointF(cat_box[0].center()),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    diagram.mouseMoveEvent(hover_event)
    assert diagram._hovered_key == "Category"
    assert "Категории" in diagram.toolTip()

    diagram.leaveEvent(QEvent(QEvent.Type.Leave))
    assert diagram._hovered_key is None
    assert diagram.toolTip() == ""

    # Full-canvas PNG export succeeds cleanly even when widget hasn't been shown
    png_path = tmp_path / "er.png"
    with patch("decui.studio_tools.QFileDialog.getSaveFileName", return_value=(str(png_path), "PNG (*.png)")):
        overview._save_diagram_png()
    assert png_path.is_file()
    assert png_path.stat().st_size > 0
    overview.deleteLater()


def test_overview_structure_tree_includes_registers_filters_and_navigates() -> None:
    _ensure_qapp()
    navigated: list[tuple[str, str]] = []
    overview = ProjectOverviewWidget(
        lambda name, tab: navigated.append((name, tab)),
        lambda: None,
        lambda: None,
    )
    project = invoice_template()
    overview.refresh(project)

    # Registers branch is present and navigable
    reg_root = next(
        overview.structure.topLevelItem(i)
        for i in range(overview.structure.topLevelItemCount())
        if overview.structure.topLevelItem(i).text(0) == "Регистры"
    )
    assert reg_root.childCount() >= 1
    first_reg = reg_root.child(0)
    overview._jump_structure(first_reg, 0)
    assert navigated[-1][1] == "Регистры"

    # Filtering hides non-matching items and keeps matching ones visible
    overview.structure_filter.setText("Stock")
    assert not reg_root.isHidden()
    assert not first_reg.isHidden()
    nav_root = overview.structure.topLevelItem(0)
    assert nav_root.isHidden() or any(
        not nav_root.child(i).isHidden() for i in range(nav_root.childCount())
    )

    # Clearing restores visibility
    overview.structure_filter.clear()
    assert not nav_root.isHidden()
    overview.deleteLater()


def test_studio_problems_merge_project_and_lsp_diagnostics() -> None:
    _ensure_qapp()
    window = StudioWindow()
    try:
        # Project with no reports and empty entity triggers structural StudioDiagnostics
        window.project = StudioProject(
            title="Диагностика",
            app_id="diag_app",
            entities=[StudioEntity(name="EmptyCat", label="Пустой справочник", kind="Справочник")],
        )
        window._load_project()
        assert window.problems_list.count() >= 1
        assert "Проблемы (" in window.bottom_tabs.tabText(1)
        assert window.bottom_tabs.tabText(1) != "Проблемы (0)"

        # Adding an LSP diagnostic merges both lists
        lsp_diag = MappedDiagnostic(
            location="Код объекта",
            entity_name="EmptyCat",
            line=0,
            col=0,
            end_line=0,
            end_col=4,
            severity=1,
            message="Undefined name 'oops'",
        )
        window._on_lsp_diagnostics([lsp_diag])
        assert window.problems_list.count() == 1 + len(window._project_diagnostics)
        assert window.bottom_tabs.tabText(1) == f"Проблемы ({window.problems_list.count()})"

        # Double-clicking a StudioDiagnostic jumps cleanly to its tab
        proj_item = next(
            window.problems_list.item(i)
            for i in range(window.problems_list.count())
            if isinstance(window.problems_list.item(i).data(Qt.ItemDataRole.UserRole), StudioDiagnostic)
            and window.problems_list.item(i).data(Qt.ItemDataRole.UserRole).tab == "Отчёты"
        )
        window._jump_to_problem_item(proj_item)
        assert window.tabs.tabText(window.tabs.currentIndex()) == "Отчёты"

        # Switching to a fresh project clears stale LSP diagnostics
        window.project = invoice_template()
        window._load_project()
        assert window._mapped_diagnostics == []
    finally:
        window.saved = repr(window.project)
        window._dirty = False
        window.close()
        window.deleteLater()


def test_studio_app_tab_scroll_console_reveal_and_quick_nav_fields_seeds() -> None:
    _ensure_qapp()
    window = StudioWindow()
    try:
        # Application settings tab uses _ObjectPage for clean editor reveal
        app_tab = window.tabs.widget(1)
        assert isinstance(app_tab, _ObjectPage)
        assert isinstance(app_tab, QScrollArea)

        # Collapsed bottom panel auto-expands and switches to console on _error()
        window._toggle_bottom_panel()
        assert window.bottom_tabs.isHidden()
        window._error(ValueError("Тестовая ошибка"))
        assert not window.bottom_tabs.isHidden()
        assert window.bottom_tabs.currentWidget() is window.console
        assert "Тестовая ошибка" in window.console.toPlainText()

        # Quick navigate includes entity fields and seeds and selects exact rows
        window.project = invoice_template()
        window.project.initial_data = [StudioSeed("Product", "p1", {"name": "Товар 1"})]
        window._load_project()

        captured: list[list[tuple[str, object]]] = []

        def fake_picker(_title: str, _placeholder: str, entries: list[tuple[str, object]]) -> object:
            captured.append(entries)
            return next(payload for label, payload in entries if "[Поле ·" in label and ".name)" in label)

        with patch.object(window, "_open_searchable_picker", side_effect=fake_picker):
            window._quick_navigate_dialog()
        assert captured
        assert any("[Данные]" in label for label, _payload in captured[0])
        assert window.tabs.currentIndex() == 0
        assert window.fields.currentRow() >= 0

        # Jump to seed via quick nav
        def pick_seed(_title: str, _placeholder: str, entries: list[tuple[str, object]]) -> object:
            return next(payload for label, payload in entries if "[Данные]" in label)

        with patch.object(window, "_open_searchable_picker", side_effect=pick_seed):
            window._quick_navigate_dialog()
        assert window.tabs.tabText(window.tabs.currentIndex()) == "Начальные данные"
        assert window.seed_list.currentRow() == 0
    finally:
        window.saved = repr(window.project)
        window._dirty = False
        window.close()
        window.deleteLater()


def test_project_global_search_and_jump() -> None:
    _ensure_qapp()
    project = StudioProject(
        title="Поиск",
        app_id="search_app",
        imports="# MAGIC_TOKEN в импортах",
        logic="def configure_app(app):\n    # logic_marker\n    pass",
        entities=[
            StudioEntity(
                name="Invoice",
                label="Накладные",
                kind="Документ",
                fields=[StudioField("total_sum", "Итоговая сумма", kind="Decimal")],
                table_parts=[
                    StudioTablePart("items", "Позиции", [StudioField("qty", "Количество", kind="Integer")])
                ],
                code="def calc_tax(self):\n    return self.total_sum * 2\n",
                form_code="def on_open(self):\n    pass  # form_marker\n",
            ),
        ],
        registers=[
            StudioRegister(
                "Balances",
                "Накопление",
                [StudioRegisterMember("amount", "Сумма", "Resource", "Decimal")],
            ),
        ],
        reports=[StudioReport("SalesRep", "Продажи", "Invoice", ["total_sum"])],
        initial_data=[StudioSeed("Invoice", "inv1", {"comment": "unique_seed_text"})],
    )

    # Whole-word & case-sensitive matching
    hits = search_project(project, "total_sum", whole_word=True)
    kinds = {h.kind for h in hits}
    assert {"field", "code", "report"} <= kinds
    assert search_project(project, "TOTAL_SUM", case_sensitive=True) == []
    assert any(h.location == "Код перед объектами" for h in search_project(project, "MAGIC_TOKEN"))
    assert any(h.location == "Код после объектов" for h in search_project(project, "logic_marker"))
    assert any(h.location == "Код формы" for h in search_project(project, "form_marker"))
    assert any(h.kind == "register" for h in search_project(project, "Balances"))
    assert any(h.kind == "seed" for h in search_project(project, "unique_seed_text"))
    assert any(h.table_part == "items" for h in search_project(project, "Количество"))

    window = StudioWindow()
    try:
        window.project = project
        window._load_project()
        jumped = []
        dlg = ProjectSearchDialog(window, project, lambda hit: (jumped.append(hit), window._jump_to_search_hit(hit)), initial_query="qty")
        assert dlg.results.count() >= 1
        dlg._activate_current()
        assert jumped and jumped[0].table_part == "items"
        assert window.table_part.currentIndex() == 1
        assert "(items)" in window.table_part.currentText()
        assert window.fields.currentRow() == 0
        dlg.deleteLater()

        # Jump straight to code line in entity logic
        tax_hit = next(h for h in search_project(project, "calc_tax") if h.kind == "code")
        window._jump_to_search_hit(tax_hit)
        assert window.tabs.currentIndex() == 0
        assert window.code.textCursor().blockNumber() == 0
    finally:
        window.saved = repr(window.project)
        window._dirty = False
        window.close()
        window.deleteLater()


def test_database_inspector_table_filter_column_filter_ddl_and_copy(tmp_path: Path) -> None:
    app = _ensure_qapp()
    db_file = tmp_path / "sample.sqlite3"
    conn = sqlite3.connect(db_file)
    try:
        conn.execute("CREATE TABLE products (id INTEGER PRIMARY KEY, name TEXT, status TEXT)")
        conn.execute("CREATE INDEX idx_products_status ON products (status)")
        conn.execute("INSERT INTO products (name, status) VALUES ('Alpha', 'active'), ('Beta', 'archived')")
        conn.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, note TEXT)")
        conn.execute("INSERT INTO orders (note) VALUES ('First')")
        conn.commit()
    finally:
        conn.close()

    dlg = DatabaseInspectorDialog(None, db_file)
    try:
        assert dlg.tables.count() == 2
        dlg.table_filter.setText("prod")
        assert not dlg.tables.item(1).isHidden()
        assert dlg.tables.item(0).isHidden()
        dlg.table_filter.clear()

        # Select products table
        prod_row = next(i for i in range(dlg.tables.count()) if dlg.tables.item(i).data(Qt.ItemDataRole.UserRole) == "products")
        dlg.tables.setCurrentRow(prod_row)
        assert dlg.grid.isSortingEnabled()
        assert "CREATE TABLE products" in dlg.ddl_view.toPlainText()
        assert "idx_products_status" in dlg.ddl_view.toPlainText()
        assert dlg.row_count_label.text() == "Строк: 2"

        # Column-scoped filter
        status_idx = dlg.filter_column.findData("status")
        assert status_idx > 0
        dlg.filter_column.setCurrentIndex(status_idx)
        dlg.filter_edit.setText("active")
        assert dlg.row_count_label.text() == "1 / 2"

        # Double-click copies cell value to clipboard
        dlg.grid.setSortingEnabled(False)
        dlg._copy_cell_value(0, 1)
        assert app.clipboard().text() == "Alpha"
        assert "Скопировано" in dlg.row_count_label.text()
    finally:
        dlg.close()
        dlg.deleteLater()
