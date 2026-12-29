"""Database lifecycle and isolation contracts for application developers."""

from __future__ import annotations

from pathlib import Path

import pytest

from decui import (
    Database,
    Document,
    Integer,
    MasterData,
    Metric,
    Movement,
    Ref,
    RefDimension,
    Registry,
    String,
    current_registry,
    document,
    get_records,
    has_permission,
    ledger,
    line_items,
    master_data,
)


def test_database_context_releases_connections_and_preserves_committed_records(tmp_path: Path) -> None:
    path = str(tmp_path / "orders.sqlite3")

    class Item(MasterData):
        title = String()

    registry = Registry(Item)
    with pytest.raises(ValueError, match="отмена"):
        with Database(path, registry=registry) as db:
            assert db.ready and db.last_error is None
            db.save(Item(title="Сохранено"))
            with db.transaction():
                db.save(Item(title="Отменено"))
                with pytest.raises(RuntimeError, match="Завершите"):
                    db.close()
                raise ValueError("отмена")
    assert not db.ready
    db.close()
    with pytest.raises(RuntimeError, match="закрыта"):
        db.list(Item)
    with pytest.raises(RuntimeError, match="закрыта"), db.session():
        pytest.fail("A closed database must never be reconnected implicitly")
    with Database(path, registry=registry) as reopened:
        assert [row.title for row in reopened.list(Item)] == ["Сохранено"]


def test_explicit_schema_upgrade_uses_database_registry_and_preserves_data(tmp_path: Path) -> None:
    path = str(tmp_path / "data.sqlite3")

    with Registry().activate():
        @master_data
        class Item(MasterData):
            title = String()

        with Database(path) as original:
            row = original.save(Item(title="Книга"))

    with Registry().activate() as updated:
        @master_data
        class Item(MasterData):
            label = String()
            count = Integer()

    with Registry().activate(), Database(
        path, registry=updated, column_renames={"Item": {"title": "label"}},
    ) as db:
        assert isinstance(db.migration_messages, tuple)
        assert any("title" in message and "label" in message for message in db.migration_messages)
        restored = db.get(Item, row.id)
        assert restored.label == "Книга" and restored.count is None
        db._init_models()
        assert db.get(Item, row.id).label == "Книга"


def test_invalid_cross_project_references_fail_before_writing_sqlite(tmp_path: Path) -> None:
    class Product(MasterData):
        title = String()

    foreign_product = Product

    class Product(MasterData):
        sku = String()

    class Order(Document):
        product = Ref(foreign_product)

        @line_items
        class Items:
            product = Ref(foreign_product)

    path = tmp_path / "invalid.sqlite3"
    db = Database(str(path), registry=Registry(Product, Order))
    assert not db.ready and db.last_error
    assert "Order.product" in db.last_error and "Order.Items.product" in db.last_error
    with pytest.raises(RuntimeError, match="Order.product"), db:
        pytest.fail("An invalid project must not enter a database context")
    assert db.last_error and "Order.Items.product" in db.last_error
    assert not path.exists()


def test_post_hooks_and_movements_use_snapshot_even_inside_another_registry() -> None:
    with Registry().activate() as project:
        project.define_role("operator", ["post"])

        @master_data
        class Product(MasterData):
            title = String()

        @ledger
        class Stock:
            product = RefDimension("Product", "Товар")
            quantity = Metric("Количество", field_type=int)

        @document
        class Receipt(Document):
            product = Ref("Product")

            def on_validate(self) -> list[str]:
                return [] if has_permission("operator", "post") else ["Проведение недоступно"]

            def before_save(self, db: Database) -> None:
                assert current_registry() is db.registry
                assert current_registry().get_entity("Product") is Product

            def get_movements(self) -> list[Movement]:
                return [Movement(Stock, dimensions={"product": self.product}, resources={"quantity": 3})]

    with Registry().activate() as other, Database.memory(registry=project) as db:
        project.define_role("operator", [])
        assert not has_permission("operator", "post")
        product = db.save(Product(title="Тетрадь"))
        receipt = db.post(Receipt(product=product))
        assert current_registry() is other
        assert db.document_movements(receipt)[Stock][0]["quantity"] == 3
        db.unpost(receipt)
        assert get_records(db, Stock) == []
        with db.transaction():
            assert current_registry() is db.registry
            with other.activate():
                db.post(receipt)
                assert current_registry() is other
        db.delete(receipt)
        assert get_records(db, Stock) == []
        assert current_registry() is other


def test_unknown_entities_are_rejected_before_running_application_code() -> None:
    class Foreign(MasterData):
        __defaults__ = {"title": lambda db: pytest.fail("Unexpected default")}
        title = String()

        def on_validate(self) -> list[str]:
            pytest.fail("Unexpected validation")

    project = Registry()
    with Database.memory(registry=project) as db:
        project.include(Foreign)
        with pytest.raises(RuntimeError, match="Foreign"):
            db.new(Foreign)
        with pytest.raises(RuntimeError, match="Foreign"):
            db.save(Foreign(), validate=True)
        assert not db.registry.entities


def test_filters_only_accept_declared_columns_and_primary_key() -> None:
    class Item(MasterData):
        title = String()

    with Database.memory(registry=Registry(Item)) as db:
        item = db.save(Item(title="100%"))
        assert db.filter(Item, id__in=[item.id], title__literal_contains="%", order_by="-id")[0].id == item.id
        with pytest.raises(ValueError, match="metadata"):
            db.filter(Item, metadata="x")
        with pytest.raises(ValueError, match="registry"):
            db.filter(Item, order_by="registry")


def test_failed_save_restores_draft_rows_without_normalizing_them_again() -> None:
    class Order(Document):
        @line_items
        class Items:
            quantity = Integer()

        def before_save(self, db: Database) -> None:
            self.Items.clear()
            raise ValueError("Запись отменена")

    with Database.memory(registry=Registry(Order)) as db:
        order = db.new(Order, Items=[{"quantity": 1}])
        draft = order.Items
        draft[0]["quantity"] = "ввод не закончен"
        with pytest.raises(ValueError, match="Запись отменена"):
            db.save(order)
        assert order.Items is draft
        assert draft == [{"quantity": "ввод не закончен"}]
        assert db.list(Order) == []


def test_protected_field_defaults_use_the_database_registry_on_read() -> None:
    def private_default() -> str:
        assert has_permission("operator", "read")
        return "подтверждено"

    class Item(MasterData):
        __field_write_roles__ = {"status": ("operator",)}
        status = String(default=private_default)

    project = Registry(Item)
    project.define_role("operator", ["read"])
    with Registry().activate() as other, Database.memory(registry=project) as db:
        saved = db.save(db.new(Item))
        assert db.get(Item, saved.id).status == "подтверждено"
        assert db.list(Item)[0].status == "подтверждено"
        assert current_registry() is other
