"""Project files shared by decui new and Studio export."""

from __future__ import annotations

import re

BASIC_APP = '''from decui import Decimal, ERPApplication, MasterData, String, master_data


@master_data
class Product(MasterData):
    __verbose_name__ = "Товары"
    __section__ = "Склад"

    name = String("Наименование", required=True)
    price = Decimal("Цена", scale=2, min_value=0)


if __name__ == "__main__":
    app = ERPApplication(title="Учёт товаров", db_path="data.sqlite3", start=Product, app_id={app_id!r})
    raise SystemExit(app.run())
'''

BASIC_TEST = '''from decimal import Decimal

from app import Product
from decui import Database


def test_product_round_trip():
    with Database.memory() as db:
        product = db.save(Product(name="Чай", price=Decimal("125.50")), validate=True)

        saved = db.get(Product, product.id)
        assert saved is not None
        assert saved.name == "Чай"
        assert saved.price == Decimal("125.50")
'''

BASIC_README = """# {project_name}

Запускайте команды из каталога с `app.py` в окружении с установленным DECUI.

```bash
decui run
```

Если используете окружение из репозитория DECUI через uv, запустите
`uv run --locked decui run` из каталога созданного проекта внутри репозитория.

1. В списке «Товары» нажмите «Новый», заполните поля и сохраните карточку.
2. Закройте окно и запустите приложение снова. Запись хранится в `data.sqlite3`.
3. Импортируйте `Integer` из `decui` и добавьте в класс `Product`
   строку `priority = Integer("Приоритет", default=3)`.
   Перезапустите приложение и откройте карточку товара.

`decui check` проверяет схему приложения. `decui test` запускает тест
сохранения товара в базе в памяти.

Файл `.gitignore` исключает локальную базу, кэши и результаты сборки.
"""

_ORDERS_IMPORTS = '''from decimal import Decimal
from decui import (
    ERPApplication,
    Database,
    MasterData,
    Transaction,
    master_data,
    transaction,
    line_items,
    String,
    Decimal as D,
    Integer,
    Ref,
    action,
    report,
    QueryReport,
    Column,
    DateParam,
)

'''

_CATALOGS = '''# ── 1. Master Data (Catalogs) ──────────────────────────────────────────

@master_data
class Customer(MasterData):
    __verbose_name__ = "Клиенты"
    __section__ = "Продажи"

    name: str = String("Наименование", required=True)
    phone: str = String("Телефон")
    email: str = String("Email")


@master_data
class Product(MasterData):
    __verbose_name__ = "Товары"
    __section__ = "Склад"

    name: str = String("Наименование", required=True)
    sku: str = String("Артикул")
    price: Decimal = D("Цена", scale=2, currency="RUB", default=Decimal("0.00"))


'''

_ORDERS = '''# ── 2. Transactions (Documents) ────────────────────────────────────────

@transaction
class SalesOrder(Transaction):
    __verbose_name__ = "Заказы клиентов"
    __section__ = "Продажи"
    __numbering__ = {{"prefix": "SO", "field": "number", "pattern": "{{prefix}}-{{year}}-{{seq:05d}}"}}

    customer = Ref(Customer, "Клиент", required=True, representation_field="name")
    comment: str = String("Комментарий", multiline=True)

    @line_items
    class Items:
        product = Ref(Product, "Товар", required=True, representation_field="name")
        quantity: int = Integer("Количество", default=1, min_value=1)
        price: Decimal = D("Цена", scale=2, default=Decimal("0.00"))
        amount: Decimal = D("Сумма", scale=2, read_only=True, default=Decimal("0.00"))

    @action("Провести")
    def post_order(self):
        for row in self.Items:
            qty = row.get("quantity") or 0
            prc = row.get("price") or Decimal("0")
            row["amount"] = Decimal(str(qty)) * Decimal(str(prc))
        self.post()


'''

_REPORTS = '''# ── 3. Reports ──────────────────────────────────────────────────────────

@report
class SalesReport(QueryReport):
    title = "Отчет по продажам"
    __section__ = "Отчеты"

    date_from = DateParam("Дата с")
    date_to = DateParam("Дата по")

    columns = [
        Column("Заказ №", "number", width=120),
        Column("Клиент", "customer", width=180),
        Column("Сумма", "total", width=120, align="right", aggregate="sum", format="{{:,.2f}}", suffix=" ₽"),
    ]

    def execute(self, db: Database, date_from=None, date_to=None, **kw):
        orders = db.filter(
            SalesOrder,
            date__date_range=(date_from, date_to),
            include_table_parts=True,
        )
        customers = {{c.id: c.name for c in db.list(Customer)}}
        rows = []
        for order in orders:
            rows.append({{
                "number": order.number or "",
                "customer": customers.get(order.customer, "—"),
                "total": order.Items.total("amount"),
            }})
        return rows


'''

_MAIN = '''# ── 4. Main Application ────────────────────────────────────────────────

def main():
    app = ERPApplication(
        title={project_name!r},
        db_path={db_filename!r},
        app_id={app_id!r},
        window_size=(1024, 680),
    )
    app.run()


if __name__ == "__main__":
    main()
'''

STARTER_APP_TEMPLATE = _ORDERS_IMPORTS + _CATALOGS + _ORDERS + _REPORTS + _MAIN

_ORDER_TEST = '''from decimal import Decimal

from {models} import Customer, Product, SalesOrder, SalesReport{extra_imports}
from decui import Database


def test_order_round_trip():
    with Database.memory({options}) as db:
        customer = db.save(Customer(name="Test customer"))
        product = db.save(Product(name="Test product"))
        order = SalesOrder(customer=customer.id)
        order.Items.add(product=product.id, quantity=2, price=Decimal("12.50"))
        db.post(order)

        restored = db.get(SalesOrder, order.id)
        assert restored is not None
        assert restored.is_posted
        assert restored.customer == customer.id
        assert restored.Items[0]["product"] == product.id
        assert restored.Items.total("amount") == Decimal("25.00")

        day = restored.date.date()
        rows = SalesReport().execute(db, date_from=day, date_to=day)
        assert [row["total"] for row in rows] == [Decimal("25.00")]
'''

STARTER_TEST = _ORDER_TEST.format(models="app", extra_imports="", options="")

STARTER_README_TEMPLATE = """# {project_name}

Пример учёта заказов на базе [DECUI](https://github.com/leokud/decui).

## Запуск

Запускайте команды из каталога с `app.py` в окружении с установленным DECUI.

```bash
decui run
decui check
decui test
```

Создайте клиента и товар. Откройте «Заказы клиентов», выберите клиента,
добавьте строку товара с количеством и ценой и нажмите «Провести и закрыть».
Откройте «Отчет по продажам» и сформируйте отчёт за дату заказа.

`decui check` проверяет схему. Тест в `test_app.py` проводит заказ в базе
в памяти и проверяет сумму сохранённой строки. Для сборки приложения
выполните `decui build`.

Файл `.gitignore` исключает локальную базу, кэши и результаты сборки.
"""

STARTER_GITIGNORE = """# Python
__pycache__/
*.pyc
.pytest_cache/
.venv/

# Локальные базы SQLite и их журналы
*.db
*.db-*
*.sqlite3
*.sqlite3-*

# Сборки PyInstaller
/build/
/dist/
"""

BASE_AGENTS = """# Работа над приложением DECUI

- Если проект ведётся в Git, проверьте `git status --short` и просмотрите diff нужных файлов.
  При параллельной работе договоритесь, кто меняет каждый модуль.
- Из каталога с `app.py` выполните `decui describe app.py --json` для обзора моделей,
  связей, команд и отчётов. Команда импортирует приложение. Используйте её только
  с доверенным кодом. Запуск окна и создание данных оставляйте под защитой
  `if __name__ == "__main__"`.
- Используйте публичные импорты из `decui`. Описывайте данные через поля
  и декораторы, бизнес-правила проверяйте на `Database.memory()`.
  Сохраняйте имена существующих полей и таблиц или задавайте явные переименования.
- После правок выполните `decui check app.py --json` и `decui test -q`.
  Для проверки миграции используйте `decui check app.py --backup копия.sqlite3`.
  Не удаляйте рабочую базу.
- При передаче работы укажите изменения, затронутые файлы, результаты проверок
  и оставшиеся вопросы.
"""

_MODULAR_LAYOUT = """
## Модули

- В `app.py` находятся настройки и запуск приложения.
- `workshop_app/catalogs.py` описывает клиентов и товары.
- `workshop_app/orders.py` содержит заказ, строки и правила проведения.
- В `workshop_app/reports.py` находится отчёт по заказам.
- Новый модуль подключите в `workshop_app/__init__.py` внутри блока
  `with Registry().activate() as registry`. Этот реестр используют и приложение,
  и тесты. Внутри пакета импортируйте зависимости напрямую из соседних модулей.
- В `test_app.py` проверяется цепочка от создания заказа до формирования отчёта.
"""

_MODULAR_INIT = '''"""Импорт модулей регистрирует справочники, документы и отчёты."""

from decui import Registry

with Registry().activate() as registry:
    from .catalogs import Customer, Product
    from .orders import SalesOrder
    from .reports import SalesReport

__all__ = ["Customer", "Product", "SalesOrder", "SalesReport", "registry"]
'''

_MODULAR_APP = '''from decui import ERPApplication
from workshop_app import SalesOrder, registry


if __name__ == "__main__":
    app = ERPApplication(
        title={project_name!r},
        db_path={db_filename!r},
        app_id={app_id!r},
        registry=registry,
        start=SalesOrder,
    )
    raise SystemExit(app.run())
'''

_MODULAR_CATALOGS = '''from decimal import Decimal

from decui import Decimal as D, MasterData, String, master_data


''' + _CATALOGS.rstrip() + "\n"

_MODULAR_ORDERS = '''from decimal import Decimal

from decui import Decimal as D, Integer, Ref, String, Transaction, action, line_items, transaction

from .catalogs import Customer, Product


''' + _ORDERS.format().rstrip() + "\n"

_MODULAR_REPORTS = '''from decui import Column, Database, DateParam, QueryReport, report

from .catalogs import Customer
from .orders import SalesOrder


''' + _REPORTS.format().rstrip() + "\n"


def project_files(name: str, template: str) -> dict[str, str]:
    """Render a full starter project as UTF-8 text keyed by relative path."""
    slug = name.lower().replace("-", "_").replace(" ", "_")
    app_id = re.sub(r"[^a-z0-9_-]+", "-", slug).strip("-_") or f"app-{slug.encode().hex()}"
    options = {"project_name": name, "db_filename": f"{slug}.db", "app_id": app_id}
    files = {".gitignore": STARTER_GITIGNORE, "AGENTS.md": BASE_AGENTS}
    if template == "basic":
        return {
            **files,
            "app.py": BASIC_APP.format(**options),
            "test_app.py": BASIC_TEST,
            "README.md": BASIC_README.format(**options),
        }
    readme = STARTER_README_TEMPLATE.format(**options)
    if template == "modular":
        return {
            **files,
            "app.py": _MODULAR_APP.format(**options),
            "workshop_app/__init__.py": _MODULAR_INIT,
            "workshop_app/catalogs.py": _MODULAR_CATALOGS,
            "workshop_app/orders.py": _MODULAR_ORDERS,
            "workshop_app/reports.py": _MODULAR_REPORTS,
            "test_app.py": _ORDER_TEST.format(
                models="workshop_app", extra_imports=", registry", options="registry=registry"
            ),
            "README.md": readme + _MODULAR_LAYOUT,
            "AGENTS.md": BASE_AGENTS + _MODULAR_LAYOUT,
        }
    return {
        **files,
        "app.py": STARTER_APP_TEMPLATE.format(**options),
        "test_app.py": STARTER_TEST,
        "README.md": readme,
    }
