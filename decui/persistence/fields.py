"""Map field descriptors to SQLite columns and convert values in both directions."""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Integer, Numeric, String, Text

from ..fields import (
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

if TYPE_CHECKING:
    from ..registry import Registry


def table_name(name: str) -> str:
    parts: list[str] = []
    for i, ch in enumerate(name):
        if ch.isupper() and i > 0:
            parts.append("_")
        parts.append(ch.lower())
    return "".join(parts)


def column_for_field(field: Field, registry: Registry) -> Column:
    nullable = not field.required
    col_kwargs: dict[str, Any] = {
        "nullable": nullable,
        "index": bool(field.indexed),
        "unique": bool(field.unique),
    }

    if isinstance(field, StringField):
        if getattr(field, "multiline", False):
            return Column(Text, **col_kwargs)
        return Column(String(field.max_length or 255), **col_kwargs)

    if isinstance(field, IntegerField):
        return Column(Integer, **col_kwargs)

    if isinstance(field, DecimalField):
        return Column(Numeric(field.precision, field.scale), **col_kwargs)

    if isinstance(field, BooleanField):
        return Column(Boolean, default=field.default, **col_kwargs)

    if isinstance(field, DateField):
        return Column(Date, **col_kwargs)

    if isinstance(field, DateTimeField):
        return Column(DateTime, **col_kwargs)

    if isinstance(field, TimeField):
        return Column(String(5), **col_kwargs)  # HH:MM

    if isinstance(field, ChoiceField):
        return Column(String(255), **col_kwargs)  # VAL1|VAL2|...

    if isinstance(field, RefField):
        target = field.resolve_target(registry)
        target_table = table_name(target.__name__)
        return Column(
            Integer,
            ForeignKey(f"{target_table}.id", ondelete=field.on_delete),
            **col_kwargs,
        )

    raise TypeError(f"Неизвестный тип поля: {type(field).__name__}")


def coerce_to_db(field: Field, val: Any) -> Any:
    """Convert an entity field value into a SQLite/SQLAlchemy compatible value."""
    if val is None:
        return None
    if isinstance(field, TimeField):
        if isinstance(val, datetime.time):
            return f"{val.hour:02d}:{val.minute:02d}"
        if isinstance(val, datetime.datetime):
            return f"{val.hour:02d}:{val.minute:02d}"
    if isinstance(field, DateField):
        if isinstance(val, datetime.datetime):
            return val.date()
        if isinstance(val, str) and val:
            return field.to_python(val)
    if isinstance(field, DateTimeField) and isinstance(val, str) and val:
        return field.to_python(val)
    if isinstance(field, RefField) and hasattr(val, "_id"):
        return field.to_python(val)
    if isinstance(field, ChoiceField) and isinstance(val, (list, tuple)):
        return field.to_python(val)
    return val


def coerce_from_db(field: Field, val: Any) -> Any:
    """Convert a database column value back to Python entity field type."""
    if val is None:
        return None
    if isinstance(field, TimeField) and isinstance(val, str) and ":" in val:
        parts = val.split(":")
        return datetime.time(int(parts[0]), int(parts[1]))
    return val
