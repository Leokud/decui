from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from decui.studio_project import StudioField, StudioProject, StudioReport, goal_template


def test_studio_project_can_roundtrip_export_and_check(tmp_path):
    from decui.studio_project import StudioTablePart

    project = goal_template()
    ref = next(item for entity in project.entities for item in entity.fields if item.kind == "Ref")
    ref.create_from = "Создать на основании"
    ref.basis_fields = {"deadline": "deadline"}
    comment = next(field for field in project.entities[1].fields if field.name == "description")
    comment.visibility_field = "is_completed"
    comment.visibility_value = False
    comment.required_when_visible = True
    project.entities[0].table_parts.append(StudioTablePart("Milestones", "Этапы", [StudioField("name", "Название")]))
    project.entities[1].table_parts.append(StudioTablePart("Steps", "Шаги", [StudioField("title", "Шаг")]))
    ref.basis_tables = {"Steps": {"source": "Milestones", "columns": {"title": "name"}}}
    project.entities[0].fields[0].form_tab = "Подробности"
    project.entities[0].fields[0].form_group = "Основные сведения"
    project.reports.append(StudioReport("TaskList", "Все задачи", "Task", ["name", "deadline"], "-deadline", "goal"))
    project_file = tmp_path / "goals.decui.json"
    project.write(project_file)
    restored = StudioProject.read(project_file)
    assert restored == project
    entry = restored.export(tmp_path / "export")
    original = entry.read_bytes()
    generated = entry.read_text(encoding="utf-8")
    assert "__form_groups__" in generated
    assert "__form_tabs__" in generated
    assert "__form_visible_when__ = {'description': ('is_completed', False)}" in generated
    assert "__required_when_visible__ = ('description',)" in generated
    assert "create_from='Создать на основании'" in generated
    assert "basis_fields={'deadline': 'deadline'}" in generated
    assert "basis_tables={'Steps': {'source': 'Milestones', 'columns': {'title': 'name'}}}" in generated
    with pytest.raises(FileExistsError):
        restored.export(entry.parent)
    assert entry.read_bytes() == original
    result = subprocess.run(
        [sys.executable, "-m", "decui.cli", "check", str(entry)],
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"}, capture_output=True, text=True,
        check=False, timeout=15,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "сущностей — 2, отчётов — 2" in result.stdout


def test_studio_rejects_unresolved_references_and_duplicate_fields():
    project = goal_template()
    project.entities[1].fields[1].target = "Missing"
    with pytest.raises(ValueError, match="выберите объект"):
        project.source()
    project.entities[1].fields[1].target = "Goal"
    project.entities[1].fields.append(StudioField("name", "Дубликат"))
    with pytest.raises(ValueError, match="повторяющееся поле"):
        project.source()


def test_studio_document_with_table_part_roundtrips_through_sqlite(tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QComboBox, QDialogButtonBox, QLineEdit

    from decui.studio import StudioWindow
    from decui.studio_project import StudioEntity

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.project = StudioProject(entities=[
        StudioEntity("Product", "Товары", fields=[StudioField("name", "Название", required=True)]),
        StudioEntity("Invoice", "Накладные", kind="Документ", numbering_prefix="INV"),
    ])
    window._load_project()
    window.entities.setCurrentRow(1)

    def fill_dialog():
        dialog = app.activeModalWidget()
        name, label = dialog.findChildren(QLineEdit)[:2]
        name.setText("Items")
        label.setText("Товары накладной")
        dialog.findChild(QComboBox).setCurrentText("Позиции")
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()

    QTimer.singleShot(0, fill_dialog)
    window._edit_table_part(None)
    selected = window.table_part.currentText()
    assert selected == "Товары накладной (Items)"
    window._field_list().extend([
        StudioField("product", "Товар", kind="Ref", required=True, target="Product"),
        StudioField("quantity", "Количество", kind="Integer", required=True, default="1"),
    ])

    path = tmp_path / "invoice.decui.json"
    window.project.write(path)
    project = StudioProject.read(path)
    assert project.entities[1].table_parts[0].form_tab == "Позиции"
    assert "__form_table_tabs__ = {'Items': 'Позиции'}" in project.source()
    assert project == window.project
    project.export(tmp_path)
    program = """
from pathlib import Path
from app import Invoice, Product
from decui import Database

db_path = str(Path('invoice.sqlite3').resolve())
db = Database(db_path)
product = db.save(Product(name='Бумага'))
invoice = db.save(Invoice(Items=[{'product': product.id, 'quantity': 3}]), validate=True)
assert invoice.number
fresh = Database(db_path)
restored = fresh.get(Invoice, invoice.id)
assert restored.Items[0]["product"] == product.id
assert restored.Items[0]["quantity"] == 3
fresh.delete(restored)
assert fresh.get(Invoice, invoice.id) is None
"""
    workspace = str(Path(__file__).resolve().parents[1])
    result = subprocess.run(
        [sys.executable, "-c", program], cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": workspace}, capture_output=True, text=True, timeout=15,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_studio_register_export_posts_and_rolls_back_reposting(tmp_path):
    from decui.studio_project import (
        StudioRegister,
        StudioRegisterMember,
        invoice_template,
    )

    project = invoice_template()
    project.registers.append(StudioRegister("PriceHistory", "Сведения", [
        StudioRegisterMember("product", "Товар", "Измерение", "Ссылка", "Product"),
        StudioRegisterMember("price", "Цена", "Ресурс", "Десятичное"),
    ]))
    project_file = tmp_path / "warehouse.decui.json"
    project.write(project_file)
    StudioProject.read(project_file).export(tmp_path)
    program = """
from decimal import Decimal
from PySide6.QtWidgets import QApplication, QMessageBox
from app import Invoice, PriceHistory, Product, Stock, WarehouseBalances
from decui import Database, get_balance, get_latest, set_record
from decui.ui.form import AutoForm

qt = QApplication([])
db = Database.memory()
product = db.save(Product(name='Бумага'))
set_record(db, PriceHistory, {'product': product.id}, {'price': Decimal('12.50')})
assert get_latest(db, PriceHistory, product=product.id)['price'] == Decimal('12.50')
invoice = Invoice(Items=[{'product': product.id, 'quantity': 3, 'price': Decimal('12.50')}])
form = AutoForm(Invoice, db)
form.load_entity(invoice)
assert form._save()
stale_draft = db.get(Invoice, invoice.id)
assert form._run_post()
assert db.get(Invoice, invoice.id).is_posted
assert WarehouseBalances().execute(db) == [{'product': 'Бумага', 'quantity': 3}]
row = form._tab_widgets['Items']._table.cellWidget(0, 1)
row.setValue(7)
QMessageBox.critical = lambda *args: None
assert not form._save()
assert db.get(Invoice, invoice.id).Items[0]['quantity'] == 3
assert get_balance(db, Stock)[0]['quantity'] == 3
stale_form = AutoForm(Invoice, db)
stale_form.load_entity(stale_draft)
assert not stale_form._save()
assert db.get(Invoice, invoice.id).is_posted
original_write = Invoice.write_movements
def broken_write(self, database):
    original_write(self, database)
    raise RuntimeError('movement failed')
Invoice.write_movements = broken_write
assert not form._run_post()
assert db.get(Invoice, invoice.id).Items[0]['quantity'] == 3
assert get_balance(db, Stock)[0]['quantity'] == 3
Invoice.write_movements = original_write
assert form._run_post()
assert get_balance(db, Stock)[0]['quantity'] == 7
"""
    workspace = str(Path(__file__).resolve().parents[1])
    result = subprocess.run(
        [sys.executable, "-c", program], cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": workspace, "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True, text=True, timeout=15, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_studio_movement_editor_maps_typed_fields_and_roundtrips(tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import (
        QApplication,
        QComboBox,
        QDialogButtonBox,
        QTableWidget,
    )

    from decui.studio import StudioWindow
    from decui.studio_project import invoice_template

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.project = invoice_template()
    window._load_project()
    window.entities.setCurrentRow(1)
    window.current.movements.clear()

    def fill_dialog():
        dialog = app.activeModalWidget()
        register, source, direction = dialog.findChildren(QComboBox)[:3]
        register.setCurrentIndex(register.findData("Stock"))
        source.setCurrentIndex(source.findData("Items"))
        direction.setCurrentText("Расход")
        table = dialog.findChild(QTableWidget)
        for index, field_name in enumerate(("row:product", "row:quantity")):
            box = table.cellWidget(index, 1)
            box.setCurrentIndex(box.findData(field_name))
        assert table.cellWidget(0, 1).findData("row:quantity") == -1
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()

    QTimer.singleShot(0, fill_dialog)
    window._edit_movement(-1)
    movement = window.current.movements[0]
    assert not movement.income
    assert movement.register == "Stock"
    assert movement.mapping == {"product": "row:product", "quantity": "row:quantity"}
    path = tmp_path / "warehouse.decui.json"
    window.project.write(path)
    loaded = StudioProject.read(path)
    entry = loaded.export(tmp_path)
    program = """
from app import Invoice, Product, Stock
from decui import Database, get_balance

db = Database.memory()
item = db.save(Product(name='Бумага'))
invoice = db.save(Invoice(Items=[{'product': item.id, 'quantity': 3}]))
invoice.write_movements(db)
assert get_balance(db, Stock)[0]['quantity'] == -3
"""
    assert entry.is_file()
    workspace = str(Path(__file__).resolve().parents[1])
    result = subprocess.run(
        [sys.executable, "-c", program], cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": workspace}, capture_output=True, text=True, timeout=15,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_studio_register_report_editor_exports_dated_grouped_balances(tmp_path):
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QComboBox,
        QDialogButtonBox,
        QLineEdit,
        QListWidget,
    )

    from decui.studio import StudioWindow
    from decui.studio_project import (
        StudioRegister,
        StudioRegisterMember,
        StudioReport,
        invoice_template,
    )

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.project = invoice_template()
    window.project.registers[0].members.append(
        StudioRegisterMember("warehouse", "Склад", "Измерение", "Строка", required=False)
    )
    window.project.registers.append(StudioRegister("Prices", "Сведения", [
        StudioRegisterMember("product", "Товар", "Измерение", "Ссылка", "Product"),
        StudioRegisterMember("price", "Цена", "Ресурс", "Десятичное"),
    ]))
    window.project.reports.append(StudioReport(
        "PriceHistory", "История цен", "Prices", ["period", "product", "price"],
        source_kind="register", as_of=True,
    ))
    window._load_project()

    def fill_dialog():
        dialog = app.activeModalWidget()
        name, title = dialog.findChildren(QLineEdit)
        name.setText("BalancesByWarehouse")
        title.setText("Остатки по складам")
        source, _, sort, ref = dialog.findChildren(QComboBox)
        source.setCurrentIndex(source.findData("register:Stock"))
        sort.setCurrentIndex(sort.findData("-quantity"))
        ref.setCurrentIndex(ref.findData("product"))
        group_list = dialog.findChildren(QListWidget)[1]
        for i in (0, 2):
            group_list.item(i).setCheckState(Qt.CheckState.Checked)
        for box in dialog.findChildren(QCheckBox):
            box.setChecked(True)
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()

    QTimer.singleShot(0, fill_dialog)
    window._edit_report(-1)
    report = window.project.reports[-1]
    assert report.source_kind == "register" and report.totals and report.as_of
    assert report.ref_filter == "product"
    assert report.group_by == ["product", "warehouse"]
    path = tmp_path / "report.decui.json"
    window.project.write(path)
    StudioProject.read(path).export(tmp_path)

    program = """
from datetime import date
from decimal import Decimal
from app import BalancesByWarehouse, PriceHistory, Prices, Product, Stock, WarehouseBalances
from decui import Database, set_record
from PySide6.QtWidgets import QApplication
from decui.ui.report_view import ReportView

qt = QApplication([])
db = Database.memory()
paper = db.save(Product(name='Бумага'))
pens = db.save(Product(name='Ручки'))
early, late = date(2026, 10, 1), date(2026, 10, 2)
set_record(db, Stock, {'product': paper.id, 'warehouse': 'A'}, {'quantity': 3}, period=early)
set_record(db, Stock, {'product': paper.id, 'warehouse': 'B'}, {'quantity': 5}, period=early)
set_record(db, Stock, {'product': paper.id, 'warehouse': 'A'}, {'quantity': 7}, period=late)
set_record(db, Stock, {'product': pens.id, 'warehouse': 'B'}, {'quantity': 2}, period=early)
dated = BalancesByWarehouse().execute(db, through=early, selected=paper.id)
assert dated == [
    {'product': 'Бумага', 'quantity': 5, 'warehouse': 'B', '_group_keys': {'product': paper.id}},
    {'product': 'Бумага', 'quantity': 3, 'warehouse': 'A', '_group_keys': {'product': paper.id}},
]
assert BalancesByWarehouse.columns[1].aggregate == 'sum'
view = ReportView(BalancesByWarehouse, db)
view._show_results(dated)
model = view._table.model()
assert not view._table.isSortingEnabled()
assert model.rowCount() == 6
assert model.index(0, 0).data() == 'Товар: Бумага'
assert model.index(0, 1).data() == '8'
assert model.index(1, 2).data() == '    Склад: B'
assert model.index(5, 0).data() == 'Итого'
assert model.index(5, 1).data() == '8'
assert BalancesByWarehouse.to_csv(dated).splitlines()[-1] == 'Итого;8;'
assert WarehouseBalances().execute(db, selected=paper.id) == [{'product': 'Бумага', 'quantity': 15}]
set_record(db, Prices, {'product': paper.id}, {'price': Decimal('4.50')}, period=early)
set_record(db, Prices, {'product': paper.id}, {'price': Decimal('6.50')}, period=late)
assert PriceHistory().execute(db, through=early) == [
    {'period': early, 'product': 'Бумага', 'price': Decimal('4.50')},
]
"""
    workspace = str(Path(__file__).resolve().parents[1])
    result = subprocess.run(
        [sys.executable, "-c", program], cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": workspace, "QT_QPA_PLATFORM": "offscreen"}, capture_output=True, text=True, timeout=15,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_grouped_report_keeps_reference_identity_and_detail_drilldown():
    from typing import ClassVar

    from PySide6.QtWidgets import QApplication

    from decui import Column, Database, Report
    from decui.ui.report_view import ReportView

    class ProductReport(Report):
        group_by = ("product",)
        columns: ClassVar[list[Column]] = [
            Column("Товар", "product"),
            Column("Количество", "quantity", aggregate="sum"),
        ]

    qt = QApplication.instance() or QApplication([])
    view = ReportView(ProductReport, Database.memory())
    details = [
        {
            "product": "Бумага", "quantity": quantity, "_group_keys": {"product": product_id},
            "_entity_class": ProductReport, "_entity_id": product_id,
        }
        for product_id, quantity in ((1, 3), (2, 5))
    ]
    view._show_results(details)
    model = view._table.model()
    assert [model.index(row, 1).data() for row in (0, 2, 4)] == ["3", "5", "8"]
    opened = []
    view.drill_down_requested.connect(lambda entity, entity_id: opened.append((entity, entity_id)))
    view._on_double_click(model.index(2, 0))
    view._on_double_click(model.index(3, 0))
    assert opened == [(ProductReport, 2)]
    qt.processEvents()


def test_studio_approval_roundtrip_and_posting_gate(tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import (
        QApplication,
        QDialogButtonBox,
        QPlainTextEdit,
        QTableWidget,
    )

    from decui.studio import StudioWindow
    from decui.studio_project import approval_template

    qt = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.project = approval_template()
    window.project.preview_role = "reviewer"
    window._load_project()
    window.entities.setCurrentRow(1)

    def edit_route():
        dialog = qt.activeModalWidget()
        status_input = dialog.findChild(QPlainTextEdit)
        assert status_input.toPlainText().splitlines()[0] == "Черновик"
        steps = dialog.findChild(QTableWidget)
        steps.item(0, 0).setText("Отправить заявку")
        steps.item(2, 3).setText("reviewer, lead")
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()

    QTimer.singleShot(0, edit_route)
    window._edit_workflow()
    path = tmp_path / "approval.decui.json"
    window.project.write(path)
    project = StudioProject.read(path)
    assert project == window.project
    entry = project.export(tmp_path)
    assert "set_role(" not in entry.read_text(encoding="utf-8")
    assert "set_role('reviewer')" in project.source(preview_database=tmp_path / "preview.sqlite3")
    program = """
import sqlite3
from decimal import Decimal
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox, QTableWidget
from app import Invoice, Product, Stock
from decui import Database, get_balance, set_role
from decui.ui.form import AutoForm

qt = QApplication([])
db = Database("approval.sqlite3")
product = db.save(Product(name='Бумага'))
invoice = db.save(Invoice(Items=[{'product': product.id, 'quantity': 3, 'price': Decimal('1')}]))
assert invoice.approval_status == 'Черновик'
stale = db.get(Invoice, invoice.id)
form = AutoForm(Invoice, db)
form.load_entity(invoice)
assert form._workflow_actions.currentText() == 'Отправить заявку'

QMessageBox.critical = lambda *args: None
assert not form._run_post()
assert not db.get(Invoice, invoice.id).is_posted
assert get_balance(db, Stock)[0]['quantity'] == 0

invoice.approval_status = 'Согласовано'
try:
    db.save(invoice)
except ValueError as exc:
    assert 'не разрешён' in str(exc)
else:
    raise AssertionError('Forbidden direct status update succeeded')
invoice.approval_status = 'Черновик'
form._run_workflow_action()
assert db.get(Invoice, invoice.id).approval_status == 'На согласовании'
try:
    db.transition(stale, 'Отправить заявку')
except ValueError as exc:
    assert 'изменился' in str(exc)
else:
    raise AssertionError('Action on stale copy succeeded')

form._workflow_actions.setCurrentText('Вернуть на доработку')
form._run_workflow_action()
assert invoice.approval_status == 'Черновик'
form._run_workflow_action()
assert form._workflow_actions.findText('Согласовать') == -1
before = db.workflow_history(invoice)
try:
    db.transition(invoice, 'Согласовать')
except PermissionError:
    pass
else:
    raise AssertionError('Restricted named action succeeded')
invoice.approval_status = 'Согласовано'
try:
    db.save(invoice)
except PermissionError:
    pass
else:
    raise AssertionError('Restricted direct state update succeeded')
assert db.workflow_history(invoice) == before
invoice.approval_status = 'На согласовании'
set_role('reviewer')
form.load_entity(invoice)
assert form._workflow_actions.findText('Согласовать') >= 0
form._workflow_actions.setCurrentText('Согласовать')
form._run_workflow_action()
assert form._workflow_actions.isHidden() and not form._workflow_box.isHidden()
assert invoice.approval_status == 'Согласовано'
assert form._run_post()
assert get_balance(db, Stock)[0]['quantity'] == 3
assert invoice.copy_for_edit(db).approval_status == 'Черновик'
reopened = Database("approval.sqlite3")
events = reopened.workflow_history(reopened.get(Invoice, invoice.id))
assert [(e.source, e.target, e.action) for e in events] == [
    ('На согласовании', 'Согласовано', 'Согласовать'),
    ('Черновик', 'На согласовании', 'Отправить заявку'),
    ('На согласовании', 'Черновик', 'Вернуть на доработку'),
    ('Черновик', 'На согласовании', 'Отправить заявку'),
    (None, 'Черновик', None),
]
assert all(e.occurred_at.tzinfo is not None for e in events)
assert [e.role for e in events] == ['reviewer', 'admin', 'admin', 'admin', 'admin']

def check_history():
    dialog = qt.activeModalWidget()
    table = dialog.findChild(QTableWidget)
    assert table.rowCount() == 5
    assert table.item(0, 1).text() == 'Согласовать'
    assert table.item(0, 4).text() == 'reviewer'
    dialog.accept()
QTimer.singleShot(0, check_history)
form._show_workflow_history()

draft = db.save(Invoice())
try:
    with db.transaction():
        db.transition(draft, 'Отправить заявку')
        assert len(db.workflow_history(draft)) == 2
        raise RuntimeError('rollback')
except RuntimeError:
    pass
assert db.get(Invoice, draft.id).approval_status == draft.approval_status == 'Черновик'
assert len(db.workflow_history(draft)) == 1

direct = db.get(Invoice, draft.id)
direct.approval_status = 'На согласовании'
db.save(direct)
assert db.workflow_history(direct)[0].action is None
deleted_id = draft.id
db.delete(direct)
replacement = db.save(Invoice())
assert replacement.id == deleted_id
assert len(db.workflow_history(replacement)) == 1

with sqlite3.connect('approval.sqlite3') as sqlite:
    sqlite.execute('ALTER TABLE _erp_workflow_events DROP COLUMN role')
    sqlite.execute("UPDATE _erp_config SET value = 'prior-schema' WHERE key = 'schema_hash'")
upgraded = Database('approval.sqlite3')
old_events = upgraded.workflow_history(upgraded.get(Invoice, invoice.id))
assert len(old_events) == 5 and all(e.role is None for e in old_events)
assert upgraded.workflow_history(upgraded.save(Invoice()))[0].role == 'reviewer'
"""
    workspace = str(Path(__file__).resolve().parents[1])
    result = subprocess.run(
        [sys.executable, "-c", program], cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": workspace, "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True, text=True, timeout=15, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_print_form_exports_saved_document_and_filters_hidden_values(tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLineEdit

    from decui.studio import StudioWindow
    from decui.studio_project import invoice_template

    qt = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.project = invoice_template()
    window.project.local_accounts = True
    window.project.entities[1].table_parts[0].fields[2].read_roles = ["pricing"]
    window._load_project()
    window.entities.setCurrentRow(1)

    def update_form():
        dialog = qt.activeModalWidget()
        dialog.findChild(QLineEdit).setText("Накладная склада")
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()

    QTimer.singleShot(0, update_form)
    window._edit_print_form()
    project_file = tmp_path / "print.decui.json"
    window.project.write(project_file)
    StudioProject.read(project_file).export(tmp_path)
    program = """
from decimal import Decimal
from pathlib import Path
from PySide6.QtWidgets import QApplication
from app import Invoice, Product
from decui import Database
from decui.accounts import Account, set_current_account

qt = QApplication([])
db = Database.memory()
set_current_account(Account('pricing', 'pricing'))
product = db.save(Product(name='Бумага <А4>'))
document = db.save(Invoice(Items=[{'product': product.id, 'quantity': 4, 'price': Decimal('125.32')}]))
print_form = document.__print_form__
document.Items[0]['price'] = Decimal('999')
html = print_form.render_html(db, document)
assert 'Накладная склада' in html
assert 'Бумага &lt;А4&gt;' in html
assert '125.32' in html and '999' not in html
set_current_account(Account('reader', 'reader'))
html = print_form.render_html(db, document)
assert 'Цена' not in html and '125.32' not in html
print_form.export_pdf(db, document, 'invoice.pdf')
assert Path('invoice.pdf').read_bytes().startswith(b'%PDF-')
"""
    workspace = str(Path(__file__).resolve().parents[1])
    result = subprocess.run(
        [sys.executable, "-c", program], cwd=tmp_path, capture_output=True, text=True, timeout=15,
        env={**os.environ, "PYTHONPATH": workspace, "QT_QPA_PLATFORM": "offscreen"},
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_studio_build_uses_export_settings_and_keeps_existing_executable(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from decui import studio

    qt = QApplication.instance() or QApplication([])
    window = studio.StudioWindow()
    window.project = goal_template()
    window.project.preview_role = "preview-user"
    window._load_project()

    def mock_builder(source, *, name, dist_dir):
        generated = source.read_text(encoding="utf-8")
        assert "preview.sqlite3" not in generated
        assert "preview-user" not in generated
        filename = name + (".exe" if sys.platform == "win32" else "")
        output = dist_dir / filename
        return [
            "-c",
            (
                "from pathlib import Path; "
                f"p = Path({str(output)!r}); p.parent.mkdir(); "
                "p.write_bytes(b'executable'); p.chmod(0o755)"
            ),
        ]

    monkeypatch.setattr(studio, "build_arguments", mock_builder)
    destination = tmp_path / "application"
    window._start_project("build", destination)
    assert window.process.waitForFinished(15_000)
    assert destination.read_bytes() == b"executable"
    if sys.platform != "win32":
        assert os.access(destination, os.X_OK)
    assert window.preview_dir is None
    destination.write_bytes(b"existing")
    window._start_project("build", destination)
    assert "уже существует" in window.console.toPlainText()
    assert destination.read_bytes() == b"existing"
    qt.processEvents()


def test_studio_jumps_to_local_and_generated_python_errors():
    from PySide6.QtWidgets import QApplication

    from decui.studio import StudioWindow

    qt = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.project = goal_template()
    window._load_project()
    window.entities.setCurrentRow(1)
    window.code.setPlainText("\n\ndef broken(:\n    pass")
    window.check()
    assert window.diagnostic_button.isEnabled()
    window.diagnostic_button.click()
    assert window.tabs.currentIndex() == 0
    assert window.code.textCursor().selectedText() == "def broken(:"
    assert window.code.textCursor().blockNumber() == 2

    window.code.clear()
    window.logic.setPlainText("raise RuntimeError('runtime test')")
    window.check()
    assert window.process.waitForFinished(15_000)
    assert window.diagnostic_button.isEnabled()
    assert "runtime test" in window.console.toPlainText()
    window.diagnostic_button.click()
    assert window.tabs.currentIndex() == 1
    assert window.logic.textCursor().selectedText() == "raise RuntimeError('runtime test')"

    window.entities.setCurrentRow(1)
    window.code.setPlainText("\n\ndef broken(self):\n    raise RuntimeError('inside object')")
    window.logic.setPlainText("Task().broken()")
    window.check()
    assert window.process.waitForFinished(15_000)
    assert "inside object" in window.console.toPlainText()
    window.diagnostic_button.click()
    assert window.tabs.currentIndex() == 0
    assert window.code.textCursor().blockNumber() == 3
    assert window.code.textCursor().selectedText().strip() == "raise RuntimeError('inside object')"

    window.code.clear()
    window.diagnostic_button.click()
    assert window.tabs.currentWidget() is window.source
    assert window.source.textCursor().selectedText().strip() == "raise RuntimeError('inside object')"
    assert window.preview_dir is None
    qt.processEvents()


def test_studio_stages_backup_without_touching_original_or_bypassing_login(tmp_path):
    import sqlite3

    from PySide6.QtWidgets import QApplication

    from decui.files import stage_decui_backup
    from decui.studio import StudioWindow

    qt = QApplication.instance() or QApplication([])
    project = goal_template()
    bootstrap = tmp_path / "bootstrap"
    project.export(bootstrap)
    archive = tmp_path / "snapshot.sqlite3"
    setup = """
from app import Goal
from decui import Database
import sys

db = Database.memory()
with db.session() as session:
    connection = session.connection()
    connection.exec_driver_sql("CREATE TABLE backup_marker (value TEXT)")
    connection.exec_driver_sql("INSERT INTO backup_marker VALUES ('original')")
db.backup(sys.argv[1])
"""
    workspace = str(Path(__file__).resolve().parents[1])
    result = subprocess.run(
        [sys.executable, "-c", setup, str(archive)], cwd=bootstrap,
        env={**os.environ, "PYTHONPATH": workspace}, capture_output=True, text=True, timeout=15, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    original = archive.read_bytes()

    window = StudioWindow()
    window.project = project
    window.project.preview_role = "test-role"
    window.project.logic = (
        "def configure_app(app: ERPApplication) -> None:\n"
        "    with app.database.session() as session:\n"
        "        cursor = session.connection().exec_driver_sql('SELECT value FROM backup_marker')\n"
        "        assert cursor.scalar() == 'original'\n"
        "        session.connection().exec_driver_sql(\"UPDATE backup_marker SET value = 'preview'\")\n"
        "    print('Working copy opened', flush=True)\n"
        "    raise SystemExit(0)"
    )
    window._load_project()
    window._start_project("backup", backup=archive)
    assert window.process.waitForFinished(15_000)
    assert "Working copy opened" in window.console.toPlainText()
    assert archive.read_bytes() == original
    assert window.preview_dir is None
    assert "set_role('test-role')" not in window._entry_snapshot[1]

    with sqlite3.connect(archive) as connection:
        connection.execute("CREATE TABLE _erp_accounts (login TEXT PRIMARY KEY)")
    staged = tmp_path / "working.sqlite3"
    assert stage_decui_backup(archive, staged)
    generated = window.project.source(preview_database=staged, backup_has_accounts=True)
    assert "local_accounts=True" in generated and "set_role(" not in generated
    qt.processEvents()


def test_studio_initial_data_resolves_dependencies_and_loads_only_once(tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialogButtonBox, QTableWidget

    from decui.studio import StudioWindow
    from decui.studio_project import invoice_template

    qt = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.project = invoice_template()
    window._load_project()

    def edit_seed():
        dialog = qt.activeModalWidget()
        dialog.findChild(QTableWidget).item(0, 1).setText("Бумага для склада")
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()

    QTimer.singleShot(0, edit_seed)
    window._edit_seed(0)
    window.project.initial_data.reverse()
    spec = tmp_path / "warehouse.decui.json"
    window.project.write(spec)
    project = StudioProject.read(spec)
    assert project.initial_data[0].key == "delivery"
    assert "first_run=_seed_initial_data" in project.source()
    assert "first_run=_seed_initial_data" not in project.source(
        preview_database=tmp_path / "backup.sqlite3", backup_has_accounts=False,
    )
    project.export(tmp_path)
    program = """
from app import Invoice, Product, _seed_initial_data
from decui import Database

db = Database('warehouse.sqlite3')
assert db.initialize(_seed_initial_data)
record = db.get(Invoice, db.list(Invoice)[0].id)
paper = db.filter(Product, name='Бумага для склада')[0]
assert record.Items[0]['product'] == paper.id
assert record.Items[0]['quantity'] == 12
assert not db.initialize(_seed_initial_data)
assert len(db.list(Product)) == 2
assert len(db.list(Invoice)) == 1
"""
    workspace = str(Path(__file__).resolve().parents[1])
    result = subprocess.run(
        [sys.executable, "-c", program], cwd=tmp_path, capture_output=True, text=True, timeout=15,
        env={**os.environ, "PYTHONPATH": workspace}, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_initial_data_rejects_circular_references():
    from decui.studio_project import StudioEntity, StudioSeed

    project = StudioProject(
        entities=[StudioEntity("Category", "Категории", fields=[
            StudioField("parent", "Родитель", kind="Ref", target="Category"),
        ])],
        initial_data=[
            StudioSeed("one", "Category", {"parent": "two"}),
            StudioSeed("two", "Category", {"parent": "one"}),
        ],
    )
    with pytest.raises(ValueError, match="по кругу"):
        project.source()



def test_field_dialog_updates_form_preview_before_saving():
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QLineEdit, QTabWidget

    from decui.studio import StudioWindow

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.project = goal_template()
    window._load_project()
    window.entities.setCurrentRow(0)
    window.saved = repr(window.project)
    window._field_list()[0].form_tab = "До изменения"
    observed = []

    def edit_draft():
        dialog = app.activeModalWidget()
        try:
            tabs = dialog.findChild(QTabWidget)
            observed.append(tabs.tabText(tabs.currentIndex()))
            dialog.findChild(QLineEdit, "field_form_tab").setText("После изменения")
            tabs = dialog.findChild(QTabWidget)
            observed.append(tabs.tabText(tabs.currentIndex()))
        finally:
            dialog.reject()

    QTimer.singleShot(0, edit_draft)
    window._field_dialog(0)
    assert observed == ["До изменения", "После изменения"]
    assert window._field_list()[0].form_tab == "До изменения"
    window.saved = repr(window.project)
    window.close()



def test_studio_field_order_follows_header_moves_and_survives_reload(tmp_path):
    from PySide6.QtWidgets import QApplication

    from decui.studio import StudioWindow
    from decui.studio_project import StudioEntity, StudioTablePart

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    main_fields = [StudioField(name, name) for name in ("first", "second", "third")]
    part_fields = [StudioField(name, name) for name in ("item", "quantity")]
    window.project = StudioProject(entities=[
        StudioEntity("Example", "Пример", fields=main_fields, table_parts=[
            StudioTablePart("Rows", "Строки", part_fields),
        ]),
    ])
    window._load_project()
    window.entities.setCurrentRow(0)
    window.fields.verticalHeader().moveSection(0, 2)
    assert window.fields.currentRow() == 2
    window._move_selected_field(-1)
    assert [window.fields.item(row, 0).text() for row in range(3)] == ["second", "first", "third"]
    window.table_part.setCurrentIndex(1)
    window.fields.verticalHeader().moveSection(1, 0)
    path = tmp_path / "order.decui.json"
    window.project.write(path)
    project = StudioProject.read(path)
    entity = project.entities[0]
    assert [field.name for field in entity.fields] == ["second", "first", "third"]
    assert [field.name for field in entity.table_parts[0].fields] == ["quantity", "item"]
    source = project.source()
    assert source.index("second:") < source.index("first:") < source.index("third:")
    assert source.index("quantity:") < source.index("item:")
    window.saved = repr(window.project)
    window.close()
    app.processEvents()



def test_studio_object_editor_scrolls_on_small_screen():
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QApplication, QPushButton, QScrollArea

    from decui.studio import StudioWindow

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.setFont(QFont("DejaVu Sans", 9))
    window.project = goal_template()
    window._load_project()
    window.entities.setCurrentRow(1)
    window.resize(800, 600)
    window.show()
    app.processEvents()
    assert (window.width(), window.height()) == (800, 600)
    page = window.tabs.widget(0)
    assert isinstance(page, QScrollArea)
    assert page.horizontalScrollBar().maximum() == 0
    assert page.verticalScrollBar().maximum() > 0
    page.ensureWidgetVisible(window.code)
    app.processEvents()
    assert page.viewport().rect().contains(window.code.geometry().translated(
        window.editor.mapTo(page.viewport(), window.editor.rect().topLeft())
    ))
    buttons = [button for button in window.editor.findChildren(QPushButton) if button.isVisible()]
    assert all(not left.geometry().intersects(right.geometry())
               for index, left in enumerate(buttons) for right in buttons[index + 1:])
    window.saved = repr(window.project)
    window.close()


def test_order_invoice_template_creates_and_posts_invoice_from_seed_order(tmp_path):
    from decui.studio_project import order_invoice_template

    project = order_invoice_template()
    path = tmp_path / "orders.decui.json"
    project.write(path)
    StudioProject.read(path).export(tmp_path)
    program = """
from decimal import Decimal
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox, QTableWidget, QTabWidget
from app import Invoice, SalesOrder, WarehouseBalances, _seed_initial_data
from decui import Database
from decui.ui.form import AutoForm

app = QApplication([])
db = Database.memory()
assert db.initialize(_seed_initial_data)
order = db.get(SalesOrder, db.list(SalesOrder)[0].id)
assert order.number == '00000001'
assert not db.list(Invoice)
form = AutoForm(SalesOrder, db)
form.load_entity(order)
action = next(action for action in form._basis_menu.actions() if action.text() == 'Создать накладную')
outcomes = []
errors = []
QMessageBox.warning = lambda *args: errors.append(str(args[-1]))
QMessageBox.critical = lambda *args: errors.append(str(args[-1]))

def post_invoice():
    dialog = app.activeModalWidget()
    try:
        invoice_form = dialog.findChild(AutoForm)
        outcomes.append(invoice_form._run_post())
    finally:
        dialog.accept()

QTimer.singleShot(0, post_invoice)
action.trigger()
assert outcomes == [True], errors
invoice = db.get(Invoice, db.list(Invoice)[0].id)
assert invoice.order_ref == order.id
assert invoice.comment == 'Доставить до обеда'
assert invoice.number == '00000001'
assert invoice.posted
assert [(row['quantity'], row['price']) for row in invoice.Items] == [
    (12, Decimal('380.00')), (40, Decimal('28.50')),
]
assert sorted(row['quantity'] for row in WarehouseBalances().execute(db)) == [12, 40]
assert sorted(row["quantity"] for rows in db.document_movements(invoice).values() for row in rows) == [12, 40]

movements_form = AutoForm(Invoice, db)
movements_form.load_entity(invoice)
displayed = []

def inspect_movements():
    dialog = app.activeModalWidget()
    try:
        tabs = dialog.findChild(QTabWidget)
        table = tabs.widget(0)
        assert isinstance(table, QTableWidget)
        displayed.append((tabs.tabText(0), sorted(
            (table.item(row, 1).text(), table.item(row, 2).text()) for row in range(table.rowCount())
        )))
    finally:
        dialog.reject()

QTimer.singleShot(0, inspect_movements)
movements_form._movements_button.click()
assert displayed == [("Stock", [("Бумага А4", "12"), ("Ручки синие", "40")])]

try:
    with db.transaction():
        db.unpost(invoice)
        assert not invoice.is_posted
        assert WarehouseBalances().execute(db) == []
        raise RuntimeError("Отменить операцию")
except RuntimeError:
    pass
assert invoice.is_posted
assert sorted(row['quantity'] for row in WarehouseBalances().execute(db)) == [12, 40]

invoice_form = AutoForm(Invoice, db)
invoice_form.load_entity(invoice)
invoice_form._widgets["comment"].setPlainText("Несохранённое изменение")
messages = []
def confirm(*args):
    messages.append(args[2])
    return QMessageBox.StandardButton.Yes
QMessageBox.question = confirm
assert not invoice_form._unpost_button.isHidden()
invoice_form._unpost_button.click()
assert "Несохранённые изменения" in messages[0]
assert not invoice_form._entity.is_posted
assert invoice_form._unpost_button.isHidden()
assert not db.get(Invoice, invoice.id).is_posted
assert db.get(Invoice, invoice.id).comment == "Доставить до обеда"
assert WarehouseBalances().execute(db) == []
assert db.document_movements(invoice) == {}
"""
    result = subprocess.run(
        [sys.executable, "-c", program], cwd=tmp_path, capture_output=True, text=True, timeout=15,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr



def test_studio_welcome_opens_example_and_local_guide(monkeypatch, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QAction, QDesktopServices
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QFileDialog, QPushButton

    from decui.cli import local_docs_path
    from decui.studio import StudioWindow

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.resize(800, 600)
    window.show()
    app.processEvents()
    assert window.welcome.isVisible()
    assert not window.editor.isVisible()
    urls = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: not urls.append(url))
    next(button for button in window.findChildren(QPushButton) if button.accessibleName() == "Учебник").click()
    next(button for button in window.findChildren(QPushButton) if button.text() == "Справка (оффлайн)").click()
    QTest.keyClick(window, Qt.Key.Key_F1)
    assert [Path(url.toLocalFile()) for url in urls] == [local_docs_path()] * 3
    next(button for button in window.welcome.findChildren(QPushButton) if "Заказы и накладные" in button.text()).click()
    assert window.project.title == "Заказы и накладные"
    assert window.editor.isVisible()
    assert not window.welcome.isVisible()
    description = tmp_path / "README.md"

    def accept_export(dialog):
        assert dialog.defaultSuffix() == "md"
        assert Path(dialog.selectedFiles()[0]).name == description.name
        dialog.selectFile(str(description))
        return 1

    monkeypatch.setattr(QFileDialog, "exec", accept_export)
    next(button for button in window.overview.findChildren(QPushButton)
         if button.text() == "Экспорт описания (README.md)").click()
    assert description.read_text(encoding="utf-8") == window.project.describe()
    window.saved = repr(window.project)
    window.new_project()
    first_app_id = window.project.app_id
    window.new_project()
    assert window.project.app_id != first_app_id
    assert window.project.app_id == window.app_id.text()
    window.close()



def test_studio_renaming_metadata_updates_dependent_settings():
    from decui.studio_project import order_invoice_template

    project = order_invoice_template()
    _, order, invoice = project.entities
    report = StudioReport("OrderNotes", "Заказы", order.name, ["instructions"], "-instructions", group_by=["instructions"])
    project.reports.append(report)
    for entity, part, old, new in (
        (order, "", "instructions", "delivery_notes"),
        (invoice, "", "comment", "delivery_comment"),
        (order, "Lines", "ordered_qty", "requested"),
        (invoice, "Items", "quantity", "received"),
    ):
        fields = next(table.fields for table in entity.table_parts if table.name == part) if part else entity.fields
        next(item for item in fields if item.name == old).name = new
        project.rename_field_references(entity, part, old, new)
    for entity, old, new in ((order, "Lines", "Detail"), (invoice, "Items", "Receipt")):
        entity.table_parts[0].name = new
        project.rename_table_references(entity, old, new)

    link = invoice.fields[0]
    assert link.basis_fields == {"delivery_comment": "delivery_notes"}
    assert link.basis_tables["Receipt"] == {
        "source": "Detail", "columns": {"product": "product", "received": "requested", "price": "price"},
    }
    seed = project.initial_data[-1]
    assert seed.values == {"delivery_notes": "Доставить до обеда"}
    assert seed.tables["Detail"][0]["requested"] == "12"
    assert report.columns == report.group_by == ["delivery_notes"]
    assert report.order_by == "-delivery_notes"
    assert invoice.movements[0].table_part == "Receipt"
    assert invoice.movements[0].mapping["quantity"] == "row:received"
    assert invoice.print_form.tables["Receipt"] == ["product", "received", "price"]
    compile(project.source(), "app.py", "exec")


def test_studio_column_migration_from_dialog_survives_export(tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QComboBox, QDialogButtonBox, QPushButton, QTableWidget

    from decui.studio import StudioWindow
    from decui.studio_project import order_invoice_template

    qt = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.project = order_invoice_template()
    window._load_project()
    observations = []

    def configure(owner_name, old_name, new_name):
        dialog = qt.activeModalWidget()
        try:
            next(button for button in dialog.findChildren(QPushButton) if button.text() == "Добавить строку").click()
            table = dialog.findChild(QTableWidget)
            owner = table.cellWidget(0, 0)
            target = table.cellWidget(0, 2)
            assert isinstance(owner, QComboBox) and isinstance(target, QComboBox)
            owner.setCurrentIndex(owner.findData(owner_name))
            target.setCurrentIndex(target.findData(new_name))
            table.item(0, 1).setText(old_name)
            observations.append(target.currentText())
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
        finally:
            if dialog.isVisible():
                dialog.reject()

    QTimer.singleShot(0, lambda: configure("SalesOrder.Lines", "previous_qty", "ordered_qty"))
    window._edit_column_renames()
    QTimer.singleShot(0, lambda: configure("SalesOrder", "PreviousLines", "Lines"))
    window._edit_column_renames(table_parts=True)
    order = next(entity for entity in window.project.entities if entity.name == "SalesOrder")
    lines = order.table_parts[0]
    qty = next(field for field in lines.fields if field.name == "ordered_qty")
    assert observations == [f"{qty.label} (ordered_qty)", f"{lines.label} (Lines)"]
    path = tmp_path / "orders.decui.json"
    window.project.write(path)
    project = StudioProject.read(path)
    assert project.table_part_renames == {"SalesOrder": {"PreviousLines": "Lines"}}
    assert project.column_renames == {"SalesOrder.Lines": {"previous_qty": "ordered_qty"}}
    for options in ({}, {"preview_database": tmp_path / "copy.sqlite3", "backup_has_accounts": False}):
        assert "_DECUI_TABLE_PART_RENAMES = {'SalesOrder': {'PreviousLines': 'Lines'}}" in project.source(**options)
        assert "_DECUI_COLUMN_RENAMES = {'SalesOrder.Lines': {'previous_qty': 'ordered_qty'}}" in project.source(**options)
    with pytest.raises(ValueError, match="проверьте старые и новые имена"):
        project.validate_column_renames({"SalesOrder.Lines": {"product": "ordered_qty"}})
    window.saved = repr(window.project)
    window.close()


def test_studio_checks_migration_on_copy_without_opening_app(tmp_path):
    import sqlite3
    from contextlib import closing

    from PySide6.QtWidgets import QApplication

    from decui.studio import StudioWindow
    from decui.studio_project import StudioEntity

    app = QApplication.instance() or QApplication([])
    archive = tmp_path / "old.sqlite3"
    with closing(sqlite3.connect(archive)) as connection, connection:
        connection.executescript("""
            CREATE TABLE _erp_config (key TEXT PRIMARY KEY, value TEXT);
            INSERT INTO _erp_config VALUES ('schema_hash', 'legacy');
            CREATE TABLE buyer (id INTEGER PRIMARY KEY, previous_name TEXT);
            INSERT INTO buyer VALUES (1, 'Покупатель');
        """)
    window = StudioWindow()
    window.project = StudioProject(
        entities=[StudioEntity("Buyer", "Покупатели", fields=[StudioField("name", "Имя")])],
        column_renames={"Buyer": {"previous_name": "name"}},
        logic="def configure_app(app):\n    raise RuntimeError('GUI must not start')",
    )
    window._load_project()
    original = archive.read_bytes()
    window._start_project("migration", backup=archive)
    assert window.process.waitForFinished(15_000)
    assert "Копия базы открыта" in window.console.toPlainText()
    assert "переименована колонка «previous_name» → «name»" in window.console.toPlainText()
    assert window.process.exitCode() == 0
    assert window.preview_dir is None
    assert archive.read_bytes() == original

    with closing(sqlite3.connect(archive)) as connection, connection:
        connection.execute("ALTER TABLE buyer ADD COLUMN name TEXT")
    original = archive.read_bytes()
    window._start_project("migration", backup=archive)
    assert window.process.waitForFinished(15_000)
    assert "существуют оба столбца" in window.console.toPlainText()
    assert window.process.exitCode() == 1
    assert archive.read_bytes() == original
    with closing(sqlite3.connect(archive)) as connection, connection:
        connection.execute("ALTER TABLE buyer DROP COLUMN previous_name")
    original = archive.read_bytes()
    window._start_project("migration", backup=archive)
    assert window.process.waitForFinished(15_000)
    assert window.process.exitCode() == 0
    assert "колонка «name» уже существует" in window.console.toPlainText()
    assert archive.read_bytes() == original
    window.saved = repr(window.project)
    window.close()
    app.processEvents()


def test_studio_list_configuration_exports_visible_order_and_default_sort(tmp_path):
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtWidgets import QApplication, QComboBox, QDialogButtonBox, QListWidget

    from decui.studio import StudioWindow
    from decui.studio_project import StudioEntity

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.project = StudioProject(entities=[
        StudioEntity("PriceItem", "Товары", fields=[
            StudioField("name", "Название"),
            StudioField("price", "Цена", "Integer"),
            StudioField("note", "Заметка"),
        ]),
    ])
    window._load_project()

    def configure():
        dialog = app.activeModalWidget()
        try:
            fields = dialog.findChild(QListWidget)
            fields.item(2).setCheckState(Qt.CheckState.Unchecked)
            fields.insertItem(0, fields.takeItem(1))
            sort, direction = dialog.findChildren(QComboBox)
            sort.setCurrentIndex(sort.findData("price"))
            direction.setCurrentIndex(1)
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
        finally:
            if dialog.isVisible():
                dialog.reject()

    QTimer.singleShot(0, configure)
    window._edit_list_columns()
    path = tmp_path / "prices.decui.json"
    window.project.write(path)
    project = StudioProject.read(path)
    assert project.entities[0].list_columns == ["price", "name"]
    assert project.entities[0].list_order == "-price"
    project.export(tmp_path)
    program = """
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from app import PriceItem
from decui import Database
from decui.ui.listview import ListView

app = QApplication([])
db = Database.memory()
db.save(PriceItem(name="Бумага", price=3, note="Первая"))
db.save(PriceItem(name="Папка", price=10, note="Вторая"))
view = ListView(PriceItem, db)
model = view._table.model()
assert [model.headerData(i, Qt.Orientation.Horizontal) for i in range(model.columnCount())] == ["Цена", "Название"]
assert model.data(model.index(0, 0)) == "10"
"""
    result = subprocess.run(
        [sys.executable, "-c", program], cwd=tmp_path, capture_output=True, text=True, timeout=15,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    window.saved = repr(window.project)
    window.close()


def test_studio_exposes_plain_method_as_action(tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QComboBox, QDialogButtonBox, QPushButton, QTableWidget

    from decui.studio import StudioWindow
    from decui.studio_project import StudioEntity

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.project = StudioProject(local_accounts=True, entities=[
        StudioEntity("ActionCatalog", "Карточки", fields=[StudioField("name", "Имя")], code=(
            "def mark(self):\n    self.name = 'Готово'\n\n"
            "def needs_argument(self, value):\n    self.name = value"
        )),
    ])
    window._load_project()
    offered = []

    def configure():
        dialog = app.activeModalWidget()
        try:
            next(button for button in dialog.findChildren(QPushButton) if button.text() == "Добавить действие").click()
            table = dialog.findChild(QTableWidget)
            method = table.cellWidget(0, 0)
            assert isinstance(method, QComboBox)
            offered.extend(method.itemText(index) for index in range(method.count()))
            table.item(0, 1).setText("Отметить")
            table.item(0, 2).setText("accountant")
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
        finally:
            if dialog.isVisible():
                dialog.reject()

    QTimer.singleShot(0, configure)
    window._edit_commands()
    assert offered == ["mark"]
    assert window.project.entities[0].commands == {"mark": "Отметить"}
    assert window.project.entities[0].command_roles == {"mark": ["accountant"]}
    source = window.project.source()
    assert "mark = command('Отметить')(mark)" in source
    path = tmp_path / "actions.decui.json"
    window.project.write(path)
    StudioProject.read(path).export(tmp_path)
    result = subprocess.run(
        [sys.executable, "-c", """from app import ActionCatalog
from decui import Database
from decui.accounts import Account, set_current_account
from decui.ui.form import AutoForm
from PySide6.QtWidgets import QApplication, QPushButton
app = QApplication([])
db = Database.memory()
set_current_account(Account("clerk", "clerk"))
draft = ActionCatalog(name="Черновик")
form = AutoForm(ActionCatalog, db)
form.load_entity(draft)
assert not any(button.text() == "Отметить" for button in form.findChildren(QPushButton))
try:
    db.execute_command(draft, "mark")
except PermissionError:
    pass
else:
    raise AssertionError("Unauthorized command accepted")
assert draft.name == "Черновик"
set_current_account(Account("bookkeeper", "accountant"))
record = db.execute_command(draft, "mark")
assert db.get(ActionCatalog, record.id).name == "Готово"
"""],
        cwd=tmp_path, capture_output=True, text=True, timeout=15, check=False,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    window.saved = repr(window.project)
    window.close()


def test_studio_can_create_action_method_and_cancel_draft(monkeypatch):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialogButtonBox, QInputDialog, QPushButton

    from decui.studio import StudioWindow
    from decui.studio_project import StudioEntity

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.project = StudioProject(entities=[StudioEntity("Product", "Товары")])
    window._load_project()
    monkeypatch.setattr(QInputDialog, "getText", lambda *_args, **_kwargs: ("mark", True))

    def create(save):
        dialog = app.activeModalWidget()
        try:
            next(button for button in dialog.findChildren(QPushButton) if button.text() == "Создать метод…").click()
            which = QDialogButtonBox.StandardButton.Save if save else QDialogButtonBox.StandardButton.Cancel
            dialog.findChild(QDialogButtonBox).button(which).click()
        finally:
            if dialog.isVisible():
                dialog.reject()

    QTimer.singleShot(0, lambda: create(False))
    window._edit_commands()
    assert window.code.toPlainText() == ""
    assert window.project.entities[0].commands == {}

    QTimer.singleShot(0, lambda: create(True))
    window._edit_commands()
    assert window.code.toPlainText() == "def mark(self) -> None:\n    pass\n"
    assert window.code.textCursor().selectedText() == "pass"
    assert window.project.entities[0].commands == {"mark": "Новое действие"}
    assert "mark = command('Новое действие')(mark)" in window.project.source()
    window.saved = repr(window.project)
    window.close()


def test_studio_python_editor_indents_suites_and_highlights_multiline_strings():
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QTextCursor
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from decui.ui.python_editor import PythonEditor

    app = QApplication.instance() or QApplication([])
    editor = PythonEditor()
    editor.setPlainText('def handle(self):  # комментарий')
    editor.moveCursor(QTextCursor.MoveOperation.End)
    QTest.keyClick(editor, Qt.Key.Key_Return)
    assert editor.toPlainText().endswith("\n    ")
    QTest.keyClick(editor, Qt.Key.Key_Tab)
    assert editor.toPlainText().endswith("\n        ")

    editor.setPlainText('    text = "# строка:"')
    editor.moveCursor(QTextCursor.MoveOperation.End)
    QTest.keyClick(editor, Qt.Key.Key_Return)
    assert editor.toPlainText().endswith("\n    ")

    editor.setPlainText('text = """Первая\n# часть строки\n"""\nreturn 3')
    editor._highlighter.rehighlight()
    app.processEvents()
    middle = editor.document().findBlockByNumber(1).layout().formats()
    assert [(span.format.foreground().color().name(), span.length) for span in middle] == [("#17653e", 14)]


def test_preview_shows_command_traceback_while_process_is_running():
    import time

    from PySide6.QtCore import QProcess
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from decui.studio import StudioWindow
    from decui.studio_project import StudioEntity

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.project = StudioProject(
        entities=[StudioEntity(
            "PreviewItem", "Товары",
            fields=[StudioField("name", "Имя")],
            code="def fail(self):\n    raise RuntimeError('Ошибка тестовой команды')",
            commands={"fail": "Проверка"},
        )],
        logic="""def configure_app(app):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMessageBox

    def click():
        QMessageBox.critical = lambda *args: None
        window = app.main_window
        window._on_create(PreviewItem)
        window._active_widget._execute_command("fail")

    QTimer.singleShot(0, click)
""",
    )
    window._load_project()
    window.preview()
    try:
        deadline = time.monotonic() + 8
        while "RuntimeError: Ошибка тестовой команды" not in window.console.toPlainText() and time.monotonic() < deadline:
            QTest.qWait(30)
        assert window.process.state() == QProcess.ProcessState.Running
        assert "RuntimeError: Ошибка тестовой команды" in window.console.toPlainText()
        assert window.diagnostic_button.isEnabled()
        window.diagnostic_button.click()
        assert window.tabs.currentIndex() == 0
        assert window.code.textCursor().selectedText().strip() == "raise RuntimeError('Ошибка тестовой команды')"
    finally:
        if window.process.state() != QProcess.ProcessState.NotRunning:
            window.process.kill()
            window.process.waitForFinished(5000)
        window.saved = repr(window.project)
        window.close()
        app.processEvents()


def test_studio_dependent_ref_editor_roundtrip_export_and_validation(tmp_path):
    import json

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QComboBox, QDialogButtonBox, QLineEdit

    from decui.studio import StudioWindow
    from decui.studio_project import StudioEntity

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.project = StudioProject(entities=[
        StudioEntity("Buyer", "Покупатели", fields=[StudioField("name", "Имя")]),
        StudioEntity("Address", "Адреса", fields=[
            StudioField("owner", "Владелец", "Ref", target="Buyer"),
        ]),
        StudioEntity("Order", "Заказы", kind="Документ", fields=[
            StudioField("buyer", "Покупатель", "Ref", target="Buyer"),
            StudioField("address", "Доставка", "Ref", target="Address", representation_field="owner", auto_fill="owner"),
            StudioField("owner", "Владелец", "Ref", target="Buyer"),
        ]),
    ])
    window._load_project()
    window.entities.setCurrentRow(2)
    legacy_path = tmp_path / "previous.decui.json"
    window.project.write(legacy_path)
    raw = json.loads(legacy_path.read_text(encoding="utf-8"))
    for entity in raw["entities"]:
        for field in entity["fields"]:
            field.pop("choice_filter")
    legacy_path.write_text(json.dumps(raw), encoding="utf-8")
    assert StudioProject.read(legacy_path) == window.project

    saved_choices = []

    def fill_filter():
        dialog = app.activeModalWidget()
        saved_choices.extend(
            (box.currentText(), box.currentData())
            for box in dialog.findChildren(QComboBox) if box.isEditable() and box.findData("owner") >= 0
        )
        dialog.findChild(QLineEdit, "field_choice_filter").setText("owner=buyer")
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()

    QTimer.singleShot(0, fill_filter)
    window._field_dialog(1)
    project = window.project
    assert saved_choices == [("Владелец (owner)", "owner")] * 2
    assert project.entities[2].fields[1].representation_field == "owner"
    assert project.entities[2].fields[1].auto_fill == "owner"
    assert project.entities[2].fields[1].choice_filter == {"owner": "buyer"}
    address, order = project.entities[1:]
    address.fields[0].name = "customer"
    project.rename_field_references(address, "", "owner", "customer")
    order.fields[2].name = "customer"
    project.rename_field_references(order, "", "owner", "customer")
    order.fields[0].name = "client"
    project.rename_field_references(order, "", "buyer", "client")
    assert order.fields[1].choice_filter == {"customer": "client"}

    path = tmp_path / "delivery.decui.json"
    project.write(path)
    restored = StudioProject.read(path)
    assert restored == project
    entry = restored.export(tmp_path / "export")
    assert "choice_filter={'customer': 'client'}" in entry.read_text(encoding="utf-8")

    def check(entry):
        return subprocess.run(
            [sys.executable, "-m", "decui.cli", "check", str(entry)],
            capture_output=True, text=True, check=False, timeout=15,
        )

    result = check(entry)
    assert result.returncode == 0, result.stdout + result.stderr
    restored.entities[2].fields[1].choice_filter = {"customer": "missing"}
    invalid = check(restored.export(tmp_path / "invalid"))
    assert invalid.returncode == 1
    assert "Order.address: неизвестное поле источника «missing»" in invalid.stdout

    window.saved = repr(window.project)
    window.close()


def test_studio_choice_filter_validation_returns_focus(monkeypatch):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLineEdit, QMessageBox

    from decui.studio import StudioWindow
    from decui.studio_project import StudioEntity, StudioField, StudioProject

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.project = StudioProject(entities=[
        StudioEntity("Buyer", "Покупатели", fields=[StudioField("name", "Имя")]),
        StudioEntity("Address", "Адреса", fields=[StudioField("owner", "Владелец", "Ref", target="Buyer")]),
        StudioEntity("Order", "Заказы", kind="Документ", fields=[
            StudioField("buyer", "Покупатель", "Ref", target="Buyer"),
            StudioField("address", "Доставка", "Ref", target="Address"),
        ]),
    ])
    window._load_project()
    window.entities.setCurrentRow(2)
    warnings = []
    focused = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *_a: warnings.append(_a[-1]))

    def submit_invalid():
        dialog = app.activeModalWidget()
        try:
            choice_edit = dialog.findChild(QLineEdit, "field_choice_filter")
            choice_edit.setText("bad syntax")
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
            app.processEvents()
            focused.append(choice_edit.hasFocus())
        finally:
            dialog.reject()

    QTimer.singleShot(0, submit_invalid)
    window._field_dialog(1)
    assert len(warnings) == 1
    assert "Укажите уникальные пары полей" in warnings[0]
    assert focused == [True]
    window.saved = repr(window.project)
    window.close()


def test_studio_extended_field_and_entity_options_roundtrip_and_execute(tmp_path):
    from decui.studio_project import StudioEntity, suggest_identifier

    assert suggest_identifier("Цена закупки") == "tsena_zakupki"
    assert suggest_identifier("Заказы клиентов", pascal=True) == "ZakazyKlientov"
    assert suggest_identifier("123 номер") == "f_123_nomer"
    assert suggest_identifier("Дата") == "data"
    assert suggest_identifier("id") == "id_value"

    project = StudioProject(
        title="Расширенный учёт",
        app_id="ext-studio",
        start_target="Order",
        window_width=1360,
        window_height=840,
        entities=[
            StudioEntity("Product", "Товары", fields=[
                StudioField("sku", "Артикул", max_length=20, required=True, unique=True),
                StudioField("name", "Название", required=True),
                StudioField(
                    "price", "Цена", kind="Decimal", precision=12, scale=3,
                    min_value="0.000", max_value="999999.999", currency="RUB", default="10.500",
                ),
                StudioField("tags", "Метки", kind="Choice", choices="Хит, Новинка, Акция", multi=True),
            ]),
            StudioEntity(
                "Order", "Заказы", kind="Документ",
                numbering_prefix="ORD", numbering_pattern="{prefix}-{year}-{seq:04d}",
                check_sequence=True,
                fields=[
                    StudioField(
                        "product", "Товар", kind="Ref", required=True, target="Product",
                        representation_field="sku", auto_fill="price",
                    ),
                    StudioField("price", "Цена", kind="Decimal", precision=12, scale=3, currency="RUB"),
                    StudioField("qty", "Количество", kind="Integer", min_value="1", max_value="100", default="2"),
                    StudioField("ship_date", "Дата отгрузки", kind="Date", default="today"),
                    StudioField("created_at", "Создано", kind="DateTime", default="now"),
                ],
            ),
        ],
    )
    spec = tmp_path / "ext.decui.json"
    project.write(spec)
    restored = StudioProject.read(spec)
    assert restored == project
    generated = restored.source()
    assert "max_length=20" in generated
    assert "precision=12, scale=3" in generated
    assert "currency='RUB'" in generated
    assert "multi=True" in generated
    assert "representation_field='sku'" in generated
    assert "auto_fill='price'" in generated
    assert "default=datetime.date.today" in generated
    assert "default=datetime.datetime.now" in generated
    assert "__sequence__ = True" in generated
    assert "'pattern': '{prefix}-{year}-{seq:04d}'" in generated
    assert "start=Order" in generated
    assert "window_size=(1360, 840)" in generated

    restored.export(tmp_path)
    program = """
import datetime
from decimal import Decimal
from PySide6.QtWidgets import QApplication
from app import Order, Product
from decui import Database, SequenceViolationError
from decui.ui.form import AutoForm

app = QApplication([])
db = Database.memory()
prod = db.save(Product(sku='SKU-01', name='Кофе', price=Decimal('125.500'), tags='Хит|Акция'), validate=True)
assert prod.tags == 'Хит|Акция'

form = AutoForm(Order, db)
form.load_new()
combo = form._widgets['product']
assert combo.itemText(1) == 'SKU-01'
combo.setCurrentIndex(1)
assert form._widgets['price'].value() == 125.5

later = db.save(Order(
    product=prod.id, price=Decimal('125.500'), qty=2,
    date=datetime.datetime(2026, 11, 20, 12, 0),
), validate=True)
assert later.number.startswith('ORD-2026-')
db.post(later)

earlier = db.save(Order(
    product=prod.id, price=Decimal('125.500'), qty=1,
    date=datetime.datetime(2026, 11, 10, 12, 0),
), validate=True)
try:
    db.post(earlier)
except SequenceViolationError:
    pass
else:
    raise AssertionError('Expected SequenceViolationError for out-of-order posting')
"""
    result = subprocess.run(
        [sys.executable, "-c", program], cwd=tmp_path, capture_output=True, text=True, timeout=15,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_crm_delivery_template_export_line_item_report_and_smoke_tests(tmp_path):
    from decui.studio_project import crm_delivery_template

    project = crm_delivery_template()
    spec = tmp_path / "crm.decui.json"
    project.write(spec)
    restored = StudioProject.read(spec)
    assert restored == project

    bundle = tmp_path / "bundle"
    entry = restored.export_full_project(bundle)
    assert entry.is_file()
    for filename in ("app.py", "test_app.py", "README.md", ".gitignore", "studio-crm-delivery.decui.json"):
        assert (bundle / filename).is_file()

    check = subprocess.run(
        [sys.executable, "-m", "decui.cli", "check", str(entry)],
        capture_output=True, text=True, timeout=15, check=False,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
    )
    assert check.returncode == 0, check.stdout + check.stderr

    smoke = subprocess.run(
        [sys.executable, "-m", "pytest", "-v", "test_app.py"],
        cwd=bundle, capture_output=True, text=True, timeout=15, check=False,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
    )
    assert smoke.returncode == 0, smoke.stdout + smoke.stderr

    program = """
import datetime
from decimal import Decimal
from app import Customer, DeliveryOrder, SalesLinesReport, _seed_initial_data
from decui import Database
from decui.reports import RefParam

db = Database.memory()
assert db.initialize(_seed_initial_data)
order = db.get(DeliveryOrder, db.list(DeliveryOrder)[0].id)
assert order.is_posted
assert order.total == Decimal('3850.00')
assert SalesLinesReport._report_meta.params['selected'].from_record is True
rows = SalesLinesReport().execute(db)
assert len(rows) == 2
assert sum(r['amount'] for r in rows) == Decimal('3850.00')
today = datetime.date.today()
assert len(SalesLinesReport().execute(db, date_from=today, date_to=today)) == 2
tomorrow = today + datetime.timedelta(days=1)
assert SalesLinesReport().execute(db, date_from=tomorrow, date_to=tomorrow) == []
"""
    verify = subprocess.run(
        [sys.executable, "-c", program], cwd=bundle, capture_output=True, text=True, timeout=15,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
        check=False,
    )
    assert verify.returncode == 0, verify.stdout + verify.stderr


def test_studio_tools_overview_reminders_roles_and_db_inspector(tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QComboBox, QDialogButtonBox, QLineEdit, QPushButton

    from decui.studio import StudioWindow
    from decui.studio_project import StudioEntity, StudioReminder, crm_delivery_template
    from decui.studio_tools import DatabaseInspectorDialog, FormPreviewDialog, RolesOverviewDialog

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.project = crm_delivery_template()
    window.project.local_accounts = True
    window.project.entities[3].permissions = {"read": ["sales"], "create": ["sales"], "update": ["sales"], "delete": [], "post": ["sales"]}
    window.project.reminders.append(StudioReminder("DeliveryOrder", "due_date", "posted", "number", 30))
    window._load_project()

    # Entity filter, duplicate, reorder
    assert window.entities.count() == 4
    window.entity_filter.setText("достав")
    assert window.entities.count() == 2
    window.entity_filter.clear()
    assert window.entities.count() == 4
    window.entities.setCurrentRow(0)
    window._duplicate_entity()
    assert len(window.project.entities) == 5
    assert window.project.entities[1].name == "CustomerCopy"
    window._remove_entity_silent = window.project.entities.pop(1)
    window._refresh_entity_list(select_index=0)

    # Duplicate field
    window.fields.selectRow(0)
    window._duplicate_field()
    assert len(window.project.entities[0].fields) == 4
    window.project.entities[0].fields.pop(1)
    window._show_fields()

    # Reminders export
    source = window.project.source()
    assert "app.enable_reminders([DeliveryOrder], date_field='due_date', done_field='posted', title_field='number', notify_before_minutes=30)" in source

    # Overview tab & diagnostics jump
    window.tabs.setCurrentWidget(window.overview)
    assert "Справочников: 3" in window.overview.stats.text()
    window.project.entities[0].fields[0].name = "123bad"
    window.overview.refresh(window.project)
    assert window.overview.diag_list.count() >= 1
    window.project.entities[0].fields[0].name = "name"

    # Roles overview & Form preview dialogs
    roles_dlg = RolesOverviewDialog(window, window.project)
    assert roles_dlg.isVisible() is False
    roles_dlg.deleteLater()

    window.entities.setCurrentRow(3)
    preview_dlg = FormPreviewDialog(window, window.current, window._form_preview)
    preview_dlg.deleteLater()

    # Persistent working DB + Database Inspector + Smoke test runner
    db_file = tmp_path / "work.sqlite3"
    window.project.export(tmp_path)
    seed_script = """
from app import _seed_initial_data
from decui import Database
from decui.accounts import Account, set_current_account
set_current_account(Account('admin', 'admin'))
db = Database('work.sqlite3')
db.initialize(_seed_initial_data)
"""
    res = subprocess.run(
        [sys.executable, "-c", seed_script], cwd=tmp_path, capture_output=True, text=True, timeout=15,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}, check=False,
    )
    assert res.returncode == 0, res.stdout + res.stderr

    inspector = DatabaseInspectorDialog(window, db_file)
    assert inspector.tables.count() >= 4
    assert "Таблиц:" in inspector.summary.text()
    inspector.deleteLater()

    # Run smoke tests through Studio QProcess
    window.run_smoke_tests()
    assert window.process.waitForFinished(20_000)
    assert window.process.exitCode() == 0, window.console.toPlainText()
    assert "passed" in window.console.toPlainText()

    # Test Reminders dialog interactive edit
    def save_reminders():
        dlg = app.activeModalWidget()
        dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()

    QTimer.singleShot(0, save_reminders)
    window._edit_reminders()

    # Test ChoiceFilterDialog helper button inside _field_dialog
    window.entities.setCurrentRow(3)

    def inspect_choice_filter_button():
        dlg = app.activeModalWidget()
        btn = next(b for b in dlg.findChildren(QPushButton) if b.text() == "Подобрать…")
        assert btn.isVisible()
        dlg.reject()

    QTimer.singleShot(0, inspect_choice_filter_button)
    window._field_dialog(3)

    window.saved = repr(window.project)
    window.close()


def test_python_editor_line_numbers_indent_dedent_and_find():
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QTextCursor
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from decui.ui.python_editor import PythonEditor

    app = QApplication.instance() or QApplication([])
    editor = PythonEditor()
    editor.setPlainText("alpha\nbeta\ngamma")
    cursor = editor.textCursor()
    cursor.movePosition(QTextCursor.MoveOperation.Start)
    cursor.movePosition(QTextCursor.MoveOperation.Down, QTextCursor.MoveMode.KeepAnchor, 1)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Tab)
    assert editor.toPlainText() == "    alpha\n    beta\ngamma"
    QTest.keyClick(editor, Qt.Key.Key_Backtab)
    assert editor.toPlainText() == "alpha\nbeta\ngamma"

    editor.open_find()
    assert editor.find_text("beta")
    assert editor.textCursor().selectedText() == "beta"
    assert not editor.find_text("missing")
    app.processEvents()


def test_studio_report_advanced_dialog_and_persistent_working_db(tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QDialogButtonBox, QLineEdit, QPushButton

    from decui.studio import StudioWindow
    from decui.studio_project import crm_delivery_template
    from decui.studio_tools import ReportAdvancedDialog

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.project = crm_delivery_template()
    project_file = tmp_path / "crm.decui.json"
    window.path = project_file
    window.project.write(project_file)
    window.saved = repr(window.project)
    window._load_project()

    # Edit existing report via ReportAdvancedDialog
    def edit_report_with_advanced():
        dlg = app.activeModalWidget()
        adv_btn = next(b for b in dlg.findChildren(QPushButton) if "формат колонок" in b.text())

        def configure_adv():
            adv = app.activeModalWidget()
            assert isinstance(adv, ReportAdvancedDialog)
            adv.section.setCurrentText("Аналитика")
            adv.auto_run.setChecked(False)
            adv.from_record.setChecked(True)
            adv.table.item(4, 3).setText("~")
            adv.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()

        QTimer.singleShot(0, configure_adv)
        adv_btn.click()
        dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()

    QTimer.singleShot(0, edit_report_with_advanced)
    window._edit_report(0)
    rep = window.project.reports[0]
    assert rep.section == "Аналитика"
    assert rep.auto_run is False
    assert rep.ref_filter_from_record is True
    assert rep.column_options["amount"]["prefix"] == "~"
    generated = window.project.source()
    assert "__section__ = 'Аналитика'" in generated
    assert "auto_run = False" in generated
    assert "prefix='~'" in generated

    # Test persistent working DB execution, migration check, backup, and cleanup
    work_db = window._resolve_working_db()
    assert work_db == tmp_path / "crm.sqlite3"
    window.logic.setPlainText(
        "def configure_app(app):\n"
        "    print('persistent-ok', app.database._path, flush=True)\n"
        "    raise SystemExit(0)"
    )
    try:
        window.preview_persistent()
        assert window.process.waitForFinished(15_000)
        assert window.process.exitCode() == 0, window.console.toPlainText()
        assert work_db.is_file()
        assert "persistent-ok" in window.console.toPlainText()

        window.logic.clear()
        window.check_working_db_migration()
        assert window.process.waitForFinished(15_000)
        assert window.process.exitCode() == 0, window.console.toPlainText()
        assert "Копия базы открыта" in window.console.toPlainText()

        from contextlib import closing
        import sqlite3
        from decui.files import copy_sqlite

        backup_copy = tmp_path / "manual-backup.sqlite3"
        uri = work_db.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as src, closing(sqlite3.connect(backup_copy)) as dst:
            copy_sqlite(src, dst)
        assert backup_copy.is_file()
    finally:
        if window.process.state() != window.process.ProcessState.NotRunning:
            window.process.kill()
            window.process.waitForFinished(5000)
        window.saved = repr(window.project)
        window.close()


@pytest.mark.parametrize("factory_name", [
    "goal_template",
    "invoice_template",
    "order_invoice_template",
    "approval_template",
    "crm_delivery_template",
    "purchase_prices_template",
])
def test_all_studio_templates_pass_check_and_generated_smoke_tests(tmp_path, factory_name):
    import decui.studio_project as sp

    project = getattr(sp, factory_name)()
    project.export_full_project(tmp_path)
    check = subprocess.run(
        [sys.executable, "-m", "decui.cli", "check", str(tmp_path / "app.py")],
        capture_output=True, text=True, timeout=15, check=False,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
    )
    assert check.returncode == 0, check.stdout + check.stderr
    smoke = subprocess.run(
        [sys.executable, "-m", "pytest", "-v", "test_app.py"],
        cwd=tmp_path, capture_output=True, text=True, timeout=15, check=False,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
    )
    assert smoke.returncode == 0, smoke.stdout + smoke.stderr


def test_purchase_prices_calculations_validations_and_field_options(tmp_path):
    from decimal import Decimal
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QDialogButtonBox, QLineEdit, QMessageBox
    from decui.studio import StudioWindow
    from decui.studio_project import StudioCalculation, StudioValidation, purchase_prices_template
    from decui.studio_tools import CalculationsValidationsDialog

    project = purchase_prices_template()
    project.export_full_project(tmp_path / "app_dir")
    script = (
        "from decimal import Decimal\n"
        "from decui import Database\n"
        "import app\n"
        "db = Database.memory()\n"
        "db.initialize(app._seed_initial_data)\n"
        "sup = db.filter(app.Supplier, name='ООО Север')[0]\n"
        "paper = db.filter(app.Product, name='Бумага А4')[0]\n"
        "order = app.PurchaseOrder(supplier=sup.id, Items=[{'product': paper.id, 'quantity': 3}])\n"
        "db.save(order, validate=True)\n"
        "assert order.Items[0]['price'] == Decimal('360.00'), order.Items[0]\n"
        "assert order.Items[0]['amount'] == Decimal('1080.00'), order.Items[0]\n"
        "assert order.total == Decimal('1080.00'), order.total\n"
        "empty_order = app.PurchaseOrder(supplier=sup.id, Items=[])\n"
        "try:\n"
        "    db.save(empty_order, validate=True)\n"
        "    raise AssertionError('Expected validation error')\n"
        "except ValueError as exc:\n"
        "    assert 'позицию' in str(exc)\n"
        "dup_order = app.PurchaseOrder(supplier=sup.id, Items=[{'product': paper.id, 'quantity': 1}, {'product': paper.id, 'quantity': 2}])\n"
        "try:\n"
        "    db.save(dup_order, validate=True)\n"
        "    raise AssertionError('Expected duplicate error')\n"
        "except ValueError as exc:\n"
        "    assert 'дважды' in str(exc)\n"
        "prices = app.CurrentSupplierPrices().execute(db)\n"
        "assert len(prices) == 2\n"
        "purchases = app.PurchasesBySupplier().execute(db)\n"
        "assert len(purchases) == 2\n"
    )
    run = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path / "app_dir",
        capture_output=True, text=True, timeout=15, check=False,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
    )
    assert run.returncode == 0, run.stdout + run.stderr

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.project = project
    window._load_project()
    # Select PurchaseOrder
    window.entities.setCurrentRow(3)
    assert "Расчёты и проверки (5)" in window.rules_button.text()

    def edit_rules_dialog():
        dlg = app.activeModalWidget()
        assert isinstance(dlg, CalculationsValidationsDialog)
        dlg._calculations.append(StudioCalculation("total", "header_formula", left="total", operator="+", right="0"))
        dlg._validations.append(StudioValidation("compare", "total", operator=">=", other="0", message="Сумма >= 0"))
        dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()

    QTimer.singleShot(0, edit_rules_dialog)
    window._edit_rules()
    assert len(window.current.calculations) == 4
    assert len(window.current.validations) == 3

    # Test field visible=False and Time="now" in _field_dialog
    window.entities.setCurrentRow(0)
    window._add_field() if False else None
    window.current.fields.append(StudioField("hidden_time", "Время", kind="Time", default="now", visible=False))
    window._show_fields()
    assert "скрытое" in window.fields.item(window.fields.rowCount() - 1, 4).text()

    # Check source compiles with extra header_formula, compare, Time=now, and visible=False
    src = window.project.source()
    assert "default=datetime.time(12, 0)" not in src
    assert "hidden_time: Time = Time('Время'" in src
    assert "visible=False" in src
    assert "datetime.datetime.now().time().replace(second=0, microsecond=0)" in src
    window.saved = repr(window.project)
    window.close()


def test_studio_report_chart_row_styles_latest_only_and_live_preview(tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialogButtonBox, QPushButton
    from decui.studio import StudioWindow
    from decui.studio_project import purchase_prices_template
    from decui.studio_tools import ReportAdvancedDialog, ReportPreviewDialog

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.project = purchase_prices_template()
    window._load_project()

    # Edit PurchaseOrder report and configure chart + sortable=False + row style + filters via ReportAdvancedDialog
    def edit_rep():
        dlg = app.activeModalWidget()
        adv_btn = next(b for b in dlg.findChildren(QPushButton) if "формат колонок" in b.text())

        def cfg_adv():
            adv = app.activeModalWidget()
            assert isinstance(adv, ReportAdvancedDialog)
            adv.sortable.setChecked(False)
            adv.chart_label.setCurrentIndex(adv.chart_label.findData("supplier"))
            adv.chart_value.setCurrentIndex(adv.chart_value.findData("amount"))
            adv.chart_title.setText("Итоги закупок")
            adv.chart_color.setCurrentText("#059669")
            adv.text_filter_field.setCurrentIndex(adv.text_filter_field.findData("number"))
            adv._add_style_row({
                "field": "supplier",
                "value": "ООО Север",
                "style": "completed",
                "color": "#dcfce7",
                "bold": "1",
            })
            adv.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()

        QTimer.singleShot(0, cfg_adv)
        adv_btn.click()
        dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()

    QTimer.singleShot(0, edit_rep)
    window._edit_report(1)
    rep = window.project.reports[1]
    assert rep.sortable is False
    assert rep.chart_title == "Итоги закупок"
    assert rep.chart_color == "#059669"
    assert rep.text_filter_field == "number"
    assert rep.row_styles and rep.row_styles[0]["style"] == "completed"

    code = window.project.source()
    assert "sortable = False" in code
    assert "chart = {'label': 'supplier'" in code
    assert "latest_only=True" in code
    assert "row['_style'] = 'completed'" in code

    # Live isolated ReportPreviewDialog on in-memory seed data
    preview = ReportPreviewDialog(window, window.project, "PurchasesBySupplier", None)
    assert preview.table.rowCount() >= 2
    styled = [
        preview.table.item(row, 0) for row in range(preview.table.rowCount())
        if preview.table.item(row, 0).font().strikeOut()
    ]
    assert len(styled) == 2
    assert all(item.foreground().color().name() == "#dcfce7" and item.font().bold() for item in styled)
    assert not preview.chart.isHidden()
    assert preview.chart._title == "Итоги закупок"
    preview.close()
    preview.deleteLater()

    window.saved = repr(window.project)
    window.close()


def test_studio_import_python_and_capture_seeds_roundtrip(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QInputDialog
    from decui.studio import StudioWindow
    from decui.studio_import import import_python_project
    from decui.studio_project import purchase_prices_template

    original = purchase_prices_template()
    exported_dir = tmp_path / "exported"
    exported_app = original.export(exported_dir)
    imported, warnings = import_python_project(
        exported_app.read_text(encoding="utf-8"),
        default_title="Imported",
        default_app_id="imported_app",
    )
    assert {e.name for e in imported.entities} == {e.name for e in original.entities}
    assert {r.name for r in imported.registers} == {r.name for r in original.registers}
    assert {rp.name for rp in imported.reports} == {rp.name for rp in original.reports}

    # Check imported project also passes decui check
    reexport_dir = tmp_path / "reexport"
    reexported = imported.export(reexport_dir)
    chk = subprocess.run(
        [sys.executable, "-m", "decui.cli", "check", str(reexported)],
        capture_output=True, text=True, timeout=15, check=False,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
    )
    assert chk.returncode == 0, chk.stdout + chk.stderr

    # Create a populated SQLite DB using exported app and capture seeds via StudioWindow._capture_seeds_from_path
    db_file = tmp_path / "live_data.sqlite3"
    seed_script = (
        "from decui import Database\n"
        "import app\n"
        f"db = Database({str(db_file)!r})\n"
        "db.initialize(app._seed_initial_data)\n"
    )
    seed_res = subprocess.run(
        [sys.executable, "-c", seed_script],
        cwd=exported_dir,
        capture_output=True, text=True, timeout=15, check=False,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
    )
    assert seed_res.returncode == 0, seed_res.stdout + seed_res.stderr

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    assert window._import_python_path(exported_app)
    initial_count = len(window.project.initial_data)
    assert window._capture_seeds_from_path(db_file)
    assert len(window.project.initial_data) == initial_count + 6
    assert any(s.tables.get("Items") for s in window.project.initial_data if s.entity == "PurchaseOrder")
    assert window._capture_seeds_from_path(db_file)
    assert len(window.project.initial_data) == initial_count + 12
    appended = window.project.initial_data[-6:]
    keys = {seed.key for seed in appended}
    assert next(seed for seed in appended if seed.entity == "PurchaseOrder").values["supplier"] in keys
    window._preview_data_path = db_file
    monkeypatch.setattr(QInputDialog, "getItem", lambda *_args, **_kwargs: ("Заменить весь начальный набор", True))
    window._capture_seeds_from_preview()
    assert len(window.project.initial_data) == 6
    window.saved = repr(window.project)
    window.close()


def test_python_editor_replace_comment_goto_error_and_completions():
    from PySide6.QtWidgets import QApplication
    from decui.ui.python_editor import PythonEditor

    app = QApplication.instance() or QApplication([])
    editor = PythonEditor()
    editor.setPlainText("foo = 1\nbar = foo + 2\nbaz = foo * 3")

    editor.open_find(replace=True)
    assert editor.replace_all("foo", "qux") == 3
    assert "qux = 1\nbar = qux + 2\nbaz = qux * 3" == editor.toPlainText()

    cursor = editor.textCursor()
    cursor.setPosition(0)
    editor.setTextCursor(cursor)
    editor.toggle_comment()
    assert editor.toPlainText().startswith("# qux = 1")
    editor.toggle_comment()
    assert editor.toPlainText().startswith("qux = 1")

    editor.set_error_line(2)
    assert editor._error_line == 2
    assert len(editor.extraSelections()) == 2

    editor.set_completion_words(["SupplierPrices", "PurchaseOrder"])
    cursor = editor.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    cursor.insertText("\nSup")
    editor.setTextCursor(cursor)
    editor.trigger_completion(force=True)
    assert "SupplierPrices" in editor._completion_model.stringList()
    editor._insert_completion("SupplierPrices")
    assert editor.toPlainText().endswith("SupplierPrices")


def test_studio_overview_diagram_sql_inspector_undo_redo_and_cleanup(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QMessageBox
    from decui.studio import StudioWindow
    from decui.studio_project import purchase_prices_template
    from decui.studio_tools import DatabaseInspectorDialog, FormPreviewDialog

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    window.project = purchase_prices_template()
    window._load_project()
    window.tabs.setCurrentWidget(window.overview)
    app.processEvents()
    window.overview.diagram.resize(800, 500)
    assert len(window.overview.diagram._boxes) >= len(window.project.entities)

    # Test auto-naming when adding entity
    window._add_entity()
    window.label.setText("Договор поставки")
    assert window.name.text() == "DogovorPostavki"
    assert "*" in window.windowTitle()

    # Test preset + undo/redo
    before_preset_count = len(window.project.entities)
    window._add_preset_entity("task")
    assert len(window.project.entities) == before_preset_count + 1
    assert window._undo_action.isEnabled()
    window.undo()
    assert len(window.project.entities) == before_preset_count
    window.redo()
    assert len(window.project.entities) == before_preset_count + 1

    # Test safe deletion removes dependent references & reports
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_kw: QMessageBox.StandardButton.Yes)
    supplier_idx = next(i for i, e in enumerate(window.project.entities) if e.name == "Supplier")
    window.entities.setCurrentRow(supplier_idx)
    window._remove_entity()
    assert all(e.name != "Supplier" for e in window.project.entities)
    assert all(f.target != "Supplier" for e in window.project.entities for f in e.fields)
    window.undo()
    assert any(e.name == "Supplier" for e in window.project.entities)

    # Test FormPreviewDialog initial_data Ref loading
    po = next(e for e in window.project.entities if e.name == "PurchaseOrder")
    preview = FormPreviewDialog(window, po, window._form_preview, project=window.project)
    preview.close()
    preview.deleteLater()

    # Test DatabaseInspectorDialog read-only SQL query and rejection of writes
    db_path = tmp_path / "inspect.sqlite3"
    exported_dir = tmp_path / "exp"
    window.project.export(exported_dir)
    subprocess.run(
        [sys.executable, "-c", f"from decui import Database; import app; db = Database({str(db_path)!r}); db.initialize(app._seed_initial_data)"],
        cwd=exported_dir, capture_output=True, text=True, timeout=15, check=True,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
    )
    inspector = DatabaseInspectorDialog(window, db_path)
    inspector.sql_edit.setPlainText("SELECT name FROM sqlite_master WHERE type='table'")
    inspector._run_readonly_sql()
    assert inspector.sql_grid.rowCount() >= 2
    inspector.sql_edit.setPlainText("DROP TABLE product")
    inspector._run_readonly_sql()
    assert "Разрешены только запросы чтения" in inspector.sql_status.text()
    inspector.close()
    inspector.deleteLater()

    window.saved = repr(window.project)
    window.close()


def test_resolve_studio_target_and_import_dir(tmp_path):
    from decui.studio import StudioWindow, resolve_studio_target

    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    assert resolve_studio_target(empty_dir) is None

    py_dir = tmp_path / "py_proj"
    py_dir.mkdir()
    app_file = py_dir / "app.py"
    app_file.write_text(
        "from decui import MasterData, String, master_data\n\n"
        "@master_data\n"
        "class Item(MasterData):\n"
        "    name = String('Наименование')\n",
        encoding="utf-8",
    )
    assert resolve_studio_target(py_dir) == app_file
    assert resolve_studio_target(app_file) == app_file

    json_file = py_dir / "py_proj.decui.json"
    json_file.write_text("{}", encoding="utf-8")
    assert resolve_studio_target(py_dir) == json_file

    proj_json = py_dir / "project.decui.json"
    proj_json.write_text("{}", encoding="utf-8")
    assert resolve_studio_target(py_dir) == proj_json

    window = StudioWindow()
    assert window._import_python_path(app_file) is True
    assert window._project_dir == py_dir.resolve()
    window.saved = repr(window.project)
    window.close()


def test_studio_improved_ux_context_bar_nav_panels_and_banner():
    from PySide6.QtWidgets import QApplication

    from decui.studio import StudioWindow
    from decui.studio_project import purchase_prices_template

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    try:
        window.project = purchase_prices_template()
        window._load_project()

        # Context bar reflects selected Catalog
        window.entities.setCurrentRow(0)
        assert window._ctx_kind_badge.text() == "Справочник"
        assert window._ctx_title.text() == window.project.entities[0].label

        # Context bar reflects Document and movement details
        doc_idx = next(i for i, e in enumerate(window.project.entities) if e.kind == "Документ")
        window.entities.setCurrentRow(doc_idx)
        assert window._ctx_kind_badge.text() == "Документ"
        assert "Движения позволяют" in window._movement_detail_label.text() or "Регистр:" in window._movement_detail_label.text()

        # Master-detail summaries populated for reports, registers, seeds
        assert window.report_list.count() >= 1
        assert window.project.reports[0].title in window._report_detail_label.text()
        assert window.register_list.count() >= 1
        assert window.project.registers[0].name in window._register_detail_label.text()
        assert window.seed_list.count() >= 1
        assert window.project.initial_data[0].key in window._seed_detail_label.text()

        # Sidebar project quick-jump buttons navigate and display counts
        assert f"Отчёты ({len(window.project.reports)})" == window._nav_buttons["reports"].text()
        window._nav_buttons["reports"].click()
        assert window.tabs.tabText(window.tabs.currentIndex()) == "Отчёты"

        # Toolbar undo/redo sync with history
        assert not window._undo_btn.isEnabled()
        window._add_preset_entity("task")
        assert window._undo_btn.isEnabled()
        window._undo_btn.click()
        assert window._redo_btn.isEnabled()

        # Form designer auto-mode banner toggles cleanly
        window.tabs.setCurrentWidget(window.form_designer)
        assert not window.form_designer.auto_banner.isHidden()
        window.form_designer.enabled_check.setChecked(True)
        assert window.form_designer.auto_banner.isHidden()
        window.form_designer.enabled_check.setChecked(False)
        assert not window.form_designer.auto_banner.isHidden()

        # Bottom IDE panel collapse/expand toggle
        assert not window.bottom_tabs.isHidden()
        window._toggle_bottom_btn.click()
        assert window.bottom_tabs.isHidden()
        window._toggle_bottom_btn.click()
        assert not window.bottom_tabs.isHidden()
    finally:
        window.saved = repr(window.project)
        window._dirty = False
        window.close()
        app.processEvents()


def test_studio_codegen_choice_codes_multiline_calls_init_omission_and_roundtrip(tmp_path):
    from decui.studio_import import import_python_project
    from decui.studio_project import (
        StudioCalculation,
        StudioEntity,
        StudioPrintForm,
        StudioRegister,
        StudioRegisterMember,
        StudioSeed,
        StudioTablePart,
        StudioTransition,
        StudioWorkflow,
        parse_choice_options,
    )

    assert parse_choice_options("NEW: Новый, DONE: Готов") == [("NEW", "Новый"), ("DONE", "Готов")]
    assert parse_choice_options("Alpha, Beta") == [("Alpha", "Alpha"), ("Beta", "Beta")]
    with pytest.raises(ValueError, match="выбор|вариант"):
        parse_choice_options("  ", strict_owner="Статус")

    project = goal_template()
    project.title = "Длинный заголовок корпоративного проекта для проверки аккуратного переноса ERPApplication"
    task = project.entities[1]
    task.code = ""
    task.fields.append(StudioField("stage", "Этап", kind="Choice", choices="NEW: Новый, DONE: Готов", default="NEW"))
    task.fields.append(StudioField("checked_at", "Проверено", kind="DateTime"))
    task.fields[1].related_list = "Задачи выбранной цели с длинным заголовком для проверки многострочного переноса Ref"
    task.fields[1].representation_field = "name"
    task.fields[2].placeholder = "Опишите задачу"
    task.workflow = StudioWorkflow(
        states=["NEW", "DONE"],
        initial="NEW",
        transitions=[StudioTransition("Завершить", "NEW", "DONE")],
    )

    # Information register + optional Date dimension mapped from DateTime must guard .date() against None
    reg = StudioRegister(
        name="GoalLog",
        kind="Сведения",
        members=[
            StudioRegisterMember("goal", "Цель", "Измерение", "Ссылка", target="Goal"),
            StudioRegisterMember("at_date", "Дата", "Измерение", "Дата", required=False),
            StudioRegisterMember("score", "Оценка", "Ресурс", "Строка"),
        ],
    )
    project.registers.append(reg)
    task.calculations.append(
        StudioCalculation(
            target="description",
            kind="lookup",
            register="GoalLog",
            resource="score",
            dimension_map={"goal": "header:goal", "at_date": "header:checked_at"},
        )
    )

    # Document with table parts keeps explicit def __init__ and verifies PrintForm in smoke tests
    part_entity = StudioEntity(
        name="Checklist",
        label="Чеклист",
        kind="Документ",
        fields=[StudioField("name", "Название", required=True)],
        table_parts=[StudioTablePart("Rows", "Строки", [StudioField("step", "Шаг")])],
        print_form=StudioPrintForm(title="Карточка документа", fields=["date", "name"]),
    )
    project.entities.append(part_entity)

    # Catalog without lookup also gets required Choice field so smoke tests exercise Choice CODE: Label generation
    project.entities[0].fields.append(StudioField("priority", "Приоритет", kind="Choice", choices="LOW: Низкий, HIGH: Высокий", default="LOW", required=True))

    project.reports.append(
        StudioReport(
            name="StageReport",
            title="По этапам",
            entity="Task",
            columns=["name", "stage"],
            choice_filter_field="stage",
        )
    )
    project.initial_data.extend([
        StudioSeed("seed_goal", "Goal", {
            "name": "Цель А", "priority": "HIGH", "deadline": "2027-01-10T18:00",
        }),
        StudioSeed("seed_task", "Task", {
            "name": "Задача 1", "goal": "seed_goal", "stage": "NEW", "deadline": "2027-01-09T18:00",
        }),
    ])

    src = project.source()
    smoke = project.smoke_test_source(app_module="app")

    # No redundant def __init__ on Goal / Task, kept on Checklist (has table_parts)
    goal_section = src.split("class Goal(")[1].split("class Task(")[0]
    assert "def __init__" not in goal_section
    checklist_section = src.split("class Checklist(")[1].split("class StageReport(")[0]
    assert "def __init__(self, **values: Any) -> None:" in checklist_section

    # CODE: Label parsing across field, report ChoiceParam, initial_data, and smoke tests
    assert "choices=[('NEW', 'Новый'), ('DONE', 'Готов')]" in src
    assert "ChoiceParam('Этап', [('NEW', 'Новый'), ('DONE', 'Готов')])" in src
    assert "'stage': 'NEW'" in src
    assert "priority=" in smoke and "'LOW'" in smoke
    assert ".__print_form__.render_html(db," in smoke

    # Safe DateTime -> .date() guard and clean defaults omitted on Transition / PrintForm
    assert "self._data.get('checked_at').date() if self._data.get('checked_at') is not None else None" in src
    assert "roles=()" not in src
    assert "assigned_only=False" not in src
    assert "tables=()" not in src
    assert "goal: Ref = Ref('Goal', 'Цель',\n" in src
    assert "representation_field='name'" in src and "placeholder='Опишите задачу'" in src

    entry = project.export(tmp_path / "app")
    result = subprocess.run(
        [sys.executable, "-m", "decui.cli", "check", str(entry)],
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    assert result.returncode == 0, result.stdout + result.stderr

    # Generated smoke test file executes cleanly against exported app module
    smoke_path = entry.parent / "test_generated_smoke.py"
    smoke_path.write_text(smoke, encoding="utf-8")
    smoke_res = subprocess.run(
        [sys.executable, "-m", "pytest", str(smoke_path), "-q"],
        cwd=str(entry.parent),
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert smoke_res.returncode == 0, smoke_res.stdout + smoke_res.stderr

    imported, notes = import_python_project(entry.read_text(encoding="utf-8"))
    assert any("OpenTasks" in note for note in notes)
    assert any(report.name == "StageReport" for report in imported.reports)
    imported_task = next(e for e in imported.entities if e.name == "Task")
    assert imported_task.workflow is not None and imported_task.workflow.transitions[0].label == "Завершить"
    imported_checklist = next(e for e in imported.entities if e.name == "Checklist")
    assert imported_checklist.print_form is not None and imported_checklist.print_form.title == "Карточка документа"


def test_studio_formula_shows_labels_and_preserves_identifiers_and_literals(monkeypatch):
    from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QFormLayout

    from decui.studio_project import StudioCalculation, StudioEntity, StudioTablePart
    from decui.studio_tools import CalculationsValidationsDialog

    app = QApplication.instance() or QApplication([])
    entity = StudioEntity("Repair", "Ремонты", kind="Документ", table_parts=[
        StudioTablePart("Parts", "Использованные запчасти", [
            StudioField("qty", "Количество", "Integer"),
            StudioField("price", "Цена", "Decimal"),
            StudioField("amount", "Сумма", "Decimal"),
        ]),
    ], calculations=[
        StudioCalculation("Parts.amount", "row_formula", "Parts", "qty", "*", "price"),
    ])
    dialog = CalculationsValidationsDialog(None, entity, StudioProject(entities=[entity]))
    expected_text = iter(("Цена (price)", "Цена (price)", "12.50"))

    def edit_formula(modal):
        form = modal.layout()
        assert isinstance(form, QFormLayout)
        labels = {}
        for combo in modal.findChildren(QComboBox):
            labels[form.labelForField(combo).text()] = combo
        assert labels["Таблица"].currentText() == "Использованные запчасти (Parts)"
        assert labels["Целевая колонка"].currentText() == "Сумма (amount)"
        assert labels["Левый операнд"].currentText() == "Количество (qty)"
        operand = labels["Правый операнд / число"]
        assert operand.currentText() == next(expected_text)
        if dialog.result_calculations[0].operator == "+":
            operand.setEditText(" 12.50 ")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, "exec", edit_formula)
    dialog._open_calc_dialog("row_formula", row=0)
    assert dialog.result_calculations[0].right == "price"
    dialog.result_calculations[0].operator = "+"
    dialog._open_calc_dialog("row_formula", row=0)
    assert dialog.result_calculations[0].right == "12.50"
    dialog._open_calc_dialog("row_formula", row=0)
    assert dialog.result_calculations[0].right == "12.50"
    dialog.close()
    app.processEvents()


def test_studio_ui_polish_entity_cards_theme_sync_status_pills_and_rule_editing():
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QComboBox, QDialogButtonBox, QLineEdit

    from decui.studio import StudioWindow, _EntityListDelegate
    from decui.studio_project import purchase_prices_template
    from decui.studio_tools import CalculationsValidationsDialog

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    try:
        window.project = purchase_prices_template()
        window._load_project()

        # Entity list card delegate and live count badge on filter
        assert isinstance(window.entities.itemDelegate(), _EntityListDelegate)
        total = len(window.project.entities)
        assert window._entity_count_label.text() == str(total)
        first_label = window.project.entities[0].label
        window.entity_filter.setText(first_label[:4])
        assert f"/ {total}" in window._entity_count_label.text()
        window.entity_filter.clear()

        # Save dirty indicator property
        window.saved = repr(window.project)
        window._dirty = False
        window._update_window_title()
        assert window._save_btn.property("saveDirty") is False
        window._mark_dirty()
        assert window._save_btn.property("saveDirty") is True
        window._dirty = False
        window._update_window_title()

        # LSP status pill state transitions
        window._on_lsp_status(True, "Готов")
        assert window.lsp_status_label.property("statusPill") == "ok"
        window._on_lsp_status(False, "Индексация")
        assert window.lsp_status_label.property("statusPill") == "warn"
        window._on_lsp_status(False, "Отключён")
        assert window.lsp_status_label.property("statusPill") == "off"

        # Theme sync propagates to overview diagram & form designer
        initial_theme = window._theme
        window.toggle_theme()
        expected_theme = "light" if initial_theme == "dark" else "dark"
        assert window._theme == expected_theme
        assert window.overview.diagram._theme == expected_theme
        assert window.form_designer._theme == expected_theme
        window.toggle_theme()

        # Editing existing calculations & validations via CalculationsValidationsDialog
        receipt = next(e for e in window.project.entities if e.calculations and e.validations)
        dlg = CalculationsValidationsDialog(window, receipt, window.project)
        orig_calc_count = len(dlg.result_calculations)
        orig_val_count = len(dlg.result_validations)
        assert orig_calc_count >= 1 and orig_val_count >= 1
        dlg.calc_list.setCurrentRow(0)

        def edit_calc_modal():
            modal = QApplication.activeModalWidget()
            assert modal is not None and "Изменить" in modal.windowTitle()
            for box in modal.findChildren(QComboBox):
                if box.findText("+") >= 0:
                    box.setCurrentText("+")
                    break
            modal.findChild(QDialogButtonBox).accepted.emit()

        QTimer.singleShot(0, edit_calc_modal)
        dlg._edit_selected_calc()
        app.processEvents()
        assert len(dlg.result_calculations) == orig_calc_count

        dlg.val_list.setCurrentRow(0)

        def edit_val_modal():
            modal = QApplication.activeModalWidget()
            assert modal is not None and "Изменить" in modal.windowTitle()
            for edit in modal.findChildren(QLineEdit):
                edit.setText("Обновлённая проверка")
                break
            modal.findChild(QDialogButtonBox).accepted.emit()

        QTimer.singleShot(0, edit_val_modal)
        dlg._edit_selected_val()
        app.processEvents()
        assert len(dlg.result_validations) == orig_val_count
        assert dlg.result_validations[0].message == "Обновлённая проверка"
        dlg.close()
    finally:
        window.saved = repr(window.project)
        window._dirty = False
        window.close()
        app.processEvents()


def test_visual_business_rules_and_offline_description(tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialogButtonBox

    from decui.studio_project import StudioEntity, StudioField, invoice_template
    from decui.studio_tools import CalculationsValidationsDialog

    qt = QApplication.instance() or QApplication([])
    project = invoice_template()
    invoice = next(e for e in project.entities if e.name == "Invoice")
    invoice.movements[0].income = False
    # The stock seed would be an expense after changing the movement direction.
    project.initial_data = [seed for seed in project.initial_data if seed.entity != "Invoice"]
    booking = StudioEntity("Booking", "Бронирования", fields=[
        StudioField("room", "Кабинет"), StudioField("starts", "Начало", "DateTime"),
        StudioField("ends", "Окончание", "DateTime"),
    ])
    project.entities.append(booking)
    for entity, kind in [(invoice, "balance"), (booking, "overlap")]:
        dialog = CalculationsValidationsDialog(None, entity, project)

        def accept_rule():
            modal = qt.activeModalWidget()
            assert modal is not None
            modal.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()

        QTimer.singleShot(0, accept_rule)
        dialog._open_val_dialog(kind)
        entity.validations = dialog.result_validations
        assert len(entity.validations) == 1
        dialog.close()

    path = tmp_path / "project.decui.json"
    project.write(path)
    project = StudioProject.read(path)
    assert "\n## Роли\n" in project.describe()
    assert "Табличная часть" in project.describe()
    entry = project.export_full_project(tmp_path / "export")
    readme = (entry.parent / "README.md").read_text(encoding="utf-8")
    assert readme.startswith(project.describe())
    assert "decui build" in readme
    source = entry.read_text(encoding="utf-8")
    assert f"app_id={project.app_id!r}" in source
    assert "first_run=_seed_initial_data" in source

    program = """
from datetime import datetime
from app import Booking, Invoice, Product, Stock, _seed_initial_data
from decui import Database, Movement, get_balance, write_movements
import pytest

db = Database.memory()
_seed_initial_data(db)
product = db.list(Product)[0]
other = db.list(Product)[1]
write_movements(db, [
    Movement(Stock, dimensions={'product': product.id}, resources={'quantity': 5}),
    Movement(Stock, dimensions={'product': other.id}, resources={'quantity': 10}),
])
invoice = Invoice(Items=[{'product': product.id, 'quantity': 3}, {'product': product.id, 'quantity': 3}])
db.save(invoice)
with pytest.raises(ValueError, match='Недостаточно остатков'):
    db.post(invoice)
assert not invoice.is_posted
assert get_balance(db, Stock, product=product.id)[0]['quantity'] == 5
invoice.Items[1]['quantity'] = 2
db.post(invoice)
db.post(invoice)
assert get_balance(db, Stock, product=product.id)[0]['quantity'] == 0
invoice.Items[1]['quantity'] = 3
with pytest.raises(ValueError, match='Недостаточно остатков'):
    db.post(invoice)
assert db.get(Invoice, invoice.id).Items[1]['quantity'] == 2
assert get_balance(db, Stock, product=product.id)[0]['quantity'] == 0
db.unpost(invoice)
assert get_balance(db, Stock, product=product.id)[0]['quantity'] == 5

def hour(n):
    return datetime(2026, 11, 28, n)

first = db.save(Booking(room='101', starts=hour(9), ends=hour(10)))
db.save(first)
db.save(Booking(room='102', starts=hour(9), ends=hour(10)))
db.save(Booking(room='101', starts=hour(10), ends=hour(11)))
with pytest.raises(ValueError, match='Интервал уже занят'):
    db.save(Booking(room='101', starts=hour(9), ends=hour(11)))
with pytest.raises(ValueError, match='должно быть позже'):
    db.save(Booking(room='101', starts=hour(10), ends=hour(10)))
"""
    result = subprocess.run(
        [sys.executable, "-c", program], cwd=entry.parent,
        capture_output=True, text=True, timeout=15, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_studio_bugfixes_import_roundtrip_and_project_integrity():
    from decui.studio_import import import_python_project
    from decui.studio_project import (
        StudioEntity,
        StudioField,
        StudioFormConfig,
        StudioFormNode,
        StudioMovement,
        StudioProject,
        StudioRegister,
        StudioRegisterMember,
        StudioReport,
        StudioTablePart,
        StudioValidation,
        form_source,
    )

    project = StudioProject(
        title="Проверка",
        app_id="verify_app",
        entities=[
            StudioEntity(
                name="Goal",
                label="Цели",
                kind="Справочник",
                fields=[
                    StudioField("title", "Название", required=True),
                    StudioField("limit_date", "Срок", kind="Date"),
                ],
            ),
            StudioEntity(
                name="Order",
                label="Заказы",
                kind="Документ",
                fields=[
                    StudioField("goal", "Цель", kind="Ref", target="Goal"),
                    StudioField("doc_date", "Дата документа", kind="Date"),
                    StudioField("urgent", "Срочно", kind="Boolean"),
                    StudioField("note", "Комментарий"),
                    StudioField("amount", "Сумма", kind="Decimal"),
                ],
                table_parts=[
                    StudioTablePart("Items", "Позиции", [
                        StudioField("amount", "Сумма строки", kind="Decimal"),
                    ]),
                ],
                commands={"mark_done": "Готово"},
                code="def mark_done(self) -> None:\n    self.urgent = True\n",
                movements=[
                    StudioMovement(
                        register="Ledger",
                        period_field="doc_date",
                        mapping={"goal": "header:goal", "amount": "header:amount"},
                    ),
                ],
                validations=[
                    StudioValidation(
                        kind="compare",
                        target="doc_date",
                        operator="<=",
                        other="goal.limit_date",
                        message="Дата позже срока цели",
                    ),
                ],
            ),
        ],
        registers=[
            StudioRegister(
                name="Ledger",
                kind="Сведения",
                members=[
                    StudioRegisterMember("goal", "Цель", "Измерение", "Ссылка", target="Goal"),
                    StudioRegisterMember("amount", "Сумма", "Ресурс", "Десятичное"),
                ],
            ),
        ],
        reports=[
            StudioReport(
                name="OrderReport",
                title="Отчёт по заказам",
                entity="Order",
                columns=["goal", "amount"],
                posted_only=True,
                date_filter="doc_date",
                choice_filter_field="urgent",
                text_filter_field="note",
                order_by="-amount",
                group_by=["goal"],
                row_styles=[{"field": "urgent", "value": "True", "style": "current"}],
            ),
            StudioReport(
                name="ItemsReport",
                title="Строки заказов",
                entity="Order",
                table_part="Items",
                columns=["amount"],
            ),
        ],
    )

    # Round-trip generated source through AST importer
    src = project.source()
    imported, _warnings = import_python_project(src)
    imp_order = next(e for e in imported.entities if e.name == "Order")
    assert imp_order.commands == {"mark_done": "Готово"}
    imp_report = next(r for r in imported.reports if r.name == "OrderReport")
    assert imp_report.posted_only is True
    assert imp_report.date_filter == "doc_date"
    assert imp_report.choice_filter_field == "urgent"
    assert imp_report.text_filter_field == "note"
    assert imp_report.order_by == "-amount"
    assert imp_report.group_by == ["goal"]
    assert len(imp_report.row_styles) == 1
    assert imp_report.row_styles[0]["style"] == "current"

    # Field rename cascades to movement.period_field, compare dot-paths, and spares table-part columns
    goal = project.entities[0]
    order = project.entities[1]
    project.rename_field_references(order, "", "doc_date", "issued_on")
    assert order.movements[0].period_field == "issued_on"
    assert order.validations[0].target == "issued_on"
    order.fields[0].name = "target_goal"
    project.rename_field_references(order, "", "goal", "target_goal")
    assert order.validations[0].other == "target_goal.limit_date"
    goal.fields[1].name = "due_date"
    project.rename_field_references(goal, "", "limit_date", "due_date")
    assert order.validations[0].other == "target_goal.due_date"
    project.rename_field_references(order, "", "amount", "total_amount")
    assert project.reports[0].columns == ["target_goal", "total_amount"]
    assert project.reports[1].columns == ["amount"]

    # lsp_document avoids duplicate __init__ when entity.code defines __init__
    order.code = "def __init__(self, **values):\n    super().__init__(**values)\n"
    lsp_src, _spans = project.lsp_document()
    order_lsp = lsp_src.split("class Order(")[1]
    assert order_lsp.count("def __init__(") == 1

    # form_source validates Choice visibility_value membership
    bad_entity = StudioEntity(
        name="Ticket",
        label="Заявки",
        fields=[
            StudioField("status", "Статус", kind="Choice", choices="NEW: Новая, DONE: Закрыта"),
            StudioField("reason", "Причина"),
        ],
        form=StudioFormConfig(
            enabled=True,
            items=[
                StudioFormNode("field", target="status"),
                StudioFormNode("field", target="reason", visibility_field="status", visibility_value="UNKNOWN"),
            ],
        ),
    )
    with pytest.raises(ValueError, match="условие видимости"):
        form_source(bad_entity, set())


def test_studio_bugfixes_ui_icons_editor_diagram_commands_and_renames():
    from PySide6.QtCore import QPointF, Qt, QTimer
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication, QDialogButtonBox, QPushButton

    from decui.studio import StudioWindow
    from decui.studio_form_designer import render_studio_form_preview
    from decui.studio_icons import studio_icon
    from decui.studio_project import StudioEntity, StudioField, StudioReport, invoice_template
    from decui.studio_tools import ReportAdvancedDialog
    from decui.ui.python_editor import PythonEditor

    app = QApplication.instance() or QApplication([])

    # Missing 'edit' icon now renders non-transparent pixels
    edit_img = studio_icon("edit", size=16).pixmap(16, 16).toImage()
    assert any(edit_img.pixelColor(x, y).alpha() > 0 for x in range(16) for y in range(16))

    # PythonEditor.replace_next handles case-insensitive selections
    editor = PythonEditor()
    editor.setPlainText("Hello world")
    assert editor.find_text("hello") is True
    assert editor.replace_next("hello", "Hi") is True
    assert editor.toPlainText() == "Hi world"
    editor.deleteLater()

    # Auto-layout preview wires conditional visibility
    cond_entity = StudioEntity(
        name="Task",
        label="Задачи",
        fields=[
            StudioField("flag", "Включить", kind="Boolean"),
            StudioField("details", "Детали", visibility_field="flag", visibility_value=True),
        ],
    )
    preview_widget = render_studio_form_preview(cond_entity)
    assert preview_widget is not None
    preview_widget.deleteLater()

    window = StudioWindow()
    try:
        window.project = invoice_template()
        window.project.start_target = "Invoice"
        window._load_project()

        # Entity rename preserves updated start_target across subsequent _store() calls
        inv_idx = next(i for i, e in enumerate(window.project.entities) if e.name == "Invoice")
        window.entities.setCurrentRow(inv_idx)
        window.name.setText("SalesInvoice")
        window._store()
        assert window.project.start_target == "SalesInvoice"
        window._store()
        assert window.project.start_target == "SalesInvoice"

        # ER diagram click navigates cleanly to register
        window.overview.refresh(window.project)
        diagram = window.overview.diagram
        reg_card = next(c for c in diagram._boxes if c[5] == "Регистры")
        center = QPointF(reg_card[0].center())
        evt = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            center,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        diagram.mousePressEvent(evt)
        assert window.tabs.tabText(window.tabs.currentIndex()) == "Регистры"

        # ReportAdvancedDialog refreshes field pickers when switching table_part
        sales_inv = next(e for e in window.project.entities if e.name == "SalesInvoice")
        inv_report = StudioReport("InvReport", "Накладные", "SalesInvoice", ["number"])
        rep_dlg = ReportAdvancedDialog(window, inv_report, window.project, "entity", sales_inv.name, ["number"])
        assert rep_dlg.table_part.count() >= 2
        rep_dlg.table_part.setCurrentIndex(1)
        assert any(rep_dlg.chart_value.itemData(i) == "quantity" for i in range(rep_dlg.chart_value.count()))
        rep_dlg.close()
        rep_dlg.deleteLater()

        # Visual no-code action persists into window.code and survives _store()
        prod_idx = next(i for i, e in enumerate(window.project.entities) if e.name == "Product")
        window.entities.setCurrentRow(prod_idx)

        def create_and_save_visual_action():
            cmds_modal = QApplication.activeModalWidget()
            assert cmds_modal is not None

            def accept_visual_builder():
                builder = QApplication.activeModalWidget()
                assert builder is not None and builder is not cmds_modal
                builder.findChild(QDialogButtonBox).accepted.emit()

                def accept_cmds():
                    cmds_modal.findChild(QDialogButtonBox).accepted.emit()

                QTimer.singleShot(0, accept_cmds)

            QTimer.singleShot(0, accept_visual_builder)
            btn = next(b for b in cmds_modal.findChildren(QPushButton) if "без кода" in b.text())
            btn.click()

        QTimer.singleShot(0, create_and_save_visual_action)
        window._edit_commands()
        app.processEvents()
        assert "def otmetit_vypolnennym(self) -> None:" in window.code.toPlainText()
        window._store()
        assert "def otmetit_vypolnennym(self) -> None:" in window.current.code
    finally:
        window.saved = repr(window.project)
        window._dirty = False
        window.close()
        app.processEvents()


def test_visual_parent_rules_save_move_delete_and_notify(tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QComboBox, QDialogButtonBox, QLineEdit

    from decui.studio_import import import_python_project
    from decui.studio_project import StudioEntity, StudioField
    from decui.studio_tools import CalculationsValidationsDialog

    qt = QApplication.instance() or QApplication([])
    goal = StudioEntity("Goal", "Цели", fields=[
        StudioField("deadline", "Срок цели", "Date"),
        StudioField("total", "Сумма", "Decimal", required=True),
        StudioField("count", "Количество", "Integer"),
        StudioField("progress", "Прогресс", "Decimal"),
    ])
    category = StudioEntity("Category", "Категории", fields=[StudioField("name", "Название")])
    task = StudioEntity("Task", "Задачи", fields=[
        StudioField("goal", "Цель", "Ref", target="Goal"),
        StudioField("due", "Срок задачи", "DateTime"),
        StudioField("amount", "Стоимость", "Decimal"),
        StudioField("status", "Статус", "Choice", choices="open: В работе, done: Готово", multi=False),
        StudioField("category", "Категория", "Ref", target="Category", cascade=True),
    ])
    project = StudioProject(entities=[goal, task, category])
    editor = CalculationsValidationsDialog(None, task, project)

    def accept_date():
        modal = qt.activeModalWidget()
        modal.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()

    def set_rollup(target, operation):
        def accept_rollup():
            modal = qt.activeModalWidget()
            _, target_box, operation_box, _, status_box = modal.findChildren(QComboBox)
            target_box.setCurrentIndex(target_box.findData(target))
            operation_box.setCurrentIndex(operation_box.findData(operation))
            if operation == "percent":
                status_box.setCurrentIndex(status_box.findData("done"))
                modal.findChild(QLineEdit).setText("Цель достигнута")
            modal.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()

        QTimer.singleShot(0, accept_rollup)
        editor._open_calc_dialog("parent_rollup")

    QTimer.singleShot(0, accept_date)
    editor._open_val_dialog("parent_date")
    for target, operation in (("total", "sum"), ("count", "count"), ("progress", "percent")):
        set_rollup(target, operation)
    task.validations = editor.result_validations
    task.calculations = editor.result_calculations
    path = tmp_path / "goals.decui.json"
    project.write(path)
    project = StudioProject.read(path)
    goal, task, _ = project.entities
    goal.fields[0].name = "ends"
    project.rename_field_references(goal, "", "deadline", "ends")
    task.fields[0].name = "parent"
    project.rename_field_references(task, "", "goal", "parent")
    entry = project.export(tmp_path)
    imported, _ = import_python_project(entry.read_text(encoding="utf-8"))
    imported_task = next(entity for entity in imported.entities if entity.name == "Task")
    assert imported_task.validations == task.validations
    assert [calc.operator for calc in imported_task.calculations] == ["sum", "count", "percent"]

    program = """
from decimal import Decimal

import pytest
from sqlalchemy import text
from app import Category, Goal, Task
from decui import Database

db = Database.memory()
notifications = []
db.notification_handler = notifications.append
goal = db.save(Goal(ends='2026-11-28'), validate=True)
other = db.save(Goal(ends='2026-11-29'))
assert (goal.total, goal.count, goal.progress) == (0, 0, 0)
with pytest.raises(ValueError, match='не может быть позже'):
    db.save(Task(parent=goal.id, due='2026-11-29T00:00:00'))
first = db.save(Task(parent=goal.id, due='2026-11-28T23:59:59', amount='2.35', status='done'))
second = db.save(Task(parent=goal.id, due='2026-11-27T15:00:00', amount='4.80', status='open'))
assert notifications == ['Цель достигнута']
assert (db.get(Goal, goal.id).count, db.get(Goal, goal.id).progress) == (2, 50)
db.save(goal)
assert goal.total == Decimal('7.15')
assert Goal._meta.fields['total'].read_only

with pytest.raises(RuntimeError):
    with db.transaction():
        second.status = 'done'
        db.save(second)
        assert db.get(Goal, goal.id).progress == 100
        raise RuntimeError('rollback')
assert notifications == ['Цель достигнута']
assert db.get(Task, second.id).status == 'open'
assert db.get(Goal, goal.id).progress == 50

first.parent = other.id
db.save(first)
assert (db.get(Goal, goal.id).count, db.get(Goal, goal.id).total) == (1, Decimal('4.80'))
assert db.get(Goal, other.id).progress == 100
assert notifications == ['Цель достигнута', 'Цель достигнута']
db.save(first)
assert len(notifications) == 2
db.delete_by_id(Task, first.id)
assert (db.get(Goal, other.id).count, db.get(Goal, other.id).total, db.get(Goal, other.id).progress) == (0, 0, 0)

category = db.save(Category(name='Информатика'))
db.seed([Task(parent=other.id, status='done'), Task(parent=other.id, status='open', category=category.id)])
assert db.get(Goal, other.id).progress == 50
assert len(notifications) == 2
db.delete(category)
assert db.get(Goal, other.id).progress == 100
assert len(notifications) == 3

legacy = Database('legacy.sqlite3')
old_goal = legacy.save(Goal())
legacy.save(Task(parent=old_goal.id, status='done', amount='8.45'))
with legacy.session() as session:
    session.execute(text("DELETE FROM _erp_config WHERE key = 'parent_rollups'"))
    session.execute(text('UPDATE goal SET count=0, total=0, progress=0'))
fresh = Database('legacy.sqlite3').get(Goal, old_goal.id)
assert (fresh.count, fresh.total, fresh.progress) == (1, Decimal('8.45'), 100)
"""
    result = subprocess.run(
        [sys.executable, "-c", program], cwd=entry.parent,
        capture_output=True, text=True, timeout=15, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_studio_recent_projects_single_ini_entry(tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QPushButton

    from decui.studio import StudioWindow

    app = QApplication.instance() or QApplication([])
    conf_path = tmp_path / "Studio.conf"
    first = tmp_path / "first.decui.json"
    second = tmp_path / "second.decui.json"
    StudioProject(title="First").write(first)
    StudioProject(title="Second").write(second)

    # Simulate Qt INI format storing a single recent project as a plain string
    seed_settings = QSettings(str(conf_path), QSettings.Format.IniFormat)
    seed_settings.setValue("recent_projects", str(first.resolve()))
    seed_settings.sync()

    window = StudioWindow()
    try:
        monkeypatch.setattr(
            window,
            "_recent_settings",
            lambda: QSettings(str(conf_path), QSettings.Format.IniFormat),
        )
        window._refresh_recent_menu()

        menu_texts = [action.text() for action in window._recent_menu.actions()]
        assert any(first.name in text for text in menu_texts)
        assert not window._welcome_recent_title.isHidden()
        welcome_buttons = window._welcome_recent_box.findChildren(QPushButton)
        assert [btn.text() for btn in welcome_buttons] == [f"{first.name} — {first.resolve().parent}"]

        window._remember_recent(second)
        menu_texts = [action.text() for action in window._recent_menu.actions()]
        assert any(second.name in text for text in menu_texts)
        assert any(first.name in text for text in menu_texts)
    finally:
        window.saved = repr(window.project)
        window._dirty = False
        window.close()
        app.processEvents()


def test_studio_dual_naming_and_new_item_identifier_validation():
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QApplication, QComboBox, QDialogButtonBox, QLineEdit, QListWidget, QMessageBox

    from decui.studio import StudioWindow
    from decui.studio_project import invoice_template

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    try:
        window.project = invoice_template()
        window._load_project()

        # start_target and report_list show both user label/title and Python name
        start_texts = [window.start_target.itemText(i) for i in range(window.start_target.count())]
        assert any("Товары (Product)" in text for text in start_texts)
        rep0 = window.project.reports[0]
        assert any(f"({rep0.name}" in text for text in [window.report_list.item(i).text() for i in range(window.report_list.count())])

        # Live sync of entity list card metadata on label/name edits
        window.entities.setCurrentRow(0)
        window.name.setText("CatalogItem")
        meta = window.entities.currentItem().data(Qt.ItemDataRole.UserRole + 1)
        assert meta[0] == "CatalogItem"
        window.name.setText("Product")

        # Creating a new field rejects invalid Python identifier before saving
        warnings: list[str] = []

        def reject_invalid_field():
            dialog = app.activeModalWidget()
            assert dialog is not None
            edits = dialog.findChildren(QLineEdit)
            edits[0].setText("Цена закупки")
            edits[1].setText("123bad")
            # Check Ref target combo shows both user and Python names
            combos = dialog.findChildren(QComboBox)
            target_combo = next(box for box in combos if box.findData("Product") >= 0)
            assert target_combo.itemText(target_combo.findData("Product")) == "Товары (Product)"

            def close_warning():
                warn = app.activeModalWidget()
                if isinstance(warn, QMessageBox):
                    warnings.append(warn.text())
                    warn.accept()
                dialog.reject()

            QTimer.singleShot(0, close_warning)
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()

        QTimer.singleShot(0, reject_invalid_field)
        window._field_dialog(None)
        assert warnings and "имя Python" in warnings[0]
        assert all(f.name != "123bad" for f in window.current.fields)

        # Report dialog shows both user and Python names for source, table part, and columns
        seen_report_ui: dict[str, list[str]] = {}

        def inspect_report_dialog():
            dialog = app.activeModalWidget()
            assert dialog is not None
            combos = dialog.findChildren(QComboBox)
            source_combo = next(box for box in combos if box.findData("entity:Invoice") >= 0)
            seen_report_ui["source"] = [source_combo.itemText(i) for i in range(source_combo.count())]
            source_combo.setCurrentIndex(source_combo.findData("entity:Invoice"))
            lists = dialog.findChildren(QListWidget)
            seen_report_ui["columns"] = [lists[0].item(i).text() for i in range(lists[0].count())]
            dialog.reject()

        QTimer.singleShot(0, inspect_report_dialog)
        window._edit_report(-1)
        assert any("Накладные (Invoice)" in text for text in seen_report_ui["source"])
        assert any("Дата (date)" in text for text in seen_report_ui["columns"])
    finally:
        window.saved = repr(window.project)
        window._dirty = False
        window.close()
        app.processEvents()


def test_temporal_field_types_and_calendar_popups(tmp_path):
    from PySide6.QtCore import QDate, QDateTime, QTime, QTimer
    from PySide6.QtWidgets import QApplication, QComboBox, QDateEdit, QDateTimeEdit, QDialogButtonBox, QLineEdit, QPushButton, QTimeEdit

    from decui.fields import DateField, DateTimeField, TimeField
    from decui.studio import StudioWindow, _OptionalSeedDateTimeWidget
    from decui.studio_import import import_python_project
    from decui.studio_project import StudioEntity, StudioField, StudioRegister, StudioRegisterMember, StudioSeed
    from decui.ui.editors import create_editor

    app = QApplication.instance() or QApplication([])

    # Framework editors have calendarPopup enabled for Date and DateTime
    date_ed = create_editor(DateField("Дата"))
    dt_ed = create_editor(DateTimeField("Момент"))
    time_ed = create_editor(TimeField("Время"))
    assert isinstance(date_ed, QDateEdit) and date_ed.calendarPopup()
    assert isinstance(dt_ed, QDateTimeEdit) and dt_ed.calendarPopup()
    assert isinstance(time_ed, QTimeEdit)

    # Register dimensions support date, datetime, and time
    reg = StudioRegister(
        "ScheduleLog",
        "Сведения",
        members=[
            StudioRegisterMember("day", "День", "Измерение", "Дата"),
            StudioRegisterMember("moment", "Момент", "Измерение", "Дата и время"),
            StudioRegisterMember("slot", "Время", "Измерение", "Время"),
            StudioRegisterMember("note", "Заметка", "Ресурс", "Строка"),
        ],
    )
    project = StudioProject(
        entities=[
            StudioEntity(
                "Event",
                "События",
                fields=[
                    StudioField("title", "Название", required=True),
                    StudioField("day", "День", "Date"),
                    StudioField("starts_at", "Начало", "DateTime"),
                    StudioField("at_time", "Время", "Time"),
                ],
            )
        ],
        registers=[reg],
        initial_data=[
            StudioSeed("ev_1", "Event", {"title": "Встреча", "day": "2026-11-29", "starts_at": "2026-11-29T14:30", "at_time": "14:30"})
        ],
    )
    src = project.source()
    imported, _ = import_python_project(src)
    assert [m.value_type for m in imported.registers[0].members[:3]] == ["Дата", "Дата и время", "Время"]

    window = StudioWindow()
    try:
        window.project = project
        window._load_project()
        window.entities.setCurrentRow(0)

        # Field dialog shows clear Russian labels for Date / DateTime / Time and opens calendar picker
        seen_kinds: list[str] = []

        def inspect_field_dialog():
            dialog = app.activeModalWidget()
            assert dialog is not None
            combos = dialog.findChildren(QComboBox)
            kind_box = next(box for box in combos if box.findData("DateTime") >= 0)
            seen_kinds.extend(kind_box.itemText(i) for i in range(kind_box.count()))
            kind_box.setCurrentIndex(kind_box.findData("DateTime"))
            pick_btn = next(btn for btn in dialog.findChildren(QPushButton) if btn.text() == "Календарь…")
            assert not pick_btn.isHidden()

            def accept_picker():
                picker = app.activeModalWidget()
                assert picker is not None
                dt_widget = picker.findChild(QDateTimeEdit)
                assert dt_widget is not None and dt_widget.calendarPopup()
                dt_widget.setDateTime(QDateTime(QDate(2026, 12, 1), QTime(10, 15)))
                picker.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
                dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()

            QTimer.singleShot(0, accept_picker)
            pick_btn.click()

        QTimer.singleShot(0, inspect_field_dialog)
        window._field_dialog(2)
        assert any("Только дата" in text for text in seen_kinds)
        assert any("Дата и время" in text for text in seen_kinds)
        assert any("Только время" in text for text in seen_kinds)
        assert window.current.fields[2].default == "2026-12-01T10:15"

        # Seed dialog uses calendar-enabled temporal editors
        seen_seed_widgets: list[tuple[type, bool]] = []

        def inspect_seed_dialog():
            dialog = app.activeModalWidget()
            assert dialog is not None
            wrappers = dialog.findChildren(_OptionalSeedDateTimeWidget)
            assert len(wrappers) == 3
            for w in wrappers:
                cal = w.editor.calendarPopup() if hasattr(w.editor, "calendarPopup") else False
                seen_seed_widgets.append((type(w.editor), cal))
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()

        QTimer.singleShot(0, inspect_seed_dialog)
        window._edit_seed(0)
        assert seen_seed_widgets == [(QDateEdit, True), (QDateTimeEdit, True), (QTimeEdit, False)]
        assert window.project.initial_data[0].values == {
            "title": "Встреча", "day": "2026-11-29", "starts_at": "2026-11-29T14:30", "at_time": "14:30",
        }
        path = tmp_path / "legacy.decui.json"
        path.write_text(window.project.to_json().replace('"2026-11-29"', '"2026-11-29T00:00"')
                        .replace('"14:30"', '"2000-01-01T14:30"'), encoding="utf-8")
        restored = StudioProject.read(path)
        assert restored.initial_data == window.project.initial_data
        assert restored.source() == window.project.source()
    finally:
        window.saved = repr(window.project)
        window._dirty = False
        window.close()
        app.processEvents()


@pytest.mark.parametrize("edit_movements", [False, True])
def test_initial_data_orders_income_before_expense_movements(tmp_path, edit_movements):
    import importlib.util

    from decui import Database, get_balance
    from decui.studio_project import (
        StudioEntity,
        StudioField,
        StudioMovement,
        StudioProject,
        StudioRegister,
        StudioRegisterMember,
        StudioSeed,
        StudioValidation,
    )

    project = StudioProject(
        title="Склад ремонта",
        app_id="repair_stock",
        entities=[
            StudioEntity(
                name="Part",
                label="Детали",
                kind="Справочник",
                fields=[StudioField("name", "Название", required=True)],
            ),
            StudioEntity(
                name="SupplyReceipt",
                label="Поступления",
                kind="Документ",
                fields=[
                    StudioField("part", "Деталь", kind="Ref", target="Part", required=True),
                    StudioField("qty", "Количество", kind="Integer", required=True),
                ],
                movements=[
                    StudioMovement(
                        register="Stock",
                        income=True,
                        mapping={"part": "header:part", "qty": "header:qty"},
                    ),
                ],
            ),
            StudioEntity(
                name="RepairOrder",
                label="Заказ-наряды",
                kind="Документ",
                fields=[
                    StudioField("part", "Деталь", kind="Ref", target="Part", required=True),
                    StudioField("qty", "Количество", kind="Integer", required=True),
                ],
                movements=[
                    StudioMovement(
                        register="Stock",
                        income=False,
                        mapping={"part": "header:part", "qty": "header:qty"},
                    ),
                ],
                validations=[
                    StudioValidation(
                        kind="balance",
                        register="Stock",
                        resource="qty",
                        message="Недостаточно деталей на складе",
                    ),
                ],
            ),
        ],
        registers=[
            StudioRegister(
                name="Stock",
                kind="Накопление",
                members=[
                    StudioRegisterMember("part", "Деталь", "Измерение", "Ссылка", target="Part"),
                    StudioRegisterMember("qty", "Количество", "Ресурс", "Целое"),
                ],
            ),
        ],
        initial_data=[
            StudioSeed("repair_1", "RepairOrder", {"part": "part_1", "qty": "3"}, post=True),
            StudioSeed("part_1", "Part", {"name": "Фильтр"}),
            StudioSeed("supply_1", "SupplyReceipt", {"part": "part_1", "qty": "5"}, post=True),
        ],
    )

    source = project.source()
    seed_source = source[source.index("def _seed_initial_data"):]
    assert seed_source.index("SupplyReceipt") < seed_source.index("RepairOrder")

    if edit_movements:
        from decui.studio_import import import_python_project
        from decui.studio_project import sync_initial_data

        edited = source.replace("movements: list[Movement] = []", "movements: list[Movement] = list()")
        imported, _ = import_python_project(edited, previous_project=project)
        imported.initial_data = sync_initial_data(project.initial_data, project.entities, imported.entities)
        project_file = tmp_path / "stock.decui.json"
        imported.write(project_file)
        project = StudioProject.read(project_file)

    entry = project.export(tmp_path / "export")
    spec = importlib.util.spec_from_file_location("repair_stock_app", entry)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    db = Database.memory()
    assert db.initialize(module._seed_initial_data)
    part = db.filter(module.Part, name="Фильтр")[0]
    rows = get_balance(db, module.Stock, part=part.id)
    assert rows[0]["qty"] == 2


def test_studio_source_sync_preserves_seeds_temporal_defaults_and_movements(tmp_path):
    from PySide6.QtWidgets import QApplication

    from decui.studio import StudioWindow
    from decui.studio_project import StudioValidation, invoice_template

    app = QApplication.instance() or QApplication([])
    window = StudioWindow()
    project = invoice_template()
    product, invoice = project.entities
    product.fields.extend([
        StudioField("day", "День", "Date", default="today"),
        StudioField("moment", "Момент", "DateTime", default="now"),
        StudioField("slot", "Время", "Time", default="now"),
    ])
    invoice.movements[0].income = False
    invoice.validations.append(StudioValidation(kind="balance", register="Stock", resource="quantity"))
    window.project = project
    window.saved = repr(project)
    window._load_project()
    try:
        window.source_edit_check.setChecked(True)
        source = window.source.toPlainText().replace("String('Название'", "String('Наименование'")
        window.source.setPlainText(source + "\n# Комментарий\n")
        assert window._apply_source_to_project(), window.console.toPlainText()
        assert window.project.entities[0].fields[0].label == "Наименование"
        assert window.project.initial_data == project.initial_data
        assert [field.default for field in window.project.entities[0].fields[-3:]] == ["today", "now", "now"]
        assert window.project.entities[1].movements == invoice.movements
        assert window.project.entities[1].validations == invoice.validations

        source = window.project.source()
        window.source.setPlainText(source.replace("String('Наименование',", "String('Наименование', max_length=3,"))
        assert not window._apply_source_to_project()
        assert "не может быть длиннее 3 симв." in window.console.toPlainText()

        window.source.setPlainText(source.replace("name: String = String('Наименование'", "title: String = String('Наименование'"))
        assert not window._apply_source_to_project()
        assert "Начальная запись «paper»: поле «name» не найдено" in window.console.toPlainText()
        assert window.project.initial_data == project.initial_data

        # Edited methods survive as Python code, including their imports.
        source = source.replace("movements: list[Movement] = []", "movements: list[Movement] = list()")
        window.source.setPlainText(source)
        assert window._apply_source_to_project(), window.console.toPlainText()
        entry = window.project.export(tmp_path)
        program = """
from app import Invoice, Product, Stock, _seed_initial_data
from decui import Database, get_balance
from decui.movement import write_movements, Movement

db = Database.memory()
assert db.initialize(_seed_initial_data)
paper = db.filter(Product, name='Бумага А4')[0]
invoice = db.save(Invoice(Items=[{'product': paper.id, 'quantity': 2}]))
try:
    db.post(invoice)
except ValueError:
    pass
else:
    raise AssertionError('Расход без остатка должен быть запрещён')
assert not db.get(Invoice, invoice.id).is_posted

write_movements(db, [Movement(Stock, dimensions={'product': paper.id}, resources={'quantity': 5})])
db.post(invoice)
assert get_balance(db, Stock, product=paper.id)[0]['quantity'] == 3
"""
        result = subprocess.run([sys.executable, "-c", program], cwd=entry.parent,
                                capture_output=True, text=True, timeout=15, check=False)
        assert result.returncode == 0, result.stdout + result.stderr
    finally:
        window.saved = repr(window.project)
        window._dirty = False
        window.close()
        app.processEvents()


def test_studio_report_preview_date_filters_and_choice_labels(tmp_path):
    from PySide6.QtCore import QDate
    from PySide6.QtWidgets import QApplication

    from decui.studio_project import StudioEntity, StudioSeed
    from decui.studio_tools import ReportPreviewDialog

    app = QApplication.instance() or QApplication([])
    project = StudioProject(
        entities=[StudioEntity("Request", "Заявки", fields=[
            StudioField("day", "День", "Date"),
            StudioField("decision", "Решение", "Choice", choices="APPROVED: Утверждён, DENIED: Отклонён"),
            StudioField("tags", "Метки", "Choice", choices="A: Срочно, B: Важно", multi=True),
        ])],
        initial_data=[
            StudioSeed("approved", "Request", {"day": "2021-01-01", "decision": "APPROVED", "tags": "A|B"}),
            StudioSeed("denied", "Request", {"day": "2022-02-02", "decision": "DENIED"}),
        ],
        reports=[StudioReport(
            "Journal", "Журнал", "Request", ["decision", "tags"],
            date_filter="day", choice_filter_field="decision", order_by="day",
            row_styles=[{"field": "decision", "value": "APPROVED", "style": "completed"}],
        )],
    )
    preview = ReportPreviewDialog(None, project, "Journal")
    try:
        assert preview.table.rowCount() == 2, preview.summary.text()
        preview.run_btn.click()
        assert preview.table.rowCount() == 2
        assert preview.table.item(0, 0).text() == "Утверждён"
        assert preview.table.item(0, 0).font().strikeOut()
        assert preview.table.item(0, 1).text() == "Срочно, Важно"

        start = preview._param_widgets["date_from"][1]
        start.date_edit.setDate(QDate(2022, 2, 2))
        start.checkbox.setChecked(True)
        preview.run_btn.click()
        assert preview.table.rowCount() == 1
        assert preview.table.item(0, 0).text() == "Отклонён"
        start.checkbox.setChecked(False)
        choice = preview._param_widgets["filter_choice"][1]
        assert choice.itemText(choice.findData("APPROVED")) == "Утверждён"
        choice.setCurrentIndex(choice.findData("APPROVED"))
        preview.run_btn.click()
        assert preview.table.rowCount() == 1
        assert preview.table.item(0, 0).text() == "Утверждён"
    finally:
        preview.close()
        app.processEvents()

    entry = project.export(tmp_path)
    program = """
from PySide6.QtWidgets import QApplication
from app import Journal, _seed_initial_data
from decui import Database
from decui.ui.report_view import ReportView

app = QApplication([])
db = Database.memory()
assert db.initialize(_seed_initial_data)
view = ReportView(Journal, db)
view._generate()
model = view._table.model()
assert model.data(model.index(0, 0)) == 'Утверждён'
assert model.data(model.index(0, 1)) == 'Срочно, Важно'
"""
    result = subprocess.run([sys.executable, "-c", program], cwd=entry.parent,
                            capture_output=True, text=True, timeout=15, check=False)
    assert result.returncode == 0, result.stdout + result.stderr


def test_studio_report_preview_accepts_datetime_default():
    from PySide6.QtWidgets import QApplication

    from decui.studio_project import StudioEntity
    from decui.studio_tools import ReportPreviewDialog

    app = QApplication.instance() or QApplication([])
    project = StudioProject(
        entities=[StudioEntity("Item", "Товары", fields=[StudioField("name", "Название")])],
        imports="from datetime import datetime\nfrom decui import Column, DateParam, Report, report",
        logic="""
@report
class Journal(Report):
    day = DateParam('Дата', default=lambda: datetime(2020, 1, 2, 3, 4))
    columns = [Column('Дата', 'day')]

    def execute(self, db, **params):
        return [{'day': params['day']}]
""",
    )
    preview = ReportPreviewDialog(None, project, "Journal")
    try:
        assert preview.table.rowCount() == 1, preview.summary.text()
        assert preview._collect_params() == {"day": "2020-01-02"}
        assert preview.table.item(0, 0).text() == "02.01.2020"
    finally:
        preview.close()
        app.processEvents()
