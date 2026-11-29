from __future__ import annotations

import argparse
import ast
import importlib
import importlib.util
import os
import re
import sqlite3
import subprocess
import sys
import traceback
import webbrowser
from contextlib import redirect_stdout
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .entity import Entity

VERSION = "0.4.1"


def local_docs_path() -> Path:
    return Path(__file__).resolve().parent / "docs" / "index.html"


def _docs_fallback() -> str:
    directory = local_docs_path().parent
    paths = (directory / "cheatsheet.md", directory / "00-guide.md")
    return "\n".join(str(path) for path in paths if path.is_file()) or str(directory / "*.md")


def cmd_docs() -> int:
    target = local_docs_path()
    if target.is_file():
        try:
            if webbrowser.open(target.as_uri()):
                return 0
        except (OSError, webbrowser.Error):
            pass
    print(f"Откройте локальную справку:\n{_docs_fallback()}")
    return 0


def cmd_doctor() -> int:
    python_ok = sys.version_info >= (3, 12)
    print(f"Python {sys.version.split()[0]}" + ("" if python_ok else " — требуется версия 3.12 или новее"), flush=True)
    unavailable: set[str] = set()
    for package, module in (
        ("PySide6", "PySide6.QtWidgets"), ("SQLAlchemy", "sqlalchemy"),
        ("PyInstaller", "PyInstaller"), ("pyrefly", "pyrefly"), ("pytest", "pytest"),
    ):
        try:
            importlib.import_module(module)
            if package == "pyrefly":
                subprocess.run(
                    [sys.executable, "-m", module, "--version"], check=True,
                    capture_output=True, text=True, timeout=15,
                )
            print(f"{package} {version(package)}", flush=True)
        except Exception as exc:
            unavailable.add(package)
            print(f"{package}: недоступен ({exc})", flush=True)

    database_ok = False
    try:
        from .orm import Database

        db = Database.memory()
        try:
            db._check_ready()
            with db.session() as session:
                database_ok = session.connection().exec_driver_sql("SELECT 1").scalar_one() == 1
            print("Database.memory(): OK" if database_ok else "Database.memory(): неожиданный ответ SQLite")
        finally:
            db._engine.dispose()
    except Exception as exc:
        print(f"Database.memory(): ошибка ({exc})")

    build_ok = False
    if unavailable & {"PyInstaller", "PySide6", "SQLAlchemy"}:
        print("Пробная сборка: установите недостающие зависимости.")
    else:
        platform_name = ".exe для Windows" if sys.platform == "win32" else f"исполняемый файл для {sys.platform}"
        print(f"Пробная сборка PyInstaller во временной папке ({platform_name})…", flush=True)
        try:
            with TemporaryDirectory(prefix="decui-doctor-") as temporary:
                root = Path(temporary)
                target = root / "doctor_app.py"
                target.write_text(BASIC_APP.format(app_id="decui-doctor"), encoding="utf-8")
                result = subprocess.run(
                    [sys.executable, *build_arguments(target)], cwd=root,
                    env={**os.environ, "PYINSTALLER_CONFIG_DIR": str(root / "cache")},
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
                )
                binary = root / "dist" / ("doctor_app.exe" if sys.platform == "win32" else "doctor_app")
                build_ok = result.returncode == 0 and binary.is_file()
                if not build_ok:
                    print((result.stderr or result.stdout).strip())
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"PyInstaller: {exc}")
        print("Пробная сборка: OK" if build_ok else "Пробная сборка: ошибка")
    return 0 if python_ok and not unavailable and database_ok and build_ok else 1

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
    db = Database.memory()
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

STARTER_APP_TEMPLATE = '''from decimal import Decimal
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

# ── 1. Master Data (Catalogs) ──────────────────────────────────────────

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


# ── 2. Transactions (Documents) ────────────────────────────────────────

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


# ── 3. Reports ──────────────────────────────────────────────────────────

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


# ── 4. Main Application ────────────────────────────────────────────────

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

STARTER_TEST = '''from decimal import Decimal

from app import Customer, Product, SalesOrder, SalesReport
from decui import Database


def test_order_round_trip():
    db = Database.memory()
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

_HIDDEN_IMPORTS = [
    "sqlalchemy.sql.default_comparator",
    "sqlalchemy.ext.declarative",
    "sqlalchemy.orm",
    "decui",
    "decui.accounts",
    "decui.csv_import",
    "decui.diagnostics",
    "decui.fields",
    "decui.files",
    "decui.forms",
    "decui.entity",
    "decui.registry",
    "decui.commands",
    "decui.orm",
    "decui.numbering",
    "decui.movement",
    "decui.printing",
    "decui.sequence",
    "decui.reports",
    "decui.reminders",
    "decui.workflow",
    "decui.app",
    "decui.cli",
    "decui.ui",
    "decui.ui.accounts",
    "decui.ui.editors",
    "decui.ui.form",
    "decui.ui.listview",
    "decui.ui.navigation",
    "decui.ui.python_editor",
    "decui.ui.report_view",
    "decui.ui.chart",
    "decui.ui.theme",
]


def _resolve_entrypoint(file_arg: str | None) -> Path | None:
    if file_arg is None:
        for name in ("app.py", "main.py"):
            candidate = Path(name)
            if candidate.is_file():
                return candidate
        print(
            "В текущем каталоге нет app.py или main.py. "
            "Перейдите в каталог приложения или укажите путь к каталогу или Python-файлу.",
            file=sys.stderr,
        )
        return None

    target = Path(file_arg)
    if target.is_dir():
        for name in ("app.py", "main.py"):
            candidate = target / name
            if candidate.is_file():
                return candidate
        print(
            f"В каталоге «{file_arg}» нет app.py или main.py. Проверьте путь к проекту.",
            file=sys.stderr,
        )
        return None

    if target.is_file():
        return target

    print(f"Файл или каталог «{file_arg}» не найден. Проверьте путь к приложению.", file=sys.stderr)
    return None


def _project_pythonpath_entries(pytest_args: list[str]) -> list[str]:
    entries: list[str] = []
    seen: set[str] = set()
    for raw in pytest_args:
        if raw.startswith("-"):
            continue
        path_part = raw.split("::", 1)[0]
        candidate = Path(path_part)
        if not candidate.exists():
            continue
        project_dir = (candidate if candidate.is_dir() else candidate.parent).resolve()
        if any((project_dir / marker).is_file() for marker in ("app.py", "main.py", "test_app.py")):
            resolved = str(project_dir)
            if resolved not in seen:
                seen.add(resolved)
                entries.append(resolved)
    return entries


def cmd_new(args: argparse.Namespace) -> int:
    name = args.name.strip()
    if not name:
        print("Укажите имя каталога, например: decui new warehouse --template basic", file=sys.stderr)
        return 1

    project_dir = Path(name)
    slug = project_dir.name.lower().replace("-", "_").replace(" ", "_")
    app_id = re.sub(r"[^a-z0-9_-]+", "-", slug).strip("-_") or f"app-{slug.encode().hex()}"
    template = getattr(args, "template", "orders")
    if template == "basic":
        app, test, readme = BASIC_APP.format(app_id=app_id), BASIC_TEST, BASIC_README
    else:
        app = STARTER_APP_TEMPLATE.format(project_name=project_dir.name, db_filename=f"{slug}.db", app_id=app_id)
        test, readme = STARTER_TEST, STARTER_README_TEMPLATE

    try:
        if project_dir.exists() and (not project_dir.is_dir() or any(project_dir.iterdir())):
            print(f"Выберите новый или пустой каталог. Путь «{project_dir}» уже занят.", file=sys.stderr)
            return 1
        project_dir.mkdir(parents=True, exist_ok=True)
        for filename, content in (
            ("app.py", app),
            ("test_app.py", test),
            ("README.md", readme.format(project_name=project_dir.name)),
            (".gitignore", STARTER_GITIGNORE),
        ):
            with (project_dir / filename).open("x", encoding="utf-8") as project_file:
                project_file.write(content)
    except OSError as exc:
        print(f"Не удалось создать проект «{project_dir}»: {exc}", file=sys.stderr)
        return 1

    print(f"Проект создан в каталоге «{project_dir}».")
    print(f"Запуск: decui run {project_dir}  ·  Studio: decui studio {project_dir}")
    print(f"Проверка: decui check {project_dir}  ·  Тест: decui test {project_dir}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    target = _resolve_entrypoint(args.file)
    if target is None:
        return 1

    target_path = target.resolve()
    print(f"Запускается {target}…", flush=True)
    return subprocess.call([sys.executable, str(target_path)], cwd=str(target_path.parent))


def _reference_errors(entities: list[type[Entity]], reports: list[type]) -> list[str]:
    from .fields import RefField
    from .movement import RefDimension, get_all_registers
    from .reports import RefParam

    registered = set(entities)
    errors: list[str] = []

    def check(path: str, reference: RefField | RefParam | RefDimension) -> None:
        if isinstance(reference, RefField) and not reference.representation_field:
            print(
                f"Предупреждение: {path}: укажите representation_field для понятного отображения ссылки.",
                file=sys.stderr,
            )
        try:
            target = reference.resolve_target()
        except KeyError:
            target = None
        if not isinstance(target, type) or target not in registered:
            name = getattr(reference.target, "__name__", reference.target)
            errors.append(
                f"{path}: цель ссылки «{name}» не зарегистрирована. "
                "Проверьте имя, декоратор и импорт модели."
            )

    for cls in entities:
        for name, field in cls._meta.fields.items():
            if isinstance(field, RefField):
                check(f"{cls.__name__}.{name}", field)
        for part_name, part in cls._meta.table_parts.items():
            for name, field in part.fields.items():
                if isinstance(field, RefField):
                    check(f"{cls.__name__}.{part_name}.{name}", field)

    for cls in reports:
        for name, param in cls._report_meta.params.items():
            if isinstance(param, RefParam):
                check(f"{cls.__name__}.{name}", param)

    for cls in get_all_registers():
        for name, dimension in cls._register_meta.dimensions.items():
            if isinstance(dimension, RefDimension):
                check(f"{cls.__name__}.{name}", dimension)

    return errors


def _load_project(target: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location("_decui_project_target", target)
    if spec is None or spec.loader is None:
        raise ValueError(f"Не удалось загрузить модуль из {target}")

    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(target.parent))
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.modules.pop(spec.name, None)
        sys.path.pop(0)
    return mod


def _is_main_guard(node: ast.stmt) -> bool:
    if not isinstance(node, ast.If) or not isinstance(test := node.test, ast.Compare):
        return False
    if len(test.ops) != 1 or not isinstance(test.ops[0], ast.Eq):
        return False
    operands = (test.left, test.comparators[0])
    return (
        any(isinstance(item, ast.Name) and item.id == "__name__" for item in operands)
        and any(isinstance(item, ast.Constant) and item.value == "__main__" for item in operands)
    )


def _application_calls(source: ast.Module) -> list[ast.Call]:
    names = {"ERPApplication"}
    for node in ast.walk(source):
        if isinstance(node, ast.ImportFrom) and node.module in ("decui", "decui.app"):
            names.update(item.asname or item.name for item in node.names if item.name == "ERPApplication")
    return [
        node for node in ast.walk(source) if isinstance(node, ast.Call) and (
            isinstance(node.func, ast.Name) and node.func.id in names
            or isinstance(node.func, ast.Attribute) and node.func.attr == "ERPApplication"
        )
    ]


def _source_warnings(source: ast.Module) -> list[str]:
    warnings: list[str] = []
    if not any(_is_main_guard(node) for node in source.body):
        warnings.append('Оберните запуск приложения в блок if __name__ == "__main__":')
    for call in _application_calls(source):
        options = {item.arg: item.value for item in call.keywords}
        app_id = options.get("app_id")
        if (app_id is None and None not in options) or (
            isinstance(app_id, ast.Constant) and not app_id.value
        ):
            warnings.append(f"Строка {call.lineno}: укажите app_id в ERPApplication для стабильного пути к базе.")
    return warnings


def cmd_check(args: argparse.Namespace) -> int:
    """Validate entrypoint models, Ref targets, registers, and SQLite initialization without GUI."""
    target = _resolve_entrypoint(args.file)
    if target is None:
        return 1
    target_path = target.resolve()
    try:
        source = ast.parse(target_path.read_bytes(), filename=str(target_path))
        for warning in _source_warnings(source):
            print(f"Предупреждение: {warning}", file=sys.stderr)
        mod = _load_project(target_path)
    except (Exception, SystemExit) as exc:
        print(f"Ошибка импорта {target}: {exc}", file=sys.stderr, flush=True)
        traceback.print_exc(file=sys.stderr)
        return 1

    from decui.entity import Document
    from decui.orm import Database
    from decui.registry import get_all_entities, get_all_reports

    entities = get_all_entities()
    reports = get_all_reports()
    for entity in entities:
        if issubclass(entity, Document) and (
            entity.get_movements is not Document.get_movements
            or entity.get_ledger_entries is not Document.get_ledger_entries
            or entity.write_movements is not Document.write_movements
        ) and not any(command.is_posting for command in entity._meta.commands.values()):
            print(
                f"Предупреждение: {entity.__name__} формирует движения без явной команды проведения. "
                "Используется стандартное проведение DECUI.",
                file=sys.stderr,
            )
    errors = _reference_errors(entities, reports)

    backup = getattr(args, "backup", None)
    if not errors:
        options = {
            "column_renames": getattr(mod, "_DECUI_COLUMN_RENAMES", None),
            "table_part_renames": getattr(mod, "_DECUI_TABLE_PART_RENAMES", None),
        }
        if backup is None:
            db = Database(**options)
            if not db._ready:
                errors.append(
                    f"Не удалось инициализировать базу данных: {db._last_error or 'неизвестная ошибка'}"
                )
        else:
            from decui.files import stage_decui_backup

            try:
                with TemporaryDirectory(prefix="decui-migration-") as temporary:
                    copy = Path(temporary) / "migration.sqlite3"
                    stage_decui_backup(Path(backup), copy)
                    db = Database(str(copy), **options)
                    try:
                        if not db._ready:
                            errors.append(f"Ошибка миграции: {db._last_error or 'неизвестная ошибка'}")
                        else:
                            with db._engine.connect() as connection:
                                violation = connection.exec_driver_sql("PRAGMA foreign_key_check").first()
                            if violation is not None:
                                errors.append(f"Нарушена ссылочная целостность: таблица «{violation[0]}».")
                            else:
                                for message in db._migration_messages:
                                    print(message)
                    finally:
                        db._engine.dispose()
            except (OSError, ValueError, TimeoutError, sqlite3.Error) as exc:
                errors.append(f"Не удалось проверить копию базы: {exc}")

    if errors:
        print("Проверка не пройдена:")
        for e in errors:
            print(f"  - {e}")
        return 1

    if backup is not None:
        print("Копия базы открыта, ссылочная целостность проверена.")
    print(
        f"Проверка пройдена ({target_path.name}): сущностей — {len(entities)}, отчётов — {len(reports)}."
    )
    return 0


def _describe_python(target: Path) -> str:
    from .fields import RefField
    from .movement import get_all_registers
    from .registry import get_all_entities, get_all_reports
    from .sequence import _ROLES

    source = ast.parse(target.read_bytes(), filename=str(target))
    calls = _application_calls(source)
    title = target.parent.name if target.name in ("app.py", "main.py") else target.stem
    for call in calls:
        title_arg = next((item.value for item in call.keywords if item.arg == "title"), None)
        if isinstance(title_arg, ast.Constant) and isinstance(title_arg.value, str):
            title = title_arg.value
            break
    with redirect_stdout(sys.stderr):
        _load_project(target)

    roles = set(_ROLES)
    lines = [f"# {title}", "", "## Сущности"]
    for cls in get_all_entities():
        meta = cls._meta
        kind = "Документ" if meta.is_document else "Справочник"
        lines.extend(("", f"### {meta.verbose_name} (`{meta.name}`) — {kind}"))
        for part_name, fields in [(None, meta.fields), *((p.verbose_name, p.fields) for p in meta.table_parts.values())]:
            lines.append("")
            if part_name is not None:
                lines.extend((f"#### Табличная часть «{part_name}»", ""))
            for name, field in fields.items():
                type_name = type(field).__name__.removesuffix("Field")
                if isinstance(field, RefField):
                    type_name += f" → {getattr(field.target, '__name__', field.target)}"
                required = ", обязательное" if field.required else ""
                lines.append(f"- `{name}` — {field.display_name} ({type_name}{required})")
        for rules in (cls.__permissions__, cls.__command_roles__, cls.__field_read_roles__, cls.__field_write_roles__):
            for allowed in (rules or {}).values():
                roles.update(allowed)
        if cls.__workflow__ is not None:
            for transition in cls.__workflow__.transitions:
                roles.update(transition.roles or ())

    lines.extend(("", "## Регистры", ""))
    for register in get_all_registers():
        meta = register._register_meta
        kind = "Накопление" if meta.register_type == "accumulation" else "Сведения"
        dims = ", ".join(meta.dimensions) or "нет"
        resources = ", ".join(meta.resources)
        lines.append(f"- `{meta.name}` — {kind}. Измерения — {dims}. Ресурсы — {resources}.")
    lines.extend(("", "## Отчёты", ""))
    for cls in get_all_reports():
        meta = cls._report_meta
        columns = ", ".join(column.title for column in cls.columns)
        params = ", ".join(meta.params)
        details = (f" Колонки — {columns}." if columns else "") + (f" Параметры — {params}." if params else "")
        lines.append(f"- {meta.title} (`{meta.name}`).{details}")
    if any(
        item.arg == "local_accounts" and isinstance(item.value, ast.Constant) and item.value.value is True
        for call in calls for item in call.keywords
    ):
        roles.add("admin")
    lines.extend(("", "## Роли", "", *(f"- `{role}`" for role in sorted(roles))))
    if not roles:
        lines.append("Роли не настроены.")
    return "\n".join(lines) + "\n"


def cmd_describe(args: argparse.Namespace) -> int:
    path = Path(args.file or ".")
    try:
        if path.is_dir():
            projects = sorted(path.glob("*.decui.json"))
            if len(projects) > 1:
                raise ValueError("В папке несколько проектов Studio. Укажите нужный файл .decui.json.")
            if projects:
                path = projects[0]
        if path.name.endswith(".json"):
            from .studio_project import StudioProject

            description = StudioProject.read(path).describe()
        else:
            target = _resolve_entrypoint(args.file)
            if target is None:
                return 1
            description = _describe_python(target.resolve())
    except (Exception, SystemExit) as exc:
        print(f"Не удалось описать проект «{path}»: {exc}", file=sys.stderr)
        return 1
    output = args.output
    if output is None:
        print(description, end="")
        return 0
    try:
        with output.open("x", encoding="utf-8") as file:
            file.write(description)
    except OSError as exc:
        print(f"Не удалось сохранить описание в «{output}»: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_test(args: argparse.Namespace) -> int:
    env = os.environ.copy()
    if sys.platform != "win32" and not env.get("DISPLAY") and not env.get("WAYLAND_DISPLAY"):
        env.setdefault("QT_QPA_PLATFORM", "offscreen")

    raw_args = list(args.pytest_args or [])
    extra_paths = _project_pythonpath_entries(raw_args)
    if extra_paths:
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = os.pathsep.join(filter(None, (*extra_paths, existing_pp)))

    test_args = [sys.executable, "-m", "pytest"] + raw_args
    return subprocess.call(test_args, env=env)


def build_arguments(target: Path, *, name: str | None = None, dist_dir: Path | None = None) -> list[str]:
    """Build the arguments shared by the CLI and Studio."""
    build_cmd = [
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--onefile",
        "--windowed",
        f"--name={name or target.stem}",
        "--paths",
        str(Path(__file__).resolve().parents[1]),
        "--collect-all",
        "sqlalchemy",
        "--collect-data",
        "decui",
    ]
    if dist_dir is not None:
        build_cmd.extend(["--distpath", str(dist_dir)])
    for hi in _HIDDEN_IMPORTS:
        build_cmd.extend(["--hidden-import", hi])
    build_cmd.append(str(target))
    return build_cmd


def cmd_build(args: argparse.Namespace) -> int:
    target = _resolve_entrypoint(args.file)
    if target is None:
        return 1

    build_cmd = [sys.executable, *build_arguments(target.resolve())]

    print(f"Сборка исполняемого файла для {target}…")
    return subprocess.call(build_cmd)


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")


def studio_main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(
        prog="decui-studio",
        description="Открыть визуальный редактор DECUI Studio",
    )
    parser.add_argument(
        "file",
        nargs="?",
        help="Необязательный путь к каталогу проекта, .decui.json или .py файлу",
    )
    parser.add_argument("--version", action="version", version=f"decui {VERSION}")
    args = parser.parse_args(argv)
    from decui.studio import run_studio

    return run_studio(args.file)


def main() -> None:
    _configure_stdio()
    parser = argparse.ArgumentParser(
        prog="decui",
        description="Создание, запуск и проверка приложений DECUI",
        epilog="Первый проект можно создать командой decui new warehouse --template basic.",
    )
    parser.add_argument("--version", action="version", version=f"decui {VERSION}")

    subparsers = parser.add_subparsers(dest="command", help="Команды")

    p_studio = subparsers.add_parser("studio", help="Открыть визуальный редактор DECUI Studio")
    p_studio.add_argument("file", nargs="?", help="Необязательный путь к каталогу проекта, .decui.json или .py файлу")

    p_new = subparsers.add_parser("new", help="Создать проект DECUI")
    p_new.add_argument("name", help="Путь к каталогу нового проекта")
    p_new.add_argument(
        "--template",
        choices=("basic", "orders"),
        default="orders",
        help="basic — один справочник для первого запуска, orders — заказы и отчёт (по умолчанию)",
    )

    entrypoint_help = "Путь к каталогу проекта или Python-файлу (по умолчанию app.py или main.py)"
    p_run = subparsers.add_parser("run", help="Запустить приложение")
    p_run.add_argument("file", nargs="?", help=entrypoint_help)

    p_check = subparsers.add_parser("check", help="Проверить модели, ссылки и схему базы")
    p_check.add_argument("file", nargs="?", help=entrypoint_help)
    p_check.add_argument("--backup", type=Path, help="Проверить обновление схемы на копии резервной базы")

    p_test = subparsers.add_parser("test", help="Запустить тесты через pytest")
    p_test.add_argument("pytest_args", nargs=argparse.REMAINDER, help="Дополнительные аргументы pytest")

    p_build = subparsers.add_parser("build", help="Собрать исполняемый файл")
    p_build.add_argument("file", nargs="?", help=entrypoint_help)
    subparsers.add_parser("docs", help="Открыть локальную справку")
    subparsers.add_parser("doctor", help="Проверить окружение, SQLite и сборку PyInstaller")
    p_describe = subparsers.add_parser("describe", help="Подготовить Markdown-описание проекта")
    p_describe.add_argument("file", nargs="?", help="Путь к каталогу проекта, .decui.json или Python-файлу")
    p_describe.add_argument("-o", "--output", type=Path, help="Сохранить описание в новый файл Markdown (UTF-8)")

    argv = sys.argv[1:]
    if argv[:1] == ["test"] and argv[1:] not in (["-h"], ["--help"]):
        # argparse rejects options before the first positional in a REMAINDER.
        # Let pytest parse its own arguments in their original order.
        args = parser.parse_args(argv[:1])
        args.pytest_args = argv[1:]
    else:
        args = parser.parse_args(argv)

    if args.command == "studio":
        from decui.studio import run_studio

        sys.exit(run_studio(args.file))
    elif args.command == "new":
        sys.exit(cmd_new(args))
    elif args.command == "run":
        sys.exit(cmd_run(args))
    elif args.command == "check":
        sys.exit(cmd_check(args))
    elif args.command == "test":
        sys.exit(cmd_test(args))
    elif args.command == "build":
        sys.exit(cmd_build(args))
    elif args.command == "docs":
        sys.exit(cmd_docs())
    elif args.command == "doctor":
        sys.exit(cmd_doctor())
    elif args.command == "describe":
        sys.exit(cmd_describe(args))
    else:
        parser.print_help()
        sys.exit(0)


if __name__ == "__main__":
    main()
