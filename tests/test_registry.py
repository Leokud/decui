"""Contracts for independent DECUI applications sharing a Python process."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from decimal import Decimal

import pytest
from PySide6.QtWidgets import QApplication

from decui import (
    Catalog, Column, Database, Decimal as D, Document, ERPApplication, Integer, Movement, PrintForm,
    Ref, RefDimension, RefParam, Registry, Report, Resource, String, catalog, current_registry,
    define_role, document, get_balance, has_permission, ledger, register_report_rows, report,
    tab_part, write_movements,
)
from decui.csv_import import parse_tabular_rows
from decui.ui.form import AutoForm
from decui.ui.listview import ListView
from decui.ui.report_view import ReportView
from examples.features import isolated_app


def test_metadata_imports_do_not_initialize_qt_or_sqlalchemy() -> None:
    subprocess.run(
        [sys.executable, "-c", """
import sys
from decui import Registry, Catalog, String, catalog

with Registry().activate() as registry:
    @catalog
    class Item(Catalog):
        title = String()

assert registry.get_entity("Item") is Item
assert "PySide6" not in sys.modules and "sqlalchemy" not in sys.modules
"""],
        check=True,
    )


def test_nested_and_concurrent_registries_restore_context(isolated_registry: Registry) -> None:
    async def collect(label: str) -> Registry:
        with Registry().activate() as local:
            @catalog
            class Item(Catalog):
                title = String(label)

            define_role("staff", [label])
            await asyncio.sleep(0)
            assert current_registry() is local
            assert has_permission("staff", label)
            with pytest.raises(ValueError, match="уже есть"):
                with local.activate():
                    local.include(type("Item", (Catalog,), {}))
            assert current_registry() is local and local.get_entity("Item") is Item
            return local

    async def run() -> None:
        first, second = await asyncio.gather(collect("А"), collect("Б"))
        assert first.get_entity("Item") is not second.get_entity("Item")
        assert current_registry() is isolated_registry

    asyncio.run(run())
    assert not isolated_registry.entities and not isolated_registry.roles


def test_copy_and_snapshot_do_not_replay_decorators(isolated_registry: Registry) -> None:
    source = isolated_app.registry
    snapshot = source.snapshot()
    expanded = snapshot.copy()

    class Extra(Catalog):
        name = String()

    expanded.include(Extra, Extra)
    assert set(expanded.entities) == {"Order", "Product", "Extra"}
    assert list(snapshot.entities) == list(source.entities) == ["Product", "Order"]
    assert snapshot.get_entity("Product") is isolated_app.Product
    with pytest.raises(RuntimeError, match="зафиксирован"):
        snapshot.include(Extra)
    with pytest.raises(TypeError):
        snapshot.entities["Other"] = Extra
    with pytest.raises(TypeError, match="класс"):
        expanded.include(str)
    assert not isolated_registry.entities


def test_defaults_and_row_batches_match_form_and_round_trip(isolated_registry: Registry) -> None:
    qt = QApplication.instance() or QApplication([])
    calls = []

    def default_note(db: Database) -> str:
        calls.append(current_registry())
        return "По умолчанию"

    @document
    class Order(Document):
        __defaults__ = {"note": default_note, "Items": lambda db: [{"qty": "3"}]}

        note = String(default=lambda: pytest.fail("overridden field default was evaluated"))

        @tab_part
        class Items:
            qty = Integer(default=1)
            price = D(default=lambda: Decimal("2.50"))

    with Database.memory() as db:
        form = AutoForm(Order, db)
        form.load_new()
        assert form.entity is not None and form.entity.note == "По умолчанию"
        assert form.entity.Items == [{"qty": 3, "price": Decimal("2.50")}]
        form.load_new({"note": "Вручную", "Items": []})
        assert form.entity.note == "Вручную" and not form.entity.Items
        form.close()
        qt.processEvents()

        order = db.new(Order, note="", Items=[])
        assert calls == [db.registry] and order.id is None and order.note == ""
        order.Items.extend({"qty": str(value)} for value in (2, 3))
        order.Items.insert(0, {"price": "7"})
        order.Items += [{"qty": "4"}]
        order.Items[1] = {"qty": "5"}
        order.Items[2:3] = [{"qty": "6"}]
        assert [row["qty"] for row in order.Items] == [1, 5, 6, 4]
        assert order.Items.total("price") == Decimal("14.50")
        before = list(order.Items)
        with pytest.raises(ValueError):
            order.Items.extend([{"qty": 2}, {"qty": "ошибка"}])
        assert order.Items == before
        db.save(order)
        assert db.get(Order, order.id).Items == order.Items


def test_same_names_in_two_projects_keep_navigation_forms_reports_and_ledgers_separate() -> None:
    qt = QApplication.instance() or QApplication([])
    with Registry().activate() as first:
        @catalog
        class Product(Catalog):
            name = String()

        @document
        class Receipt(Document):
            product = Ref("Product", "Товар", representation_field="name")

        @ledger
        class Stock:
            product = RefDimension("Product", "Товар")
            qty = Resource("Количество", field_type=int)

        @report
        class Totals(Report):
            product = RefParam("Товар", "Product", from_record=True)
            columns = [Column("Товар", "product")]

            def execute(self, db, **params):
                assert current_registry() is db.registry
                return register_report_rows(db, stock_cls, ["product", "qty"])

    product_cls, stock_cls = Product, Stock
    with Registry().activate() as other:
        @catalog
        class Product(Catalog):
            title = String()

        @ledger
        class Stock:
            qty = Resource("Другое количество", field_type=int)

        app = ERPApplication(registry=first, start=Receipt)
        db = app.database
        try:
            paper = db.save(product_cls(name="Бумага"))
            receipt = db.save(Receipt(product=paper))
            write_movements(db, [Movement(stock_cls, dimensions={"product": paper}, resources={"qty": 5})])
            with Database.memory(registry=other):
                with pytest.raises(ValueError, match="не входит"):
                    get_balance(db, Stock)
            assert set(app.main_window._nav._item_map.values()) == {product_cls, Receipt, Totals}
            assert isinstance(app.main_window._active_widget, ListView)
            assert "Бумага" in PrintForm("Приход", fields=("product",)).render_html(db, receipt)
            assert parse_tabular_rows("Бумага", [("product", Receipt.product)], db) == [{"product": paper.id}]
            form = AutoForm(Receipt, db)
            form.load_entity(receipt)
            assert form.get_field_widget("product").currentData() == paper.id
            view = ReportView(Totals, db)
            view._generate()
            assert view._last_rows == [{"product": "Бумага", "qty": 5}]
            assert current_registry() is other
            view.close()
            form.close()
        finally:
            app.main_window.close()
            db.close()
            qt.processEvents()


def test_example_seed_and_database_dependent_defaults() -> None:
    from examples.features.isolated_app import Order, registry, seed

    with Database.memory(registry=registry) as db:
        db.initialize(seed)
        [order] = db.list(Order, include_table_parts=True)
        assert order.note == "Товаров в каталоге — 2"
        assert order.Items.total("quantity") == 3
        assert db.new(Order, note="Срочно").note == "Срочно"
