"""Field declarations, form presets and layout generation for Studio."""

from __future__ import annotations

import ast
import datetime
from collections.abc import Container
from decimal import Decimal, InvalidOperation

from .studio_schema import (
    FIELD_TYPES,
    FORM_BUILTIN_BUTTONS,
    FORM_LABEL_STYLES,
    FORM_NODE_KINDS,
    StudioEntity,
    StudioField,
    StudioFormConfig,
    StudioFormNode,
    _target_field_names,
    identifier,
    parse_choice_options,
)


def _format_call(
    prefix: str, args: list[str], *, indent: str = "    ", max_line: int = 100, inline_count: int = 0,
) -> str:
    """Format a Python call on one line when compact, or cleanly wrapped across lines."""
    single = f"{prefix}({', '.join(args)})"
    if len(indent) + len(single) <= max_line and "\n" not in single:
        return single
    inner_indent = indent + "    "
    head = args[:inline_count] if inline_count and len(args) > inline_count else []
    tail = args[len(head):]
    if head and len(indent) + len(prefix) + 2 + sum(len(a) + 2 for a in head) <= max_line:
        lines: list[str] = [f"{prefix}({', '.join(head)},"]
    else:
        lines = [f"{prefix}("]
        tail = args
    current = inner_indent
    for idx, arg in enumerate(tail):
        sep = ", " if current != inner_indent else ""
        candidate = current + sep + arg
        if current != inner_indent and len(candidate) + 1 > max_line:
            lines.append(current + ",")
            current = inner_indent + arg
        else:
            current = candidate
        if idx == len(tail) - 1:
            lines.append(current + ",")
    lines.append(f"{indent})")
    return "\n".join(lines)


def field_source(
    item: StudioField,
    owner: str,
    names: Container[str],
    imports: set[str],
    *,
    entities: dict[str, StudioEntity] | None = None,
    siblings: list[StudioField] | None = None,
    indent: str = "    ",
) -> str:
    if item.kind not in FIELD_TYPES or not item.label.strip():
        raise ValueError(f"{owner}.{item.name}: проверьте тип и подпись.")
    if item.choice_filter and (item.kind != "Ref" or not isinstance(item.choice_filter, dict)
                              or not all(isinstance(name, str) and identifier(name)
                                         for pair in item.choice_filter.items() for name in pair)):
        raise ValueError(f"{owner}.{item.name}: проверьте соответствие полей choice_filter.")
    imports.add(item.kind)
    args = [repr(item.label)]
    if item.kind == "Ref":
        if item.target not in names:
            raise ValueError(f"{owner}.{item.name}: выберите объект для ссылки.")
        args.insert(0, repr(item.target))
        target_entity = entities.get(item.target) if entities else None
        if item.representation_field.strip():
            rep = item.representation_field.strip()
            if not identifier(rep):
                raise ValueError(f"{owner}.{item.name}: проверьте поле представления «{rep}».")
            if target_entity is not None and rep not in _target_field_names(target_entity):
                raise ValueError(f"{owner}.{item.name}: поле «{rep}» отсутствует в объекте «{item.target}».")
            args.append(f"representation_field={rep!r}")
        if item.auto_fill.strip():
            af = item.auto_fill.strip()
            if not identifier(af) or af == item.name:
                raise ValueError(f"{owner}.{item.name}: проверьте поле автоподстановки «{af}».")
            if target_entity is not None and af not in _target_field_names(target_entity):
                raise ValueError(f"{owner}.{item.name}: поле автоподстановки «{af}» отсутствует в «{item.target}».")
            if siblings is not None and not any(sibling.name == af for sibling in siblings):
                raise ValueError(f"{owner}.{item.name}: добавьте поле «{af}» для автоподстановки в {owner}.")
            args.append(f"auto_fill={af!r}")
        if item.related_list:
            args.append(f"related_list={item.related_list!r}")
        if item.choice_filter:
            args.append(f"choice_filter={item.choice_filter!r}")
        if item.create_from.strip():
            args.append(f"create_from={item.create_from.strip()!r}")
            if item.basis_fields:
                args.append(f"basis_fields={item.basis_fields!r}")
            if item.basis_tables:
                args.append(f"basis_tables={item.basis_tables!r}")
        if item.cascade:
            args.append('on_delete="CASCADE"')
    if item.kind == "String":
        if item.multiline:
            args.append("multiline=True")
        if item.placeholder.strip():
            args.append(f"placeholder={item.placeholder.strip()!r}")
        if item.max_length is not None:
            if isinstance(item.max_length, bool) or not isinstance(item.max_length, int) or item.max_length < 1:
                raise ValueError(f"{owner}.{item.name}: длина строки должна быть положительным целым числом.")
            args.append(f"max_length={item.max_length}")
    if item.kind == "Integer":
        lo: int | None = None
        hi: int | None = None
        if item.min_value.strip():
            try:
                lo = int(item.min_value.strip())
            except ValueError as exc:
                raise ValueError(f"{owner}.{item.name}: укажите целое минимальное значение.") from exc
            args.append(f"min_value={lo}")
        if item.max_value.strip():
            try:
                hi = int(item.max_value.strip())
            except ValueError as exc:
                raise ValueError(f"{owner}.{item.name}: укажите целое максимальное значение.") from exc
            args.append(f"max_value={hi}")
        if lo is not None and hi is not None and lo > hi:
            raise ValueError(f"{owner}.{item.name}: минимум не может превышать максимум.")
    if item.kind == "Decimal":
        if (
            isinstance(item.precision, bool) or not isinstance(item.precision, int) or item.precision < 1
            or isinstance(item.scale, bool) or not isinstance(item.scale, int)
            or item.scale < 0 or item.scale > item.precision
        ):
            raise ValueError(f"{owner}.{item.name}: проверьте точность и число знаков после запятой.")
        if item.precision != 10:
            args.append(f"precision={item.precision}")
        if item.scale != 2:
            args.append(f"scale={item.scale}")
        min_dec: Decimal | None = None
        max_dec: Decimal | None = None
        if item.min_value.strip():
            raw_min = item.min_value.strip()
            try:
                min_dec = Decimal(raw_min)
                if not min_dec.is_finite():
                    raise ValueError
            except (InvalidOperation, ValueError) as exc:
                raise ValueError(f"{owner}.{item.name}: некорректное минимальное десятичное число.") from exc
            imports.add("DecimalValue")
            args.append(f"min_value=DecimalValue({raw_min!r})")
        if item.max_value.strip():
            raw_max = item.max_value.strip()
            try:
                max_dec = Decimal(raw_max)
                if not max_dec.is_finite():
                    raise ValueError
            except (InvalidOperation, ValueError) as exc:
                raise ValueError(f"{owner}.{item.name}: некорректное максимальное десятичное число.") from exc
            imports.add("DecimalValue")
            args.append(f"max_value=DecimalValue({raw_max!r})")
        if min_dec is not None and max_dec is not None and min_dec > max_dec:
            raise ValueError(f"{owner}.{item.name}: минимум не может превышать максимум.")
        if item.currency.strip():
            args.append(f"currency={item.currency.strip()!r}")
    if item.kind == "Choice":
        choice_pairs = parse_choice_options(item.choices, strict_owner=f"{owner}.{item.name}")
        choice_codes = [code_s for code_s, _ in choice_pairs]
        if item.default:
            chosen = [p.strip() for p in item.default.split("|") if p.strip()] if item.multi else [item.default]
            if not chosen or not set(chosen).issubset(choice_codes):
                raise ValueError(f"{owner}.{item.name}: значение по умолчанию должно входить в список вариантов.")
        args.extend((f"choices={choice_pairs!r}", f"multi={item.multi!r}"))
    if not item.visible:
        args.append("visible=False")
    for option in ("required", "read_only", "indexed", "unique"):
        if getattr(item, option):
            args.append(f"{option}=True")
    if item.default:
        default = item.default
        if item.kind == "Date" and default.strip().casefold() == "today":
            imports.add("datetime")
            args.append("default=datetime.date.today")
            default = None
        elif item.kind == "DateTime" and default.strip().casefold() == "now":
            imports.add("datetime")
            args.append("default=datetime.datetime.now")
            default = None
        elif item.kind == "Time" and default.strip().casefold() == "now":
            imports.add("datetime")
            args.append("default=lambda: datetime.datetime.now().time().replace(second=0, microsecond=0)")
            default = None
        else:
            temporal_type = {"Date": datetime.date, "DateTime": datetime.datetime, "Time": datetime.time}.get(item.kind)
            if temporal_type is not None:
                try:
                    temporal_type.fromisoformat(default)
                except ValueError as exc:
                    raise ValueError(f"{owner}.{item.name}: используйте формат ISO.") from exc
                imports.add("datetime")
                args.append(f"default=datetime.{temporal_type.__name__}.fromisoformat({default!r})")
                default = None
            elif item.kind == "Decimal":
                try:
                    if not Decimal(default).is_finite():
                        raise ValueError
                except (InvalidOperation, ValueError) as exc:
                    raise ValueError(f"{owner}.{item.name}: укажите десятичное число.") from exc
                imports.add("DecimalValue")
                args.append(f"default=DecimalValue({default!r})")
                default = None
        if default is not None and item.kind not in ("String", "Choice", "Date", "DateTime", "Time", "Decimal"):
            try:
                default = ast.literal_eval(default)
            except (ValueError, SyntaxError) as exc:
                raise ValueError(f"{owner}.{item.name}: некорректное значение по умолчанию.") from exc
            expected_type = bool if item.kind == "Boolean" else int
            if type(default) is not expected_type:
                raise ValueError(f"{owner}.{item.name}: проверьте тип значения по умолчанию.")
        if default is not None:
            args.append(f"default={default!r}")
    inline = 2 if item.kind == "Ref" else 1
    return _format_call(f"{item.name}: {item.kind} = {item.kind}", args, indent=indent, inline_count=inline)


def default_form_for_entity(entity: StudioEntity, preset: str = "standard") -> StudioFormConfig:
    """Build an initial StudioFormConfig from an entity's fields and table parts."""
    visible_fields = [f for f in entity.fields if f.visible]
    items: list[StudioFormNode] = []

    if preset == "compact" or (preset == "two_column" and entity.kind == "Документ"):
        if entity.kind == "Документ":
            items.append(StudioFormNode(
                "row",
                children=[
                    StudioFormNode("field", target="number", stretch=1),
                    StudioFormNode("field", target="date", stretch=1),
                    StudioFormNode("field", target="posted", stretch=0),
                ],
            ))
    elif entity.kind == "Документ":
        items.append(StudioFormNode(
            "row",
            children=[
                StudioFormNode("field", target="number", stretch=1),
                StudioFormNode("field", target="date", stretch=1),
                StudioFormNode("field", target="posted", stretch=0),
            ],
        ))

    if preset == "two_column":
        row_buf: list[StudioFormNode] = []
        for f in visible_fields:
            if f.multiline:
                if row_buf:
                    items.append(StudioFormNode("row", children=row_buf))
                    row_buf = []
                items.append(StudioFormNode("field", target=f.name))
            else:
                row_buf.append(StudioFormNode("field", target=f.name, stretch=1))
                if len(row_buf) == 2:
                    items.append(StudioFormNode("row", children=row_buf))
                    row_buf = []
        if row_buf:
            items.append(StudioFormNode("row", children=row_buf))
        if entity.table_parts:
            tabs = [
                StudioFormNode("tab", title=part.label or part.name, children=[StudioFormNode("table", target=part.name)])
                for part in entity.table_parts
            ]
            items.append(StudioFormNode("tabs", children=tabs))
        return StudioFormConfig(enabled=True, items=items)

    # "standard" or "compact": respect existing form_tab / form_group settings
    root_groups: dict[str, list[StudioFormNode]] = {}
    tab_groups: dict[str, dict[str, list[StudioFormNode]]] = {}
    for f in visible_fields:
        node = StudioFormNode("field", target=f.name)
        t = f.form_tab.strip()
        g = f.form_group.strip()
        if t:
            tab_groups.setdefault(t, {}).setdefault(g, []).append(node)
        else:
            root_groups.setdefault(g, []).append(node)

    for grp, nodes in root_groups.items():
        if grp:
            items.append(StudioFormNode("group", title=grp, children=nodes))
        else:
            items.extend(nodes)

    tab_tables: dict[str, list[StudioFormNode]] = {}
    inline_tables: list[StudioFormNode] = []
    for part in entity.table_parts:
        t_node = StudioFormNode("table", target=part.name)
        t = part.form_tab.strip()
        if t or (preset == "compact" and len(entity.table_parts) >= 1):
            tab_tables.setdefault(t or part.label or part.name, []).append(t_node)
        else:
            inline_tables.append(t_node)

    items.extend(inline_tables)
    all_tab_names = list(dict.fromkeys([*tab_groups.keys(), *tab_tables.keys()]))
    if all_tab_names:
        tabs_nodes: list[StudioFormNode] = []
        for tab_name in all_tab_names:
            children: list[StudioFormNode] = []
            for grp, nodes in tab_groups.get(tab_name, {}).items():
                if grp:
                    children.append(StudioFormNode("group", title=grp, children=nodes))
                else:
                    children.extend(nodes)
            children.extend(tab_tables.get(tab_name, []))
            tabs_nodes.append(StudioFormNode("tab", title=tab_name, children=children))
        items.append(StudioFormNode("tabs", children=tabs_nodes))

    return StudioFormConfig(enabled=True, items=items)


def _iter_form_nodes(nodes: list[StudioFormNode]) -> list[StudioFormNode]:
    out: list[StudioFormNode] = []
    for node in nodes:
        out.append(node)
        out.extend(_iter_form_nodes(node.children))
    return out


def _rename_form_field(nodes: list[StudioFormNode], old: str, new: str) -> None:
    for node in _iter_form_nodes(nodes):
        if node.kind == "field" and node.target == old:
            node.target = new
        if node.visibility_field == old:
            node.visibility_field = new


def _rename_form_table(nodes: list[StudioFormNode], old: str, new: str) -> None:
    for node in _iter_form_nodes(nodes):
        if node.kind == "table" and node.target == old:
            node.target = new


def form_source(
    entity: StudioEntity,
    imports: set[str],
    *,
    indent: str = "    ",
    attr_name: str = "__form__",
) -> list[str]:
    """Serialize entity.form into declarative Form(...) Python source lines."""
    cfg = entity.form
    if cfg is None or not cfg.enabled:
        return []
    known_fields = _target_field_names(entity)
    fields_by_name = {f.name: f for f in entity.fields}
    known_tables = {part.name for part in entity.table_parts}
    known_commands = set(entity.commands) | set(FORM_BUILTIN_BUTTONS)

    def render_node(node: StudioFormNode, pad: str) -> str:
        if node.kind not in FORM_NODE_KINDS:
            raise ValueError(f"{entity.label}: неизвестный элемент формы «{node.kind}».")
        if node.kind == "field":
            if node.target not in known_fields:
                raise ValueError(f"{entity.label}: поле «{node.target}» на форме не найдено.")
            imports.add("FormField")
            args = [repr(node.target)]
            if node.label.strip():
                args.append(f"label={node.label.strip()!r}")
            if node.placeholder.strip():
                args.append(f"placeholder={node.placeholder.strip()!r}")
            if node.read_only is not None:
                args.append(f"read_only={node.read_only!r}")
            if node.stretch != 1:
                args.append(f"stretch={node.stretch}")
            if node.min_width > 0:
                args.append(f"min_width={node.min_width}")
            if node.visibility_field:
                ctrl = fields_by_name.get(node.visibility_field)
                if ctrl is None or ctrl.name == node.target:
                    raise ValueError(f"{entity.label}: проверьте условие видимости поля формы «{node.target}».")
                if ctrl.kind == "Boolean":
                    valid = isinstance(node.visibility_value, bool)
                else:
                    choice_codes = [code for code, _ in parse_choice_options(ctrl.choices)]
                    valid = (
                        ctrl.kind == "Choice"
                        and not ctrl.multi
                        and isinstance(node.visibility_value, str)
                        and node.visibility_value in choice_codes
                    )
                if not valid:
                    raise ValueError(f"{entity.label}: недопустимое условие видимости на форме для «{node.target}».")
                args.append(f"visible_when=({node.visibility_field!r}, {node.visibility_value!r})")
            return f"{pad}FormField({', '.join(args)})"

        if node.kind == "table":
            if node.target not in known_tables:
                raise ValueError(f"{entity.label}: табличная часть «{node.target}» на форме не найдена.")
            imports.add("FormTable")
            args = [repr(node.target)]
            if node.title.strip():
                args.append(f"title={node.title.strip()!r}")
            if node.min_height > 0:
                args.append(f"min_height={node.min_height}")
            if node.read_only:
                args.append("read_only=True")
            return f"{pad}FormTable({', '.join(args)})"

        if node.kind == "button":
            if node.target not in known_commands:
                raise ValueError(f"{entity.label}: кнопка формы ссылается на неизвестное действие «{node.target}».")
            imports.add("FormButton")
            args = [repr(node.target)]
            if node.label.strip():
                args.append(f"label={node.label.strip()!r}")
            if node.primary:
                args.append("primary=True")
            return f"{pad}FormButton({', '.join(args)})"

        if node.kind == "label":
            imports.add("FormLabel")
            style = node.style if node.style in FORM_LABEL_STYLES else "normal"
            args = [repr(node.title or node.label)]
            if style != "normal":
                args.append(f"style={style!r}")
            return f"{pad}FormLabel({', '.join(args)})"

        if node.kind == "divider":
            imports.add("FormDivider")
            return f"{pad}FormDivider()"

        if node.kind == "row":
            imports.add("FormRow")
            child_pad = pad + "    "
            inner = [render_node(ch, child_pad) for ch in node.children]
            kw = [f"spacing={node.spacing}"] if node.spacing != 12 else []
            if not inner and not kw:
                return f"{pad}FormRow()"
            lines = [f"{pad}FormRow("]
            lines.extend(f"{line}," for line in inner)
            lines.extend(f"{child_pad}{k}," for k in kw)
            lines.append(f"{pad})")
            return "\n".join(lines)

        if node.kind == "column":
            imports.add("FormColumn")
            child_pad = pad + "    "
            inner = [render_node(ch, child_pad) for ch in node.children]
            kw = []
            if node.stretch != 1:
                kw.append(f"stretch={node.stretch}")
            if node.spacing != 8:
                kw.append(f"spacing={node.spacing}")
            lines = [f"{pad}FormColumn("]
            lines.extend(f"{line}," for line in inner)
            lines.extend(f"{child_pad}{k}," for k in kw)
            lines.append(f"{pad})")
            return "\n".join(lines)

        if node.kind == "group":
            imports.add("FormGroup")
            child_pad = pad + "    "
            inner = [render_node(ch, child_pad) for ch in node.children]
            kw = []
            if node.collapsible:
                kw.append("collapsible=True")
            if node.collapsed:
                kw.append("collapsed=True")
            lines = [f"{pad}FormGroup({node.title!r},"]
            lines.extend(f"{line}," for line in inner)
            lines.extend(f"{child_pad}{k}," for k in kw)
            lines.append(f"{pad})")
            return "\n".join(lines)

        if node.kind == "tab":
            imports.add("FormTab")
            child_pad = pad + "    "
            inner = [render_node(ch, child_pad) for ch in node.children]
            lines = [f"{pad}FormTab({(node.title or 'Вкладка')!r},"]
            lines.extend(f"{line}," for line in inner)
            lines.append(f"{pad})")
            return "\n".join(lines)

        if node.kind == "tabs":
            if any(ch.kind != "tab" for ch in node.children):
                raise ValueError(f"{entity.label}: контейнер вкладок может содержать только вкладки (FormTab).")
            imports.add("FormTabs")
            child_pad = pad + "    "
            inner = [render_node(ch, child_pad) for ch in node.children]
            lines = [f"{pad}FormTabs("]
            lines.extend(f"{line}," for line in inner)
            lines.append(f"{pad})")
            return "\n".join(lines)

        raise ValueError(f"{entity.label}: неизвестный элемент формы «{node.kind}».")

    imports.add("Form")
    child_pad = indent + "    "
    rendered_children = [render_node(item, child_pad) for item in cfg.items]
    kw_args: list[str] = []
    if cfg.title.strip():
        kw_args.append(f"title={cfg.title.strip()!r}")
    if cfg.include_remaining:
        kw_args.append("include_remaining=True")
    if not cfg.show_actions:
        kw_args.append("show_actions=False")
    result = [f"{indent}{attr_name} = Form("]
    result.extend(f"{line}," for line in rendered_children)
    result.extend(f"{child_pad}{kw}," for kw in kw_args)
    result.append(f"{indent})")
    return result
