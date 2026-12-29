"""Build SQLAlchemy model classes for a single database and registry snapshot."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Index, Integer, String, Table
from sqlalchemy.orm import declarative_base

from ..fields import RefField, StringField
from ..movement import create_register_models
from .fields import column_for_field, table_name as sql_name

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

    from ..entity import TablePart
    from ..registry import Registry


Base = declarative_base()


_WORKFLOW_EVENTS = Table(
    "_erp_workflow_events",
    Base.metadata,
    Column("id", Integer, primary_key=True),
    Column("entity", String, nullable=False),
    Column("entity_id", Integer, nullable=False),
    Column("occurred_at", DateTime, nullable=False),
    Column("source", String),
    Column("target", String, nullable=False),
    Column("action", String),
    Column("role", String),
    Column("login", String),
    Index("ix_erp_workflow_record", "entity", "entity_id", "id"),
)


_REPORT_VARIANTS = Table(
    "_erp_report_variants",
    Base.metadata,
    Column("owner", String, primary_key=True),
    Column("report", String, primary_key=True),
    Column("name", String, primary_key=True),
    Column("params", JSON, nullable=False),
)


_LIST_SETTINGS = Table(
    "_erp_list_settings",
    Base.metadata,
    Column("owner", String, primary_key=True),
    Column("entity", String, primary_key=True),
    Column("settings", JSON, nullable=False),
)


_LIST_VARIANTS = Table(
    "_erp_list_variants",
    Base.metadata,
    Column("owner", String, primary_key=True),
    Column("entity", String, primary_key=True),
    Column("name", String, primary_key=True),
    Column("settings", JSON, nullable=False),
)


class ModelMap:
    """Own local mappings. Metadata on the Python classes is only a legacy mirror."""

    def __init__(self, registry: Registry, template: type = Base) -> None:
        self.registry = registry
        self.base = declarative_base()
        for table in template.metadata.tables.values():
            if table.name.startswith("_erp_"):
                table.to_metadata(self.base.metadata)
        self.entities: dict[type, type] = {}
        self.parts: dict[tuple[type, str], type] = {}
        self.registers: dict[type, type] = {}
        self.tables: dict[type, str] = {}
        self.part_tables: dict[tuple[type, str], str] = {}

    def prepare(self, engine: Engine) -> None:
        # Choice filters and register factories may resolve string references.
        with self.registry.activate():
            errors = [f"{path}: {message}" for path, message in self.registry.reference_errors()]
            if errors:
                raise ValueError("\n".join(errors))
            self._prepare_entities()
            create_register_models(engine, self.base, models=self.registers)

    def _prepare_entities(self) -> None:
        entities = self.registry.entities.values()
        for entity_class in entities:
            entity_class._meta.prepare_choice_filters()
        for entity_class in entities:
            owner = entity_class.__owner_field__
            fields = entity_class._meta.fields
            restrictions = (
                (entity_class.__field_write_roles__ or {}).keys()
                | (entity_class.__field_read_roles__ or {}).keys()
            )
            known_fields = set(fields) | {
                f"{name}.{column}" for name, part in entity_class._meta.table_parts.items()
                for column in part.fields
            }
            route = entity_class.__workflow__
            system = {"date", "number", "posted", owner}
            if route is not None:
                system.update((route.field, route.assignee_field))
            if system & (entity_class.__field_read_roles__ or {}).keys():
                raise ValueError(f"{entity_class.__name__}: системное поле нельзя скрыть по роли.")
            if restrictions - known_fields:
                raise ValueError(f"{entity_class.__name__}: неизвестный реквизит в правах на изменение.")
            if owner is not None and not isinstance(fields.get(owner), StringField):
                raise ValueError(f"{entity_class.__name__}: для владельца требуется строковое поле.")
            if owner is not None or entity_class.__permissions__ is not None:
                if any(isinstance(item, RefField) and item.on_delete == "CASCADE" for item in fields.values()):
                    raise ValueError(f"{entity_class.__name__}: защищённая запись требует удаления через API DECUI.")
            if entity_class not in self.entities:
                self._create_model(entity_class)
            for tp_name, tp in entity_class._meta.table_parts.items():
                if (entity_class, tp_name) not in self.parts:
                    self._create_tp_model(entity_class, tp_name, tp)

    def _create_model(self, entity_class: type) -> type:
        table_name = sql_name(entity_class.__name__)
        attrs: dict[str, Any] = {
            "__tablename__": table_name,
            "__table_args__": {"extend_existing": True},
            "id": Column(Integer, primary_key=True, autoincrement=True),
        }
        for name, field in entity_class._meta.fields.items():
            attrs[name] = column_for_field(field, self.registry)

        model = type(f"{entity_class.__name__}Model", (self.base,), attrs)
        self.entities[entity_class] = model
        self.tables[entity_class] = table_name
        entity_class._meta.orm_model = model
        entity_class._meta.table_name = table_name
        return model

    def _create_tp_model(
        self,
        parent_class: type,
        tp_name: str,
        tp: TablePart,
    ) -> type:
        parent_table = sql_name(parent_class.__name__)
        table_name = f"{parent_table}_{sql_name(tp_name)}"
        attrs: dict[str, Any] = {
            "__tablename__": table_name,
            "__table_args__": {"extend_existing": True},
            "id": Column(Integer, primary_key=True, autoincrement=True),
            "parent_id": Column(
                Integer,
                ForeignKey(f"{parent_table}.id", ondelete="CASCADE"),
                nullable=False,
            ),
        }
        for name, field in tp.fields.items():
            attrs[name] = column_for_field(field, self.registry)
        model = type(f"{parent_class.__name__}_{tp_name}Model", (self.base,), attrs)
        self.parts[(parent_class, tp_name)] = model
        self.part_tables[(parent_class, tp_name)] = table_name
        tp.orm_model = model
        tp.table_name = table_name
        return model
