"""Contracts for CLI output consumed by tools and agents."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from decui import Catalog, Database, Registry, String, catalog, cli, current_registry, current_role, define_role
from decui.studio_project import order_invoice_template


def _command(*args: str | Path, status: int = 0) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "decui", *args],
        capture_output=True, encoding="utf-8", timeout=30,
        env={**os.environ, "PYTHONIOENCODING": "cp1252", "QT_QPA_PLATFORM": "offscreen"},
    )
    assert result.returncode == status, result.stdout + result.stderr
    assert result.stderr == ""
    return result.stdout


def test_modular_template_can_be_checked_described_and_tested(tmp_path: Path) -> None:
    project = tmp_path / "Магазин"
    _command("new", project, "--template", "modular")
    assert {p.name for p in (project / "workshop_app").glob("*.py")} == {
        "__init__.py", "catalogs.py", "orders.py", "reports.py",
    }
    agent_guide = (project / "AGENTS.md").read_text(encoding="utf-8")
    assert "workshop_app/orders.py" in agent_guide
    assert "decui check app.py --json" in agent_guide
    checked = json.loads(_command("check", "--json", project))
    described = json.loads(_command("describe", project, "--json"))
    assert checked == described
    assert checked["schema_version"] == 1 and checked["ok"]
    assert checked["errors"] == checked["warnings"] == checked["messages"] == []
    app = checked["project"]
    assert (app["source"], app["title"]) == ("python", "Магазин")
    customer, product, order = app["entities"]
    assert [customer["name"], product["name"], order["name"]] == ["Customer", "Product", "SalesOrder"]
    assert order["kind"] == "document"
    assert order["file"] == "workshop_app/orders.py"
    assert order["commands"] == [{"name": "post_order", "label": "Провести"}]
    assert order["table_parts"][0]["fields"][0]["target"] == "Product"
    assert order["fields"][0]["target"] == "Customer"
    assert app["reports"][0]["columns"][-1] == {"name": "total", "label": "Сумма"}
    assert app["reports"][0]["params"][0]["type"] == "Date"
    assert app["reports"][0]["file"] == "workshop_app/reports.py"
    assert "1 passed" in _command("test", "-q", project)


def test_check_json_lists_invalid_references_and_separates_warnings(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text(
        """from decui import Document, Ref, RefDimension, RefParam, Report, Resource, document, ledger, report, tab_part
import sys
print("Вывод приложения")
print("Журнал приложения", file=sys.stderr)

@document
class Order(Document):
    customer = Ref('Buyer')
    @tab_part
    class Lines:
        product = Ref('Item')

@report
class Orders(Report):
    buyer = RefParam('Покупатель', 'Buyer')

@ledger
class Stock:
    product = RefDimension('Item', 'Товар')
    balance = Resource('Количество')
""", encoding="utf-8",
    )
    result = json.loads(_command("check", tmp_path, "--json", status=1))
    assert not result["ok"]
    assert [e["path"] for e in result["errors"]] == [
        "Order.customer", "Order.Lines.product", "Orders.buyer", "Stock.product",
    ]
    assert all(e["code"] == "unregistered_reference" and e["message"] for e in result["errors"])
    assert {w["code"] for w in result["warnings"]} == {"missing_main_guard", "missing_representation_field"}
    project = result["project"]
    assert project["reports"][0]["params"][0]["target"] == "Buyer"
    assert project["registers"][0]["dimensions"][0]["target"] == "Item"
    assert project["registers"][0]["file"] == "app.py"
    assert project["registers"][0]["resources"][0]["type"] == "Decimal"
    # Describing an incomplete project should still return the same metadata.
    assert json.loads(_command("describe", tmp_path, "--json"))["project"] == project


def test_check_json_isolates_imports_roles_and_explicit_registries(
    tmp_path: Path, isolated_registry: Registry, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    define_role("outside", [])

    @catalog
    class External(Catalog):
        pass

    saved_module = ModuleType("models")
    monkeypatch.setitem(sys.modules, "models", saved_module)
    saved_path = sys.path.copy()
    old_role = current_role()
    for app_name in ("First", "Second", "First"):
        path = tmp_path / app_name
        path.mkdir(exist_ok=True)
        (path / "models.py").write_text(
            f"""from decui import Registry, Catalog, catalog, define_role, set_role

set_role("test-user")

@catalog
class Hidden(Catalog):
    pass

with Registry().activate() as registry:
    define_role("{app_name}", [])
    @catalog
    class {app_name}(Catalog):
        pass
""", encoding="utf-8",
        )
        (path / "app.py").write_text("from models import registry\n", encoding="utf-8")
        args = argparse.Namespace(file=str(path), json=True)
        for command in (cli.cmd_check, cli.cmd_describe):
            assert command(args) == 0
            project = json.loads(capsys.readouterr().out)["project"]
            assert [item["name"] for item in project["entities"]] == [app_name]
            assert project["roles"] == [app_name]
            assert sys.modules["models"] is saved_module and sys.path == saved_path
            assert current_registry() is isolated_registry
            assert current_role() == old_role
            assert isolated_registry.entities == {"External": External}
            assert list(isolated_registry.roles) == ["outside"]


@pytest.mark.parametrize("command", ["check", "describe"])
def test_json_failures_are_machine_readable_and_leave_no_imports(
    tmp_path: Path, command: str, capsys: pytest.CaptureFixture[str], isolated_registry: Registry,
) -> None:
    args = argparse.Namespace(file=str(tmp_path), json=True)
    callback = cli.cmd_check if command == "check" else cli.cmd_describe
    entrypoint = tmp_path / "app.py"
    for source in (None, 'print("строка")\nraise SystemExit(7)', 'class Broken:\n', 'raise ValueError("Ошибка")'):
        if source is not None:
            entrypoint.write_text(source, encoding="utf-8")
        assert callback(args) == 1
        captured = capsys.readouterr()
        assert not captured.err
        data = json.loads(captured.out)
        assert data["ok"] is False and data["project"] is None
        assert data["errors"][0]["code"] and data["errors"][0]["message"]
        assert current_registry() is isolated_registry
        assert "_decui_project_target" not in sys.modules


def test_json_studio_description_uses_only_metadata_and_preserves_output(tmp_path: Path) -> None:
    project = order_invoice_template()
    project.logic = "raise RuntimeError('Не выполнять этот код')"
    project.write(tmp_path / "orders.decui.json")
    output = tmp_path / "метаданные.json"
    assert _command("describe", tmp_path, "--json", "-o", output) == ""
    content = output.read_text(encoding="utf-8")
    assert "Не выполнять этот код" not in content
    snapshot = json.loads(content)["project"]
    assert (snapshot["source"], snapshot["title"]) == ("studio", project.title)
    assert snapshot["registers"][0]["kind"] == "accumulation"
    assert snapshot["registers"][0]["dimensions"][0]["target"]
    assert snapshot["reports"][0]["columns"]
    assert any(entity["table_parts"] for entity in snapshot["entities"])
    error = json.loads(_command("describe", tmp_path, "--json", "-o", output, status=1))
    assert error["errors"][0]["code"] == "write_error"
    assert output.read_text(encoding="utf-8") == content


def test_json_backup_check_preserves_original_and_returns_migration_messages(
    tmp_path: Path, isolated_registry: Registry, capsys: pytest.CaptureFixture[str],
) -> None:
    @catalog
    class Buyer(Catalog):
        old_name: str = String()

    backup = tmp_path / "shop.sqlite3"
    with Database(str(backup)) as db:
        db.save(Buyer(old_name="Покупатель"))
    before = backup.read_bytes()
    (tmp_path / "app.py").write_text(
        'from decui import Catalog, String, catalog\n'
        '@catalog\nclass Buyer(Catalog):\n    name = String()\n'
        '_DECUI_COLUMN_RENAMES = {"Buyer": {"old_name": "name"}}\n', encoding="utf-8",
    )
    args = argparse.Namespace(file=str(tmp_path), json=True, backup=backup)
    assert cli.cmd_check(args) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] and any("old_name" in entry for entry in data["messages"])
    assert backup.read_bytes() == before
    args.backup = tmp_path / "missing.sqlite3"
    assert cli.cmd_check(args) == 1
    assert json.loads(capsys.readouterr().out)["errors"][0]["code"] == "invalid_backup"
