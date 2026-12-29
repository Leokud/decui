from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from types import MappingProxyType
from typing import TypeVar, dataclass_transform

from .entity import Entity, EntityMeta
from .fields import (
    BooleanField,
    ChoiceField,
    DateField,
    DateTimeField,
    DecimalField,
    Field,
    IntegerField,
    RefField,
    StringField,
    TimeField,
)
from .references import Reference

TEntity = TypeVar("TEntity", bound=Entity)


class Registry:
    """An ordered set of application declarations, independent of the Qt and SQL layers.

    Build from imported classes, or activate the registry while declaring them.
    Database instances take a read-only snapshot of the membership.
    """

    def __init__(self, *declarations: type) -> None:
        self._entities: dict[str, type[Entity]] = {}
        self._reports: dict[str, type] = {}
        self._registers: dict[str, type] = {}
        self._roles: dict[str, tuple[str, ...]] = {}
        self._frozen = False
        self.include(*declarations)

    @property
    def entities(self) -> Mapping[str, type[Entity]]:
        return MappingProxyType(self._entities)

    @property
    def reports(self) -> Mapping[str, type]:
        return MappingProxyType(self._reports)

    @property
    def registers(self) -> Mapping[str, type]:
        return MappingProxyType(self._registers)

    @property
    def roles(self) -> Mapping[str, tuple[str, ...]]:
        return MappingProxyType(self._roles)

    def _require_mutable(self) -> None:
        if self._frozen:
            raise RuntimeError("Состав базы уже зафиксирован. Добавьте классы в реестр до создания базы.")

    def include(self, *declarations: type) -> None:
        """Include existing classes without importing or re-executing their modules."""
        self._require_mutable()
        for cls in declarations:
            if isinstance(cls, EntityMeta):
                self._add(self._entities, cls._meta.name, cls)
            elif isinstance(cls, type) and "_report_meta" in vars(cls):
                self._add(self._reports, cls.__name__, cls)
            elif isinstance(cls, type) and "_register_meta" in vars(cls):
                self._add(self._registers, cls.__name__, cls)
            else:
                raise TypeError(f"Ожидался класс сущности, отчёта или регистра DECUI, получено {cls!r}.")

    def _add(self, collection: dict[str, type], name: str, cls: type) -> None:
        # Older, single-project scripts allow a later definition to replace a class.
        if self is not _default_registry and name in collection and collection[name] is not cls:
            raise ValueError(f"В реестре уже есть другой класс с именем «{name}».")
        collection[name] = cls

    def define_role(self, name: str, permissions: list[str]) -> None:
        self._require_mutable()
        self._roles[name] = tuple(permissions)

    def get_entity(self, name: str) -> type[Entity]:
        try:
            return self._entities[name]
        except KeyError:
            raise KeyError(f"Сущность «{name}» не зарегистрирована.") from None

    def references(self) -> Iterator[tuple[str, Reference]]:
        """Walk all relationships with human-readable paths, in declaration order."""
        for cls in self._entities.values():
            for name, field in cls._meta.fields.items():
                if isinstance(field, RefField):
                    yield f"{cls.__name__}.{name}", field
            for part_name, part in cls._meta.table_parts.items():
                for name, field in part.fields.items():
                    if isinstance(field, RefField):
                        yield f"{cls.__name__}.{part_name}.{name}", field
        for report in self._reports.values():
            for name, param in report._report_meta.params.items():
                if isinstance(param, Reference):
                    yield f"{report.__name__}.{name}", param
        for register in self._registers.values():
            for name, dimension in register._register_meta.dimensions.items():
                if isinstance(dimension, Reference):
                    yield f"{register.__name__}.{name}", dimension

    def reference_errors(self) -> Iterator[tuple[str, str]]:
        """Validate direct class identity as well as forward references, without a database."""
        for path, ref in self.references():
            name = ref.target.__name__ if isinstance(ref.target, type) else ref.target
            target = self._entities.get(name)
            if target is None or (isinstance(ref.target, type) and ref.target is not target):
                yield path, f"цель ссылки «{name}» не зарегистрирована. Проверьте имя, декоратор и импорт модели."

    def copy(self) -> Registry:
        """Create an independently extensible registry with the same class objects."""
        other = Registry()
        other._entities = self._entities.copy()
        other._reports = self._reports.copy()
        other._registers = self._registers.copy()
        other._roles = self._roles.copy()
        return other

    def snapshot(self) -> Registry:
        """Freeze membership and role permissions, retaining class identity."""
        if self._frozen:
            return self
        snapshot = self.copy()
        snapshot._frozen = True
        return snapshot

    @contextmanager
    def activate(self) -> Iterator[Registry]:
        """Direct decorators and unqualified lookups to this registry in the current context."""
        token = _active_registry.set(self)
        try:
            yield self
        finally:
            _active_registry.reset(token)


_default_registry = Registry()
_active_registry: ContextVar[Registry] = ContextVar("decui_registry", default=_default_registry)


def current_registry() -> Registry:
    """Return the active application registry or the legacy default registry."""
    return _active_registry.get()


def register_entity(cls: type[TEntity]) -> type[TEntity]:
    current_registry().include(cls)
    return cls


def get_entity(name: str) -> type[Entity]:
    return current_registry().get_entity(name)


def get_all_entities() -> list[type[Entity]]:
    return list(current_registry().entities.values())


def register_report(cls: type) -> type:
    current_registry().include(cls)
    return cls


def get_all_reports() -> list[type]:
    return list(current_registry().reports.values())


def get_report(name: str) -> type:
    try:
        return current_registry().reports[name]
    except KeyError:
        raise KeyError(f"Отчёт «{name}» не зарегистрирован.") from None


def get_all_metadata_types() -> list[type]:
    return get_all_entities() + get_all_reports()


def clear() -> None:
    """Clear entities and reports in the active registry (legacy API)."""
    registry = current_registry()
    registry._require_mutable()
    registry._entities.clear()
    registry._reports.clear()


# ── Decorators ─────────────────────────────────────────────────────

@dataclass_transform(
    kw_only_default=True,
    field_specifiers=(
        Field,
        StringField,
        IntegerField,
        DecimalField,
        BooleanField,
        DateField,
        DateTimeField,
        TimeField,
        ChoiceField,
        RefField,
    ),
)
def catalog(cls: type[TEntity]) -> type[TEntity]:
    """Register a master data / catalog entity (subclass of ``Catalog`` / ``MasterData``)."""
    if not isinstance(cls, EntityMeta):
        raise TypeError(f"@catalog requires an Entity subclass, got {type(cls)}")
    cls._meta.entity_type = "catalog"
    register_entity(cls)
    return cls


# Universal aliases for @catalog
lookup = catalog
master_data = catalog


@dataclass_transform(
    kw_only_default=True,
    field_specifiers=(
        Field,
        StringField,
        IntegerField,
        DecimalField,
        BooleanField,
        DateField,
        DateTimeField,
        TimeField,
        ChoiceField,
        RefField,
    ),
)
def document(cls: type[TEntity]) -> type[TEntity]:
    """Register a transaction / document entity (subclass of ``Document`` / ``Transaction``)."""
    if not isinstance(cls, EntityMeta):
        raise TypeError(f"@document requires an Entity subclass, got {type(cls)}")
    cls._meta.entity_type = "document"
    register_entity(cls)
    return cls


# Universal alias for @document
transaction = document
