"""Studio calculations, validations, parent rollups and register movements."""

from __future__ import annotations

import datetime
from decimal import Decimal, InvalidOperation

from .studio_schema import (
    StudioCalculation,
    StudioEntity,
    StudioField,
    StudioRegister,
    StudioRegisterMember,
    _target_field_names,
    parse_choice_options,
)


PARENT_ROLLUP_OPERATIONS = {"sum": "Сумма", "count": "Количество", "percent": "% выполненных"}


def studio_date_fields(entity: StudioEntity) -> list[StudioField]:
    fields = [item for item in entity.fields if item.kind in ("Date", "DateTime")]
    if entity.kind == "Документ":
        fields.insert(0, StudioField("date", "Дата документа", "DateTime"))
    return fields


def studio_status_fields(entity: StudioEntity) -> list[StudioField]:
    fields = [
        item for item in entity.fields
        if item.kind == "Boolean" or (item.kind == "Choice" and not item.multi)
    ]
    if entity.kind == "Документ":
        fields.append(StudioField("posted", "Проведён", "Boolean"))
    if entity.workflow is not None:
        workflow = entity.workflow
        choices = ",".join(workflow.states)
        fields.append(StudioField(workflow.field_name, "Статус согласования", "Choice", choices=choices))
    return fields


def parent_rollup_source(
    entity: StudioEntity, rule: StudioCalculation, entities: dict[str, StudioEntity],
) -> tuple[tuple[str, str], str]:
    ref = next((item for item in entity.fields if item.name == rule.parent_ref and item.kind == "Ref"), None)
    parent = entities.get(ref.target) if ref is not None else None
    target = next((item for item in parent.fields if item.name == rule.target), None) if parent else None
    if target is None or target.kind not in ("Integer", "Decimal") or rule.operator not in PARENT_ROLLUP_OPERATIONS:
        raise ValueError(f"{entity.label}: для итога выберите ссылку, числовое поле родителя и операцию.")
    assert parent is not None
    completed: bool | str = True
    if rule.operator == "sum":
        source = next((item for item in entity.fields if item.name == rule.left), None)
        if source is None or source.kind not in ("Integer", "Decimal"):
            raise ValueError(f"{entity.label}: для суммы выберите числовое поле дочерней записи.")
        if source.kind == "Decimal" and target.kind == "Integer":
            raise ValueError(f"{entity.label}: для десятичной суммы выберите десятичное поле родителя.")
    if rule.operator == "percent":
        status = next((item for item in studio_status_fields(entity) if item.name == rule.left), None)
        valid = False
        if status is not None and status.kind == "Boolean":
            valid = rule.status_value in ("true", "false")
            completed = rule.status_value == "true"
        elif status is not None:
            choices = (entity.workflow.states if entity.workflow and status.name == entity.workflow.field_name
                       else [code for code, _ in parse_choice_options(status.choices)])
            valid = rule.status_value in choices
            completed = rule.status_value
        if not valid:
            raise ValueError(f"{entity.label}: выберите поле статуса и значение завершения.")
    notification = rule.notification if rule.operator == "percent" else ""
    return (parent.name, target.name), (
        f"ParentRollup({rule.parent_ref!r}, {rule.target!r}, {rule.operator!r}, "
        f"{rule.left!r}, {completed!r}, {notification!r})"
    )


def movement_fields(entity: StudioEntity, table_part: str) -> dict[str, StudioField]:
    """Fields available to a posting rule, keyed by header or row origin."""
    result = {f"header:{item.name}": item for item in entity.fields}
    result["header:date"] = StudioField("date", "Дата документа", "DateTime")
    result["header:number"] = StudioField("number", "Номер документа")
    result["header:posted"] = StudioField("posted", "Проведён", "Boolean")
    if table_part:
        part = next((item for item in entity.table_parts if item.name == table_part), None)
        if part is None:
            raise ValueError(f"{entity.label}: табличная часть «{table_part}» не найдена.")
        result.update((f"row:{item.name}", item) for item in part.fields)
    return result


def movement_compatible(member: StudioRegisterMember, source: StudioField) -> bool:
    if member.value_type == "Ссылка":
        return source.kind == "Ref" and source.target == member.target
    allowed = {
        "Строка": {"String", "Choice"},
        "Целое": {"Integer"},
        "Десятичное": {"Decimal", "Integer"},
        "Дата": {"Date", "DateTime"},
        "Да / нет": {"Boolean"},
    }
    return source.kind in allowed.get(member.value_type, set())


def movement_source(entity: StudioEntity, registers: dict[str, StudioRegister]) -> list[str]:
    if entity.kind != "Документ":
        raise ValueError(f"{entity.label}: движения добавляются к документам.")
    header_dates = {item.name for item in entity.fields if item.kind in ("Date", "DateTime")} | {"date"}
    lines = ["", "    def get_movements(self) -> list[Movement]:", "        movements: list[Movement] = []"]
    for rule in entity.movements:
        register = registers.get(rule.register)
        if register is None:
            raise ValueError(f"{entity.label}: регистр «{rule.register}» не найден.")
        if register.kind == "Сведения" and not rule.income:
            raise ValueError(f"{register.name}: у регистра сведений нет расхода.")
        if rule.period_field and rule.period_field not in header_dates:
            raise ValueError(f"{entity.label}: поле периода «{rule.period_field}» должно быть датой документа.")
        fields = movement_fields(entity, rule.table_part)
        members = {item.name: item for item in register.members}
        if set(rule.mapping) - members.keys():
            raise ValueError(f"{register.name}: обновите соответствия полей регистра.")
        arguments = {"Измерение": [], "Ресурс": []}
        for name, member in members.items():
            source = rule.mapping.get(name)
            if not source and not member.required:
                continue
            column = fields.get(source or "")
            if column is None or not movement_compatible(member, column):
                raise ValueError(f"{register.name}.{name}: выберите совместимое поле документа или строки.")
            origin, _, _ = (source or "").partition(":")
            container = "row" if origin == "row" else "self._data"
            expression = f"{container}.get({column.name!r})"
            if member.value_type == "Дата" and column.kind == "DateTime":
                expression = f"{expression}.date() if {expression} is not None else None"
            arguments[member.kind].append(f"{name!r}: {expression}")
        indent = "        "
        if rule.table_part:
            lines.append(f"        for row in self._table_data.get({rule.table_part!r}, []):")
            indent += "    "
        period_line = (
            [f"{indent}    period=self._data.get({rule.period_field!r}),"]
            if rule.period_field and rule.period_field != "date"
            else []
        )
        lines.extend((
            f"{indent}movements.append(Movement(",
            f"{indent}    {register.name},",
            *period_line,
            f"{indent}    dimensions={{{', '.join(arguments['Измерение'])}}},",
            f"{indent}    resources={{{', '.join(arguments['Ресурс'])}}},",
            f"{indent}    is_income={rule.income!r},",
            f"{indent}))",
        ))
    lines.append("        return movements")
    return lines


def movement_validation_source(
    entity: StudioEntity, registers: dict[str, StudioRegister], imports: set[str],
) -> list[str]:
    rules = [rule for rule in entity.validations if rule.kind == "balance"]
    if not rules:
        return []
    imports.update(("Database", "Movement", "ensure_movement_balances"))
    lines = ["", "    def validate_movements(self, db: Database, movements: list[Movement]) -> None:"]
    for rule in rules:
        register = registers.get(rule.register)
        if (
            entity.kind != "Документ" or register is None or register.kind != "Накопление"
            or not any(m.name == rule.resource and m.kind == "Ресурс" for m in register.members)
            or not any(m.register == rule.register and not m.income and rule.resource in m.mapping
                       for m in entity.movements)
        ):
            raise ValueError(f"{entity.label}: для контроля остатков выберите ресурс расходного движения.")
        lines.append(
            f"        ensure_movement_balances(db, movements, {register.name}, {rule.resource!r}, message={rule.message!r})"
        )
    return lines


_ARITHMETIC_OPS = ("+", "-", "*", "/")
_COMPARE_OPS = ("==", "!=", "<", "<=", ">", ">=")
_TOTAL_OPS = ("sum", "avg", "count", "min", "max")


def _calc_split_target(target: str) -> tuple[str, str]:
    part, sep, col = target.partition(".")
    return (part, col) if sep else ("", target)


def _quantize_expr(expr: str, target_field: StudioField) -> str:
    if target_field.kind == "Integer":
        return f"int({expr})"
    scale = max(0, target_field.scale)
    if scale == 0:
        return f"({expr}).quantize(_Dec('1'), rounding=ROUND_HALF_UP)"
    return f"({expr}).quantize(_Dec('0.' + '0' * {scale}), rounding=ROUND_HALF_UP)"


def calculations_and_validations_source(
    entity: StudioEntity,
    entities: dict[str, StudioEntity],
    registers: dict[str, StudioRegister],
    imports: set[str],
) -> tuple[list[str], list[str]]:
    """Generate on_validate and before_save method lines from visual calculation and validation rules."""
    if not entity.calculations and not entity.validations:
        return [], []
    header_fields = {f.name: f for f in entity.fields}
    if entity.kind == "Документ":
        header_fields.setdefault("date", StudioField("date", "Дата", "DateTime"))
        header_fields.setdefault("number", StudioField("number", "Номер", "String"))
        header_fields.setdefault("posted", StudioField("posted", "Проведён", "Boolean"))
    part_fields = {p.name: {f.name: f for f in p.fields} for p in entity.table_parts}
    part_labels = {p.name: p.label for p in entity.table_parts}

    validate_body: list[str] = []
    before_body: list[str] = []
    needs_decimal = False

    def numeric_operand(expr_name: str, container: str, fields_map: dict[str, StudioField], label: str) -> str:
        if expr_name in fields_map:
            f_def = fields_map[expr_name]
            if f_def.kind not in ("Integer", "Decimal"):
                raise ValueError(f"{entity.label}: поле «{f_def.label}» в {label} должно быть числовым.")
            return f"_Dec(str({container}.get({expr_name!r}) or 0))"
        try:
            num = Decimal(expr_name.strip())
            if not num.is_finite():
                raise ValueError
        except (InvalidOperation, ValueError) as exc:
            raise ValueError(f"{entity.label}: некорректный операнд «{expr_name}» в {label}.") from exc
        return f"_Dec({str(num)!r})"

    # 1. Validations
    for idx, rule in enumerate(entity.validations):
        msg = rule.message.strip()
        if rule.kind == "balance":
            continue
        if rule.kind == "overlap":
            key, start, end = (header_fields.get(name) for name in (rule.target, rule.column, rule.other))
            if (
                key is None or start is None or end is None or rule.column == rule.other
                or key.name in (start.name, end.name)
                or start.kind not in ("Date", "DateTime", "Time") or end.kind != start.kind
            ):
                raise ValueError(f"{entity.label}: выберите ключ и два разных поля даты или времени одного типа.")
            before_body.append(
                f"        db.ensure_no_overlap(self, {key.name!r}, {start.name!r}, {end.name!r}, message={msg!r})"
            )
        elif rule.kind == "parent_date":
            ref = header_fields.get(rule.column)
            parent = entities.get(ref.target) if ref is not None and ref.kind == "Ref" else None
            if (
                rule.operator not in ("<=", ">=") or parent is None
                or rule.target not in {item.name for item in studio_date_fields(entity)}
                or rule.other not in {item.name for item in studio_date_fields(parent)}
            ):
                raise ValueError(f"{entity.label}: выберите ссылку, даты дочерней и родительской записей и условие.")
            before_body.append(
                f"        db.ensure_parent_date(self, {rule.column!r}, {rule.target!r}, {rule.other!r}, "
                f"no_later={rule.operator == '<='!r}, message={msg!r})"
            )
        elif rule.kind == "require_rows":
            if rule.target not in part_fields:
                raise ValueError(f"{entity.label}: табличная часть «{rule.target}» не найдена в проверке.")
            err = msg or f"Добавьте хотя бы одну строку в «{part_labels[rule.target]}»."
            validate_body.extend((
                f"        if not self._table_data.get({rule.target!r}):",
                f"            errors.append({err!r})",
            ))
        elif rule.kind == "unique_rows":
            if rule.target not in part_fields or rule.column not in part_fields[rule.target]:
                raise ValueError(f"{entity.label}: проверьте таблицу и колонку для проверки уникальности.")
            col_label = part_fields[rule.target][rule.column].label
            err = msg or f"В таблице «{part_labels[rule.target]}» повторяется «{col_label}»."
            seen_var = f"_seen_{idx}"
            validate_body.extend((
                f"        {seen_var}: set[object] = set()",
                f"        for _row in self._table_data.get({rule.target!r}, []):",
                f"            _val = _row.get({rule.column!r})",
                "            if _val not in (None, ''):",
                f"                if _val in {seen_var}:",
                f"                    errors.append({err!r})",
                "                    break",
                f"                {seen_var}.add(_val)",
            ))
        elif rule.kind == "compare":
            if rule.operator not in _COMPARE_OPS:
                raise ValueError(f"{entity.label}: неизвестный оператор сравнения «{rule.operator}».")
            left_field = header_fields.get(rule.target)
            if left_field is None:
                raise ValueError(f"{entity.label}: поле «{rule.target}» для проверки не найдено.")
            err = msg or f"Проверьте значение поля «{left_field.label}»."
            other = rule.other.strip()
            if "." in other:
                ref_name, _, remote_name = other.partition(".")
                ref_field = header_fields.get(ref_name)
                if ref_field is None or ref_field.kind != "Ref":
                    raise ValueError(f"{entity.label}: поле «{ref_name}» должно быть ссылкой.")
                target_ent = entities.get(ref_field.target)
                if target_ent is None or remote_name not in _target_field_names(target_ent):
                    raise ValueError(f"{entity.label}: поле «{remote_name}» не найдено в «{ref_field.target}».")
                imports.add("Database")
                before_body.extend((
                    f"        _ref_id_{idx} = self._data.get({ref_name!r})",
                    f"        if _ref_id_{idx} is not None:",
                    f"            _ref_obj_{idx} = db.get({ref_field.target}, _ref_id_{idx})",
                    f"            _lval_{idx} = self._data.get({rule.target!r})",
                    f"            _rval_{idx} = _ref_obj_{idx}._data.get({remote_name!r}) if _ref_obj_{idx} is not None else None",
                    f"            if _lval_{idx} is not None and _rval_{idx} is not None:",
                    f"                if hasattr(_lval_{idx}, 'date') != hasattr(_rval_{idx}, 'date'):",
                    f"                    _lcmp_{idx} = _lval_{idx}.date() if hasattr(_lval_{idx}, 'date') else _lval_{idx}",
                    f"                    _rcmp_{idx} = _rval_{idx}.date() if hasattr(_rval_{idx}, 'date') else _rval_{idx}",
                    "                else:",
                    f"                    _lcmp_{idx}, _rcmp_{idx} = _lval_{idx}, _rval_{idx}",
                    f"                if not (_lcmp_{idx} {rule.operator} _rcmp_{idx}):",
                    f"                    raise ValueError({err!r})",
                ))
            elif other in header_fields:
                right_field = header_fields[other]
                same_date = left_field.kind in ("Date", "DateTime") and right_field.kind in ("Date", "DateTime")
                same_num = left_field.kind in ("Integer", "Decimal") and right_field.kind in ("Integer", "Decimal")
                if left_field.kind != right_field.kind and not same_date and not same_num:
                    raise ValueError(f"{entity.label}: сравниваемые поля «{left_field.label}» и «{right_field.label}» несовместимы.")
                validate_body.extend((
                    f"        _lv_{idx} = self._data.get({rule.target!r})",
                    f"        _rv_{idx} = self._data.get({other!r})",
                    f"        if _lv_{idx} is not None and _rv_{idx} is not None:",
                    f"            if hasattr(_lv_{idx}, 'date') != hasattr(_rv_{idx}, 'date'):",
                    f"                _lc_{idx} = _lv_{idx}.date() if hasattr(_lv_{idx}, 'date') else _lv_{idx}",
                    f"                _rc_{idx} = _rv_{idx}.date() if hasattr(_rv_{idx}, 'date') else _rv_{idx}",
                    "            else:",
                    f"                _lc_{idx}, _rc_{idx} = _lv_{idx}, _rv_{idx}",
                    f"            if not (_lc_{idx} {rule.operator} _rc_{idx}):",
                    f"                errors.append({err!r})",
                ))
            else:
                if left_field.kind == "Integer":
                    try:
                        lit: object = int(other)
                    except ValueError as exc:
                        raise ValueError(f"{entity.label}: укажите целое число для сравнения с «{left_field.label}».") from exc
                    lit_expr = repr(lit)
                elif left_field.kind == "Decimal":
                    try:
                        dec = Decimal(other)
                        if not dec.is_finite():
                            raise ValueError
                    except (InvalidOperation, ValueError) as exc:
                        raise ValueError(f"{entity.label}: укажите число для сравнения с «{left_field.label}».") from exc
                    imports.add("DecimalValue")
                    lit_expr = f"DecimalValue({other!r})"
                elif left_field.kind in ("Date", "DateTime"):
                    imports.add("datetime")
                    try:
                        if left_field.kind == "Date":
                            datetime.date.fromisoformat(other)
                            lit_expr = f"datetime.date.fromisoformat({other!r})"
                        else:
                            datetime.datetime.fromisoformat(other)
                            lit_expr = f"datetime.datetime.fromisoformat({other!r})"
                    except ValueError as exc:
                        raise ValueError(f"{entity.label}: укажите дату в формате ISO (ГГГГ-ММ-ДД).") from exc
                else:
                    lit_expr = repr(other)
                validate_body.extend((
                    f"        _lv_{idx} = self._data.get({rule.target!r})",
                    f"        if _lv_{idx} is not None and not (_lv_{idx} {rule.operator} {lit_expr}):",
                    f"            errors.append({err!r})",
                ))
        else:
            raise ValueError(f"{entity.label}: неизвестный тип проверки «{rule.kind}».")

    # 2. Calculations ordered: lookup -> row_formula -> table_total -> header_formula
    order_rank = {"lookup": 0, "row_formula": 1, "table_total": 2, "header_formula": 3}
    ordered_calcs = sorted(
        (rule for rule in entity.calculations if rule.kind != "parent_rollup"),
        key=lambda c: order_rank.get(c.kind, 9),
    )
    calc_lines: list[str] = []
    for idx, calc in enumerate(ordered_calcs):
        if calc.kind == "lookup":
            reg = registers.get(calc.register)
            if reg is None or reg.kind != "Сведения":
                raise ValueError(f"{entity.label}: для подстановки выберите регистр сведений.")
            res_member = next((m for m in reg.members if m.kind == "Ресурс" and m.name == calc.resource), None)
            if res_member is None:
                raise ValueError(f"{entity.label}: ресурс «{calc.resource}» не найден в регистре «{reg.name}».")
            part_name, col_name = _calc_split_target(calc.target)
            if part_name:
                if part_name not in part_fields or col_name not in part_fields[part_name]:
                    raise ValueError(f"{entity.label}: целевая колонка «{calc.target}» не найдена.")
                target_field = part_fields[part_name][col_name]
                container = "row"
                fields_scope = movement_fields(entity, part_name)
            else:
                if col_name not in header_fields:
                    raise ValueError(f"{entity.label}: целевое поле «{col_name}» не найдено.")
                target_field = header_fields[col_name]
                container = "self._data"
                fields_scope = movement_fields(entity, "")
            dim_members = {m.name: m for m in reg.members if m.kind == "Измерение"}
            if set(calc.dimension_map) - dim_members.keys():
                raise ValueError(f"{entity.label}: обновите сопоставление измерений для «{reg.name}».")
            req_checks: list[str] = []
            kw_parts: list[str] = []
            for d_name, d_member in dim_members.items():
                src = calc.dimension_map.get(d_name, "")
                if not src and not d_member.required:
                    continue
                col_def = fields_scope.get(src)
                if col_def is None or not movement_compatible(d_member, col_def):
                    raise ValueError(f"{entity.label}: выберите совместимое поле для измерения «{d_member.label}».")
                origin, _, f_name = src.partition(":")
                src_cont = "row" if origin == "row" else "self._data"
                expr = f"{src_cont}.get({f_name!r})"
                if d_member.value_type == "Дата" and col_def.kind == "DateTime":
                    expr = f"({expr}.date() if {expr} is not None else None)"
                kw_parts.append(f"{d_name}={expr}")
                if d_member.required:
                    req_checks.append(f"{src_cont}.get({f_name!r}) is not None")
            on_date_arg = ""
            if calc.date_field:
                d_field = header_fields.get(calc.date_field)
                if d_field is None or d_field.kind not in ("Date", "DateTime"):
                    raise ValueError(f"{entity.label}: поле даты «{calc.date_field}» не найдено.")
                on_date_arg = f"on_date=self._data.get({calc.date_field!r}), "
            imports.update(("Database", "get_latest"))
            if target_field.kind == "Decimal":
                needs_decimal = True
                val_expr = f"_Dec(str(_rec[{calc.resource!r}]))"
            elif target_field.kind == "Integer":
                val_expr = f"int(_rec[{calc.resource!r}])"
            else:
                val_expr = f"_rec[{calc.resource!r}]"
            cond_empty = f"if {container}.get({col_name!r}) in (None, '', 0):" if calc.only_if_empty else ""
            dim_guard = " and ".join(req_checks) if req_checks else "True"
            kw_args = ", ".join(kw_parts)
            if part_name:
                calc_lines.append(f"        for row in self._table_data.get({part_name!r}, []):")
                indent = "            "
            else:
                indent = "        "
            if cond_empty:
                calc_lines.append(f"{indent}{cond_empty}")
                indent += "    "
            calc_lines.append(f"{indent}if {dim_guard}:")
            date_kw = (", " + on_date_arg.rstrip(", ")) if on_date_arg else ""
            dim_kw = (", " + kw_args) if kw_args else ""
            calc_lines.append(f"{indent}    _rec = get_latest(db, {reg.name}{date_kw}{dim_kw})")
            calc_lines.extend((
                f"{indent}    if _rec is not None and _rec.get({calc.resource!r}) is not None:",
                f"{indent}        {container}[{col_name!r}] = {val_expr}",
            ))
        elif calc.kind == "row_formula":
            part_name, col_name = _calc_split_target(calc.target)
            part_name = part_name or calc.source_part
            if part_name not in part_fields or col_name not in part_fields[part_name]:
                raise ValueError(f"{entity.label}: целевая колонка «{calc.target}» не найдена.")
            cols_map = part_fields[part_name]
            target_field = cols_map[col_name]
            if target_field.kind not in ("Integer", "Decimal") or calc.operator not in _ARITHMETIC_OPS:
                raise ValueError(f"{entity.label}: проверьте формулу для «{calc.target}».")
            needs_decimal = True
            imports.add("Database")
            l_expr = numeric_operand(calc.left, "row", cols_map, f"«{target_field.label}»")
            r_expr = numeric_operand(calc.right, "row", cols_map, f"«{target_field.label}»")
            calc_lines.extend((
                f"        for row in self._table_data.get({part_name!r}, []):",
                f"            _lhs = {l_expr}",
                f"            _rhs = {r_expr}",
            ))
            if calc.operator == "/":
                calc_lines.extend((
                    "            if _rhs == 0:",
                    f"                raise ValueError({f'Деление на ноль при расчёте «{target_field.label}».'!r})",
                ))
            calc_lines.append(f"            row[{col_name!r}] = {_quantize_expr(f'_lhs {calc.operator} _rhs', target_field)}")
        elif calc.kind == "table_total":
            if calc.target not in header_fields or calc.source_part not in part_fields:
                raise ValueError(f"{entity.label}: проверьте цель и таблицу для итога «{calc.target}».")
            target_field = header_fields[calc.target]
            if target_field.kind not in ("Integer", "Decimal") or calc.operator not in _TOTAL_OPS:
                raise ValueError(f"{entity.label}: проверьте операцию итога для «{target_field.label}».")
            imports.add("Database")
            rows_var = f"_rows_{idx}"
            calc_lines.append(f"        {rows_var} = self._table_data.get({calc.source_part!r}, [])")
            if calc.operator == "count":
                val_expr = f"len({rows_var})" if target_field.kind == "Integer" else f"_Dec(len({rows_var}))"
                if target_field.kind == "Decimal":
                    needs_decimal = True
                calc_lines.append(f"        self._data[{calc.target!r}] = {val_expr}")
            else:
                cols_map = part_fields[calc.source_part]
                if calc.left not in cols_map or cols_map[calc.left].kind not in ("Integer", "Decimal"):
                    raise ValueError(f"{entity.label}: выберите числовую колонку для итога «{target_field.label}».")
                needs_decimal = True
                vals_var = f"_vals_{idx}"
                calc_lines.append(
                    f"        {vals_var} = [_Dec(str(r.get({calc.left!r}))) for r in {rows_var} if r.get({calc.left!r}) is not None]"
                )
                if calc.operator == "sum":
                    res_expr = f"sum({vals_var}, _Dec('0'))"
                elif calc.operator == "avg":
                    res_expr = f"(sum({vals_var}, _Dec('0')) / len({vals_var}) if {vals_var} else _Dec('0'))"
                elif calc.operator == "min":
                    res_expr = f"(min({vals_var}) if {vals_var} else _Dec('0'))"
                else:
                    res_expr = f"(max({vals_var}) if {vals_var} else _Dec('0'))"
                calc_lines.append(f"        self._data[{calc.target!r}] = {_quantize_expr(res_expr, target_field)}")
        elif calc.kind == "header_formula":
            if calc.target not in header_fields:
                raise ValueError(f"{entity.label}: целевое поле «{calc.target}» не найдено.")
            target_field = header_fields[calc.target]
            if target_field.kind not in ("Integer", "Decimal") or calc.operator not in _ARITHMETIC_OPS:
                raise ValueError(f"{entity.label}: проверьте формулу для «{target_field.label}».")
            needs_decimal = True
            imports.add("Database")
            l_expr = numeric_operand(calc.left, "self._data", header_fields, f"«{target_field.label}»")
            r_expr = numeric_operand(calc.right, "self._data", header_fields, f"«{target_field.label}»")
            calc_lines.extend((
                f"        _lhs_{idx} = {l_expr}",
                f"        _rhs_{idx} = {r_expr}",
            ))
            if calc.operator == "/":
                calc_lines.extend((
                    f"        if _rhs_{idx} == 0:",
                    f"            raise ValueError({f'Деление на ноль при расчёте «{target_field.label}».'!r})",
                ))
            calc_lines.append(
                f"        self._data[{calc.target!r}] = {_quantize_expr(f'_lhs_{idx} {calc.operator} _rhs_{idx}', target_field)}"
            )
        else:
            raise ValueError(f"{entity.label}: неизвестный тип вычисления «{calc.kind}».")

    on_validate_lines: list[str] = []
    if validate_body:
        on_validate_lines = ["", "    def on_validate(self) -> list[str]:", "        errors: list[str] = []", *validate_body, "        return errors"]

    before_save_lines: list[str] = []
    combined_before = [*calc_lines, *before_body]
    if combined_before:
        imports.add("Database")
        header = ["", "    def before_save(self, db: Database) -> None:"]
        if needs_decimal:
            header.append("        from decimal import Decimal as _Dec, ROUND_HALF_UP")
        before_save_lines = [*header, *combined_before]

    return on_validate_lines, before_save_lines
