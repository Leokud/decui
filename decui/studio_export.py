"""Project description, generated smoke tests and file export for DECUI Studio."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from .cli_templates import BASE_AGENTS, STARTER_GITIGNORE
from .studio_schema import DESCRIPTION_FILENAME, StudioEntity, StudioField, StudioSourceSpan, parse_choice_options

if TYPE_CHECKING:
    from .studio_model import StudioProject


def describe(project: StudioProject) -> str:
    """Render the editable project metadata and reviewer guide."""
    lines = [
        f"# {project.title}",
        "",
        f"Идентификатор приложения — `{project.app_id}`.",
        "",
        "## Руководство для проверяющего (что нажимать в программе)",
        "",
        "### 1. Навигация и работа со списками",
        "- В левой панели выберите нужный раздел и пункт (справочник, документ или отчёт).",
        "- В списке записей доступны кнопки: **«+ Создать»** (новая запись), **«Открыть»** или двойной клик по строке (редактирование), **«Копировать»**, **«Удалить»**.",
        "- Все изменения автоматически сохраняются в локальной базе SQLite и остаются доступны после перезапуска программы.",
    ]

    docs = [e for e in project.entities if e.kind == "Документ"]
    if docs:
        lines.extend(["", "### 2. Документы: заполнение, проведение и отмена проведения"])
        for doc in docs:
            section = f"раздел «{doc.section}» → " if doc.section else ""
            regs = ", ".join(f"`{m.register}`" for m in doc.movements)
            reg_note = f" (при проведении записывает движения в регистр: {regs})" if regs else ""
            tp_note = (
                " Строки табличной части добавляются кнопкой **«+ Добавить строку»**."
                if doc.table_parts
                else ""
            )
            lines.append(
                f"- **{doc.label}** (`{doc.name}`, {section}«{doc.label}»): "
                f"заполните поля формы.{tp_note} Для записи черновика нажмите **«Сохранить»** / **«Сохранить и закрыть»**, "
                f"для проведения — **«Провести»** или **«Провести и закрыть»**{reg_note}. "
                f"Чтобы откатить изменения документа в регистрах или отредактировать проведённый документ, нажмите **«Отменить проведение»**."
            )

    if project.reports:
        lines.extend(["", "### 3. Механизм настройки и формирования отчётов"])
        lines.append(
            "- Откройте нужный отчёт в левом меню или из карточки связанной записи. "
            "В шапке отчёта задайте фильтры и нажмите **«Сформировать»**."
        )
        lines.append(
            "- Кнопки **«Колонки»** и **«Группировки»** позволяют пользователю менять состав видимых столбцов и группировку, "
            "список **«Вариант отчёта»** — переключать сохранённые варианты, а **«Экспорт CSV»** — выгружать таблицу."
        )
        for report in project.reports:
            parts: list[str] = []
            if report.as_of:
                parts.append("параметр **«На дату»**")
            if report.date_filter:
                parts.append(f"интервал дат по полю `{report.date_filter}`")
            if report.ref_filter:
                parts.append(f"отбор по ссылке `{report.ref_filter}`")
            if report.choice_filter_field:
                parts.append(f"отбор по значению `{report.choice_filter_field}`")
            if report.text_filter_field:
                parts.append(f"поиск по тексту `{report.text_filter_field}`")
            if report.latest_only:
                parts.append("режим «срез последних» (берутся актуальные записи на выбранную дату)")
            if report.ref_filter_from_record:
                parts.append("открывается прямо из карточки записи отбора с автоматическим фильтром")
            if report.group_by:
                parts.append("группировка по " + ", ".join(f"`{g}`" for g in report.group_by))
            if report.totals:
                parts.append("итоги по числовым колонкам")
            details = "; ".join(parts) if parts else "стандартная табличная форма"
            lines.append(f"- **{report.title}** (`{report.name}`): {details}.")

    lines.extend(["", "## Сущности"])

    def describe_fields(fields: list[StudioField]) -> None:
        lines.append("")
        for item in fields:
            target = f" → {item.target}" if item.target else ""
            required = ", обязательное" if item.required else ""
            lines.append(f"- `{item.name}` — {item.label} ({item.kind}{target}{required})")

    for entity in project.entities:
        lines.extend(("", f"### {entity.label} (`{entity.name}`) — {entity.kind}"))
        fields = entity.fields
        if entity.kind == "Документ":
            fields = [
                StudioField("date", "Дата", "DateTime"), StudioField("number", "Номер"),
                StudioField("posted", "Проведён", "Boolean"), *fields,
            ]
        describe_fields(fields)
        for part in entity.table_parts:
            lines.extend(("", f"#### Табличная часть «{part.label}» (`{part.name}`)"))
            describe_fields(part.fields)
        if entity.movements:
            lines.extend(("", "Движения — " + ", ".join(f"`{rule.register}`" for rule in entity.movements) + "."))
    lines.extend(("", "## Регистры", ""))
    for register in project.registers:
        lines.extend((f"### `{register.name}` — {register.kind}", ""))
        for member in register.members:
            target = f" → {member.target}" if member.target else ""
            lines.append(f"- `{member.name}` — {member.label} ({member.kind.lower()}, {member.value_type}{target})")
        lines.append("")
    lines.extend(("## Отчёты", ""))
    for report in project.reports:
        source = f"{report.entity}.{report.table_part}" if report.table_part else report.entity
        columns = ", ".join(report.columns)
        details = f" Колонки — {columns}." if columns else ""
        lines.append(f"- {report.title} (`{report.name}`). Источник — `{source}`.{details}")
    roles = set(project.all_roles())
    if project.local_accounts:
        roles.add("admin")
    lines.extend(("", "## Роли", "", *(f"- `{role}`" for role in sorted(roles))))
    if not roles:
        lines.append("Роли не настроены.")
    return "\n".join(lines) + "\n"


def smoke_test_source(project: StudioProject, app_module: str = "app") -> str:
    """Generate a standalone pytest smoke suite for the exported application."""
    entities_map = {entity.name: entity for entity in project.entities}
    imports = [entity.name for entity in project.entities] + [report.name for report in project.reports]
    if project.initial_data:
        imports.append("_seed_initial_data")
    lines = [
        "from __future__ import annotations",
        "",
        "import datetime",
        "from decimal import Decimal",
        "",
        f"from {app_module} import {', '.join(imports)}",
        "from decui import Database",
    ]
    if project.local_accounts:
        lines.append("from decui.accounts import Account, set_current_account")
    lines.extend(["", ""])

    lines.extend([
        "def test_schema_and_metadata():",
        "    db = Database.memory()",
        "    assert db._ready",
        "",
    ])

    if project.initial_data:
        lines.append("def test_initial_data_and_reports():")
        lines.append("    db = Database.memory()")
        if project.local_accounts:
            lines.append("    set_current_account(Account('smoke_admin', 'admin'))")
        lines.append("    assert db.initialize(_seed_initial_data)")
        lines.append("    assert not db.initialize(_seed_initial_data)")
        counts: dict[str, int] = {}
        for seed in project.initial_data:
            counts[seed.entity] = counts.get(seed.entity, 0) + 1
        for name, count in counts.items():
            lines.append(f"    assert len(db.list({name})) >= {count}")
        for report in project.reports:
            lines.append(f"    assert isinstance({report.name}().execute(db), list)")
        if project.local_accounts:
            lines.append("    set_current_account(None)")
        lines.append("")

    def sample_expr(field: StudioField, var_map: dict[str, str], idx: int) -> str | None:
        if field.kind == "Ref":
            return f"{var_map[field.target]}.id" if field.target in var_map else None
        if field.kind == "String":
            raw = f"test_{field.name}_{idx}"
            if field.max_length is not None and field.max_length > 0:
                raw = raw[:field.max_length]
            return repr(raw)
        if field.kind == "Integer":
            lo = int(field.min_value) if field.min_value.strip() else None
            hi = int(field.max_value) if field.max_value.strip() else None
            val = 1
            if lo is not None:
                val = max(val, lo)
            if hi is not None:
                val = min(val, hi)
            return repr(val)
        if field.kind == "Decimal":
            lo_d = Decimal(field.min_value) if field.min_value.strip() else None
            hi_d = Decimal(field.max_value) if field.max_value.strip() else None
            dec = Decimal("10.00")
            if lo_d is not None:
                dec = max(dec, lo_d)
            if hi_d is not None:
                dec = min(dec, hi_d)
            return f"Decimal({str(dec)!r})"
        if field.kind == "Boolean":
            return "False"
        if field.kind == "Date":
            return "datetime.date(2026, 6, 1)"
        if field.kind == "DateTime":
            return "datetime.datetime(2026, 6, 1, 12, 0)"
        if field.kind == "Time":
            return "datetime.time(12, 0)"
        if field.kind == "Choice":
            opts = parse_choice_options(field.choices)
            return repr(opts[0][0] if opts else "")
        return None

    def can_auto_build(entity: StudioEntity, visiting: set[str]) -> bool:
        if (
            entity.name in visiting
            or any(hook in entity.code for hook in ("before_save", "on_validate"))
            or any(c.kind == "lookup" for c in entity.calculations)
            or any(v.kind == "compare" for v in entity.validations)
        ):
            return False
        next_visit = visiting | {entity.name}
        for item in entity.fields:
            if item.required and item.kind == "Ref":
                target = entities_map.get(item.target)
                if target is None or not can_auto_build(target, next_visit):
                    return False
        for part in entity.table_parts:
            for item in part.fields:
                if item.required and item.kind == "Ref":
                    target = entities_map.get(item.target)
                    if target is None or not can_auto_build(target, next_visit):
                        return False
        return True

    simple_entities = [e for e in project.entities if can_auto_build(e, set())]
    if simple_entities:
        lines.append("def test_entity_roundtrip_and_reports():")
        lines.append("    db = Database.memory()")
        if project.local_accounts:
            lines.append("    set_current_account(Account('smoke_admin', 'admin'))")
        created_vars: dict[str, str] = {}
        step = 0

        def emit_create(entity: StudioEntity) -> str:
            nonlocal step
            if entity.name in created_vars:
                return created_vars[entity.name]
            for item in entity.fields:
                if item.required and item.kind == "Ref":
                    emit_create(entities_map[item.target])
            for part in entity.table_parts:
                for item in part.fields:
                    if item.required and item.kind == "Ref":
                        emit_create(entities_map[item.target])
            step += 1
            var_name = f"obj_{entity.name.lower()}"
            kwargs: list[str] = []
            for item in entity.fields:
                if item.read_only or item.visibility_field:
                    continue
                if item.required or item.unique or item.kind == "String":
                    expr = sample_expr(item, created_vars, step)
                    if expr is not None:
                        kwargs.append(f"{item.name}={expr}")
            for part in entity.table_parts:
                row_pairs: list[str] = []
                for item in part.fields:
                    if item.read_only:
                        continue
                    if item.required or item.unique:
                        expr = sample_expr(item, created_vars, step)
                        if expr is not None:
                            row_pairs.append(f"{item.name!r}: {expr}")
                kwargs.append(f"{part.name}=[{{{', '.join(row_pairs)}}}]")
            lines.append(f"    {var_name} = db.save({entity.name}({', '.join(kwargs)}), validate=True)")
            lines.append(f"    assert db.get({entity.name}, {var_name}.id) is not None")
            if entity.print_form is not None and not entity.owner_only:
                lines.append(f"    assert '<h1' in {var_name}.__print_form__.render_html(db, {var_name})")
            if (
                entity.kind == "Документ"
                and (entity.workflow is None or not entity.workflow.post_states)
                and "get_movements" not in entity.code
            ):
                lines.append(f"    db.post({var_name})")
                lines.append(f"    assert {var_name}.is_posted")
                lines.append(f"    db.unpost({var_name})")
                lines.append(f"    assert not {var_name}.is_posted")
            created_vars[entity.name] = var_name
            return var_name

        for entity in simple_entities:
            emit_create(entity)
        for report in project.reports:
            lines.append(f"    assert isinstance({report.name}().execute(db), list)")
        if project.local_accounts:
            lines.append("    set_current_account(None)")
        lines.append("")
    if not project.initial_data and not simple_entities and project.reports:
        lines.append("def test_reports_on_empty_db():")
        lines.append("    db = Database.memory()")
        if project.local_accounts:
            lines.append("    set_current_account(Account('smoke_admin', 'admin'))")
        for report in project.reports:
            lines.append(f"    assert isinstance({report.name}().execute(db), list)")
        if project.local_accounts:
            lines.append("    set_current_account(None)")
        lines.append("")
    return "\n".join(lines) + "\n"


def export(
    project: StudioProject, directory: Path, *, preview_database: Path | None = None, backup_has_accounts: bool | None = None,
    spans: list[StudioSourceSpan] | None = None,
) -> Path:
    source = project.source(preview_database=preview_database, backup_has_accounts=backup_has_accounts, spans=spans)
    directory.mkdir(parents=True, exist_ok=True)
    entry = directory / "app.py"
    with entry.open("x", encoding="utf-8") as file:
        file.write(source)
    return entry


def export_full_project(project: StudioProject, directory: Path) -> Path:
    """Export a runnable project with tests, instructions, a description, and Studio metadata."""
    # Validate the project, including app_id, before using it as part of a path.
    source = project.source()
    spec = f"{project.app_id}.decui.json"
    readme = (
        project.describe() + "\n## Запуск проекта из DECUI Studio\n\n"
        "```bash\n"
        "decui check\n"
        "decui test -q\n"
        "decui run\n"
        "decui build\n"
        "```\n\n"
        f"Исходный файл проекта Studio: `{spec}`.\n"
    )
    agents = BASE_AGENTS + f"""
## Проект DECUI Studio

- Источник визуального проекта — `{spec}`. Откройте его командой
  `decui studio {spec}`. Сохраняйте изменения в этом файле, включая
  методы Python, начальные данные и переименования.
- Studio формирует `app.py` и `test_app.py` заново. Экспортируйте проект
  в отдельную папку, сравните изменения и сохраните ручные правки.
  Дополнительные проверки бизнес-правил размещайте в отдельных тестах.
"""
    files = {
        "app.py": source,
        "test_app.py": project.smoke_test_source(),
        DESCRIPTION_FILENAME: readme,
        ".gitignore": STARTER_GITIGNORE,
        spec: project.to_json(),
    }
    for name in files:
        path = directory / name
        if path.exists() or path.is_symlink():
            raise FileExistsError(f"Файл уже существует: {path}")
    directory.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        with (directory / name).open("x", encoding="utf-8", newline="\n") as file:
            file.write(content)
    # Existing repositories may already have project-specific agent instructions.
    try:
        with (directory / "AGENTS.md").open("x", encoding="utf-8", newline="\n") as file:
            file.write(agents)
    except FileExistsError:
        pass
    return directory / "app.py"
