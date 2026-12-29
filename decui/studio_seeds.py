"""Dependency ordering, validation and Python generation for Studio initial records."""

from __future__ import annotations

import datetime
import re
from decimal import Decimal, InvalidOperation
from graphlib import CycleError, TopologicalSorter
from heapq import heapify, heappop, heappush
from typing import Any

from .fields import DecimalField, Field, IntegerField, StringField
from .studio_schema import StudioEntity, StudioField, StudioSeed, parse_choice_options


def initial_data_source(
    seeds: list[StudioSeed], entities: list[StudioEntity], imports: set[str],
) -> str:
    """Generate the database initialization function for a project's seed records."""
    return _initial_data_plan(seeds, entities, imports)[0]


def sync_initial_data(
    seeds: list[StudioSeed], previous: list[StudioEntity], updated: list[StudioEntity],
) -> list[StudioSeed]:
    """Keep the order of existing seed operations when compatible with the updated schema."""
    _, previous_order = _initial_data_plan(seeds, previous, set())
    _, updated_order = _initial_data_plan(seeds, updated, set(), check_fields=True)
    if previous_order == updated_order:
        return seeds
    by_key = {seed.key: seed for seed in seeds}
    return [by_key[key] for key in previous_order]


def _initial_data_plan(
    seeds: list[StudioSeed], entities: list[StudioEntity], imports: set[str],
    *, check_fields: bool = False,
) -> tuple[str, list[str]]:
    if not seeds:
        return "", []
    by_key = {record.key: record for record in seeds}
    by_entity = {item.name: item for item in entities}
    if len(by_key) != len(seeds) or any(not key.strip() for key in by_key):
        raise ValueError("Ключи начальных записей должны быть непустыми и уникальными.")
    imports.add("Database")
    order: TopologicalSorter[str] = TopologicalSorter()
    statements: dict[str, str] = {}
    needs_ids = False
    income_by_register: dict[str, list[str]] = {}
    for record in seeds:
        entity = by_entity.get(record.entity)
        if entity is None:
            raise ValueError(f"{record.key}: объект начальной записи не найден.")
        if record.post and entity.kind != "Документ":
            raise ValueError(f"Начальная запись «{record.key}»: проведение доступно только для документов.")
        if record.post:
            for rule in entity.movements:
                if rule.income:
                    income_by_register.setdefault(rule.register, []).append(record.key)

    def values_source(
        values: dict[str, str], fields: list[StudioField], label: str, dependencies: list[str],
    ) -> str:
        known = {item.name: item for item in fields}
        values_code = []
        for name, raw in values.items():
            item = known.get(name)
            if item is None:
                raise ValueError(f"{label}: поле «{name}» не найдено.")
            if item.kind == "Ref":
                target = by_key.get(raw)
                if target is None or target.entity != item.target:
                    raise ValueError(f"{label}: укажите ключ записи типа «{item.target}» для «{name}».")
                dependencies.append(raw)
                expression = f"created[{raw!r}]"
            elif item.kind == "Boolean":
                options = {"true": True, "false": False, "да": True, "нет": False, "1": True, "0": False}
                if raw.strip().casefold() not in options:
                    raise ValueError(f"{label}: для «{name}» укажите Да или Нет.")
                expression = repr(options[raw.strip().casefold()])
            else:
                parsers = {
                    "Integer": int, "Decimal": Decimal, "Date": datetime.date.fromisoformat,
                    "DateTime": datetime.datetime.fromisoformat, "Time": datetime.time.fromisoformat,
                }
                parser = parsers.get(item.kind)
                try:
                    if parser is not None:
                        parsed = parser(raw)
                        if isinstance(parsed, Decimal) and not parsed.is_finite():
                            raise ValueError
                    if item.kind == "Choice":
                        allowed = {code for code, _ in parse_choice_options(item.choices)}
                        selected = [part.strip() for part in raw.split("|") if part.strip()] if item.multi else [raw]
                        if not selected or not set(selected).issubset(allowed):
                            raise ValueError
                except (ValueError, InvalidOperation) as exc:
                    raise ValueError(f"{label}: проверьте значение поля «{item.label}».") from exc
                if check_fields:
                    _validate_seed_scalar(item, raw, label)
                expression = repr(raw)
            values_code.append(f"{name!r}: {expression}")
        if check_fields:
            for item in fields:
                if item.required and not item.default and not values.get(item.name):
                    raise ValueError(f"{label}: заполните обязательное поле «{item.label}».")
        return "{" + ", ".join(values_code) + "}"

    for record in seeds:
        entity = by_entity[record.entity]
        dependencies: list[str] = []
        label = f"Начальная запись «{record.key}»"

        header = list(entity.fields)
        if entity.kind == "Документ":
            header.append(StudioField("date", "Дата", "DateTime"))
        values_code = values_source(record.values, header, label, dependencies)
        arguments = [f"**{values_code}"] if record.values else []
        parts = {item.name: item.fields for item in entity.table_parts}
        for part, rows in record.tables.items():
            if part not in parts:
                raise ValueError(f"{label}: таблица «{part}» не найдена.")
            items = ", ".join(values_source(row, parts[part], label, dependencies) for row in rows)
            arguments.append(f"{part}=[{items}]")
        needs_ids |= bool(dependencies)
        if record.post:
            for rule in entity.movements:
                if not rule.income:
                    dependencies.extend(
                        key for key in income_by_register.get(rule.register, ()) if key != record.key
                    )
        order.add(record.key, *dict.fromkeys(dependencies))
        call = "db.post" if record.post else "db.save"
        extra = "" if record.post else ", validate=True"
        statements[record.key] = f"{call}({record.entity}({', '.join(arguments)}){extra})"
    try:
        order.prepare()
    except CycleError as exc:
        raise ValueError("Начальные записи не могут ссылаться друг на друга по кругу.") from exc
    priority = {key: index for index, key in enumerate(by_key)}
    ready = [(priority[key], key) for key in order.get_ready()]
    heapify(ready)
    sorted_keys: list[str] = []
    while ready:
        _, key = heappop(ready)
        sorted_keys.append(key)
        order.done(key)
        for next_key in order.get_ready():
            heappush(ready, (priority[next_key], next_key))

    lines = ["def _seed_initial_data(db: Database) -> None:"]
    if needs_ids:
        lines.append("    created: dict[str, int] = {}")
    for key in sorted_keys:
        action = statements[key]
        if needs_ids:
            lines.extend((f"    item = {action}", "    assert item.id is not None", f"    created[{key!r}] = item.id"))
        else:
            lines.append(f"    {action}")
    return "\n".join(lines), sorted_keys


def _validate_seed_scalar(item: StudioField, raw: str, label: str) -> None:
    descriptor: Field[Any]
    if item.kind == "String":
        descriptor = StringField(item.label, max_length=item.max_length)
    elif item.kind == "Integer":
        descriptor = IntegerField(
            item.label,
            min_value=int(item.min_value) if item.min_value else None,
            max_value=int(item.max_value) if item.max_value else None,
        )
    elif item.kind == "Decimal":
        descriptor = DecimalField(
            item.label,
            min_value=Decimal(item.min_value) if item.min_value else None,
            max_value=Decimal(item.max_value) if item.max_value else None,
        )
    else:
        return
    errors = descriptor.validate(descriptor.to_python(raw))
    if errors:
        raise ValueError(f"{label}: {' '.join(errors)}")


def _normalize_seed_dates(values: dict[str, str], fields: list[StudioField]) -> None:
    """Recover date and time values saved as timestamps by older Studio versions."""
    for field in fields:
        raw = values.get(field.name)
        if not isinstance(raw, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", raw):
            continue
        day, time = raw.split("T")
        if field.kind == "Date" and time == "00:00":
            values[field.name] = day
        elif field.kind == "Time" and day == "2000-01-01":
            values[field.name] = time
