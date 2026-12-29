"""Studio diagnostics and tolerant generation of the live editor document."""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

from .studio_codegen import _SourceBuilder, _import_block
from .studio_layout import _iter_form_nodes, field_source, form_source
from .studio_reports import entity_report_source, register_report_source
from .studio_rules import calculations_and_validations_source, movement_source, movement_validation_source
from .studio_schema import (
    ENTITY_TYPES,
    StudioDiagnostic,
    StudioSourceSpan,
    StudioSyntaxError,
    identifier,
    parse_studio_code,
)

if TYPE_CHECKING:
    from .studio_model import StudioProject


def diagnostics(project: StudioProject) -> list[StudioDiagnostic]:
    """Collect instant static errors and non-blocking design warnings across the project."""
    items: list[StudioDiagnostic] = []
    try:
        project.source()
    except StudioSyntaxError as exc:
        if exc.filename in ("Код перед объектами", "Код после объектов"):
            tab = "Приложение"
        elif exc.filename == "Код формы":
            tab = "Форма"
        else:
            tab = "Объект"
        items.append(StudioDiagnostic("error", f"{exc.filename} (стр. {exc.lineno or 1}): {exc.msg}", exc.entity_name, tab))
    except ValueError as exc:
        items.append(StudioDiagnostic("error", str(exc)))

    roles = project.all_roles()
    if roles and not project.local_accounts:
        items.append(StudioDiagnostic(
            "warning",
            f"В проекте настроены роли ({', '.join(roles)}), но вход по учётным записям отключён.",
            tab="Приложение",
        ))
    for entity in project.entities:
        if not entity.fields and not entity.table_parts:
            items.append(StudioDiagnostic(
                "warning",
                f"Объект «{entity.label}» не содержит собственных реквизитов или табличных частей.",
                entity.name, "Объект",
            ))
        if entity.form is not None and entity.form.enabled and not entity.form.include_remaining:
            placed = {n.target for n in _iter_form_nodes(entity.form.items) if n.kind == "field"}
            missing_req = [f.label for f in entity.fields if f.required and f.visible and f.name not in placed]
            if missing_req:
                items.append(StudioDiagnostic(
                    "warning",
                    f"На форме «{entity.label}» не размещены обязательные поля: {', '.join(missing_req)}.",
                    entity.name, "Форма",
                ))
        if entity.kind == "Документ" and project.registers and not entity.movements and "get_movements" not in entity.code:
            items.append(StudioDiagnostic(
                "warning",
                f"Документ «{entity.label}» пока не формирует движений по регистрам.",
                entity.name, "Движения",
            ))
    used_registers = {
        rule.register for entity in project.entities for rule in entity.movements
    } | {
        calc.register for entity in project.entities for calc in entity.calculations if calc.kind == "lookup"
    }
    for reg in project.registers:
        in_code = any(reg.name in e.code for e in project.entities) or reg.name in project.logic
        if reg.name not in used_registers and not in_code:
            items.append(StudioDiagnostic(
                "warning",
                f"Регистр «{reg.name}» объявлен, но пока не заполняется ни одним документом или правилом.",
                tab="Регистры",
            ))
    if project.entities and not project.reports:
        items.append(StudioDiagnostic(
            "warning",
            "В проекте пока нет отчётов. Добавьте отчёт на вкладке «Отчёты» для анализа данных.",
            tab="Отчёты",
        ))
    return items


def lsp_document(project: StudioProject) -> tuple[str, list[StudioSourceSpan]]:
    """Build a syntax-resilient virtual app.py and exact spans for live Pyrefly LSP analysis."""
    spans: list[StudioSourceSpan] = []
    imports = {
        "Any", "ClassVar", "datetime", "DecimalValue",
        "ERPApplication", "Database", "Catalog", "Document", "catalog", "document",
        "String", "Integer", "Decimal", "Boolean", "Date", "DateTime", "Time", "Choice", "Ref",
        "tab_part", "command", "Movement", "Register", "accumulation", "information",
        "Dimension", "RefDimension", "Resource", "Report", "QueryReport", "Column", "report",
        "DateParam", "RefParam", "ChoiceParam", "StringParam", "IntegerParam", "DecimalParam", "BooleanParam",
        "Form", "FormRow", "FormColumn", "FormGroup", "FormTabs", "FormTab", "FormField",
        "FormTable", "FormButton", "FormLabel", "FormDivider", "EntityForm", "form_for",
        "Transition", "Workflow", "PrintForm", "PrintTable", "get_latest", "get_balance",
        "get_records", "set_record", "register_report_rows", "define_role", "set_role",
    }
    names = {e.name for e in project.entities if identifier(e.name)}
    entities = {e.name: e for e in project.entities if identifier(e.name)}
    registers = {r.name: r for r in project.registers if identifier(r.name)}

    reg_blocks: list[str] = []
    for reg in project.registers:
        try:
            reg_blocks.append(reg.source(names, imports, entities=entities))
        except ValueError:
            pass

    entity_blocks: list[tuple[str, StudioSourceSpan | None]] = []
    for entity in project.entities:
        if not identifier(entity.name):
            continue
        decorator, base = ENTITY_TYPES.get(entity.kind, ("catalog", "Catalog"))
        lines = [f"@{decorator}", f"class {entity.name}({base}):", f"    __verbose_name__ = {entity.label or entity.name!r}"]
        for item in entity.fields:
            if not identifier(item.name):
                continue
            try:
                lines.append("    " + field_source(item, entity.name, names, imports, entities=entities, siblings=entity.fields))
            except ValueError:
                lines.append(f"    {item.name} = String({item.label or item.name!r})")
        for part in entity.table_parts:
            if not identifier(part.name):
                continue
            lines.extend(("", "    @tab_part", f"    class {part.name}:", f"        __verbose_name__ = {part.label or part.name!r}"))
            for col in part.fields:
                if not identifier(col.name):
                    continue
                try:
                    lines.append("        " + field_source(col, part.name, names, imports, entities=entities, siblings=part.fields))
                except ValueError:
                    lines.append(f"        {col.name} = String({col.label or col.name!r})")
        if entity.workflow is not None:
            try:
                lines.extend(entity.workflow.source())
            except ValueError:
                pass
        if entity.print_form is not None:
            try:
                lines.extend(entity.print_form.source(entity))
            except ValueError:
                pass
        if entity.form is not None and entity.form.enabled and not entity.form_code.strip():
            try:
                lines.extend(form_source(entity, imports, indent="    ", attr_name="__form__"))
            except ValueError:
                pass
        has_custom_init = False
        if entity.code.strip():
            try:
                code_tree = parse_studio_code(entity.code, "Код объекта", entity_name=entity.name)
                has_custom_init = any(
                    isinstance(node, ast.FunctionDef) and node.name == "__init__"
                    for node in code_tree.body
                )
            except SyntaxError:
                has_custom_init = False
        if entity.table_parts and not has_custom_init:
            lines.extend(("", "    def __init__(self, **values: Any) -> None:", "        super().__init__(**values)"))
        if entity.movements:
            try:
                lines.extend(movement_source(entity, registers))
            except ValueError:
                pass
        if entity.calculations or entity.validations:
            try:
                v_lines, s_lines = calculations_and_validations_source(entity, entities, registers, imports)
                lines.extend(v_lines)
                lines.extend(s_lines)
                lines.extend(movement_validation_source(entity, registers, imports))
            except ValueError:
                pass

        span = None
        if entity.code:
            code_lines = entity.code.split("\n")
            span = StudioSourceSpan(len(lines) + 2, len(code_lines), 1, "Код объекта", entity.code, entity.name, 4)
            lines.extend(("", *("    " + ln if ln else "" for ln in code_lines)))
        for cmd_name, cmd_lbl in entity.commands.items():
            if identifier(cmd_name) and cmd_lbl.strip():
                lines.append(f"    {cmd_name} = command({cmd_lbl!r})({cmd_name})")
        entity_blocks.append(("\n".join(lines), span))

        if entity.form_code.strip():
            f_lines_hdr = [f"@form_for({entity.name})", f"class {entity.name}Form(EntityForm):"]
            if entity.form is not None and entity.form.enabled:
                try:
                    f_lines_hdr.extend(form_source(entity, imports, indent="    ", attr_name="layout"))
                except ValueError:
                    pass
            f_code_lines = entity.form_code.split("\n")
            span = StudioSourceSpan(
                len(f_lines_hdr) + 2, len(f_code_lines), 1, "Код формы", entity.form_code, entity.name, 4,
            )
            f_lines_hdr.extend(("", *("    " + ln if ln else "" for ln in f_code_lines)))
            entity_blocks.append(("\n".join(f_lines_hdr), span))

    report_blocks: list[str] = []
    for rep in project.reports:
        try:
            if rep.source_kind == "register" and rep.entity in registers:
                report_blocks.append(register_report_source(rep, registers[rep.entity], imports))
            elif rep.source_kind == "entity" and rep.entity in entities:
                report_blocks.append(entity_report_source(rep, entities[rep.entity], imports))
        except ValueError:
            pass

    builder = _SourceBuilder(spans)
    builder.append(_import_block(imports))
    builder.append_editor(project.imports, "Код перед объектами", strip=False)
    for block in reg_blocks:
        builder.append(block)
    for block, span in entity_blocks:
        builder.append(block, span)
    for block in report_blocks:
        builder.append(block)
    builder.append_editor(project.logic, "Код после объектов", strip=False)
    return builder.render(), spans
