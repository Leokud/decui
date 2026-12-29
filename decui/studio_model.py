"""Studio project editing, renames and JSON persistence. Rendering lives in separate modules."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import studio_analysis, studio_codegen, studio_export
from .studio_layout import _rename_form_field, _rename_form_table
from .studio_rules import _calc_split_target
from .studio_schema import (
    StudioCalculation,
    StudioDiagnostic,
    StudioEntity,
    StudioField,
    StudioMovement,
    StudioPrintForm,
    StudioRegister,
    StudioRegisterMember,
    StudioReminder,
    StudioReport,
    StudioSeed,
    StudioSourceSpan,
    StudioTablePart,
    StudioValidation,
    identifier,
    read_form_config,
    read_workflow,
)
from .studio_seeds import _normalize_seed_dates


def _rename_key[Value](mapping: dict[str, Value], old: str, new: str) -> None:
    if old in mapping:
        items = [(new if key == old else key, value) for key, value in mapping.items()]
        mapping.clear()
        mapping.update(items)


@dataclass
class StudioProject:
    title: str = "Моё приложение"
    app_id: str = "my-app"
    entities: list[StudioEntity] = field(default_factory=list)
    logic: str = ""
    imports: str = ""
    reports: list[StudioReport] = field(default_factory=list)
    registers: list[StudioRegister] = field(default_factory=list)
    preview_role: str = ""
    local_accounts: bool = False
    initial_data: list[StudioSeed] = field(default_factory=list)
    column_renames: dict[str, dict[str, str]] = field(default_factory=dict)
    table_part_renames: dict[str, dict[str, str]] = field(default_factory=dict)
    start_target: str = ""
    window_width: int = 1200
    window_height: int = 800
    reminders: list[StudioReminder] = field(default_factory=list)
    working_db: str = ""

    def all_roles(self) -> list[str]:
        """Collect distinct non-admin role names configured across the project."""
        roles: list[str] = []
        seen: set[str] = set()

        def add(values: list[str] | None) -> None:
            for role in values or ():
                cleaned = role.strip()
                if cleaned and cleaned not in seen:
                    seen.add(cleaned)
                    roles.append(cleaned)

        for entity in self.entities:
            for item in entity.fields:
                add(item.read_roles)
                add(item.write_roles)
            for part in entity.table_parts:
                for item in part.fields:
                    add(item.read_roles)
                    add(item.write_roles)
            if entity.permissions:
                for allowed in entity.permissions.values():
                    add(allowed)
            for allowed in entity.command_roles.values():
                add(allowed)
            if entity.workflow:
                for step in entity.workflow.transitions:
                    add(step.roles)
        return roles

    def all_sections(self) -> list[str]:
        """Collect distinct non-empty navigation sections across entities and reports."""
        sections: list[str] = []
        seen: set[str] = set()
        for item in (*self.entities, *self.reports):
            section = item.section.strip()
            if section and section not in seen:
                seen.add(section)
                sections.append(section)
        return sections

    def describe(self) -> str:
        """Render the editable project metadata as Markdown."""
        return studio_export.describe(self)

    def column_rename_targets(self) -> dict[str, list[str]]:
        targets: dict[str, list[str]] = {}
        for entity in self.entities:
            targets[entity.name] = [item.name for item in entity.fields]
            targets.update({
                f"{entity.name}.{part.name}": [item.name for item in part.fields]
                for part in entity.table_parts
            })
        return targets

    def table_part_rename_targets(self) -> dict[str, list[str]]:
        return {entity.name: [part.name for part in entity.table_parts] for entity in self.entities}

    def validate_column_renames(self, renames: dict[str, dict[str, str]]) -> None:
        self._validate_renames(renames, self.column_rename_targets())

    def validate_table_part_renames(self, renames: dict[str, dict[str, str]]) -> None:
        self._validate_renames(renames, self.table_part_rename_targets())

    @staticmethod
    def _validate_renames(renames: dict[str, dict[str, str]], available: dict[str, list[str]]) -> None:
        for name, changes in renames.items():
            columns = available.get(name)
            targets = set(changes.values())
            if columns is None:
                raise ValueError(f"Миграция: объект «{name}» не найден.")
            if (
                len(targets) != len(changes) or not targets.issubset(columns)
                or set(changes).intersection(columns) or any(not identifier(old) for old in changes)
            ):
                raise ValueError(f"Миграция «{name}»: проверьте старые и новые имена.")

    def rename_field_references(self, entity: StudioEntity, part: str, old: str, new: str) -> None:
        if old == new:
            return
        key = f"{entity.name}.{part}" if part else entity.name
        for previous, target in self.column_renames.get(key, {}).items():
            if target == old:
                self.column_renames[key][previous] = new
        if not part:
            for item in entity.fields:
                if item.visibility_field == old:
                    item.visibility_field = new
                if item.auto_fill == old:
                    item.auto_fill = new
                for target, source in item.choice_filter.items():
                    if source == old:
                        item.choice_filter[target] = new
            entity.list_columns = [new if name == old else name for name in entity.list_columns]
            if entity.list_order.removeprefix("-") == old:
                entity.list_order = ("-" if entity.list_order.startswith("-") else "") + new
            if entity.numbering_field == old:
                entity.numbering_field = new
            for reminder in self.reminders:
                if reminder.entity == entity.name:
                    if reminder.date_field == old:
                        reminder.date_field = new
                    if reminder.done_field == old:
                        reminder.done_field = new
                    if reminder.title_field == old:
                        reminder.title_field = new
            for report in self.reports:
                if report.source_kind == "entity" and report.entity == entity.name:
                    tp_field_names: set[str] = set()
                    if report.table_part:
                        tp_obj = next((p for p in entity.table_parts if p.name == report.table_part), None)
                        if tp_obj is not None:
                            tp_field_names = {f.name for f in tp_obj.fields}
                    if report.date_filter == old:
                        report.date_filter = new
                    if old not in tp_field_names:
                        report.columns = [new if name == old else name for name in report.columns]
                        report.group_by = [new if name == old else name for name in report.group_by]
                        if report.ref_filter == old:
                            report.ref_filter = new
                        if report.order_by.removeprefix("-") == old:
                            report.order_by = ("-" if report.order_by.startswith("-") else "") + new
                        if report.choice_filter_field == old:
                            report.choice_filter_field = new
                        if report.text_filter_field == old:
                            report.text_filter_field = new
                        if report.chart_label == old:
                            report.chart_label = new
                        if report.chart_value == old:
                            report.chart_value = new
                        for style_rule in report.row_styles:
                            if style_rule.get("field") == old:
                                style_rule["field"] = new
                        _rename_key(report.column_options, old, new)
        else:
            part_obj = next((item for item in entity.table_parts if item.name == part), None)
            if part_obj is not None:
                for item in part_obj.fields:
                    if item.auto_fill == old:
                        item.auto_fill = new
            for report in self.reports:
                if report.source_kind == "entity" and report.entity == entity.name and report.table_part == part:
                    report.columns = [new if name == old else name for name in report.columns]
                    report.group_by = [new if name == old else name for name in report.group_by]
                    if report.ref_filter == old:
                        report.ref_filter = new
                    if report.order_by.removeprefix("-") == old:
                        report.order_by = ("-" if report.order_by.startswith("-") else "") + new
                    if report.choice_filter_field == old:
                        report.choice_filter_field = new
                    if report.text_filter_field == old:
                        report.text_filter_field = new
                    if report.chart_label == old:
                        report.chart_label = new
                    if report.chart_value == old:
                        report.chart_value = new
                    for style_rule in report.row_styles:
                        if style_rule.get("field") == old:
                            style_rule["field"] = new
                    _rename_key(report.column_options, old, new)
        for calc in entity.calculations:
            if calc.kind == "parent_rollup":
                if not part:
                    if calc.parent_ref == old:
                        calc.parent_ref = new
                    if calc.left == old:
                        calc.left = new
                continue
            p_name, c_name = _calc_split_target(calc.target)
            if p_name == part and c_name == old:
                calc.target = f"{part}.{new}" if part else new
            if not part:
                if calc.date_field == old:
                    calc.date_field = new
                if calc.kind == "header_formula":
                    if calc.left == old:
                        calc.left = new
                    if calc.right == old:
                        calc.right = new
            elif calc.source_part == part:
                if calc.left == old:
                    calc.left = new
                if calc.right == old:
                    calc.right = new
            if calc.dimension_map:
                pref = f"{'row' if part else 'header'}:{old}"
                new_pref = f"{'row' if part else 'header'}:{new}"
                for d_key, d_val in calc.dimension_map.items():
                    if d_val == pref:
                        calc.dimension_map[d_key] = new_pref
        for val in entity.validations:
            if not part:
                if val.kind == "parent_date":
                    if val.target == old:
                        val.target = new
                    if val.column == old:
                        val.column = new
                if val.kind in ("compare", "overlap"):
                    if val.target == old:
                        val.target = new
                    if val.other == old:
                        val.other = new
                    elif val.kind == "compare" and "." in val.other:
                        ref_f, remote_f = val.other.split(".", 1)
                        if ref_f == old:
                            val.other = f"{new}.{remote_f}"
                if val.kind == "overlap" and val.column == old:
                    val.column = new
            elif val.kind == "unique_rows" and val.target == part and val.column == old:
                val.column = new
        if not part:
            for other_ent in self.entities:
                ref_names = {f.name for f in other_ent.fields if f.kind == "Ref" and f.target == entity.name}
                if not ref_names:
                    continue
                for val in other_ent.validations:
                    if val.kind == "compare" and "." in val.other:
                        ref_f, remote_f = val.other.split(".", 1)
                        if ref_f in ref_names and remote_f == old:
                            val.other = f"{ref_f}.{new}"
            for child in self.entities:
                links = {item.name for item in child.fields if item.kind == "Ref" and item.target == entity.name}
                for rule in child.calculations:
                    if rule.kind == "parent_rollup" and rule.parent_ref in links and rule.target == old:
                        rule.target = new
                for rule in child.validations:
                    if rule.kind == "parent_date" and rule.column in links and rule.other == old:
                        rule.other = new
        if not part and entity.form is not None:
            _rename_form_field(entity.form.items, old, new)
        for reg in self.registers:
            for member in reg.members:
                if not part and member.target == entity.name and member.representation_field == old:
                    member.representation_field = new
        if entity.print_form is not None:
            fields = entity.print_form.tables.get(part, []) if part else entity.print_form.fields
            fields[:] = [new if name == old else name for name in fields]
        for seed in self.initial_data:
            if seed.entity != entity.name:
                continue
            if part:
                for row in seed.tables.get(part, []):
                    _rename_key(row, old, new)
            else:
                _rename_key(seed.values, old, new)
        prefix = "row:" if part else "header:"
        for rule in entity.movements:
            if not part and rule.period_field == old:
                rule.period_field = new
            if not part or rule.table_part == part:
                for member, source in rule.mapping.items():
                    if source == prefix + old:
                        rule.mapping[member] = prefix + new
        for destination in self.entities:
            fields = destination.fields + [item for tp in destination.table_parts for item in tp.fields]
            for link in fields:
                if not part:
                    if destination is entity:
                        _rename_key(link.basis_fields, old, new)
                    if link.target == entity.name:
                        if link.representation_field == old:
                            link.representation_field = new
                        if link.auto_fill == old:
                            link.auto_fill = new
                        _rename_key(link.choice_filter, old, new)
                        for target, source in link.basis_fields.items():
                            if source == old:
                                link.basis_fields[target] = new
                else:
                    for table, mapping in link.basis_tables.items():
                        if destination is entity and table == part:
                            _rename_key(mapping["columns"], old, new)
                        if link.target == entity.name and mapping["source"] == part:
                            for target, source in mapping["columns"].items():
                                if source == old:
                                    mapping["columns"][target] = new

    def rename_table_references(self, entity: StudioEntity, old: str, new: str) -> None:
        if old == new:
            return
        _rename_key(self.column_renames, f"{entity.name}.{old}", f"{entity.name}.{new}")
        for previous, target in self.table_part_renames.get(entity.name, {}).items():
            if target == old:
                self.table_part_renames[entity.name][previous] = new
        for rule in entity.movements:
            if rule.table_part == old:
                rule.table_part = new
        for calc in entity.calculations:
            p_name, c_name = _calc_split_target(calc.target)
            if p_name == old:
                calc.target = f"{new}.{c_name}"
            if calc.source_part == old:
                calc.source_part = new
        for val in entity.validations:
            if val.kind in ("require_rows", "unique_rows") and val.target == old:
                val.target = new
        if entity.form is not None:
            _rename_form_table(entity.form.items, old, new)
        for report in self.reports:
            if report.source_kind == "entity" and report.entity == entity.name and report.table_part == old:
                report.table_part = new
        if entity.print_form is not None:
            _rename_key(entity.print_form.tables, old, new)
        for seed in self.initial_data:
            if seed.entity == entity.name:
                _rename_key(seed.tables, old, new)
        for destination in self.entities:
            for link in destination.fields:
                if destination is entity:
                    _rename_key(link.basis_tables, old, new)
                if link.target == entity.name:
                    for mapping in link.basis_tables.values():
                        if mapping["source"] == old:
                            mapping["source"] = new

    @classmethod
    def from_dict(cls, raw: dict[str, object]) -> StudioProject:
        if raw.get("version", 1) != 1:
            raise ValueError("Версия проекта не поддерживается.")
        project = cls(
            title=str(raw["title"]), app_id=str(raw["app_id"]), logic=str(raw.get("logic", "")),
            imports=str(raw.get("imports", "")),
            preview_role=str(raw.get("preview_role", "")),
            local_accounts=bool(raw.get("local_accounts", False)),
            column_renames=raw.get("column_renames", {}),  # type: ignore[arg-type]
            table_part_renames=raw.get("table_part_renames", {}),  # type: ignore[arg-type]
            start_target=str(raw.get("start_target", "")),
            window_width=int(raw.get("window_width", 1200)),  # type: ignore[call-overload]
            window_height=int(raw.get("window_height", 800)),  # type: ignore[call-overload]
            reminders=[StudioReminder(**item) for item in raw.get("reminders", [])],  # type: ignore[attr-defined]
            working_db=str(raw.get("working_db", "")),
            initial_data=[StudioSeed(**item) for item in raw.get("initial_data", [])],  # type: ignore[attr-defined]
            reports=[StudioReport(**item) for item in raw.get("reports", [])],  # type: ignore[attr-defined]
            registers=[
                StudioRegister(item["name"], item["kind"], [StudioRegisterMember(**m) for m in item["members"]])
                for item in raw.get("registers", [])  # type: ignore[attr-defined]
            ],
            entities=[
                StudioEntity(**{
                    **item, "fields": [StudioField(**f) for f in item["fields"]],
                    "print_form": StudioPrintForm(**item["print_form"]) if item.get("print_form") else None,
                    "workflow": read_workflow(item.get("workflow")),
                    "form": read_form_config(item.get("form")),  # type: ignore[arg-type]
                    "form_code": str(item.get("form_code", "")),
                    "movements": [StudioMovement(**m) for m in item.get("movements", [])],
                    "calculations": [StudioCalculation(**c) for c in item.get("calculations", [])],
                    "validations": [StudioValidation(**v) for v in item.get("validations", [])],
                    "table_parts": [
                        StudioTablePart(
                            part["name"], part["label"], [StudioField(**f) for f in part["fields"]],
                            form_tab=part.get("form_tab", ""),
                        )
                        for part in item.get("table_parts", [])
                    ],
                })
                for item in raw["entities"]  # type: ignore[attr-defined]
            ],
        )
        entities = {entity.name: entity for entity in project.entities}
        for seed in project.initial_data:
            if (entity := entities.get(seed.entity)) is None:
                continue
            _normalize_seed_dates(seed.values, entity.fields)
            for part in entity.table_parts:
                for row in seed.tables.get(part.name, []):
                    _normalize_seed_dates(row, part.fields)
        return project

    @classmethod
    def read(cls, path: Path) -> StudioProject:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls.from_dict(raw)

    def to_json(self) -> str:
        return json.dumps({"version": 1, **asdict(self)}, ensure_ascii=False, indent=2) + "\n"

    def write(self, path: Path) -> None:
        from PySide6.QtCore import QIODevice, QSaveFile

        file = QSaveFile(str(path))
        data = self.to_json().encode()
        if not file.open(QIODevice.OpenModeFlag.WriteOnly):
            raise OSError(file.errorString())
        if file.write(data) != len(data) or not file.commit():
            raise OSError(file.errorString())

    def source(
        self, *, preview_database: Path | None = None, backup_has_accounts: bool | None = None,
        spans: list[StudioSourceSpan] | None = None,
    ) -> str:
        return studio_codegen.project_source(
            self, preview_database=preview_database, backup_has_accounts=backup_has_accounts, spans=spans,
        )

    def diagnostics(self) -> list[StudioDiagnostic]:
        """Collect instant static errors and non-blocking design warnings across the project."""
        return studio_analysis.diagnostics(self)

    def lsp_document(self) -> tuple[str, list[StudioSourceSpan]]:
        """Build a syntax-resilient virtual app.py and exact spans for live Pyrefly LSP analysis."""
        return studio_analysis.lsp_document(self)

    def smoke_test_source(self, app_module: str = "app") -> str:
        """Generate a standalone pytest smoke suite for the exported application."""
        return studio_export.smoke_test_source(self, app_module)

    def export(
        self, directory: Path, *, preview_database: Path | None = None, backup_has_accounts: bool | None = None,
        spans: list[StudioSourceSpan] | None = None,
    ) -> Path:
        return studio_export.export(
            self, directory, preview_database=preview_database, backup_has_accounts=backup_has_accounts, spans=spans,
        )

    def export_full_project(self, directory: Path) -> Path:
        """Export a runnable project with tests, instructions, a description, and Studio metadata."""
        return studio_export.export_full_project(self, directory)
