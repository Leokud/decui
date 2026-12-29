"""Небольшой проект со своим реестром. Запуск из корня: python -m examples.features.isolated_app."""

from decui import Database, Integer, MasterData, Ref, Registry, String, Transaction, line_items, master_data, transaction


with Registry().activate() as registry:
    @master_data
    class Product(MasterData):
        __verbose_name__ = "Товары"

        name = String("Название", required=True)

    @transaction
    class Order(Transaction):
        __verbose_name__ = "Заказы"
        __defaults__ = {"note": lambda db: f"Товаров в каталоге — {len(db.list(Product))}"}

        note = String("Примечание")

        @line_items
        class Items:
            product = Ref("Product", "Товар", required=True, representation_field="name")
            quantity = Integer("Количество", default=1, min_value=1)


def seed(db: Database) -> None:
    paper = db.save(Product(name="Бумага"), validate=True)
    folder = db.save(Product(name="Папка"), validate=True)
    order = db.new(Order)
    order.Items.extend([{"product": paper, "quantity": "2"}, {"product": folder}])
    db.save(order, validate=True)


if __name__ == "__main__":
    from decui import ERPApplication

    app = ERPApplication(
        title="Заказы", app_id="decui-isolated-orders", registry=registry, start=Order, first_run=seed,
    )
    raise SystemExit(app.run())
