"""Translate declarative filters to SQLAlchemy conditions without opening sessions."""

from __future__ import annotations

import datetime
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from ..fields import DateField, DateTimeField, Field
from .fields import coerce_to_db

if TYPE_CHECKING:
    from ..entity import Entity


def _date_range_conditions(column: Any, field: Field | None, bounds: Any) -> list[Any]:
    if not isinstance(field, (DateField, DateTimeField)):
        raise ValueError("Оператор __date_range доступен только для полей Date и DateTime.")
    if not isinstance(bounds, (tuple, list)) or len(bounds) != 2 or any(
        bound is not None
        and (not isinstance(bound, datetime.date) or isinstance(bound, datetime.datetime))
        for bound in bounds
    ):
        raise ValueError("Передайте две границы периода как даты (datetime.date) или None.")

    start, end = bounds
    if start is not None and end is not None and start > end:
        raise ValueError("Начало периода должно быть не позже его окончания.")

    conditions = []
    if start is not None:
        lower = datetime.datetime.combine(start, datetime.time.min) if isinstance(field, DateTimeField) else start
        conditions.append(column >= lower)
    if end is not None:
        upper = datetime.datetime.combine(end, datetime.time.max) if isinstance(field, DateTimeField) else end
        conditions.append(column <= upper)
    return conditions


def apply_filters(
    query: Any,
    entity_class: type[Entity],
    model_class: type,
    filters: dict[str, Any],
    *,
    can_read: Callable[[type, str], bool],
    order_by: str | None,
    limit: int | None,
) -> Any:
    """Filter an already visibility-constrained query by declared columns or id."""
    for key, raw_val in filters.items():
        if "__" in key:
            field_name, op = key.rsplit("__", 1)
        else:
            field_name, op = key, "eq"

        if not can_read(entity_class, field_name):
            raise PermissionError("Поле отбора недоступно для текущей роли.")
        if field_name != "id" and field_name not in entity_class._meta.fields:
            raise ValueError(
                f"Поле '{field_name}' не существует в {entity_class.__name__}"
            )
        col = getattr(model_class, field_name)
        fdef = entity_class._meta.fields.get(field_name)

        if op == "date_range":
            query = query.filter(*_date_range_conditions(col, fdef, raw_val))
            continue
        if op == "isnull":
            query = query.filter(col.is_(None) if raw_val else col.is_not(None))
            continue
        if op == "in":
            vals = [
                coerce_to_db(fdef, x) if fdef else x
                for x in raw_val
            ]
            query = query.filter(col.in_(vals))
            continue

        if op == "between":
            lower, upper = raw_val
            if fdef is not None:
                lower, upper = coerce_to_db(fdef, lower), coerce_to_db(fdef, upper)
            query = query.filter(col.between(lower, upper))
            continue

        val = coerce_to_db(fdef, raw_val) if fdef else raw_val
        if op == "eq":
            query = query.filter(col == val)
        elif op == "ne":
            query = query.filter(col != val)
        elif op == "gt":
            query = query.filter(col > val)
        elif op == "gte":
            query = query.filter(col >= val)
        elif op == "lt":
            query = query.filter(col < val)
        elif op == "lte":
            query = query.filter(col <= val)
        elif op == "literal_contains":
            query = query.filter(col.contains(val, autoescape=True))
        elif op == "contains":
            query = query.filter(col.contains(val))
        elif op == "icontains":
            query = query.filter(col.ilike(f"%{val}%"))
        else:
            raise ValueError(f"Неподдерживаемый оператор фильтрации: __{op}")

    if order_by:
        desc = order_by.startswith("-")
        col_name = order_by[1:] if desc else order_by
        if not can_read(entity_class, col_name):
            raise PermissionError("Поле сортировки недоступно для текущей роли.")
        if col_name != "id" and col_name not in entity_class._meta.fields:
            raise ValueError(
                f"Поле сортировки '{col_name}' не найдено в {entity_class.__name__}"
            )
        ocol = getattr(model_class, col_name)
        query = query.order_by(ocol.desc() if desc else ocol.asc())

    if limit is not None:
        query = query.limit(limit)

    return query
