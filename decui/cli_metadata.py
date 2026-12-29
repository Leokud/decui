"""A versioned, data-only view of Python and Studio projects for the CLI.

Do not serialize application objects, call defaults, or expose arbitrary code,
initial records or credentials. Both adapters explicitly select metadata.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .fields import Field
from .movement import Dimension, RefDimension, Resource
from .reports import ReportParam

if TYPE_CHECKING:
    from .registry import Registry
    from decui_studio.project import StudioField, StudioProject, StudioRegisterMember, StudioReport

type Metadata = dict[str, Any]


def _field(
    name: str, label: str, kind: str, required: bool = False, target: str | None = None,
) -> Metadata:
    return {"name": name, "label": label, "type": kind, "required": required, "target": target or None}


def _python_field(name: str, value: Field | ReportParam | Dimension | Resource) -> Metadata:
    target = getattr(value, "target", None)
    if isinstance(target, type):
        target = target.__name__
    if isinstance(value, (Dimension, Resource)):
        kind = "Ref" if isinstance(value, RefDimension) else getattr(value.field_type, "__name__", "str")
        return _field(name, value.name, kind, value.required, target)
    kind = type(value).__name__.removesuffix("Field").removesuffix("Param")
    item = _field(name, value.display_name, kind, value.required, target)
    if isinstance(value, Field):
        item["read_only"] = value.read_only
    return item


def _source_file(cls: type, root: Path) -> str | None:
    source = getattr(sys.modules.get(cls.__module__), "__file__", None)
    if not source:
        return None
    path = Path(source).resolve()
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else None


def python_metadata(registry: Registry, title: str, *, root: Path, local_accounts: bool) -> Metadata:
    """Describe the application registry, including inherited fields and commands."""
    roles = set(registry.roles)
    if local_accounts:
        roles.add("admin")
    entities = []
    for cls in registry.entities.values():
        meta = cls._meta
        entities.append({
            "name": meta.name, "label": meta.verbose_name, "kind": meta.entity_type, "section": meta.section,
            "file": _source_file(cls, root),
            "fields": [_python_field(key, value) for key, value in meta.fields.items()],
            "table_parts": [
                {"name": name, "label": part.verbose_name,
                 "fields": [_python_field(key, value) for key, value in part.fields.items()]}
                for name, part in meta.table_parts.items()
            ],
            "commands": [{"name": name, "label": cmd.name} for name, cmd in meta.commands.items()],
        })
        for rules in (cls.__permissions__, cls.__command_roles__, cls.__field_read_roles__, cls.__field_write_roles__):
            for allowed in (rules or {}).values():
                roles.update(allowed)
        if cls.__workflow__ is not None:
            for transition in cls.__workflow__.transitions:
                roles.update(transition.roles or ())
    registers = []
    for register in registry.registers.values():
        reg = register._register_meta
        registers.append({
            "name": reg.name, "kind": reg.register_type, "file": _source_file(register, root),
            "dimensions": [_python_field(key, value) for key, value in reg.dimensions.items()],
            "resources": [_python_field(key, value) for key, value in reg.resources.items()],
        })
    reports = []
    for report in registry.reports.values():
        info = report._report_meta
        reports.append({
            "name": info.name, "title": info.title, "section": getattr(report, "__section__", ""),
            "file": _source_file(report, root),
            "columns": [{"name": col.field, "label": col.title} for col in report.columns],
            "params": [_python_field(key, value) for key, value in info.params.items()],
        })
    return {
        "source": "python", "title": title, "entities": entities, "registers": registers,
        "reports": reports, "roles": sorted(roles),
    }


def _studio_field(item: StudioField) -> Metadata:
    return {**_field(item.name, item.label, item.kind, item.required, item.target), "read_only": item.read_only}


def _studio_member(item: StudioRegisterMember) -> Metadata:
    from decui_studio.project import DIMENSION_TYPES, INFORMATION_RESOURCE_TYPES

    kind = DIMENSION_TYPES.get(item.value_type, INFORMATION_RESOURCE_TYPES.get(item.value_type, item.value_type))
    name = (kind or "Ref").removeprefix("datetime.").removesuffix("Value")
    return _field(item.name, item.label, name, item.required, item.target)


def _studio_report(item: StudioReport, project: StudioProject) -> Metadata:
    from decui_studio.project import entity_report_fields, register_report_columns

    fields: dict[str, StudioField | StudioRegisterMember] = {}
    if item.source_kind == "register":
        register = next((reg for reg in project.registers if reg.name == item.entity), None)
        if register is not None:
            fields.update((m.name, m) for m in register_report_columns(register))
    else:
        entity = next((e for e in project.entities if e.name == item.entity), None)
        if entity is not None:
            fields.update(entity_report_fields(entity, item.table_part)[0])
    params = []
    if item.as_of:
        params.append(_field("through", "На дату", "Date"))
    if item.date_filter:
        params.extend((_field("date_from", "С", "Date"), _field("date_to", "По", "Date")))
    for name, kind, source in (
        ("selected", "Ref", item.ref_filter),
        ("filter_choice", "Choice", item.choice_filter_field),
        ("filter_text", "String", item.text_filter_field),
    ):
        if source:
            field = fields.get(source)
            params.append(_field(name, field.label if field else source, kind, target=field.target if field else None))
    return {
        "name": item.name, "title": item.title, "section": item.section,
        "columns": [{"name": key, "label": fields[key].label if key in fields else key} for key in item.columns],
        "params": params,
    }


def studio_metadata(project: StudioProject) -> Metadata:
    """Read only Studio declarations, without importing generated Python."""
    from decui_studio.project import ENTITY_TYPES, REGISTER_TYPES, entity_report_fields

    roles = set(project.all_roles())
    if project.local_accounts:
        roles.add("admin")
    entities = []
    for entity in project.entities:
        fields, _ = entity_report_fields(entity)
        header = [_studio_field(item) for item in fields.values()]
        if entity.kind == "Документ":
            for item in header:
                if item["name"] == "date":
                    item["required"] = True
                elif item["name"] == "posted":
                    item["read_only"] = True
        entities.append({
            "name": entity.name, "label": entity.label, "section": entity.section,
            "kind": ENTITY_TYPES[entity.kind][0],
            "fields": header,
            "table_parts": [
                {"name": part.name, "label": part.label, "fields": [_studio_field(f) for f in part.fields]}
                for part in entity.table_parts
            ],
            "commands": [{"name": name, "label": label} for name, label in entity.commands.items()],
        })
    registers = [
        {
            "name": reg.name, "kind": REGISTER_TYPES[reg.kind],
            "dimensions": [_studio_member(m) for m in reg.members if m.kind == "Измерение"],
            "resources": [_studio_member(m) for m in reg.members if m.kind == "Ресурс"],
        }
        for reg in project.registers
    ]
    return {
        "source": "studio", "title": project.title, "entities": entities, "registers": registers,
        "reports": [_studio_report(item, project) for item in project.reports], "roles": sorted(roles),
    }


def python_markdown(project: Metadata) -> str:
    """Render the human-readable description from the same Python metadata."""
    lines = [f"# {project['title']}", "", "## Сущности"]
    for entity in project["entities"]:
        kind = "Документ" if entity["kind"] == "document" else "Справочник"
        lines.extend(("", f"### {entity['label']} (`{entity['name']}`) — {kind}"))
        for group in (entity, *entity["table_parts"]):
            lines.append("")
            if group is not entity:
                lines.extend((f"#### Табличная часть «{group['label']}»", ""))
            for item in group["fields"]:
                target = f" → {item['target']}" if item["target"] else ""
                required = ", обязательное" if item["required"] else ""
                lines.append(f"- `{item['name']}` — {item['label']} ({item['type']}{target}{required})")
    lines.extend(("", "## Регистры", ""))
    for register in project["registers"]:
        kind = "Накопление" if register["kind"] == "accumulation" else "Сведения"
        dims = ", ".join(d["name"] for d in register["dimensions"]) or "нет"
        resources = ", ".join(r["name"] for r in register["resources"])
        lines.append(f"- `{register['name']}` — {kind}. Измерения — {dims}. Ресурсы — {resources}.")
    lines.extend(("", "## Отчёты", ""))
    for report in project["reports"]:
        columns = ", ".join(column["label"] for column in report["columns"])
        params = ", ".join(p["name"] for p in report["params"])
        details = (f" Колонки — {columns}." if columns else "") + (f" Параметры — {params}." if params else "")
        lines.append(f"- {report['title']} (`{report['name']}`).{details}")
    lines.extend(("", "## Роли", "", *(f"- `{role}`" for role in project["roles"])))
    if not project["roles"]:
        lines.append("Роли не настроены.")
    return "\n".join(lines) + "\n"
