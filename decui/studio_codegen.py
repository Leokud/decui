"""Validate a Studio project and assemble runnable Python source with editor locations."""

from __future__ import annotations

import ast
import re
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from .studio_layout import _format_call, field_source, form_source
from .studio_reports import entity_report_source, register_report_source
from .studio_rules import (
    calculations_and_validations_source,
    movement_source,
    movement_validation_source,
    parent_rollup_source,
)
from .studio_schema import (
    ENTITY_TYPES,
    RESERVED_FIELDS,
    StudioEntity,
    StudioRegister,
    StudioSourceSpan,
    StudioSyntaxError,
    _target_field_names,
    basis_field_options,
    identifier,
    parse_studio_code,
    studio_command_methods,
    validate_basis_tables,
)
from .studio_seeds import initial_data_source

if TYPE_CHECKING:
    from .studio_model import StudioProject


class _SourceBuilder:
    """Join top-level blocks and translate block-relative spans to app.py line numbers."""

    _separator = "\n\n\n"

    def __init__(self, spans: list[StudioSourceSpan] | None) -> None:
        self._spans = spans
        self._chunks: list[str] = []
        self._line = 1

    def append(self, text: str, span: StudioSourceSpan | None = None) -> None:
        if not text:
            return
        if self._spans is not None and span is not None:
            self._spans.append(replace(span, generated_start=self._line + span.generated_start - 1))
        self._chunks.append(text)
        self._line += text.count("\n") + self._separator.count("\n")

    def append_editor(self, text: str, location: str, *, strip: bool) -> None:
        # Live analysis must retain incomplete lines and the cursor's original position.
        body = text.strip() if strip else text
        leading = text[:len(text) - len(text.lstrip())].count("\n") if strip else 0
        count = len(body.splitlines()) if strip else len(body.split("\n"))
        self.append(body, StudioSourceSpan(1, count, leading + 1, location, text))

    def render(self) -> str:
        return self._separator.join(self._chunks) + "\n"


def _import_block(imports: set[str]) -> str:
    """Resolve collected names to the same modules in exports and editor previews."""
    uses_datetime = "datetime" in imports
    uses_decimal = "DecimalValue" in imports
    typing_names = [name for name in ("Any", "ClassVar") if name in imports]
    decui_names = imports - {"datetime", "DecimalValue", "Any", "ClassVar"}
    return (
        "from __future__ import annotations\n\n"
        + ("import datetime\n" if uses_datetime else "")
        + ("from decimal import Decimal as DecimalValue\n" if uses_decimal else "")
        + (f"from typing import {', '.join(typing_names)}\n" if typing_names else "")
        + ("\n" if uses_datetime or uses_decimal or typing_names else "")
        + "from decui import (\n"
        + "".join(f"    {name},\n" for name in sorted(decui_names)) + ")"
    )


def _presentation_lines(entity: StudioEntity, base: str) -> list[str]:
    """Render automatic form settings, list columns and document numbering."""
    lines: list[str] = []
    form_groups = {item.name: item.form_group.strip() for item in entity.fields if item.form_group.strip()}
    if form_groups:
        lines.append(f"    __form_groups__ = {form_groups!r}")
    conditions: dict[str, tuple[str, bool | str]] = {}
    fields_by_name = {item.name: item for item in entity.fields}
    for item in entity.fields:
        if not item.visibility_field:
            continue
        controller = fields_by_name.get(item.visibility_field)
        if controller is None or controller is item or controller.visibility_field or item.required:
            raise ValueError(f"{entity.label}, «{item.label}»: проверьте условие видимости необязательного поля.")
        value = item.visibility_value
        if controller.kind == "Boolean":
            valid = isinstance(value, bool)
        else:
            valid_codes: set[str] = set()
            for option in controller.choices.split(","):
                entry = option.strip()
                if entry:
                    valid_codes.add(entry.partition(": ")[0].strip() if ": " in entry else entry)
            valid = controller.kind == "Choice" and not controller.multi and value in valid_codes
        if not valid:
            raise ValueError(f"{entity.label}, «{item.label}»: выберите допустимое значение условия видимости.")
        conditions[item.name] = (controller.name, value)
    if conditions:
        lines.append(f"    __form_visible_when__ = {conditions!r}")
    conditional_required = tuple(item.name for item in entity.fields if item.required_when_visible)
    if conditional_required:
        if not set(conditional_required) <= conditions.keys():
            raise ValueError(f"{entity.label}: обязательность по условию требует настройки видимости.")
        lines.append(f"    __required_when_visible__ = {conditional_required!r}")
    form_tabs = {item.name: item.form_tab.strip() for item in entity.fields if item.form_tab.strip()}
    if form_tabs:
        lines.append(f"    __form_tabs__ = {form_tabs!r}")
    table_tabs = {part.name: part.form_tab.strip() for part in entity.table_parts if part.form_tab.strip()}
    if table_tabs:
        lines.append(f"    __form_table_tabs__ = {table_tabs!r}")
    list_fields = entity.list_field_options()
    if entity.list_columns:
        if len(set(entity.list_columns)) != len(entity.list_columns) or not set(entity.list_columns) <= set(list_fields):
            raise ValueError(f"{entity.label}: проверьте колонки списка.")
        lines.append(f"    __list_columns__ = {tuple(entity.list_columns)!r}")
    if entity.list_order:
        if entity.list_order.removeprefix("-") not in (entity.list_columns or list_fields):
            raise ValueError(f"{entity.label}: для сортировки выберите видимую колонку.")
        lines.append(f"    __list_order__ = {entity.list_order!r}")
    if entity.numbering_prefix:
        numbering_field = entity.numbering_field or ("number" if base == "Document" else "")
        implicit_number = base == "Document" and numbering_field == "number"
        string_number = any(item.name == numbering_field and item.kind == "String" for item in entity.fields)
        if not implicit_number and not string_number:
            raise ValueError(f"{entity.label}: для нумерации выберите строковое поле.")
        numbering: dict[str, str] = {"prefix": entity.numbering_prefix, "field": numbering_field}
        pattern = entity.numbering_pattern.strip()
        if pattern:
            try:
                if "{seq" not in pattern:
                    raise ValueError("отсутствует {seq}")
                pattern.format(prefix=entity.numbering_prefix, year=2026, month="01", seq=1)
            except (ValueError, KeyError, IndexError) as exc:
                raise ValueError(f"{entity.label}: некорректный шаблон номера «{pattern}».") from exc
            numbering["pattern"] = pattern
        lines.append(f"    __numbering__ = {numbering!r}")
    return lines


def _access_lines(
    entity: StudioEntity, used: set[str], imports: set[str], *, local_accounts: bool,
) -> list[str]:
    """Reserve any generated owner and approval fields before rendering table parts."""
    lines: list[str] = []
    field_roles = {item.name: tuple(item.write_roles) for item in entity.fields if item.write_roles is not None}
    field_roles.update({
        f"{part.name}.{item.name}": tuple(item.write_roles)
        for part in entity.table_parts for item in part.fields if item.write_roles is not None
    })
    if field_roles:
        if not local_accounts:
            raise ValueError(f"{entity.label}: включите учётные записи для прав на реквизиты.")
        lines.append(f"    __field_write_roles__ = {field_roles!r}")
    read_roles = {item.name: tuple(item.read_roles) for item in entity.fields if item.read_roles is not None}
    read_roles.update({
        f"{part.name}.{item.name}": tuple(item.read_roles)
        for part in entity.table_parts for item in part.fields if item.read_roles is not None
    })
    if read_roles:
        if not local_accounts:
            raise ValueError(f"{entity.label}: включите учётные записи для прав на чтение реквизитов.")
        lines.append(f"    __field_read_roles__ = {read_roles!r}")
    if entity.permissions is not None:
        if not local_accounts:
            raise ValueError(f"{entity.label}: включите учётные записи для настройки ролей.")
        if any(item.kind == "Ref" and item.cascade for item in entity.fields):
            raise ValueError(f"{entity.label}: отключите каскадное удаление у ссылок защищённого объекта.")
        supported = {"read", "create", "update", "delete", "post"}
        if set(entity.permissions) - supported:
            raise ValueError(f"{entity.label}: неизвестная операция в матрице ролей.")
        rights = {action: tuple(roles) for action, roles in entity.permissions.items()}
        lines.append(f"    __permissions__ = {rights!r}")
    if entity.owner_only:
        if not local_accounts:
            raise ValueError(f"{entity.label}: включите учётные записи для доступа по владельцу.")
        if "record_owner" in used:
            raise ValueError(f"{entity.label}: поле «record_owner» уже существует.")
        if any(item.kind == "Ref" and item.cascade for item in entity.fields):
            raise ValueError(f"{entity.label}: отключите каскадное удаление у ссылок записи владельца.")
        used.add("record_owner")
        imports.add("String")
        lines.extend((
            "    record_owner: String = String('Владелец', read_only=True)",
            "    __owner_field__ = 'record_owner'",
        ))
    if entity.workflow is not None:
        workflow = entity.workflow
        if workflow.field_name in used or workflow.field_name in RESERVED_FIELDS:
            raise ValueError(f"{entity.label}: поле статуса «{workflow.field_name}» уже существует.")
        if workflow.post_states and entity.kind != "Документ":
            raise ValueError(f"{entity.label}: ограничение проведения доступно только для документов.")
        used.add(workflow.field_name)
        if any(step.assigned_only for step in workflow.transitions):
            if not local_accounts:
                raise ValueError(f"{entity.label}: включите учётные записи для назначения согласующих.")
            assignee = "approval_assignee"
            if assignee in used:
                raise ValueError(f"{entity.label}: поле «{assignee}» уже существует.")
            used.add(assignee)
            imports.add("String")
            lines.append("    approval_assignee: String = String('Согласующий', read_only=True)")
        imports.update(("Choice", "Transition", "Workflow"))
        lines.extend(workflow.source())
    return lines


def _field_lines(
    entity: StudioEntity, entities: dict[str, StudioEntity], derived_fields: set[str],
    imports: set[str], *, local_accounts: bool,
) -> list[str]:
    lines: list[str] = []
    names = entities.keys()
    used: set[str] = set()
    for item in entity.fields:
        if not identifier(item.name) or item.name in RESERVED_FIELDS or item.name in used:
            raise ValueError(f"{entity.name}: недопустимое или повторяющееся поле «{item.name}».")
        used.add(item.name)
        if item.basis_fields:
            source = entities.get(item.target)
            options = {
                target.name: {field.name for field in available}
                for target, available in basis_field_options(entity, source, item.name)
            } if source is not None else {}
            if item.kind != "Ref" or not item.create_from.strip() or any(
                name not in options or source_name not in options[name]
                for name, source_name in item.basis_fields.items()
            ):
                raise ValueError(f"{entity.label}: проверьте перенос полей для «{item.label}».")
        if item.basis_tables:
            source = entities.get(item.target)
            if item.kind != "Ref" or not item.create_from.strip() or source is None:
                raise ValueError(f"{entity.label}: настройте команду создания для «{item.label}».")
            validate_basis_tables(entity, source, item)
        source_field = replace(item, read_only=True, default="0") if item.name in derived_fields else item
        lines.append(
            "    " + field_source(source_field, entity.name, names, imports, entities=entities, siblings=entity.fields)
        )
    lines.extend(_access_lines(entity, used, imports, local_accounts=local_accounts))
    for part in entity.table_parts:
        if not identifier(part.name) or part.name in used or part.name in RESERVED_FIELDS or not part.label.strip():
            raise ValueError(f"{entity.name}: недопустимое или повторяющееся имя таблицы «{part.name}».")
        if not part.fields:
            raise ValueError(f"{part.label}: добавьте хотя бы одну колонку.")
        used.add(part.name)
        imports.add("tab_part")
        lines.extend(("", "    @tab_part", f"    class {part.name}:", f"        __verbose_name__ = {part.label!r}"))
        columns: set[str] = set()
        for item in part.fields:
            if not identifier(item.name) or item.name in {"id", "parent_id"} or item.name in columns:
                raise ValueError(f"{part.label}: недопустимая или повторяющаяся колонка «{item.name}».")
            columns.add(item.name)
            if item.choice_filter:
                raise ValueError(
                    f"{entity.name}.{part.name}.{item.name}: choice_filter доступен только в шапке карточки."
                )
            lines.append(
                "        "
                + field_source(
                    item, part.name, names, imports, entities=entities, siblings=part.fields, indent="        ",
                )
            )
    return lines


def _append_methods(
    lines: list[str], entity: StudioEntity, entities: dict[str, StudioEntity],
    registers: dict[str, StudioRegister], imports: set[str], *, local_accounts: bool,
) -> StudioSourceSpan | None:
    """Append generated and handwritten methods and return the editable region, if present."""
    custom_methods = parse_studio_code(entity.code, "Код объекта", entity_name=entity.name)
    has_init = any(isinstance(node, ast.FunctionDef) and node.name == "__init__" for node in custom_methods.body)
    if not has_init and entity.table_parts:
        imports.add("Any")
        lines.extend(("", "    def __init__(self, **values: Any) -> None:", "        super().__init__(**values)"))
    if entity.movements:
        if any(isinstance(node, ast.FunctionDef) and node.name in ("get_movements", "get_ledger_entries")
               for node in custom_methods.body):
            raise ValueError(f"{entity.label}: выберите визуальные движения или методы движений в Python.")
        imports.add("Movement")
        lines.extend(movement_source(entity, registers))
    if entity.calculations or entity.validations:
        val_lines, save_lines = calculations_and_validations_source(entity, entities, registers, imports)
        movement_checks = movement_validation_source(entity, registers, imports)
        defined_methods = {node.name for node in custom_methods.body if isinstance(node, ast.FunctionDef)}
        if val_lines and "on_validate" in defined_methods:
            raise ValueError(f"{entity.label}: выберите визуальные проверки или метод on_validate() в Python.")
        if save_lines and "before_save" in defined_methods:
            raise ValueError(f"{entity.label}: выберите визуальные расчёты или метод before_save() в Python.")
        if movement_checks and "validate_movements" in defined_methods:
            raise ValueError(f"{entity.label}: выберите визуальный контроль остатков или метод validate_movements().")
        lines.extend(val_lines)
        lines.extend(save_lines)
        lines.extend(movement_checks)
    span = None
    if entity.code.strip():
        body = entity.code.strip("\n").splitlines()
        span = StudioSourceSpan(
            len(lines) + 2, len(body), len(entity.code) - len(entity.code.lstrip("\n")) + 1,
            "Код объекта", entity.code, entity.name, col_offset=4,
        )
        lines.extend(("", *("    " + line if line else "" for line in body)))
    if entity.command_roles:
        if not local_accounts:
            raise ValueError(f"{entity.label}: включите учётные записи для ограничения команд.")
        if not entity.command_roles.keys() <= entity.commands.keys():
            raise ValueError(f"{entity.label}: права указаны для неизвестной команды.")
        roles = {name: tuple(role for role in allowed) for name, allowed in entity.command_roles.items()}
        lines.append(f"    __command_roles__ = {roles!r}")
    if entity.commands:
        methods = set(studio_command_methods(custom_methods))
        for name, label in entity.commands.items():
            if name not in methods or not label.strip():
                raise ValueError(f"{entity.label}: проверьте подпись и метод команды «{name}».")
            imports.add("command")
            lines.append(f"    {name} = command({label.strip()!r})({name})")
    return span


def _entity_blocks(
    project: StudioProject, entities: dict[str, StudioEntity], registers: dict[str, StudioRegister], imports: set[str],
) -> list[tuple[str, StudioSourceSpan | None]]:
    rollups: dict[str, list[str]] = {}
    derived: dict[str, set[str]] = {}
    for child in project.entities:
        for rule in child.calculations:
            if rule.kind != "parent_rollup":
                continue
            (parent, target), expression = parent_rollup_source(child, rule, entities)
            fields = derived.setdefault(parent, set())
            if target in fields:
                raise ValueError(f"{parent}.{target}: выберите отдельное поле для каждого итога.")
            fields.add(target)
            rollups.setdefault(child.name, []).append(expression)
    if rollups:
        imports.add("ParentRollup")
    blocks: list[tuple[str, StudioSourceSpan | None]] = []
    for entity in project.entities:
        if not identifier(entity.name) or not entity.label.strip():
            raise ValueError(f"Некорректное имя или заголовок объекта «{entity.name}».")
        decorator, base = ENTITY_TYPES[entity.kind]
        imports.update((base, decorator))
        lines = [f"@{decorator}", f"class {entity.name}({base}):",
                 f"    __verbose_name__ = {entity.label!r}"]
        derived_fields = derived.get(entity.name, set())
        if derived_fields:
            lines.append(f"    __derived_fields__ = {tuple(sorted(derived_fields))!r}")
        if entity.name in rollups:
            lines.extend(("    __parent_rollups__ = (", *(f"        {item}," for item in rollups[entity.name]), "    )"))
        for rule in entity.calculations:
            local_field = rule.left if rule.kind == "parent_rollup" else rule.target
            if local_field in derived_fields:
                raise ValueError(f"{entity.name}.{local_field}: используйте отдельное поле для вычисления итога.")
        if entity.section:
            lines.append(f"    __section__ = {entity.section!r}")
        if entity.check_sequence:
            if entity.kind != "Документ":
                raise ValueError(f"{entity.label}: контроль последовательности доступен только для документов.")
            lines.append("    __sequence__ = True")
        lines.extend(_presentation_lines(entity, base))
        lines.extend(_field_lines(entity, entities, derived_fields, imports, local_accounts=project.local_accounts))
        if entity.print_form is not None:
            imports.add("PrintForm")
            if entity.print_form.tables:
                imports.add("PrintTable")
            lines.extend(entity.print_form.source(entity))
        has_custom_form_code = bool(entity.form_code.strip())
        if entity.form is not None and entity.form.enabled and not has_custom_form_code:
            lines.extend(form_source(entity, imports, indent="    ", attr_name="__form__"))
        span = _append_methods(lines, entity, entities, registers, imports, local_accounts=project.local_accounts)
        blocks.append(("\n".join(lines), span))
        if has_custom_form_code:
            parse_studio_code(entity.form_code, "Код формы", entity_name=entity.name)
            imports.update(("EntityForm", "form_for"))
            form_cls_name = f"{entity.name}Form"
            form_lines = [f"@form_for({entity.name})", f"class {form_cls_name}(EntityForm):"]
            if entity.form is not None and entity.form.enabled:
                form_lines.extend(form_source(entity, imports, indent="    ", attr_name="layout"))
            f_body = entity.form_code.strip("\n").splitlines()
            span = StudioSourceSpan(
                len(form_lines) + 2, len(f_body), len(entity.form_code) - len(entity.form_code.lstrip("\n")) + 1,
                "Код формы", entity.form_code, entity.name, col_offset=4,
            )
            form_lines.extend(("", *("    " + line if line else "" for line in f_body)))
            blocks.append(("\n".join(form_lines), span))
    return blocks


def _reminder_lines(project: StudioProject, entities: dict[str, StudioEntity]) -> list[str]:
    reminder_lines: list[str] = []
    for reminder in project.reminders:
        target = entities.get(reminder.entity)
        if target is None:
            raise ValueError(f"Напоминание: объект «{reminder.entity}» не найден.")
        target_fields = _target_field_names(target)
        date_item = next((f for f in target.fields if f.name == reminder.date_field), None)
        is_doc_date = target.kind == "Документ" and reminder.date_field == "date"
        if not is_doc_date and (date_item is None or date_item.kind not in ("Date", "DateTime")):
            raise ValueError(f"Напоминание ({target.label}): выберите поле даты/времени «{reminder.date_field}».")
        if reminder.done_field and reminder.done_field not in target_fields:
            raise ValueError(f"Напоминание ({target.label}): поле завершения «{reminder.done_field}» не найдено.")
        if reminder.title_field and reminder.title_field not in target_fields:
            raise ValueError(f"Напоминание ({target.label}): поле заголовка «{reminder.title_field}» не найдено.")
        if reminder.notify_before_minutes < 0:
            raise ValueError(f"Напоминание ({target.label}): время предупреждения не может быть отрицательным.")
        args = [f"[{target.name}]"]
        if reminder.date_field != "deadline":
            args.append(f"date_field={reminder.date_field!r}")
        if reminder.done_field != "is_completed":
            args.append(f"done_field={reminder.done_field!r}")
        if reminder.title_field != "name":
            args.append(f"title_field={reminder.title_field!r}")
        if reminder.notify_before_minutes != 60:
            args.append(f"notify_before_minutes={reminder.notify_before_minutes}")
        reminder_lines.append(f"    app.enable_reminders({', '.join(args)})")
    return reminder_lines


def _application_call(
    project: StudioProject, *, preview_database: Path | None, backup_has_accounts: bool | None,
    preview_role: str, seed: str,
) -> str:
    start_candidates = {e.name for e in project.entities} | {r.name for r in project.reports}
    start = project.start_target.strip() or project.entities[0].name
    if start not in start_candidates:
        raise ValueError(f"Стартовый экран «{start}» не найден среди объектов и отчётов.")
    app_args = [f"title={project.title!r}", f"app_id={project.app_id!r}", f"start={start}"]
    if (project.window_width, project.window_height) != (1200, 800):
        app_args.append(f"window_size=({project.window_width}, {project.window_height})")
    if preview_database is not None:
        app_args.append(f"db_path={str(preview_database)!r}")
    if (project.local_accounts or backup_has_accounts) and not preview_role:
        app_args.append("local_accounts=True")
    if seed and backup_has_accounts is None:
        app_args.append("first_run=_seed_initial_data")
    if project.column_renames:
        app_args.append("column_renames=_DECUI_COLUMN_RENAMES")
    if project.table_part_renames:
        app_args.append("table_part_renames=_DECUI_TABLE_PART_RENAMES")
    return _format_call("    app = ERPApplication", app_args, indent="    ", max_line=100)


def project_source(
    project: StudioProject, *, preview_database: Path | None = None, backup_has_accounts: bool | None = None,
    spans: list[StudioSourceSpan] | None = None,
) -> str:
    if not project.title.strip() or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", project.app_id):
        raise ValueError("Укажите заголовок и идентификатор приложения латиницей.")
    if not project.entities:
        raise ValueError("Добавьте хотя бы один объект.")
    if project.window_width < 400 or project.window_height < 300:
        raise ValueError("Размер окна должен быть не меньше 400×300.")
    names = {item.name for item in project.entities}
    if len(names) != len(project.entities):
        raise ValueError("Имена объектов должны быть уникальными.")
    project.validate_column_renames(project.column_renames)
    project.validate_table_part_renames(project.table_part_renames)
    entities = {entity.name: entity for entity in project.entities}
    imports = {"ERPApplication"}
    registers = {item.name: item for item in project.registers}
    entity_blocks = _entity_blocks(project, entities, registers, imports)
    report_blocks: list[str] = []
    for config in project.reports:
        if not identifier(config.name) or config.name in names or not config.title.strip():
            raise ValueError(f"Некорректное или повторяющееся имя отчёта «{config.name}».")
        if config.source_kind == "register":
            if config.entity not in registers:
                raise ValueError(f"{config.title}: выберите регистр.")
            report_blocks.append(register_report_source(config, registers[config.entity], imports))
            names.add(config.name)
            continue
        if config.source_kind != "entity" or config.entity not in entities:
            raise ValueError(f"{config.title}: выберите источник данных.")
        report_blocks.append(entity_report_source(config, entities[config.entity], imports))
        names.add(config.name)
    register_blocks = []
    for register in project.registers:
        if register.name in names:
            raise ValueError(f"Имя регистра «{register.name}» уже используется.")
        register_blocks.append(register.source(set(entities), imports, entities=entities))
        names.add(register.name)
    reminder_lines = _reminder_lines(project, entities)
    seed = initial_data_source(project.initial_data, project.entities, imports)
    needs_identity = any(
        entity.owner_only or entity.permissions is not None or bool(entity.command_roles)
        or any(item.write_roles is not None or item.read_roles is not None for item in entity.fields)
        or any(item.write_roles is not None or item.read_roles is not None
               for part in entity.table_parts for item in part.fields)
        or (entity.workflow and any(step.assigned_only for step in entity.workflow.transitions))
        for entity in project.entities
    )
    simulate_role = preview_database is not None and backup_has_accounts is None and not needs_identity
    preview_role = project.preview_role.strip() if simulate_role else ""
    if preview_role:
        imports.add("set_role")
    if names & (imports | {"main", "Any", "ClassVar", "datetime", "DecimalValue"}):
        raise ValueError("Имя объекта совпадает с импортом или функцией main.")
    if project.reports:
        imports.add("ClassVar")
    app_call = _application_call(
        project, preview_database=preview_database, backup_has_accounts=backup_has_accounts,
        preview_role=preview_role, seed=seed,
    )
    parse_studio_code(project.imports, "Код перед объектами")
    custom_code = parse_studio_code(project.logic, "Код после объектов")
    has_setup = any(isinstance(node, ast.FunctionDef) and node.name == "configure_app" for node in custom_code.body)
    setup_line = "\n    configure_app(app)" if has_setup else ""
    reminders_block = ("\n" + "\n".join(reminder_lines)) if reminder_lines else ""
    role_line = f"\n    set_role({preview_role!r})" if preview_role else ""
    builder = _SourceBuilder(spans)
    builder.append(_import_block(imports))
    builder.append_editor(project.imports, "Код перед объектами", strip=True)
    for block in register_blocks:
        builder.append(block)
    for block, span in entity_blocks:
        builder.append(block, span)
    for block in report_blocks:
        builder.append(block)
    builder.append_editor(project.logic, "Код после объектов", strip=True)
    for section in (
        seed,
        f"_DECUI_COLUMN_RENAMES = {project.column_renames!r}" if project.column_renames else "",
        f"_DECUI_TABLE_PART_RENAMES = {project.table_part_renames!r}" if project.table_part_renames else "",
        f"if __name__ == '__main__':\n{app_call}{setup_line}{reminders_block}{role_line}\n    raise SystemExit(app.run())",
    ):
        builder.append(section)
    source = builder.render()
    try:
        compile(source, "app.py", "exec")
    except SyntaxError as exc:
        raise StudioSyntaxError(exc, "app.py", source=source) from exc
    return source
