"""Studio report sources, columns, filters, grouping and chart generation."""

from __future__ import annotations

import re

from .studio_schema import (
    AGGREGATE_TYPES,
    ALIGN_TYPES,
    RESOURCE_TYPES,
    StudioEntity,
    StudioField,
    StudioRegister,
    StudioRegisterMember,
    StudioReport,
    parse_choice_options,
)


def register_report_columns(register: StudioRegister) -> list[StudioRegisterMember]:
    if register.kind == "Сведения":
        return [StudioRegisterMember("period", "Дата записи", "Системное поле", "Дата"), *register.members]
    return register.members


def entity_report_fields(
    entity: StudioEntity, table_part: str = "",
) -> tuple[dict[str, StudioField], set[str]]:
    """Return all selectable report fields and the subset originating from the chosen table part."""
    fields: dict[str, StudioField] = {}
    if entity.kind == "Документ":
        fields["number"] = StudioField("number", "Номер", "String")
        fields["date"] = StudioField("date", "Дата", "DateTime")
        fields["posted"] = StudioField("posted", "Проведён", "Boolean")
    for item in entity.fields:
        fields[item.name] = item
    if entity.owner_only and "record_owner" not in fields:
        fields["record_owner"] = StudioField("record_owner", "Владелец", "String")
    if entity.workflow is not None:
        fields[entity.workflow.field_name] = StudioField(
            entity.workflow.field_name, "Статус согласования", "Choice",
            choices=", ".join(entity.workflow.states), multi=False,
        )
        if any(step.assigned_only for step in entity.workflow.transitions):
            fields["approval_assignee"] = StudioField("approval_assignee", "Согласующий", "String")
    row_fields: set[str] = set()
    if table_part:
        part = next((item for item in entity.table_parts if item.name == table_part), None)
        if part is None:
            raise ValueError(f"{entity.label}: табличная часть «{table_part}» не найдена.")
        for item in part.fields:
            fields[item.name] = item
            row_fields.add(item.name)
    return fields, row_fields


def report_group_source(config: StudioReport) -> list[str]:
    if not config.group_by:
        return []
    if len(set(config.group_by)) != len(config.group_by) or not set(config.group_by) <= set(config.columns):
        raise ValueError(f"{config.title}: группировать можно по выбранным колонкам без повторений.")
    return [f"    group_by = {tuple(config.group_by)!r}"]


def _report_column_source(
    label: str,
    column: str,
    is_number: bool,
    config: StudioReport,
) -> str:
    options = config.column_options.get(column, {})
    args: list[str] = [repr(label), repr(column)]
    width_raw = options.get("width", "").strip()
    if width_raw:
        try:
            width = int(width_raw)
            if width < 0:
                raise ValueError
        except ValueError as exc:
            raise ValueError(f"{config.title}: некорректная ширина колонки «{column}».") from exc
        if width != 150:
            args.append(f"width={width}")
    align = options.get("align", "")
    if align not in ALIGN_TYPES:
        raise ValueError(f"{config.title}: некорректное выравнивание колонки «{column}».")
    effective_align = align or ("right" if is_number and (config.totals or options.get("aggregate")) else "")
    if effective_align and effective_align != "left":
        args.append(f"align={effective_align!r}")
    agg = options.get("aggregate", "")
    if agg not in AGGREGATE_TYPES:
        raise ValueError(f"{config.title}: неизвестная агрегация «{agg}».")
    if column not in config.group_by:
        effective_agg = agg if "aggregate" in options else ("sum" if is_number and config.totals else "")
        if effective_agg:
            args.append(f"aggregate={effective_agg!r}")
    fmt = options.get("format", "")
    if fmt:
        try:
            try:
                fmt.format(1234)
            except ValueError:
                fmt.format(1234.5)
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            raise ValueError(f"{config.title}: некорректный формат колонки «{column}»: {fmt}") from exc
        args.append(f"format={fmt!r}")
    if options.get("prefix"):
        args.append(f"prefix={options['prefix']!r}")
    if options.get("suffix"):
        args.append(f"suffix={options['suffix']!r}")
    return f"        Column({', '.join(args)}),"


def _report_chart_source(config: StudioReport, numeric_columns: set[str]) -> list[str]:
    if not config.chart_label and not config.chart_value:
        return []
    if not config.chart_label or not config.chart_value:
        raise ValueError(f"{config.title}: для диаграммы выберите обе колонки — подпись и числовое значение.")
    if config.chart_label not in config.columns or config.chart_value not in config.columns:
        raise ValueError(f"{config.title}: колонки диаграммы должны входить в отчёт.")
    if config.chart_value not in numeric_columns:
        raise ValueError(f"{config.title}: значение диаграммы должно быть числовой колонкой.")
    color = config.chart_color.strip()
    if color and not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
        raise ValueError(f"{config.title}: цвет диаграммы должен быть в формате #RRGGBB.")
    spec: dict[str, str] = {"label": config.chart_label, "value": config.chart_value}
    if config.chart_title.strip():
        spec["title"] = config.chart_title.strip()
    if color:
        spec["color"] = color
    return [f"    chart = {spec!r}"]


def register_report_source(
    config: StudioReport, register: StudioRegister, imports: set[str],
) -> str:
    fields = {item.name: item for item in register_report_columns(register)}
    if not config.columns or len(set(config.columns)) != len(config.columns) or any(
        col not in fields for col in config.columns
    ):
        raise ValueError(f"{config.title}: выберите существующие колонки регистра.")
    if config.order_by and config.order_by.removeprefix("-") not in config.columns:
        raise ValueError(f"{config.title}: для сортировки выберите одну из колонок отчёта.")
    selected = fields.get(config.ref_filter)
    if config.ref_filter and (selected is None or selected.value_type != "Ссылка"):
        raise ValueError(f"{config.title}: для отбора выберите измерение-ссылку.")
    if config.latest_only and register.kind != "Сведения":
        raise ValueError(f"{config.title}: «Срез последних» доступен только для регистров сведений.")
    numeric_cols = {
        name for name, m in fields.items()
        if m.kind == "Ресурс" and m.value_type in RESOURCE_TYPES
    }
    imports.update(("Column", "Database", "Report", "report", "register_report_rows"))
    lines = ["@report", f"class {config.name}(Report):", f"    title = {config.title!r}"]
    if config.section.strip():
        lines.append(f"    __section__ = {config.section.strip()!r}")
    lines.append(f"    auto_run = {config.auto_run!r}")
    if not config.sortable:
        lines.append("    sortable = False")
    lines.extend((
        *report_group_source(config),
        *_report_chart_source(config, numeric_cols),
        "    columns: ClassVar[list[Column]] = [",
    ))
    for column in config.columns:
        member = fields[column]
        is_number = column in numeric_cols
        lines.append(_report_column_source(member.label, column, is_number, config))
    lines.append("    ]")
    if config.as_of:
        imports.update(("DateParam", "datetime"))
        lines.append("    through = DateParam('На дату')")
    if selected is not None:
        imports.add("RefParam")
        from_rec = ", from_record=True" if config.ref_filter_from_record else ""
        lines.append(f"    selected = RefParam({selected.label!r}, {selected.target!r}{from_rec})")
    lines.extend(("", "    def execute(self, db: Database, **params: object) -> list[dict[str, object]]:"))
    extras = []
    if config.as_of:
        lines.append("        through = params.get('through')")
        extras.append("on_date=through if isinstance(through, datetime.date) else None")
    if selected is not None:
        lines.append("        selected = params.get('selected')")
        extras.extend(("selected=selected if isinstance(selected, int) else None", f"ref_filter={selected.name!r}"))
    grouped_refs = tuple(name for name in config.columns if fields[name].value_type == "Ссылка")
    if grouped_refs:
        extras.append(f"groups={grouped_refs!r} if self._interactive_grouping else self.group_by")
    if config.order_by:
        extras.append(f"order_by={config.order_by!r}")
    if config.latest_only:
        extras.append("latest_only=True")
    lines.extend((
        "        return register_report_rows(",
        f"            db, {register.name}, {config.columns!r},",
        *(f"            {argument}," for argument in extras),
        "        )",
    ))
    return "\n".join(lines)


def entity_report_source(
    config: StudioReport, entity: StudioEntity, imports: set[str],
) -> str:
    fields, row_fields = entity_report_fields(entity, config.table_part)
    if not config.columns or len(set(config.columns)) != len(config.columns) or any(
        col not in fields for col in config.columns
    ):
        raise ValueError(f"{config.title}: выберите существующие поля для колонок.")
    if config.order_by and config.order_by.removeprefix("-") not in fields:
        raise ValueError(f"{config.title}: выберите существующее поле для сортировки.")
    if config.ref_filter and (
        config.ref_filter not in fields or fields[config.ref_filter].kind != "Ref"
    ):
        raise ValueError(f"{config.title}: для отбора нужно поле-ссылка.")
    if config.date_filter:
        date_field = fields.get(config.date_filter)
        if date_field is None or config.date_filter in row_fields or date_field.kind not in ("Date", "DateTime"):
            raise ValueError(f"{config.title}: для периода выберите поле даты шапки объекта.")
    if config.posted_only and entity.kind != "Документ":
        raise ValueError(f"{config.title}: фильтр «Только проведённые» доступен только для документов.")
    choice_param_field = fields.get(config.choice_filter_field) if config.choice_filter_field else None
    if config.choice_filter_field and (
        choice_param_field is None
        or (choice_param_field.kind != "Boolean" and not (choice_param_field.kind == "Choice" and not choice_param_field.multi))
    ):
        raise ValueError(f"{config.title}: для отбора по значению выберите одиночный «Choice» или «Boolean».")
    text_param_field = fields.get(config.text_filter_field) if config.text_filter_field else None
    if config.text_filter_field and (text_param_field is None or text_param_field.kind != "String"):
        raise ValueError(f"{config.title}: для текстового поиска выберите строковое поле.")
    for style_rule in config.row_styles:
        s_field = style_rule.get("field", "")
        if s_field not in fields:
            raise ValueError(f"{config.title}: поле «{s_field}» в условном оформлении не найдено.")
        if style_rule.get("style", "") not in ("", "completed", "current"):
            raise ValueError(f"{config.title}: неизвестный стиль строки.")
        s_color = style_rule.get("color", "").strip()
        if s_color and not re.fullmatch(r"#[0-9A-Fa-f]{6}", s_color):
            raise ValueError(f"{config.title}: цвет строки должен быть в формате #RRGGBB.")

    numeric_cols = {name for name, item in fields.items() if item.kind in ("Integer", "Decimal")}
    imports.update(("Column", "Database", "Report", "report"))
    lines = ["@report", f"class {config.name}(Report):", f"    title = {config.title!r}"]
    if config.section.strip():
        lines.append(f"    __section__ = {config.section.strip()!r}")
    lines.append(f"    auto_run = {config.auto_run!r}")
    if not config.sortable:
        lines.append("    sortable = False")
    lines.extend((
        *report_group_source(config),
        *_report_chart_source(config, numeric_cols),
        "    columns: ClassVar[list[Column]] = [",
    ))
    for column in config.columns:
        item = fields[column]
        is_measure = column in numeric_cols
        lines.append(_report_column_source(item.label, column, is_measure, config))
    lines.append("    ]")
    if config.date_filter:
        imports.update(("DateParam", "datetime"))
        lines.extend(("    date_from = DateParam('С')", "    date_to = DateParam('По')"))
    if config.ref_filter:
        filter_field = fields[config.ref_filter]
        imports.add("RefParam")
        from_rec = ", from_record=True" if config.ref_filter_from_record else ""
        display = f", representation_field={filter_field.representation_field!r}" if filter_field.representation_field else ""
        lines.append(f"    selected = RefParam({filter_field.label!r}, {filter_field.target!r}{display}{from_rec})")
    if choice_param_field is not None:
        imports.add("ChoiceParam")
        if choice_param_field.kind == "Boolean":
            choices_pairs = [("True", "Да"), ("False", "Нет")]
        else:
            choices_pairs = parse_choice_options(choice_param_field.choices)
        lines.append(f"    filter_choice = ChoiceParam({choice_param_field.label!r}, {choices_pairs!r})")
    if text_param_field is not None:
        imports.add("StringParam")
        lines.append(f"    filter_text = StringParam({text_param_field.label!r})")

    lines.extend(("", "    def execute(self, db: Database, **params: object) -> list[dict[str, object]]:"))
    filter_parts: list[str] = []
    if config.posted_only:
        filter_parts.append("'posted': True")
    lines.append(f"        filters: dict[str, object] = {{{', '.join(filter_parts)}}}")
    if config.date_filter:
        lines.extend((
            "        date_from = params.get('date_from')",
            "        date_to = params.get('date_to')",
            "        start = date_from if isinstance(date_from, datetime.date) else None",
            "        end = date_to if isinstance(date_to, datetime.date) else None",
            f"        if (start is not None or end is not None) and db.can_read_field({config.entity}, {config.date_filter!r}):",
            f"            filters[{f'{config.date_filter}__date_range'!r}] = (start, end)",
        ))
    ref_in_row = bool(config.ref_filter and config.ref_filter in row_fields)
    if config.ref_filter:
        lines.append("        selected = params.get('selected')")
        if not ref_in_row:
            lines.extend((
                f"        if isinstance(selected, int) and db.can_read_field({config.entity}, {config.ref_filter!r}):",
                f"            filters[{config.ref_filter!r}] = selected",
            ))
    choice_in_row = bool(choice_param_field is not None and config.choice_filter_field in row_fields)
    if choice_param_field is not None:
        lines.append("        filter_choice = params.get('filter_choice')")
        if not choice_in_row:
            if choice_param_field.kind == "Boolean":
                lines.extend((
                    f"        if filter_choice in ('True', 'False') and db.can_read_field({config.entity}, {choice_param_field.name!r}):",
                    f"            filters[{choice_param_field.name!r}] = (filter_choice == 'True')",
                ))
            else:
                lines.extend((
                    f"        if isinstance(filter_choice, str) and filter_choice and db.can_read_field({config.entity}, {choice_param_field.name!r}):",
                    f"            filters[{choice_param_field.name!r}] = filter_choice",
                ))
    text_in_row = bool(text_param_field is not None and config.text_filter_field in row_fields)
    if text_param_field is not None:
        lines.append("        filter_text_raw = params.get('filter_text')")
        lines.append("        filter_text_q = filter_text_raw.strip().casefold() if isinstance(filter_text_raw, str) else ''")

    sort_field = config.order_by.removeprefix("-") if config.order_by else ""
    sort_in_row = bool(sort_field and sort_field in row_fields)
    ordering = ""
    if config.order_by and not sort_in_row:
        lines.append(
            f"        order = {config.order_by!r} if db.can_read_field({config.entity}, {sort_field!r}) else None"
        )
        ordering = ", order_by=order"
    include_tp = ", include_table_parts=True" if config.table_part else ""
    lines.append(f"        records = db.filter({config.entity}{ordering}{include_tp}, **filters)")

    references = tuple(col for col in config.columns if fields[col].kind == "Ref")
    choices = tuple(col for col in config.columns if fields[col].kind == "Choice")
    if choices:
        imports.add("Choice")
        lines.append("        choice_fields = {")
        for col in choices:
            owner = f"{config.entity}.{config.table_part}.fields[{col!r}]" if col in row_fields else f"{config.entity}.{col}"
            lines.append(f"            {col!r}: {owner},")
        lines.append("        }")
    styled_references = tuple(
        rule["field"] for rule in config.row_styles if fields[rule["field"]].kind == "Ref"
    )
    reference_labels = dict.fromkeys((*references, *styled_references))
    if reference_labels:
        lines.append("        labels = {")
        for col in reference_labels:
            field = fields[col]
            label = f"str(getattr(item, {field.representation_field!r}, None) or item)" if field.representation_field else "str(item)"
            lines.append(f"            {col!r}: {{item.id: {label} for item in db.list({field.target})}},")
        lines.append("        }")
    lines.extend(("        rows: list[dict[str, object]] = []", "        for record in records:"))
    if config.table_part:
        if text_param_field is not None and not text_in_row:
            lines.extend((
                f"            if filter_text_q and db.can_read_field({config.entity}, {text_param_field.name!r}):",
                f"                if filter_text_q not in str(getattr(record, {text_param_field.name!r}) or '').casefold():",
                "                    continue",
            ))
        lines.append(f"            for line in getattr(record, {config.table_part!r}):")
        if ref_in_row:
            lines.extend((
                f"                if isinstance(selected, int) and db.can_read_field({config.entity}, {f'{config.table_part}.{config.ref_filter}'!r}) and line.get({config.ref_filter!r}) != selected:",
                "                    continue",
            ))
        if choice_param_field is not None and choice_in_row:
            path = f"{config.table_part}.{choice_param_field.name}"
            if choice_param_field.kind == "Boolean":
                lines.extend((
                    f"                if filter_choice in ('True', 'False') and db.can_read_field({config.entity}, {path!r}) and bool(line.get({choice_param_field.name!r})) != (filter_choice == 'True'):",
                    "                    continue",
                ))
            else:
                lines.extend((
                    f"                if isinstance(filter_choice, str) and filter_choice and db.can_read_field({config.entity}, {path!r}) and line.get({choice_param_field.name!r}) != filter_choice:",
                    "                    continue",
                ))
        if text_param_field is not None and text_in_row:
            path = f"{config.table_part}.{text_param_field.name}"
            lines.extend((
                f"                if filter_text_q and db.can_read_field({config.entity}, {path!r}) and filter_text_q not in str(line.get({text_param_field.name!r}) or '').casefold():",
                "                    continue",
            ))
        indent = "                "
        row_items = ", ".join(
            f"{col!r}: line.get({col!r})" if col in row_fields else f"{col!r}: getattr(record, {col!r})"
            for col in config.columns
        )
        lines.append(f"{indent}row: dict[str, object] = {{{row_items}}}")
    else:
        if text_param_field is not None:
            lines.extend((
                f"            if filter_text_q and db.can_read_field({config.entity}, {text_param_field.name!r}):",
                f"                if filter_text_q not in str(getattr(record, {text_param_field.name!r}) or '').casefold():",
                "                    continue",
            ))
        indent = "            "
        lines.append(
            f"{indent}row: dict[str, object] = {{name: getattr(record, name) for name in {config.columns!r}}}"
        )
    coded_columns = references + choices
    if coded_columns:
        default_groups = tuple(name for name in config.group_by if name in coded_columns)
        lines.extend((
            f"{indent}group_fields = {coded_columns!r} if self._interactive_grouping else {default_groups!r}",
            f"{indent}if group_fields:",
            f"{indent}    row['_group_keys'] = {{name: row[name] for name in group_fields}}",
        ))
    if references:
        lines.extend((
            f"{indent}for name in {references!r}:",
            f"{indent}    value = row[name]",
            f"{indent}    if isinstance(value, int):",
            f"{indent}        row[name] = labels[name].get(value, value)",
        ))
    for style_rule in config.row_styles:
        s_field = style_rule["field"]
        s_val = style_rule.get("value", "")
        in_row = s_field in row_fields
        field_path = f"{config.table_part}.{s_field}" if in_row else s_field
        raw_expr = f"line.get({s_field!r})" if in_row else f"getattr(record, {s_field!r})"
        f_def = fields[s_field]
        if not (style_rule.get("style") or style_rule.get("color", "").strip()
                or style_rule.get("bold", "") in ("1", "True", "true")):
            continue
        if f_def.kind == "Boolean":
            expected = s_val.strip().casefold() in ("true", "да", "1")
            cond = f"bool({raw_expr}) is {expected!r}"
        else:
            cond = f"str({raw_expr} if {raw_expr} is not None else '') == {s_val!r}"
            if f_def.kind == "Ref":
                cond = f"({cond} or labels[{s_field!r}].get({raw_expr}) == {s_val!r})"
        lines.append(f"{indent}if db.can_read_field({config.entity}, {field_path!r}) and {cond}:")
        if style_rule.get("style"):
            lines.append(f"{indent}    row['_style'] = {style_rule['style']!r}")
        if style_rule.get("color", "").strip():
            lines.append(f"{indent}    row['_color'] = {style_rule['color'].strip()!r}")
        if style_rule.get("bold", "") in ("1", "True", "true"):
            lines.append(f"{indent}    row['_bold'] = True")
    lines.extend((
        f"{indent}row.update(_entity_class={config.entity}, _entity_id=record.id)",
        f"{indent}rows.append(row)",
    ))
    if sort_in_row and config.order_by:
        reverse_flag = "True" if config.order_by.startswith("-") else "False"
        lines.extend((
            f"        if db.can_read_field({config.entity}, {f'{config.table_part}.{sort_field}'!r}):",
            f"            known = [row for row in rows if row.get({sort_field!r}) is not None]",
            f"            known.sort(key=lambda row: row[{sort_field!r}], reverse={reverse_flag})",
            f"            rows = known + [row for row in rows if row.get({sort_field!r}) is None]",
        ))
    if choices:
        lines.extend((
            "        for row in rows:",
            "            for name, choice in choice_fields.items():",
            "                value = row[name]",
            "                if isinstance(choice, Choice) and isinstance(value, str):",
            "                    row[name] = choice.format_display(value)",
        ))
    lines.append("        return rows")
    return "\n".join(lines)
