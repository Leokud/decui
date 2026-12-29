"""Plan and apply additive SQLite changes using one database's SQLAlchemy metadata."""

from __future__ import annotations

import hashlib
import logging
from typing import TYPE_CHECKING

from sqlalchemy import inspect as sa_inspect, text as sa_text

from ..fields import Field, RefField
from .fields import table_name as sql_name

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

    from .models import ModelMap

logger = logging.getLogger(__name__)


class Schema:
    """Keep schema fingerprinting, explicit renames and SQL upgrades together."""

    def __init__(self, engine: Engine, models: ModelMap) -> None:
        self._engine = engine
        self._models = models
        self._metadata = models.base.metadata

    @staticmethod
    def _field_schema_signature(name: str, field: Field) -> str:
        info = (
            f"{name}:{type(field).__name__}:{field.field_type}:"
            f"{field.required}:{field.unique}:{field.indexed}"
        )
        if hasattr(field, "precision"):
            info += f":{getattr(field, 'precision')}:{getattr(field, 'scale')}"
        if hasattr(field, "max_length"):
            info += f":{getattr(field, 'max_length')}"
        if hasattr(field, "multiline"):
            info += f":{getattr(field, 'multiline')}"
        if hasattr(field, "min_value"):
            info += f":{getattr(field, 'min_value')}"
        if hasattr(field, "max_value"):
            info += f":{getattr(field, 'max_value')}"
        if hasattr(field, "target"):
            tgt = getattr(field, "target")
            tname = tgt.__name__ if isinstance(tgt, type) else str(tgt)
            info += f":{tname}"
            if isinstance(field, RefField) and field.on_delete != "RESTRICT":
                info += f":{field.on_delete}"
        return info

    def fingerprint(self) -> str:
        """Compute a deterministic hash of registered entities and registers."""
        h = hashlib.md5()
        h.update(b"_erp_workflow_events:role,login")
        for cls in sorted(self._models.registry.entities.values(), key=lambda c: c.__name__):
            h.update(cls.__name__.encode())
            for name, field in cls._meta.fields.items():
                h.update(self._field_schema_signature(name, field).encode())
            for tp_name, tp in cls._meta.table_parts.items():
                h.update(f"tp:{tp_name}".encode())
                for fname, ffield in tp.fields.items():
                    h.update(self._field_schema_signature(fname, ffield).encode())
        for reg in sorted(self._models.registry.registers.values(), key=lambda r: r.__name__):
            rmeta = reg._register_meta
            h.update(f"reg:{rmeta.name}:{rmeta.register_type}".encode())
            for dn, dv in rmeta.dimensions.items():
                tgt = getattr(dv, "target", None)
                tname = tgt.__name__ if isinstance(tgt, type) else (str(tgt) if tgt is not None else "")
                h.update(f"dim:{dn}:{dv.field_type}:{dv.required}:{tname}".encode())
            for rn, rv in rmeta.resources.items():
                h.update(f"res:{rn}:{rv.field_type}:{rv.required}".encode())
        return h.hexdigest()[:12]

    def save_fingerprint(self) -> None:
        try:
            with self._engine.connect() as conn:
                conn.execute(
                    sa_text("CREATE TABLE IF NOT EXISTS _erp_config (key TEXT PRIMARY KEY, value TEXT)")
                )
                conn.execute(
                    sa_text("INSERT OR REPLACE INTO _erp_config (key, value) VALUES ('schema_hash', :h)"),
                    {"h": self.fingerprint()},
                )
                conn.commit()
        except Exception:
            logger.warning("Не удалось сохранить хеш схемы базы данных.", exc_info=True)

    def _column_rename_plan(self, renames: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
        tables: dict[str, str] = {}
        for entity in self._models.registry.entities.values():
            tables[entity.__name__] = self._models.tables[entity]
            tables.update({
                f"{entity.__name__}.{name}": self._models.part_tables[entity, name]
                for name in entity._meta.table_parts
            })
        result = {}
        for name, changes in renames.items():
            table_name = tables.get(name)
            if table_name is None:
                raise ValueError(f"Переименование столбцов: объект «{name}» не найден.")
            columns = set(self._metadata.tables[table_name].columns.keys())
            targets = set(changes.values())
            if (
                len(targets) != len(changes) or not targets <= columns
                or set(changes) & columns or targets & {"id", "parent_id"}
            ):
                raise ValueError(f"Переименование столбцов для «{name}»: проверьте старые и новые имена.")
            result[table_name] = changes
        return result

    def _table_part_rename_plan(self, renames: dict[str, dict[str, str]]) -> dict[str, str]:
        entities = {entity.__name__: entity for entity in self._models.registry.entities.values()}
        plan: dict[str, str] = {}
        destinations: set[str] = set()
        known_tables = {name.casefold() for name in self._metadata.tables}
        for name, changes in renames.items():
            entity = entities.get(name)
            if entity is None:
                raise ValueError(f"Переименование таблиц: объект «{name}» не найден.")
            parent_table = self._models.tables[entity]
            for old, new in changes.items():
                part = entity._meta.table_parts.get(new)
                source = f"{parent_table}_{sql_name(old)}"
                dest = self._models.part_tables.get((entity, new), "")
                if (
                    part is None or source.casefold() in known_tables
                    or source in plan or dest in destinations
                ):
                    raise ValueError(f"Переименование таблиц для «{name}»: проверьте «{old}» и «{new}».")
                plan[source] = dest
                destinations.add(dest)
        return plan

    def upgrade(
        self, renames: dict[str, dict[str, str]], part_renames: dict[str, dict[str, str]],
    ) -> list[str]:
        """Apply explicit renames and additive SQLite changes in one transaction."""
        if not renames and not part_renames and sa_inspect(self._engine).has_table("_erp_config"):
            with self._engine.connect() as conn:
                row = conn.execute(
                    sa_text("SELECT value FROM _erp_config WHERE key = 'schema_hash'")
                ).fetchone()
            if row and row[0] == self.fingerprint():
                return []

        plan = self._column_rename_plan(renames) if renames else {}
        table_plan = self._table_part_rename_plan(part_renames) if part_renames else {}
        messages: list[str] = []
        with self._engine.begin() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            inspector = sa_inspect(conn)
            existing_tables = set(inspector.get_table_names())
            dialect = conn.dialect
            quote = dialect.identifier_preparer.quote
            for old, new in table_plan.items():
                if old not in existing_tables:
                    if new in existing_tables:
                        messages.append(f"Таблица «{new}» уже существует, «{old}» отсутствует.")
                    else:
                        messages.append(f"Таблица «{old}» отсутствует. Создаётся новая таблица «{new}».")
                    continue
                if new in existing_tables:
                    raise ValueError(f"Уже существуют обе таблицы «{old}» и «{new}».")
                conn.exec_driver_sql(f"ALTER TABLE {quote(old)} RENAME TO {quote(new)}")
                existing_tables.remove(old)
                existing_tables.add(new)
                messages.append(f"Переименована таблица: «{old}» → «{new}».")
            for table in self._metadata.sorted_tables:
                if table.name not in existing_tables:
                    if table.name in plan:
                        messages.append(f"Таблица «{table.name}» отсутствует. Колонки создаются вместе с ней.")
                    continue
                db_cols = {c["name"] for c in inspector.get_columns(table.name)}
                for old, new in plan.get(table.name, {}).items():
                    if old not in db_cols:
                        if new in db_cols:
                            messages.append(f"{table.name}: колонка «{new}» уже существует, «{old}» отсутствует.")
                        else:
                            messages.append(f"{table.name}: колонка «{old}» отсутствует. Добавляется «{new}».")
                        continue
                    if new in db_cols:
                        raise ValueError(f"Таблица {table.name}: уже существуют оба столбца «{old}» и «{new}».")
                    conn.exec_driver_sql(
                        f"ALTER TABLE {quote(table.name)} RENAME COLUMN {quote(old)} TO {quote(new)}"
                    )
                    db_cols.remove(old)
                    db_cols.add(new)
                    messages.append(f"{table.name}: переименована колонка «{old}» → «{new}».")
                removed = db_cols - set(table.columns.keys())
                if removed:
                    raise ValueError(
                        f"Таблица {table.name}: требуется миграция для столбцов {', '.join(sorted(removed))}"
                    )
                for col in table.columns:
                    if col.name in db_cols:
                        continue
                    col_type = col.type.compile(dialect=dialect)
                    conn.exec_driver_sql(
                        f"ALTER TABLE {quote(table.name)} ADD COLUMN {quote(col.name)} {col_type}"
                    )
                    if col.unique:
                        uq_name = f"uq_{table.name}_{col.name}"
                        conn.exec_driver_sql(
                            f"CREATE UNIQUE INDEX IF NOT EXISTS {quote(uq_name)} "
                            f"ON {quote(table.name)} ({quote(col.name)})"
                        )
                existing_indexes = {idx["name"] for idx in inspector.get_indexes(table.name)}
                for idx in table.indexes:
                    if idx.name and idx.name not in existing_indexes:
                        idx.create(conn)

        return messages
