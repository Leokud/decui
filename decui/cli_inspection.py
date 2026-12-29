"""Load and validate a single application without opening a window."""

from __future__ import annotations

import ast
import importlib.util
import json
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import copy_context
from dataclasses import asdict, dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType

from .cli_metadata import Metadata, python_metadata
from .entity import Document
from .fields import RefField
from .registry import Registry


@dataclass(frozen=True)
class Diagnostic:
    code: str
    path: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}: {self.message}" if self.path else self.message


@dataclass
class Inspection:
    project: Metadata | None = None
    errors: list[Diagnostic] = field(default_factory=list)
    warnings: list[Diagnostic] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)

    def to_json(self) -> str:
        data = {"schema_version": 1, "ok": not self.errors, **asdict(self)}
        return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def resolve_entrypoint(file_arg: str | None) -> Path:
    target = Path(file_arg or ".")
    if target.is_file():
        return target
    if not target.is_dir():
        raise ValueError(f"Файл или каталог «{file_arg}» не найден. Проверьте путь к приложению.")
    for name in ("app.py", "main.py"):
        candidate = target / name
        if candidate.is_file():
            return candidate
    if file_arg is None:
        raise ValueError(
            "В текущем каталоге нет app.py или main.py. "
            "Перейдите в каталог приложения или укажите путь к каталогу или Python-файлу."
        )
    raise ValueError(f"В каталоге «{file_arg}» нет app.py или main.py. Проверьте путь к проекту.")


@contextmanager
def _project_imports(target: Path) -> Iterator[ModuleType]:
    """Execute local decorators afresh even when several projects use the same module names."""
    spec = importlib.util.spec_from_file_location("_decui_project_target", target)
    if spec is None or spec.loader is None:
        raise ValueError(f"Не удалось загрузить модуль из {target}")

    root = target.parent
    names = {f.stem for f in root.glob("*.py")}
    names.update(f.parent.name for f in root.glob("*/__init__.py"))
    names.difference_update(sys.stdlib_module_names, {"decui", "__main__", "__init__"})
    names.add(spec.name)

    def local_modules() -> list[str]:
        return [key for key in tuple(sys.modules) if key.partition(".")[0] in names]

    original = {key: sys.modules.pop(key) for key in local_modules()}
    original_path = sys.path.copy()
    try:
        sys.path.insert(0, str(root))
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        yield module
    finally:
        sys.path[:] = original_path
        for key in local_modules():
            sys.modules.pop(key, None)
        sys.modules.update(original)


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


def _source_warnings(source: ast.Module, calls: list[ast.Call]) -> Iterator[Diagnostic]:
    if not any(_is_main_guard(node) for node in source.body):
        yield Diagnostic("missing_main_guard", "", 'Оберните запуск приложения в блок if __name__ == "__main__":')
    for call in calls:
        options = {item.arg: item.value for item in call.keywords}
        app_id = options.get("app_id")
        if (app_id is None and None not in options) or (
            isinstance(app_id, ast.Constant) and not app_id.value
        ):
            yield Diagnostic(
                "missing_app_id", f"Строка {call.lineno}", "укажите app_id в ERPApplication для стабильного пути к базе."
            )


def _check_models(registry: Registry, result: Inspection) -> None:
    for entity in registry.entities.values():
        if issubclass(entity, Document) and (
            entity.get_movements is not Document.get_movements
            or entity.get_ledger_entries is not Document.get_ledger_entries
            or entity.write_movements is not Document.write_movements
        ) and not any(command.is_posting for command in entity._meta.commands.values()):
            result.warnings.append(Diagnostic(
                "implicit_posting", "", f"{entity.__name__} формирует движения без явной команды проведения. "
                "Используется стандартное проведение DECUI.",
            ))
    for path, ref in registry.references():
        if isinstance(ref, RefField) and not ref.representation_field:
            result.warnings.append(Diagnostic(
                "missing_representation_field", path, "укажите representation_field для понятного отображения ссылки."
            ))
    for path, message in registry.reference_errors():
        result.errors.append(Diagnostic("unregistered_reference", path, message))


def _check_database(module: ModuleType, result: Inspection, path: Path | None = None) -> None:
    from .orm import Database

    db = Database(
        str(path) if path else ":memory:",
        column_renames=getattr(module, "_DECUI_COLUMN_RENAMES", None),
        table_part_renames=getattr(module, "_DECUI_TABLE_PART_RENAMES", None),
    )
    try:
        if not db.ready:
            label = "Ошибка миграции" if path else "Не удалось инициализировать базу данных"
            result.errors.append(Diagnostic("migration" if path else "database", "", f"{label}: {db.last_error}"))
        elif path:
            with db.session() as session:
                violation = session.connection().exec_driver_sql("PRAGMA foreign_key_check").first()
            if violation is not None:
                result.errors.append(Diagnostic(
                    "foreign_key_violation", "", f"Нарушена ссылочная целостность: таблица «{violation[0]}»."
                ))
            else:
                result.messages.extend(db.migration_messages)
    finally:
        db.close()


def _check_backup(module: ModuleType, result: Inspection, backup: Path) -> None:
    from .files import stage_decui_backup

    try:
        with TemporaryDirectory(prefix="decui-migration-") as temporary:
            copy = Path(temporary) / "migration.sqlite3"
            stage_decui_backup(backup, copy)
            _check_database(module, result, copy)
    except (OSError, ValueError, TimeoutError, sqlite3.Error) as exc:
        result.errors.append(Diagnostic("invalid_backup", str(backup), f"Не удалось проверить копию базы: {exc}"))


def inspect_python(target: Path, *, check: bool, backup: Path | None = None) -> Inspection:
    """Import one trusted entrypoint and optionally rehearse schema creation or upgrade."""
    # Changes to the current role or account made on import belong to this inspection.
    return copy_context().run(_inspect_python, target, check, backup)


def _inspect_python(target: Path, check: bool, backup: Path | None) -> Inspection:
    result = Inspection()
    source = ast.parse(target.read_bytes(), filename=str(target))
    calls = _application_calls(source)
    title = target.parent.name if target.name in ("app.py", "main.py") else target.stem
    for call in calls:
        title_arg = next((item.value for item in call.keywords if item.arg == "title"), None)
        if isinstance(title_arg, ast.Constant) and isinstance(title_arg.value, str):
            title = title_arg.value
            break
    local_accounts = any(
        item.arg == "local_accounts" and isinstance(item.value, ast.Constant) and item.value.value is True
        for call in calls for item in call.keywords
    )
    with Registry().activate() as default, _project_imports(target) as module:
        explicit = getattr(module, "registry", None)
        registry = explicit if isinstance(explicit, Registry) else default
        with registry.activate():
            result.project = python_metadata(registry, title, root=target.parent, local_accounts=local_accounts)
            if check:
                result.warnings.extend(_source_warnings(source, calls))
                _check_models(registry, result)
                if not result.errors:
                    if backup is None:
                        _check_database(module, result)
                    else:
                        _check_backup(module, result, backup)
    return result
