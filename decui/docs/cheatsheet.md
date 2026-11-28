# DECUI · шпаргалка по 1С-диалекту

Сохраните пример как `app.py`. `decui run` открывает приложение.
В «Товарах» создайте запись, в «Приходах» добавьте строки и нажмите «Провести».
Отчёт «Остатки» показывает движения проведённых документов.

```python
from decui import (
    Catalog, Column, Database, Document, ERPApplication, Integer,
    Movement, Ref, RefDimension, Report, Resource, String,
    accumulation, catalog, command, document, get_balance, get_latest,
    information, report, set_record, tab_part,
)


@catalog
class Product(Catalog):
    __verbose_name__ = "Товары"
    name = String("Название", required=True)


@accumulation
class Stock:
    product = RefDimension(Product, "Товар")
    qty = Resource("Количество", field_type=int)


@information
class Prices:
    product = RefDimension(Product, "Товар")
    price = Resource("Цена")


@document
class Receipt(Document):
    __verbose_name__ = "Приходы"

    @tab_part
    class Items:
        product = Ref(Product, "Товар", required=True)
        qty = Integer("Количество", min_value=1, default=1)

    @command("Провести")
    def post(self):
        super().post()

    def get_movements(self):
        return [
            Movement(Stock, dimensions={"product": row["product"]},
                     resources={"qty": row["qty"]}, is_income=True)
            for row in self.Items
        ]


@report
class Balances(Report):
    title = "Остатки"
    columns = [Column("Товар", "product"), Column("Количество", "qty")]

    def execute(self, db: Database, **params):
        names = {item.id: item.name for item in db.list(Product)}
        return [{"product": names.get(row["product"]), "qty": row["qty"]}
                for row in get_balance(db, Stock, group_by=["product"])]


if __name__ == "__main__":
    raise SystemExit(ERPApplication(title="Склад", app_id="warehouse", start=Product).run())
```

- `db.post(receipt)` записывает движения, `db.unpost(receipt)` отменяет их.
  В расходе передавайте положительное количество и `is_income=False`.
- Для регистра сведений используйте `set_record(db, Prices, {"product": id}, {"price": 120})`
  и `get_latest(db, Prices, product=id)`.
- `decui check` проверяет схему, `decui describe -o description.txt` сохраняет описание,
  `decui build` собирает приложение.
  `decui doctor` проверяет окружение и сборку. `decui docs` или F1 в Studio открывает учебник.
