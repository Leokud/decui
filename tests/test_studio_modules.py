"""Contracts shared by Studio project editing, generation and full export."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import decui
from decui import studio_project as studio
from decui.studio_model import StudioProject
from decui.studio_schema import StudioEntity, StudioField, StudioSourceSpan
from decui.studio_templates import invoice_template


def test_studio_imports_still_refer_to_the_same_declarations() -> None:
    assert studio.StudioProject is StudioProject
    assert studio.StudioEntity is StudioEntity
    assert studio.StudioField is StudioField
    assert studio.invoice_template is invoice_template


def test_studio_editor_and_export_use_public_imports() -> None:
    project = invoice_template()
    for document in (project.source(), project.lsp_document()[0]):
        imports = {
            item.name
            for node in ast.parse(document).body
            if isinstance(node, ast.ImportFrom) and node.module == "decui"
            for item in node.names
        }
        assert "Document" in imports
        assert imports <= set(decui.__all__)
        assert "from decimal import Decimal as DecimalValue" in document
        assert "import datetime" in document


def test_studio_spans_match_user_code_in_live_and_exported_documents() -> None:
    project = invoice_template()
    project.imports = "\nimport math\n"
    project.logic = "\n\nLIMIT = 10\n"
    entity = project.entities[0]
    entity.code = "\n\ndef mark(self):\n    return LIMIT\n"
    entity.form_code = "\ndef check(self):\n    return True\n"

    spans: list[StudioSourceSpan] = []
    source = project.source(spans=spans)
    for document, locations in ((source, spans), project.lsp_document()):
        assert {span.location for span in locations} == {
            "Код перед объектами", "Код объекта", "Код формы", "Код после объектов",
        }
        for span in locations:
            generated = document.split("\n")[span.generated_start - 1:][:span.line_count]
            original = span.text.split("\n")[span.editor_start - 1:][:span.line_count]
            assert [line[span.col_offset:] for line in generated] == original

    entity.code = "def unfinished("
    with pytest.raises(studio.StudioSyntaxError):
        project.source()
    live, locations = project.lsp_document()
    assert entity.code in live
    assert any(span.text == entity.code for span in locations)


def test_full_export_provides_project_specific_agent_instructions(tmp_path: Path) -> None:
    project = invoice_template()
    entry = project.export_full_project(tmp_path)
    spec = tmp_path / f"{project.app_id}.decui.json"
    instructions = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert f"decui studio {spec.name}" in instructions
    assert "decui check app.py --json" in instructions
    assert StudioProject.read(spec).source() == entry.read_text(encoding="utf-8")


def test_full_export_keeps_existing_agent_instructions(tmp_path: Path) -> None:
    instructions = tmp_path / "AGENTS.md"
    instructions.write_text("Мои инструкции", encoding="utf-8")
    project = invoice_template()
    entry = project.export_full_project(tmp_path)
    assert entry.read_text(encoding="utf-8") == project.source()
    assert instructions.read_text(encoding="utf-8") == "Мои инструкции"


@pytest.mark.parametrize("name", ["app.py", "test_app.py", "README.md", ".gitignore"])
def test_full_export_preserves_existing_files(tmp_path: Path, name: str) -> None:
    path = tmp_path / name
    path.write_text("Мои изменения", encoding="utf-8")
    with pytest.raises(FileExistsError):
        invoice_template().export_full_project(tmp_path)
    assert list(tmp_path.iterdir()) == [path]
    assert path.read_text(encoding="utf-8") == "Мои изменения"
