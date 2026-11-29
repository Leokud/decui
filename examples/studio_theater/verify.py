"""Run acceptance checks against a fresh export of the Theater Studio project."""

from __future__ import annotations

import importlib
import sys
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType

from PySide6.QtWidgets import QApplication

from decui import Database, get_balance
from decui.studio_project import StudioProject
from decui.ui.editors import set_editor_value
from decui.ui.form import AutoForm
from decui.ui.report_view import ReportView


DEMO_DAY = date(2026, 11, 20)


def check_schedule(app: ModuleType, db: Database) -> int:
    main_hall, small_hall = db.list(app.Room)
    rehearsal, premiere, reading = db.list(app.Booking)
    report = app.Schedule()
    assert len(report.execute(db, date_from=DEMO_DAY, date_to=DEMO_DAY)) == 3
    assert len(report.execute(db, selected=main_hall.id, filter_choice="False")) == 2
    assert [row["name"] for row in report.execute(db, filter_choice="True")] == [reading.name]
    assert not report.execute(db, date_from=DEMO_DAY + timedelta(days=1))

    view = ReportView(app.Schedule, db)
    opened = []
    view.drill_down_requested.connect(lambda entity, key: opened.append((entity, key)))
    view._table.doubleClicked.emit(view._table.model().index(0, 0))
    assert opened == [(app.Booking, rehearsal.id)]
    view.close()

    form = AutoForm(app.Booking, db)
    form.load_new()
    for key, value in {
        "name": "Разбор спектакля", "room": main_hall.id,
        "day": DEMO_DAY, "starts": time(20), "ends": time(21),
    }.items():
        set_editor_value(form._widgets[key], app.Booking._meta.fields[key], value)
    assert form._save()
    booking_id = form._entity.id
    assert db.get(app.Booking, booking_id).starts == time(20)
    form.close()

    clash = app.Booking(name="Проба", room=main_hall.id, day=DEMO_DAY, starts=time(17), ends=time(19))
    try:
        db.save(clash, validate=True)
    except ValueError as error:
        assert "Зал уже забронирован" in str(error)
    else:
        raise AssertionError("Ожидался отказ при пересечении интервалов")
    assert clash.id is None

    invalid = app.Booking(name="Ночная проба", room=small_hall.id, day=DEMO_DAY, starts=time(22), ends=time(23, 15))
    try:
        db.save(invalid, validate=True)
    except ValueError as error:
        assert "09:00 до 23:00" in str(error)
    else:
        raise AssertionError("Ожидался отказ при выходе за часы работы")

    premiere.canceled = True
    db.save(premiere, validate=True)
    clash.starts = time(18)
    db.save(clash, validate=True)
    db.save(clash, validate=True)
    db.save(app.Booking(
        name="Проба в другом зале", room=small_hall.id, day=DEMO_DAY,
        starts=time(18), ends=time(19),
    ), validate=True)
    db.save(app.Booking(
        name="Проба на следующий день", room=main_hall.id, day=DEMO_DAY + timedelta(days=1),
        starts=time(18), ends=time(19),
    ), validate=True)
    return booking_id


def check_stock(app: ModuleType, db: Database) -> None:
    lantern = db.list(app.Prop)[0]
    issue = db.list(app.PropIssue, include_table_parts=True)[0]

    def units() -> int:
        return get_balance(db, app.PropStock, prop=lantern.id)[0]["units"]

    assert units() == 7
    later = app.PropBalances().execute(db, through=DEMO_DAY, selected=lantern.id)
    earlier = app.PropBalances().execute(db, through=DEMO_DAY - timedelta(days=1), selected=lantern.id)
    assert [row["units"] for row in later] == [7]
    assert [row["units"] for row in earlier] == [10]

    excessive = app.PropIssue(booking=issue.booking, date=datetime(2026, 11, 20, 16))
    excessive.Items.add(prop=lantern.id, units=4)
    excessive.Items.add(prop=lantern.id, units=4)
    try:
        db.post(excessive)
    except ValueError as error:
        assert "Реквизита недостаточно" in str(error)
    else:
        raise AssertionError("Ожидался отказ при суммарном расходе больше остатка")
    assert excessive.id is None and units() == 7

    issue.Items[0]["units"] = 2
    db.post(issue)
    db.post(issue)
    assert units() == 8
    db.unpost(issue)
    assert units() == 10


def check_expenses(app: ModuleType, db: Database) -> None:
    report = app.ExpensesByBooking()
    rows = report.execute(db, date_from=DEMO_DAY, date_to=DEMO_DAY)
    assert {row["booking"]: row["total"] for row in rows} == {
        "Премьера «Огни»": Decimal("300.00"),
        "Генеральная репетиция": Decimal("50.00"),
    }
    assert sum(row["total"] for row in rows) == Decimal("350.00")
    assert not report.execute(db, date_to=DEMO_DAY - timedelta(days=1))
    premiere = db.filter(app.Booking, name="Премьера «Огни»")[0]
    assert [row["total"] for row in report.execute(db, selected=premiere.id)] == [Decimal("300.00")]
    expense = db.filter(app.Expense, booking=premiere.id, posted=True, include_table_parts=True)[0]
    assert [row["amount"] for row in expense.Items] == [Decimal("241.00"), Decimal("59.00")]
    db.unpost(expense)
    assert not report.execute(db, selected=premiere.id)


def main() -> None:
    qt_app = QApplication([])
    project = StudioProject.read(Path(__file__).with_name("theater.decui.json"))
    with TemporaryDirectory(prefix="decui-theater-acceptance-") as temp:
        directory = Path(temp)
        project.export(directory)
        sys.path.insert(0, str(directory))
        app = importlib.import_module("app")
        db_path = directory / "theater.sqlite3"
        db = Database(str(db_path))
        assert db.initialize(app._seed_initial_data)
        booking_id = check_schedule(app, db)
        print("Расписание: формы, открытие карточки, интервалы, отмена и отборы.")
        check_stock(app, db)
        print("Реквизит: остаток на дату, отказ, перепроведение и отмена проведения.")
        check_expenses(app, db)
        print("Финансы: расчёты, отборы, черновики и снятие проведения.")
        db._engine.dispose()
        reopened = Database(str(db_path))
        assert not reopened.initialize(app._seed_initial_data)
        assert reopened.get(app.Booking, booking_id).name == "Разбор спектакля"
        reopened._engine.dispose()
        print("SQLite: повторное открытие сохраняет изменения без дублирования начальных данных.")
    qt_app.quit()


if __name__ == "__main__":
    main()
