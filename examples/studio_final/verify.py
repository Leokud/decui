"""Check the three premiere assignments against an isolated Studio export."""

from __future__ import annotations

import importlib
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from decui import Database, get_records
from decui.ui.editors import set_editor_value
from decui.ui.form import AutoForm
from decui.studio_project import StudioProject


EARLY_DAY = date(2026, 11, 18)
LATE_DAY = date(2026, 11, 22)


def check_casting(program: ModuleType, db: Database, production: int) -> None:
    other = db.filter(program.Production, name="После дождя")[0]
    first_role = db.filter(program.StageRole, production=production)[0]
    wrong_role = db.filter(program.StageRole, production=other.id)[0]
    actor = db.filter(program.Actor, name="Лина Озёрная")[0]

    form = AutoForm(program.Audition, db)
    form.load_new({"production": production})
    role_editor = form.get_field_widget("role")
    production_editor = form.get_field_widget("production")
    assert role_editor.findData(first_role.id) >= 0
    assert role_editor.findData(wrong_role.id) < 0
    role_editor.setCurrentIndex(role_editor.findData(first_role.id))
    set_editor_value(production_editor, program.Audition._meta.fields["production"], other.id)
    assert role_editor.findData(first_role.id) < 0
    assert role_editor.findData(wrong_role.id) >= 0
    assert role_editor.currentData() is None
    form.close()

    with pytest.raises(ValueError, match="роль из указанного спектакля"):
        db.save(program.Audition(production=production, role=wrong_role.id, actor=actor.id), validate=True)
    with pytest.raises(ValueError, match="уже есть проба"):
        db.save(program.Audition(production=production, role=first_role.id, actor=actor.id), validate=True)

    report = program.Casting()
    assert len(report.execute(db, selected=production)) == 2
    approved = report.execute(db, selected=production, filter_choice="APPROVED")
    assert [row["actor"] for row in approved] == [actor.name]
    assert report.execute(db, selected=other.id) == []


def check_costs(program: ModuleType, db: Database, production: int) -> None:
    report = program.CostsAtDate()
    early = report.execute(db, selected=production, through=EARLY_DAY)
    late = report.execute(db, selected=production, through=LATE_DAY)
    assert {row["category"]: row["amount"] for row in early} == {
        "Декорации": Decimal("14000"), "Реклама": Decimal("6000"),
    }
    assert {row["category"]: row["amount"] for row in late} == {
        "Декорации": Decimal("20000"), "Реклама": Decimal("6000"),
    }
    assert report.execute(db, selected=production, through=date(2026, 11, 16)) == []

    newer = db.filter(program.CostRevision, production=production, amount=Decimal("20000"))[0]
    newer.amount = Decimal("99999")
    with pytest.raises(ValueError, match="Снимите проведение"):
        db.save(newer, validate=True)
    assert report.execute(db, selected=production, through=LATE_DAY) == late

    db.unpost(newer)
    reverted = report.execute(db, selected=production, through=LATE_DAY)
    assert {row["category"]: row["amount"] for row in reverted} == {
        "Декорации": Decimal("14000"), "Реклама": Decimal("6000"),
    }
    db.post(db.get(program.CostRevision, newer.id))
    assert report.execute(db, selected=production, through=LATE_DAY) == late


def check_prices(program: ModuleType, db: Database, production: int) -> int:
    report = program.PricesAtDate()
    early, late = db.filter(program.PricePlan, production=production, order_by="date", include_table_parts=True)
    assert report.execute(db, selected=production, through=LATE_DAY) == []
    assert early.cost is None and late.Zones[0]["price"] is None

    form = AutoForm(program.PricePlan, db)
    form.load_by_id(early.id)
    with patch.object(QMessageBox, "warning") as warning, patch.object(QMessageBox, "critical") as critical:
        assert form._run_post(), (warning.call_args, critical.call_args)
    form.close()
    db.post(late)

    early = db.get(program.PricePlan, early.id)
    assert early.cost == Decimal("20000") and early.revenue == Decimal("30000")
    assert late.cost == Decimal("26000") and late.revenue == Decimal("36000")

    def prices_on(day: date) -> dict[str, Decimal]:
        return {row["zone"]: row["price"] for row in report.execute(db, selected=production, through=day)}

    first_prices = {"STALL": Decimal("360.00"), "BALCONY": Decimal("210.00")}
    assert prices_on(EARLY_DAY) == first_prices
    assert prices_on(LATE_DAY) == {"STALL": Decimal("432.00"), "BALCONY": Decimal("252.00")}

    incomplete = program.PricePlan(production=production, date=datetime(2026, 11, 22))
    incomplete.Zones.add(zone="STALL", seats=10, weight=Decimal("1"))
    with pytest.raises(ValueError, match="партер и балкон по одному разу"):
        db.post(incomplete)

    no_budget = program.PricePlan(production=production, date=datetime(2026, 11, 16), Zones=list(late.Zones))
    with pytest.raises(ValueError, match="Сначала проведите"):
        db.post(no_budget)
    assert incomplete.id is None and no_budget.id is None

    late.surplus = Decimal("0")
    with pytest.raises(ValueError, match="Снимите проведение"):
        db.save(late, validate=True)
    restored_draft = db.unpost(late)
    assert not restored_draft.posted and restored_draft.cost is None
    assert all(row["price"] is None for row in restored_draft.Zones)
    assert prices_on(LATE_DAY) == first_prices
    assert len(get_records(db, program.PriceHistory, production=production)) == 2
    return early.id


def main() -> None:
    application = QApplication([])
    project = StudioProject.read(Path(__file__).with_name("premiere.decui.json"))
    with TemporaryDirectory(prefix="decui-final-acceptance-") as temp:
        directory = Path(temp)
        project.export(directory)
        sys.path.insert(0, str(directory))
        program = importlib.import_module("app")
        db_path = directory / "premiere.sqlite3"
        db = Database(str(db_path))
        assert db.initialize(program._seed_initial_data)
        production = db.filter(program.Production, name="Огни причала")[0].id

        check_casting(program, db, production)
        print("Пробы: зависимые ссылки, сохранение, дубликаты и отбор.")
        check_costs(program, db, production)
        print("Смета: срез на дату по двум ключам, черновик, отмена и восстановление редакции.")
        price_id = check_prices(program, db, production)
        print("Цены: проведение из формы, формула, отбор по дате, отказы и отмена проведения.")

        db._engine.dispose()
        reopened = Database(str(db_path))
        assert not reopened.initialize(program._seed_initial_data)
        assert reopened.get(program.PricePlan, price_id).posted
        assert len(reopened.list(program.PricePlan)) == 2
        reopened._engine.dispose()
        print("SQLite: данные и проведение сохранились после повторного открытия.")
    application.quit()


if __name__ == "__main__":
    main()
