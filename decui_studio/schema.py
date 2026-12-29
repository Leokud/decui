"""Serializable Studio metadata, declaration names and field relationships."""

from __future__ import annotations

import ast
import keyword
import re
from dataclasses import dataclass, field

from decui.fields import BasisTable


FIELD_TYPES = ("String", "Integer", "Decimal", "Boolean", "Date", "DateTime", "Time", "Choice", "Ref")
ENTITY_TYPES = {"Справочник": ("catalog", "Catalog"), "Документ": ("document", "Document")}
RESERVED_FIELDS = {"id", "date", "number", "posted", "save", "delete", "validate", "get", "list"}
AGGREGATE_TYPES = {
    "": "Нет",
    "sum": "Сумма",
    "avg": "Среднее",
    "count": "Количество",
    "min": "Минимум",
    "max": "Максимум",
}
ALIGN_TYPES = {"": "Авто", "left": "Слева", "center": "По центру", "right": "Справа"}
CURRENCY_PRESETS = ("", "RUB", "USD", "EUR", "₽", "$", "€")
DESCRIPTION_FILENAME = "README.md"
NUMBERING_PATTERNS = (
    "",
    "{seq:08d}",
    "{prefix}-{seq:06d}",
    "{prefix}-{year}-{seq:06d}",
    "{prefix}-{year}-{month}-{seq:04d}",
    "{year}-{month}-{seq:04d}",
)

_CYRILLIC_TO_LATIN = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


def identifier(value: str) -> bool:
    return value.isidentifier() and not keyword.iskeyword(value) and not value.startswith("_")


def suggest_identifier(label: str, *, pascal: bool = False) -> str:
    """Convert a Russian or Latin label into a valid Python identifier."""
    transliterated = "".join(_CYRILLIC_TO_LATIN.get(ch, ch) for ch in label.lower())
    words = [part for part in re.split(r"[^a-z0-9]+", transliterated) if part]
    if not words:
        return ""
    if pascal:
        candidate = "".join(word.capitalize() for word in words)
        if candidate[0].isdigit():
            candidate = "Item" + candidate
        if keyword.iskeyword(candidate):
            candidate += "Item"
        return candidate if identifier(candidate) else ""
    candidate = "_".join(words)
    if candidate[0].isdigit():
        candidate = "f_" + candidate
    if keyword.iskeyword(candidate) or candidate in RESERVED_FIELDS:
        candidate += "_value"
    return candidate if identifier(candidate) else ""


class StudioSyntaxError(SyntaxError):
    def __init__(self, error: SyntaxError, location: str, *, entity_name: str = "", source: str = ""):
        super().__init__(
            error.msg, (location, error.lineno or 1, error.offset or 1, error.text),
        )
        self.entity_name = entity_name
        self.source = source
        self.generated_line: int | None = None
        self.editor_snapshot: str | None = None


@dataclass(frozen=True)
class StudioSourceSpan:
    generated_start: int
    line_count: int
    editor_start: int
    location: str
    text: str
    entity_name: str = ""
    col_offset: int = 0


@dataclass(frozen=True)
class StudioDiagnostic:
    severity: str  # "error" | "warning"
    message: str
    entity_name: str = ""
    tab: str = ""


def parse_studio_code(code: str, location: str, *, entity_name: str = "") -> ast.Module:
    try:
        return ast.parse(code, filename=location)
    except SyntaxError as exc:
        raise StudioSyntaxError(exc, location, entity_name=entity_name) from exc


def studio_command_methods(code: ast.Module) -> list[str]:
    """Find plain instance methods that a button can call without arguments."""
    reserved = {"before_save", "after_save", "before_delete", "after_delete",
                "on_validate", "get_movements", "get_ledger_entries", "validate_movements", "check_sequence"}
    methods = {}
    for node in code.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            methods[node.name] = node
    result = []
    for name, node in methods.items():
        if not isinstance(node, ast.FunctionDef) or not identifier(name) or name in reserved or node.decorator_list:
            continue
        arguments = node.args
        positional = len(arguments.posonlyargs) + len(arguments.args)
        if positional and positional - len(arguments.defaults) <= 1 and None not in arguments.kw_defaults:
            result.append(name)
    return result


@dataclass
class StudioField:
    name: str
    label: str
    kind: str = "String"
    required: bool = False
    multiline: bool = False
    target: str = ""
    related_list: str = ""
    choices: str = ""
    default: str = ""
    read_only: bool = False
    indexed: bool = False
    unique: bool = False
    cascade: bool = False
    write_roles: list[str] | None = None
    read_roles: list[str] | None = None
    form_group: str = ""
    form_tab: str = ""
    visibility_field: str = ""
    visibility_value: bool | str = True
    required_when_visible: bool = False
    create_from: str = ""
    basis_fields: dict[str, str] = field(default_factory=dict)
    basis_tables: dict[str, BasisTable] = field(default_factory=dict)
    choice_filter: dict[str, str] = field(default_factory=dict)
    max_length: int | None = None
    min_value: str = ""
    max_value: str = ""
    precision: int = 10
    scale: int = 2
    currency: str = ""
    multi: bool = False
    representation_field: str = ""
    auto_fill: str = ""
    visible: bool = True
    placeholder: str = ""


def _target_field_names(target: StudioEntity) -> set[str]:
    names = {item.name for item in target.fields}
    if target.kind == "Документ":
        names.update({"date", "number", "posted"})
    return names


def parse_choice_options(raw: str, *, strict_owner: str = "") -> list[tuple[str, str]]:
    """Parse comma-separated Choice options supporting ``CODE: Label`` or plain ``Label``."""
    pairs: list[tuple[str, str]] = []
    codes: list[str] = []
    for raw_opt in raw.split(","):
        entry = raw_opt.strip()
        if not entry:
            continue
        if ": " in entry:
            code_part, _, label_part = entry.partition(": ")
            code_s, label_s = code_part.strip(), label_part.strip()
            if not code_s or not label_s:
                if strict_owner:
                    raise ValueError(f"{strict_owner}: проверьте пару «код: подпись» в «{entry}».")
                continue
            pairs.append((code_s, label_s))
            codes.append(code_s)
        else:
            pairs.append((entry, entry))
            codes.append(entry)
    if strict_owner and (not codes or len(set(codes)) != len(codes)):
        raise ValueError(f"{strict_owner}: укажите уникальные варианты через запятую.")
    return pairs


@dataclass
class StudioTablePart:
    name: str
    label: str
    fields: list[StudioField] = field(default_factory=list)
    form_tab: str = ""


@dataclass
class StudioMovement:
    register: str
    table_part: str = ""
    income: bool = True
    mapping: dict[str, str] = field(default_factory=dict)
    period_field: str = ""


@dataclass
class StudioCalculation:
    target: str
    kind: str = "row_formula"  # "row_formula" | "table_total" | "header_formula" | "lookup" | "parent_rollup"
    source_part: str = ""
    left: str = ""
    operator: str = "*"
    right: str = ""
    register: str = ""
    resource: str = ""
    date_field: str = ""
    dimension_map: dict[str, str] = field(default_factory=dict)
    only_if_empty: bool = True
    parent_ref: str = ""
    status_value: str = ""
    notification: str = ""


@dataclass
class StudioValidation:
    kind: str = "require_rows"  # "require_rows" | "unique_rows" | "compare" | "overlap" | "balance" | "parent_date"
    target: str = ""
    column: str = ""
    operator: str = ">="
    other: str = ""
    message: str = ""
    register: str = ""
    resource: str = ""


@dataclass
class StudioTransition:
    label: str
    source: str
    target: str
    roles: list[str] = field(default_factory=list)
    assigned_only: bool = False


@dataclass
class StudioWorkflow:
    states: list[str] = field(default_factory=list)
    initial: str = ""
    transitions: list[StudioTransition] = field(default_factory=list)
    post_states: list[str] = field(default_factory=list)
    field_name: str = "approval_status"

    def validate(self) -> None:
        from decui.workflow import Transition, Workflow

        if not identifier(self.field_name) or any(not state.strip() for state in self.states):
            raise ValueError("Проверьте имя поля маршрута и названия статусов.")
        Workflow(
            self.field_name, self.initial, tuple(self.states),
            tuple(Transition(item.label, item.source, item.target, tuple(item.roles), item.assigned_only) for item in self.transitions),
            tuple(self.post_states),
        )

    def source(self) -> list[str]:
        self.validate()
        transition_lines: list[str] = []
        for item in self.transitions:
            t_args = [repr(item.label), repr(item.source), repr(item.target)]
            if item.roles:
                t_args.append(f"roles={tuple(item.roles)!r}")
            if item.assigned_only:
                t_args.append("assigned_only=True")
            transition_lines.append(f"            Transition({', '.join(t_args)}),")
        post_line = [f"        post_states={tuple(self.post_states)!r},"] if self.post_states else []
        return [
            f"    {self.field_name}: Choice = Choice(",
            f"        'Статус согласования', choices={[(state, state) for state in self.states]!r},",
            f"        default={self.initial!r}, required=True, read_only=True, multi=False,",
            "    )",
            "    __workflow__ = Workflow(",
            f"        {self.field_name!r}, {self.initial!r}, {tuple(self.states)!r},",
            "        (",
            *transition_lines,
            "        ),",
            *post_line,
            "    )",
        ]


@dataclass
class StudioPrintForm:
    title: str
    fields: list[str] = field(default_factory=list)
    tables: dict[str, list[str]] = field(default_factory=dict)

    def source(self, entity: StudioEntity) -> list[str]:
        known = {item.name for item in entity.fields} | {"date", "number", "posted"}
        if entity.workflow is not None:
            known.add(entity.workflow.field_name)
        if entity.kind != "Документ" or not self.title.strip():
            raise ValueError("У печатной формы документа должен быть заголовок.")
        if not self.fields and not self.tables:
            raise ValueError(f"{self.title}: выберите поля или колонки.")
        if not set(self.fields) <= known:
            raise ValueError(f"{self.title}: печатная форма содержит неизвестный реквизит.")
        parts = {part.name: {item.name for item in part.fields} for part in entity.table_parts}
        for part, columns in self.tables.items():
            if not columns or part not in parts or not set(columns) <= parts[part]:
                raise ValueError(f"{self.title}: проверьте колонки табличной части «{part}».")
        if not self.tables:
            return [
                f"    __print_form__ = PrintForm({self.title!r}, fields={tuple(self.fields)!r})",
            ]
        return [
            "    __print_form__ = PrintForm(",
            f"        {self.title!r}, fields={tuple(self.fields)!r},",
            "        tables=(",
            *(f"            PrintTable({part!r}, {tuple(columns)!r})," for part, columns in self.tables.items()),
            "        ),",
            "    )",
        ]


FORM_NODE_KINDS = (
    "row", "column", "group", "tabs", "tab", "field", "table", "button", "label", "divider",
)
FORM_LABEL_STYLES = ("normal", "heading", "muted", "info", "warning")
FORM_BUILTIN_BUTTONS = {
    "save": "Сохранить",
    "save_and_close": "Сохранить и закрыть",
    "post": "Провести",
    "post_and_close": "Провести и закрыть",
    "unpost": "Отменить проведение",
    "print": "Печатная форма",
    "movements": "Движения",
    "close": "Закрыть",
}


@dataclass
class StudioFormNode:
    kind: str
    target: str = ""
    title: str = ""
    label: str = ""
    placeholder: str = ""
    style: str = "normal"
    stretch: int = 1
    spacing: int = 12
    min_width: int = 0
    min_height: int = 0
    read_only: bool | None = None
    collapsible: bool = False
    collapsed: bool = False
    primary: bool = False
    visibility_field: str = ""
    visibility_value: bool | str = True
    children: list[StudioFormNode] = field(default_factory=list)


@dataclass
class StudioFormConfig:
    enabled: bool = False
    title: str = ""
    include_remaining: bool = False
    show_actions: bool = True
    items: list[StudioFormNode] = field(default_factory=list)


def read_form_node(raw: dict[str, object]) -> StudioFormNode:
    children_raw = raw.get("children", [])
    return StudioFormNode(
        kind=str(raw.get("kind", "field")),
        target=str(raw.get("target", "")),
        title=str(raw.get("title", "")),
        label=str(raw.get("label", "")),
        placeholder=str(raw.get("placeholder", "")),
        style=str(raw.get("style", "normal")),
        stretch=int(raw.get("stretch", 1)),  # type: ignore[call-overload]
        spacing=int(raw.get("spacing", 12)),  # type: ignore[call-overload]
        min_width=int(raw.get("min_width", 0)),  # type: ignore[call-overload]
        min_height=int(raw.get("min_height", 0)),  # type: ignore[call-overload]
        read_only=raw.get("read_only") if isinstance(raw.get("read_only"), bool) else None,
        collapsible=bool(raw.get("collapsible", False)),
        collapsed=bool(raw.get("collapsed", False)),
        primary=bool(raw.get("primary", False)),
        visibility_field=str(raw.get("visibility_field", "")),
        visibility_value=raw.get("visibility_value", True),  # type: ignore[arg-type]
        children=[read_form_node(c) for c in children_raw if isinstance(c, dict)],  # type: ignore[attr-defined]
    )


def read_form_config(raw: dict[str, object] | None) -> StudioFormConfig | None:
    if raw is None:
        return None
    items_raw = raw.get("items", [])
    return StudioFormConfig(
        enabled=bool(raw.get("enabled", False)),
        title=str(raw.get("title", "")),
        include_remaining=bool(raw.get("include_remaining", False)),
        show_actions=bool(raw.get("show_actions", True)),
        items=[read_form_node(n) for n in items_raw if isinstance(n, dict)],  # type: ignore[attr-defined]
    )


@dataclass
class StudioEntity:
    name: str
    label: str
    kind: str = "Справочник"
    section: str = ""
    fields: list[StudioField] = field(default_factory=list)
    code: str = ""
    numbering_prefix: str = ""
    numbering_field: str = ""
    table_parts: list[StudioTablePart] = field(default_factory=list)
    movements: list[StudioMovement] = field(default_factory=list)
    workflow: StudioWorkflow | None = None
    owner_only: bool = False
    permissions: dict[str, list[str]] | None = None
    print_form: StudioPrintForm | None = None
    list_columns: list[str] = field(default_factory=list)
    list_order: str = ""
    commands: dict[str, str] = field(default_factory=dict)
    command_roles: dict[str, list[str]] = field(default_factory=dict)
    numbering_pattern: str = ""
    check_sequence: bool = False
    calculations: list[StudioCalculation] = field(default_factory=list)
    validations: list[StudioValidation] = field(default_factory=list)
    form: StudioFormConfig | None = None
    form_code: str = ""

    def list_field_options(self) -> dict[str, str]:
        options = {"date": "Дата", "number": "Номер", "posted": "Проведён"} if self.kind == "Документ" else {}
        options.update((item.name, item.label) for item in self.fields)
        if self.workflow is not None:
            options[self.workflow.field_name] = "Статус согласования"
            if any(step.assigned_only for step in self.workflow.transitions):
                options["approval_assignee"] = "Согласующий"
        return options


def basis_field_options(
    destination: StudioEntity, source: StudioEntity, link_name: str,
) -> list[tuple[StudioField, list[StudioField]]]:
    """Match editable destination fields with source fields of the same type."""
    return basis_column_options(
        [field for field in destination.fields if field.name not in {link_name, destination.numbering_field}],
        source.fields,
    )


def basis_column_options(
    destination: list[StudioField], source: list[StudioField],
) -> list[tuple[StudioField, list[StudioField]]]:
    return [
        (target, [
            field for field in source
            if field.kind == target.kind and (field.kind != "Ref" or field.target == target.target)
        ])
        for target in destination if not target.read_only
    ]


def validate_basis_tables(entity: StudioEntity, source: StudioEntity, link: StudioField) -> None:
    destination_parts = {part.name: part for part in entity.table_parts}
    source_parts = {part.name: part for part in source.table_parts}
    for destination, mapping in link.basis_tables.items():
        dest_part = destination_parts.get(destination)
        source_part = source_parts.get(mapping["source"])
        if dest_part is not None and source_part is not None:
            options = {
                target.name: {field.name for field in available}
                for target, available in basis_column_options(dest_part.fields, source_part.fields)
            }
            if mapping["columns"] and all(
                name in options and original in options[name] for name, original in mapping["columns"].items()
            ):
                continue
        raise ValueError(f"{entity.label}: проверьте перенос строк для «{destination}».")


@dataclass
class StudioReport:
    name: str
    title: str
    entity: str
    columns: list[str] = field(default_factory=list)
    order_by: str = ""
    ref_filter: str = ""
    source_kind: str = "entity"
    as_of: bool = False
    totals: bool = False
    group_by: list[str] = field(default_factory=list)
    section: str = ""
    auto_run: bool = True
    table_part: str = ""
    date_filter: str = ""
    posted_only: bool = False
    ref_filter_from_record: bool = False
    column_options: dict[str, dict[str, str]] = field(default_factory=dict)
    latest_only: bool = False
    sortable: bool = True
    choice_filter_field: str = ""
    text_filter_field: str = ""
    chart_label: str = ""
    chart_value: str = ""
    chart_title: str = ""
    chart_color: str = ""
    row_styles: list[dict[str, str]] = field(default_factory=list)


REGISTER_TYPES = {"Накопление": "accumulation", "Сведения": "information"}
DIMENSION_TYPES = {
    "Строка": "str",
    "Целое": "int",
    "Дата": "datetime.date",
    "Дата и время": "datetime.datetime",
    "Время": "datetime.time",
    "Да / нет": "bool",
    "Ссылка": "",
}
RESOURCE_TYPES = {"Целое": "int", "Десятичное": "DecimalValue"}
INFORMATION_RESOURCE_TYPES = {**RESOURCE_TYPES, "Строка": "str"}


@dataclass
class StudioRegisterMember:
    name: str
    label: str
    kind: str
    value_type: str
    target: str = ""
    required: bool = True
    representation_field: str = ""


@dataclass
class StudioRegister:
    name: str
    kind: str = "Накопление"
    members: list[StudioRegisterMember] = field(default_factory=list)

    def source(
        self, entity_names: set[str], imports: set[str], *, entities: dict[str, StudioEntity] | None = None,
    ) -> str:
        if not identifier(self.name) or self.kind not in REGISTER_TYPES:
            raise ValueError(f"Некорректное имя или вид регистра «{self.name}».")
        if not any(item.kind == "Ресурс" for item in self.members):
            raise ValueError(f"{self.name}: добавьте хотя бы один ресурс.")
        decorator = REGISTER_TYPES[self.kind]
        imports.update((decorator, "Register"))
        lines = [f"@{decorator}", f"class {self.name}(Register):"]
        names = {"id", "period", "doc_type", "doc_id", "metadata", "registry"}
        for item in self.members:
            if not identifier(item.name) or item.name in names or not item.label.strip():
                raise ValueError(f"{self.name}: недопустимое или повторяющееся поле «{item.name}».")
            names.add(item.name)
            if item.kind == "Измерение":
                field_type = DIMENSION_TYPES.get(item.value_type)
                constructor = "RefDimension" if item.value_type == "Ссылка" else "Dimension"
            elif item.kind == "Ресурс":
                resource_types = INFORMATION_RESOURCE_TYPES if self.kind == "Сведения" else RESOURCE_TYPES
                field_type = resource_types.get(item.value_type)
                constructor = "Resource"
            else:
                raise ValueError(f"{self.name}.{item.name}: выберите измерение или ресурс.")
            if field_type is None:
                raise ValueError(f"{self.name}.{item.name}: недопустимый тип.")
            imports.add(constructor)
            if constructor == "RefDimension":
                if item.target not in entity_names:
                    raise ValueError(f"{self.name}.{item.name}: выберите объект для ссылки.")
                arguments = f"{item.target!r}, {item.label!r}"
                rep = item.representation_field.strip()
                if rep:
                    if not identifier(rep):
                        raise ValueError(f"{self.name}.{item.name}: проверьте поле представления «{rep}».")
                    target_entity = entities.get(item.target) if entities else None
                    if target_entity is not None and rep not in _target_field_names(target_entity):
                        raise ValueError(f"{self.name}.{item.name}: поле «{rep}» отсутствует в «{item.target}».")
                    arguments += f", representation_field={rep!r}"
            else:
                arguments = f"{item.label!r}, field_type={field_type}"
                if field_type in ("datetime.date", "datetime.datetime", "datetime.time", "DecimalValue"):
                    imports.add(field_type.split(".")[0])
            lines.append(f"    {item.name} = {constructor}({arguments}, required={item.required!r})")
        return "\n".join(lines)


def read_workflow(raw: dict | None) -> StudioWorkflow | None:
    if raw is None:
        return None
    return StudioWorkflow(**{
        **raw, "transitions": [StudioTransition(**item) for item in raw.get("transitions", [])],
    })


@dataclass
class StudioSeed:
    key: str
    entity: str
    values: dict[str, str] = field(default_factory=dict)
    tables: dict[str, list[dict[str, str]]] = field(default_factory=dict)
    post: bool = False

    def remap_references(self, entity: StudioEntity, keys: dict[str, str]) -> None:
        """Update links to other initial records after renaming their keys."""
        def remap(values: dict[str, str], fields: list[StudioField]) -> None:
            for item in fields:
                if item.kind == "Ref" and item.name in values:
                    value = values[item.name]
                    values[item.name] = keys.get(value, value)

        remap(self.values, entity.fields)
        for part in entity.table_parts:
            for values in self.tables.get(part.name, []):
                remap(values, part.fields)


@dataclass
class StudioReminder:
    entity: str
    date_field: str = "deadline"
    done_field: str = "is_completed"
    title_field: str = "name"
    notify_before_minutes: int = 60
