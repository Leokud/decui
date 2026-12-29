from __future__ import annotations

import datetime
import logging
import os
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from contextvars import ContextVar
from copy import deepcopy
from decimal import ROUND_DOWN, Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import TracebackType
from typing import TYPE_CHECKING, Any, Callable, Self, TypeVar

from sqlalchemy import URL, create_engine, event as sa_event, false, func, select, text as sa_text
from sqlalchemy.exc import DataError, IntegrityError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from .accounts import AccountStore, current_account
from .fields import DecimalField, RefField
from .files import copy_sqlite, publish_new_file
from .numbering import NumberingService
from .persistence.fields import coerce_from_db as _coerce_from_db, coerce_to_db as _coerce_to_db
from .persistence.migrations import Schema
from .persistence.models import Base, ModelMap
from .persistence.preferences import PreferenceStore
from .persistence.queries import apply_filters
from .registry import Registry, current_registry
from .sequence import current_role
from .workflow import WorkflowEvent

if TYPE_CHECKING:
    from .entity import Document, Entity, ParentRollup

type _CompletionNotice = tuple[type[Entity], int, str, str]

T = TypeVar("T")
TEntity = TypeVar("TEntity", bound="Entity")

logger = logging.getLogger(__name__)


def _chunked(items: Iterable[T], size: int = 500) -> Iterator[list[T]]:
    batch: list[T] = []
    for item in items:
        batch.append(item)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def _translate_sql_error(action: str, exc: SQLAlchemyError) -> ValueError | RuntimeError:
    """Log the underlying SQLAlchemy exception and return a user-safe Russian error."""
    logger.error("Ошибка базы данных при %s: %s", action, exc, exc_info=exc)
    orig: Any = getattr(exc, "orig", None)
    upper = str(orig if orig is not None else exc).upper()

    if "UNIQUE CONSTRAINT" in upper:
        return ValueError("Нарушена уникальность: запись с таким значением уже существует.")
    if "FOREIGN KEY CONSTRAINT" in upper:
        return ValueError(
            "Операция невозможна: на запись ссылаются другие данные или указана несуществующая ссылка."
        )
    if "NOT NULL CONSTRAINT" in upper:
        return ValueError("Не заполнено обязательное поле.")
    if "CHECK CONSTRAINT" in upper:
        return ValueError("Значение не соответствует ограничениям базы данных.")
    if isinstance(exc, IntegrityError):
        return ValueError(f"Нарушена целостность данных при {action}.")
    if "LOCKED" in upper or "BUSY" in upper:
        return RuntimeError("База данных временно заблокирована другим процессом. Повторите попытку.")
    if "READONLY" in upper or "READ-ONLY" in upper:
        return RuntimeError("База данных открыта только для чтения.")
    if "NO SUCH TABLE" in upper or "NO SUCH COLUMN" in upper:
        return RuntimeError("Структура базы данных не соответствует текущей схеме приложения.")
    if "DISK I/O" in upper or "MALFORMED" in upper or "NOT A DATABASE" in upper or "CORRUPT" in upper:
        return RuntimeError("Файл базы данных повреждён или недоступен для чтения и записи.")
    if "DISK" in upper and "FULL" in upper:
        return RuntimeError("Недостаточно места на диске для записи в базу данных.")
    if isinstance(exc, DataError):
        return ValueError(f"Некорректный формат или размер данных при {action}.")
    if isinstance(exc, OperationalError):
        return RuntimeError(f"Ошибка доступа к базе данных при {action}. Подробности записаны в журнал.")
    return RuntimeError(f"Ошибка базы данных при {action}. Подробности записаны в журнал.")


def _enable_fk(dbapi_con: Any, _con_record: Any) -> None:
    try:
        cursor = dbapi_con.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.execute("PRAGMA busy_timeout = 5000")
        cursor.close()
    except Exception:
        logger.warning("Не удалось настроить параметры подключения SQLite.", exc_info=True)


class Database:
    """Persistence layer — creates SQLAlchemy models, manages sessions, CRUD."""

    def __init__(
        self, path: str = ":memory:", echo: bool = False, *,
        registry: Registry | None = None,
        column_renames: dict[str, dict[str, str]] | None = None,
        table_part_renames: dict[str, dict[str, str]] | None = None,
    ) -> None:
        self._last_error: str | None = None
        self._path = path
        self._ready = False
        self._migration_messages: list[str] = []
        self._closed = False
        self._active_sessions = 0
        declarations = registry if registry is not None else current_registry()
        self._models = ModelMap(declarations.snapshot(), Base)
        self._base = self._models.base
        tables = self._base.metadata.tables
        self._workflow_events_table = tables["_erp_workflow_events"]
        self._list_settings = PreferenceStore(tables["_erp_list_settings"], "entity", "settings")
        self._list_variants = PreferenceStore(tables["_erp_list_variants"], "entity", "settings")
        self._report_variants = PreferenceStore(tables["_erp_report_variants"], "report", "params")
        self.notification_handler: Callable[[str], None] | None = None
        self._write_state: ContextVar[tuple[Session, list[Callable[[], None]], list[_CompletionNotice]] | None] = (
            ContextVar("write_state", default=None)
        )
        try:
            self._engine = create_engine(
                URL.create("sqlite", database=path),
                echo=echo,
                connect_args={"check_same_thread": False},
            )
            sa_event.listen(self._engine, "connect", _enable_fk)
            self._session_factory = sessionmaker(bind=self._engine)
            self._models.prepare(self._engine)
            self.numbering = NumberingService(self._engine)
            self._schema = Schema(self._engine, self._models)
            self._migration_messages = self._schema.upgrade(column_renames or {}, table_part_renames or {})
            self._base.metadata.create_all(self._engine)
            self._schema.save_fingerprint()
            self._backfill_parent_rollups()
            self._ready = True
        except SQLAlchemyError as exc:
            self._last_error = str(_translate_sql_error("инициализации базы данных", exc))
        except Exception as exc:
            logger.exception("Ошибка при инициализации базы данных")
            self._last_error = str(exc) or type(exc).__name__

    @property
    def registry(self) -> Registry:
        """The application declarations captured when the database was opened."""
        return self._models.registry

    @property
    def ready(self) -> bool:
        """Whether initialization succeeded and the database is still open."""
        return self._ready

    @property
    def last_error(self) -> str | None:
        """Startup error, if any. Closing a database preserves this diagnostic."""
        return self._last_error

    @property
    def migration_messages(self) -> tuple[str, ...]:
        """Messages from the last successful schema upgrade."""
        return tuple(self._migration_messages)

    def _get_entity_model(self, entity_class: type) -> type | None:
        return self._models.entities.get(entity_class)

    def _require_entity_model(self, entity_class: type) -> type:
        model = self._get_entity_model(entity_class)
        if model is None:
            raise RuntimeError(
                f"Модель для {entity_class.__name__} не создана. "
                "Включите класс в реестр до открытия базы данных."
            )
        return model

    def _get_tp_model(self, entity_class: type, tp_name: str) -> type | None:
        return self._models.parts.get((entity_class, tp_name))

    def _get_register_model(self, register_cls: type) -> type | None:
        return self._models.registers.get(register_cls)

    @classmethod
    def memory(cls, echo: bool = False, *, registry: Registry | None = None) -> Self:
        """Create an in-memory database using the supplied or active metadata."""
        return cls(":memory:", echo=echo, registry=registry)

    def __enter__(self) -> Self:
        """Check startup and take responsibility for releasing database connections."""
        try:
            self._check_ready()
        except RuntimeError:
            self.close()
            raise
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        """Release pooled connections. Finish any active transaction before closing."""
        if self._closed:
            return
        if self._active_sessions:
            raise RuntimeError("Завершите транзакцию или сеанс перед закрытием базы данных.")
        if hasattr(self, "_engine"):
            self._engine.dispose()
        self._ready = False
        self._closed = True

    def new(self, entity_class: type[TEntity], /, **values: Any) -> TEntity:
        """Construct an unsaved record using form defaults, with explicit values taking precedence."""
        self._check_ready()
        self._require_entity_model(entity_class)
        meta = entity_class._meta
        with self.registry.activate():
            for name, default in meta.defaults.items():
                if name not in values and (name in meta.fields or name in meta.table_parts):
                    values[name] = default(self) if callable(default) else default
            return entity_class(**values)

    def _schema_hash(self) -> str:
        return self._schema.fingerprint()

    def _init_models(self) -> None:
        """Backward-compatible wrapper ensuring models and tables exist."""
        self._check_ready()
        self._models.prepare(self._engine)
        self._base.metadata.create_all(self._engine)

    @contextmanager
    def session(self) -> Iterator[Session]:
        # Initial rollup backfill uses a session before startup is complete.
        if self._closed or self._last_error is not None:
            self._check_ready()
        state = self._write_state.get()
        if state is not None:
            yield state[0]
            return
        sess = self._session_factory()
        self._active_sessions += 1
        try:
            yield sess
            sess.commit()
        except BaseException:
            sess.rollback()
            raise
        finally:
            try:
                sess.close()
            finally:
                self._active_sessions -= 1

    @contextmanager
    def _preference_session(self, action: str) -> Iterator[Session]:
        self._check_ready()
        try:
            with self.session() as session:
                yield session
        except SQLAlchemyError as exc:
            raise _translate_sql_error(action, exc) from exc

    def list_settings(self, entity: type) -> dict[str, Any] | None:
        with self._preference_session("чтении настроек списка") as session:
            return self._list_settings.load(session, entity.__name__)

    def save_list_settings(self, entity: type, settings: dict[str, Any]) -> None:
        with self._preference_session("сохранении настроек списка") as session:
            self._list_settings.save(session, entity.__name__, settings)

    def list_variants(self, entity: type) -> dict[str, dict[str, Any]]:
        with self._preference_session("чтении вариантов списка") as session:
            return self._list_variants.variants(session, entity.__name__)

    def save_list_variant(self, entity: type, name: str, settings: dict[str, Any]) -> None:
        with self._preference_session("сохранении варианта списка") as session:
            self._list_variants.save(session, entity.__name__, settings, name=name)

    def delete_list_variant(self, entity: type, name: str) -> None:
        with self._preference_session("удалении варианта списка") as session:
            self._list_variants.delete(session, entity.__name__, name)

    def report_variants(self, report: str) -> dict[str, dict[str, Any]]:
        """Read named report settings for the current application user."""
        with self._preference_session("чтении вариантов отчёта") as session:
            return self._report_variants.variants(session, report)

    def save_report_variant(self, report: str, name: str, params: dict[str, Any]) -> None:
        with self._preference_session("сохранении варианта отчёта") as session:
            self._report_variants.save(session, report, params, name=name)

    def delete_report_variant(self, report: str, name: str) -> None:
        with self._preference_session("удалении варианта отчёта") as session:
            self._report_variants.delete(session, report, name)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Group related writes into one SQLite transaction."""
        self._check_ready()
        with self._write_transaction():
            yield

    @contextmanager
    def _write_transaction(self) -> Iterator[Session]:
        state = self._write_state.get()
        if state is not None:
            sess, restore, notifications = state
            start = len(restore)
            first_notification = len(notifications)
            try:
                with self.registry.activate(), sess.begin_nested():
                    yield sess
            except BaseException:
                for undo in reversed(restore[start:]):
                    undo()
                del restore[start:]
                del notifications[first_notification:]
                raise
            return

        restore: list[Callable[[], None]] = []
        notifications: list[_CompletionNotice] = []
        messages: list[str] = []
        try:
            with self.registry.activate(), self.session() as sess:
                # Start the transaction before hook reads and SQLite savepoints.
                sess.connection().exec_driver_sql("BEGIN IMMEDIATE")
                token = self._write_state.set((sess, restore, notifications))
                try:
                    yield sess
                    for target, parent_id, field, message in dict.fromkeys(notifications):
                        model = self._get_entity_model(target)
                        assert model is not None
                        parent = sess.get(model, parent_id)
                        if parent is not None and getattr(parent, field) == 100:
                            messages.append(message)
                finally:
                    self._write_state.reset(token)
        except BaseException:
            for undo in reversed(restore):
                undo()
            raise
        if self.notification_handler is not None:
            for message in messages:
                try:
                    self.notification_handler(message)
                except Exception:
                    logger.exception("Не удалось показать уведомление.")

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    @staticmethod
    def allows(entity_class: type, action: str) -> bool:
        rules = entity_class.__permissions__
        if rules is None:
            return True
        account = current_account()
        if account is None:
            return False
        if account.role == "admin":
            return True
        return account.role in rules.get("read", ()) and account.role in rules.get(action, ())

    def _require_permission(self, entity_class: type, action: str) -> None:
        if not self.allows(entity_class, action):
            raise PermissionError("Операция недоступна для текущей роли.")

    @staticmethod
    def _owner_condition(entity_class: type, model: Any) -> Any:
        owner = entity_class.__owner_field__
        account = current_account()
        if owner is None or (account and account.role == "admin"):
            return None
        return getattr(model, owner) == account.login if account else false()

    def _read_condition(self, entity_class: type, model: Any) -> Any:
        if not self.allows(entity_class, "read"):
            return false()
        condition = self._owner_condition(entity_class, model)
        account = current_account()
        route = entity_class.__workflow__
        if condition is not None and account and route and route.uses_assignment:
            condition = condition | (getattr(model, route.assignee_field) == account.login)
        return condition

    def _visible_query(self, sess: Session, entity_class: type, model: Any, *, write: bool = False) -> Any:
        query = sess.query(model)
        condition = self._owner_condition(entity_class, model) if write else self._read_condition(entity_class, model)
        return query if condition is None else query.filter(condition)

    @staticmethod
    def can_edit(entity: Entity) -> bool:
        action = "create" if entity._id is None else "update"
        if not Database.allows(type(entity), action):
            return False
        return Database._can_write_record(entity)

    @staticmethod
    def can_read_field(entity_class: type, field: str) -> bool:
        roles = (entity_class.__field_read_roles__ or {}).get(field)
        if roles is None:
            return True
        account = current_account()
        return bool(account and (account.role == "admin" or account.role in roles))

    def masked_fields(self, entity_class: type) -> set[str]:
        return {field for field in (entity_class.__field_read_roles__ or {})
                if not self.can_read_field(entity_class, field)}

    @staticmethod
    def can_edit_field(entity_class: type, field: str) -> bool:
        if not Database.can_read_field(entity_class, field):
            return False
        roles = (entity_class.__field_write_roles__ or {}).get(field)
        if roles is None:
            return True
        account = current_account()
        return bool(account and (account.role == "admin" or account.role in roles))

    def _check_field_changes(self, entity: Entity, model: Any, sess: Session, *, creating: bool) -> None:
        masked = self.masked_fields(type(entity))
        for name in (entity.__field_write_roles__ or {}).keys() | masked:
            if "." in name or self.can_edit_field(type(entity), name):
                continue
            field = entity._meta.fields[name]
            expected = (
                _coerce_to_db(field, entity._protected_defaults.get(name))
                if creating else getattr(model, name)
            )
            actual = _coerce_to_db(field, entity._data.get(name))
            if not creating and name in masked and actual is None:
                continue
            if actual != expected:
                raise PermissionError(f"Текущая роль не может изменить реквизит «{field.display_name}».")

        for part_name, part in entity._meta.table_parts.items():
            protected = {
                name: field for name, field in part.fields.items()
                if not self.can_edit_field(type(entity), f"{part_name}.{name}")
            }
            if not protected:
                continue
            rows = entity._table_data.get(part_name, [])
            stored = []
            part_model = self._get_tp_model(type(entity), part_name)
            if not creating and part_model is not None:
                stored = sess.query(part_model).filter_by(parent_id=entity._id).order_by(part_model.id).all()
            if len(rows) < len(stored):
                raise PermissionError(f"Текущая роль не может удалить строки из «{part.verbose_name}».")
            for index, row in enumerate(rows):
                for name, field in protected.items():
                    if index < len(stored):
                        expected = getattr(stored[index], name)
                    else:
                        default = field.get_default()
                        expected = _coerce_to_db(field, field.to_python(default)) if default is not None else None
                    actual = _coerce_to_db(field, row.get(name))
                    if index < len(stored) and f"{part_name}.{name}" in masked and actual is None:
                        continue
                    if actual != expected:
                        raise PermissionError(
                            f"Текущая роль не может изменить «{field.display_name}» в строке {index + 1}."
                        )

    @staticmethod
    def _can_write_record(entity: Entity) -> bool:
        owner = entity.__owner_field__
        account = current_account()
        return owner is None or bool(account and (
            account.role == "admin" or entity._id is None or entity._data.get(owner) == account.login
        ))

    def can_delete(self, entity: Entity) -> bool:
        return self.allows(type(entity), "delete") and self._can_write_record(entity)

    @staticmethod
    def _require_full_entity(entity: Entity) -> None:
        if not entity._table_parts_loaded:
            raise ValueError(
                f"Перед изменением загрузите табличные части через db.get({type(entity).__name__}, {entity.id})."
            )

    def _remember_entity_for_rollback(self, entity: Entity) -> None:
        data = deepcopy(entity._data)
        tables = entity._table_data.copy()
        rows = {name: deepcopy(list(items)) for name, items in tables.items()}
        identifier = entity._id
        workflow_state = getattr(entity, "_workflow_state", None)

        def restore() -> None:
            entity._data.clear()
            entity._data.update(data)
            for name, items in tables.items():
                # Restore the exact draft, bypassing LineItemsCollection normalization and defaults.
                list.__setitem__(items, slice(None), rows[name])
            entity._table_data = tables
            object.__setattr__(entity, "_id", identifier)
            if entity.__workflow__ is not None:
                object.__setattr__(entity, "_workflow_state", workflow_state)

        state = self._write_state.get()
        assert state is not None
        state[1].append(restore)

    def _refresh_document_movements(self, document: Document) -> None:
        document.clear_movements(self)
        if document.is_posted:
            document.write_movements(self)

    @staticmethod
    def allows_command(entity_class: type, name: str) -> bool:
        if name not in entity_class._meta.commands:
            return False
        roles = entity_class.__command_roles__.get(name)
        account = current_account()
        return roles is None or bool(account and (account.role == "admin" or account.role in roles))

    def execute_command(self, entity: TEntity, name: str) -> TEntity:
        """Run a declared command and save its effects in one transaction."""
        from .entity import Document

        self._check_ready()
        self._require_entity_model(type(entity))
        if not self.can_edit(entity):
            raise PermissionError("Изменение записи недоступно.")
        command = entity._meta.commands.get(name)
        if command is None:
            raise ValueError(f"Команда «{name}» не найдена.")
        if not self.allows_command(type(entity), name):
            raise PermissionError("Команда недоступна для текущей роли.")
        self._require_full_entity(entity)
        with self._write_transaction():
            self._remember_entity_for_rollback(entity)
            command.execute(entity)
            self.save(entity, validate=True)
            if isinstance(entity, Document) and self.can_post(entity):
                self._refresh_document_movements(entity)
        return entity

    def post(self, document: TEntity) -> TEntity:
        """Validate and post a document, replacing its register movements atomically."""
        from .entity import Document

        self._check_ready()
        if not isinstance(document, Document):
            raise TypeError("Провести можно только документ.")
        self._require_entity_model(type(document))
        if not self.can_post(document):
            raise PermissionError("Проведение документа недоступно.")
        self._require_full_entity(document)
        with self.registry.activate():
            errors = document.validate()
        if errors:
            raise ValueError("\n".join(errors))

        with self._write_transaction():
            self._remember_entity_for_rollback(document)
            document.check_sequence(self)
            for name, command in document._meta.commands.items():
                if command.is_posting:
                    if not self.allows_command(type(document), name):
                        raise PermissionError("Команда проведения недоступна для текущей роли.")
                    command.execute(document)
                    break
            else:
                document._data["posted"] = True
            self.save(document, validate=True)
            self._refresh_document_movements(document)
        return document

    def unpost(self, document: TEntity) -> TEntity:
        """Cancel posting on the persisted document and return the refreshed record."""
        from .entity import Document

        self._check_ready()
        if not isinstance(document, Document) or document.id is None:
            raise ValueError("Отменить проведение можно только у сохранённого документа.")
        with self._write_transaction():
            stored = self.get(type(document), document.id)
            if stored is None or not self.can_post(stored):
                raise PermissionError("Отмена проведения недоступна.")
            state = self._write_state.get()
            assert state is not None
            if stored.is_posted:
                state[1].append(lambda: stored._data.__setitem__("posted", True))
                stored.unpost()
                self.save(stored)
                if stored.is_posted:
                    raise ValueError("Документ не удалось вернуть в черновик.")
                stored.clear_movements(self)
            previous = document._data["posted"]
            state[1].append(lambda: document._data.__setitem__("posted", previous))
            document._data["posted"] = False
        return stored

    def document_movements(self, document: Entity) -> dict[type, list[dict[str, Any]]]:
        """Read register rows written by this document and visible to the current user."""
        from .movement import get_records

        self._check_ready()
        if not document._meta.is_document or document.id is None:
            return {}
        entity = type(document)
        if self.masked_fields(entity) or self.get(entity, document.id) is None:
            raise PermissionError("Движения документа недоступны.")
        result: dict[type, list[dict[str, Any]]] = {}
        for register in self.registry.registers.values():
            rows = get_records(self, register, doc_type=entity.__name__, doc_id=document.id)
            if rows:
                result[register] = rows
        return result

    def can_post(self, entity: Entity) -> bool:
        return self.can_edit(entity) and self.allows(type(entity), "post") and not self.masked_fields(type(entity))

    def ensure_no_overlap(
        self, entity: Entity, key: str, start: str, end: str, *, message: str = "",
    ) -> None:
        """Reject incomplete or overlapping half-open intervals for the same key."""
        key_value, start_value, end_value = (entity._data.get(name) for name in (key, start, end))
        fields = entity._meta.fields
        if key_value in (None, "") or start_value is None or end_value is None:
            raise ValueError(f"Заполните «{fields[key].display_name}», «{fields[start].display_name}» и «{fields[end].display_name}».")
        start_value = _coerce_to_db(fields[start], start_value)
        end_value = _coerce_to_db(fields[end], end_value)
        if start_value >= end_value:
            raise ValueError(f"«{fields[end].display_name}» должно быть позже «{fields[start].display_name}».")
        model = self._get_entity_model(type(entity))
        if model is None:
            raise ValueError(f"Модель «{entity._meta.verbose_name}» недоступна.")
        # Check all reservations, including records hidden from this user.
        with self.session() as sess:
            query = sess.query(model.id).filter(
                getattr(model, key) == _coerce_to_db(fields[key], key_value),
                getattr(model, start) < end_value,
                getattr(model, end) > start_value,
            )
            if entity.id is not None:
                query = query.filter(model.id != entity.id)
            if query.first() is not None:
                raise ValueError(message or f"Интервал уже занят. Проверьте «{fields[key].display_name}» и выберите другое время.")

    def ensure_parent_date(
        self, entity: Entity, link: str, child_date: str, parent_date: str, *,
        no_later: bool, message: str = "",
    ) -> None:
        """Validate a linked date, comparing calendar days if either field is Date."""
        field = entity._meta.fields[link]
        assert isinstance(field, RefField)
        parent_id = _coerce_to_db(field, entity._data.get(link))
        value = _coerce_to_db(entity._meta.fields[child_date], entity._data.get(child_date))
        if parent_id is None or value is None:
            return
        parent = field.resolve_target(self.registry)
        model = self._get_entity_model(parent)
        if model is None:
            raise ValueError(f"Модель «{parent._meta.verbose_name}» недоступна.")
        with self.session() as sess:
            other = sess.scalar(select(getattr(model, parent_date)).where(model.id == parent_id))
        if other is None:
            raise ValueError(f"Заполните дату в связанной записи «{field.display_name}».")
        if isinstance(value, datetime.datetime) != isinstance(other, datetime.datetime):
            value = value.date() if isinstance(value, datetime.datetime) else value
            other = other.date() if isinstance(other, datetime.datetime) else other
        elif isinstance(value, datetime.datetime) and isinstance(other, datetime.datetime):
            # SQLite stores DateTime fields without an offset.
            value, other = value.replace(tzinfo=None), other.replace(tzinfo=None)
        if (no_later and value > other) or (not no_later and value < other):
            direction = "позже" if no_later else "раньше"
            label = entity._meta.fields[child_date].display_name
            remote = parent._meta.fields[parent_date].display_name
            raise ValueError(message or f"«{label}» не может быть {direction} поля «{remote}» в связанной записи.")

    def _refresh_parent_rollup(
        self, sess: Session, child: type[Entity], rule: ParentRollup, parent_ids: set[int] | None = None,
    ) -> None:
        if parent_ids is not None and not parent_ids:
            return
        ref = child._meta.fields[rule.link]
        assert isinstance(ref, RefField)
        target = ref.resolve_target(self.registry)
        parent_model = self._get_entity_model(target)
        child_model = self._get_entity_model(child)
        if parent_model is None or child_model is None:
            raise ValueError(f"Связанные модели «{child._meta.verbose_name}» и «{target._meta.verbose_name}» недоступны.")

        link = getattr(child_model, rule.link)
        count = func.count(child_model.id)
        aggregates = [count]
        if rule.operation == "sum":
            aggregates = [func.sum(getattr(child_model, rule.source))]
        elif rule.operation == "percent":
            status = getattr(child_model, rule.source)
            aggregates.append(count.filter(status == rule.completed))
        totals = select(link, *aggregates).where(link.is_not(None)).group_by(link)
        parents = select(parent_model)
        if parent_ids is not None:
            totals = totals.where(link.in_(parent_ids))
            parents = parents.where(parent_model.id.in_(parent_ids))
        values = {row[0]: row[1:] for row in sess.execute(totals)}
        target_field = target._meta.fields[rule.target]
        state = self._write_state.get()
        assert state is not None
        for parent in sess.scalars(parents):
            totals_for_parent = values.get(parent.id)
            value = (totals_for_parent[0] or 0) if totals_for_parent else 0
            if rule.operation == "percent" and totals_for_parent:
                total, completed = totals_for_parent
                scale = target_field.scale if isinstance(target_field, DecimalField) else 0
                value = (Decimal(100 * completed) / total).quantize(Decimal(1).scaleb(-scale), rounding=ROUND_DOWN)
            if (
                self.notification_handler is not None and rule.notification
                and rule.operation == "percent" and value == 100 and getattr(parent, rule.target) != 100
                and rule.target not in self.masked_fields(target)
                and self._visible_query(sess, target, parent_model).filter_by(id=parent.id).first() is not None
            ):
                state[2].append((target, parent.id, rule.target, rule.notification))
            setattr(parent, rule.target, target_field.to_python(value))

    def _backfill_parent_rollups(self) -> None:
        rules = {
            cls: cls.__parent_rollups__
            for cls in sorted(self.registry.entities.values(), key=lambda entity: entity.__name__)
            if cls.__parent_rollups__
        }
        if not rules:
            return
        signature = repr((self._schema_hash(), [(cls.__name__, values) for cls, values in rules.items()]))
        with self._write_transaction() as sess:
            config = sa_text("SELECT value FROM _erp_config WHERE key = 'parent_rollups'")
            if sess.scalar(config) == signature:
                return
            for child, child_rules in rules.items():
                for rule in child_rules:
                    self._refresh_parent_rollup(sess, child, rule)
            sess.execute(
                sa_text("INSERT OR REPLACE INTO _erp_config (key, value) VALUES ('parent_rollups', :signature)"),
                {"signature": signature},
            )

    def _update_parent_rollups(self, sess: Session, entity: Entity, model: Any, previous: dict[str, Any]) -> None:
        for rule in entity.__parent_rollups__:
            ids = {previous.get(rule.link), getattr(model, rule.link)} - {None}
            self._refresh_parent_rollup(sess, type(entity), rule, ids)

    def _cascade_rollup_sources(self, entity_class: type[Entity]) -> set[type[Entity]]:
        entities = self.registry.entities.values()
        sources = {item for item in entities if item.__parent_rollups__}
        if not sources:
            return set()
        children: dict[type[Entity], set[type[Entity]]] = {}
        for child in entities:
            for field in child._meta.fields.values():
                if isinstance(field, RefField) and field.on_delete == "CASCADE":
                    parent = field.resolve_target(self.registry)
                    children.setdefault(parent, set()).add(child)
        affected: set[type[Entity]] = set()
        pending = list(children.get(entity_class, ()))
        while pending:
            child = pending.pop()
            if child not in affected:
                affected.add(child)
                pending.extend(children.get(child, ()))
        return sources & affected

    def _register_query(self, sess: Session, model: Any, *, write: bool = False) -> Any:
        query = sess.query(model)
        for entity_class in self.registry.entities.values():
            if not entity_class.__owner_field__ and entity_class.__permissions__ is None and not entity_class.__field_read_roles__:
                continue
            document_model = self._get_entity_model(entity_class)
            if document_model is None:
                continue
            action = "post" if write else "read"
            condition = (
                self._owner_condition(entity_class, document_model)
                if self.allows(entity_class, action) and not self.masked_fields(entity_class) else false()
            )
            if condition is not None:
                visible_ids = select(document_model.id).where(condition)
                # NULL document types belong to independent register records.
                query = query.filter(
                    model.doc_type.is_(None) | (model.doc_type != entity_class.__name__)
                    | model.doc_id.in_(visible_ids)
                )
        return query

    def _require_register_document(self, sess: Session, doc_type: str | None, doc_id: int | None) -> None:
        for entity_class in self.registry.entities.values():
            if entity_class.__name__ != doc_type:
                continue
            self._require_permission(entity_class, "post")
            if self.masked_fields(entity_class):
                raise PermissionError("Закрытые реквизиты документа не позволяют записать движения.")
            if not entity_class.__owner_field__ and entity_class.__permissions__ is None:
                return
            model = self._get_entity_model(entity_class)
            if model is None or self._visible_query(sess, entity_class, model, write=True).filter(model.id == doc_id).first() is None:
                raise PermissionError("Документ регистра недоступен для текущего пользователя.")
            return

    def _entity_to_model(self, entity: Entity, model: Any) -> None:
        masked = self.masked_fields(type(entity)) if entity._id is not None else set()
        for name, field in entity._meta.fields.items():
            if name in masked:
                continue
            val = _coerce_to_db(field, entity._data.get(name))
            setattr(model, name, val)

    def _model_to_entity(
        self,
        model: Any,
        entity_class: type[TEntity],
    ) -> TEntity:
        data: dict[str, Any] = {}
        masked = self.masked_fields(entity_class)
        for name, field in entity_class._meta.fields.items():
            if name in masked:
                data[name] = None
                continue
            raw_val = getattr(model, name)
            data[name] = _coerce_from_db(field, raw_val)
        workflow = entity_class.__workflow__
        if workflow is not None:
            data[workflow.field] = workflow.state(data[workflow.field])
        instance = entity_class(**data)
        object.__setattr__(instance, "_masked_fields", masked)
        if workflow is not None:
            object.__setattr__(instance, "_workflow_state", data[workflow.field])
        object.__setattr__(instance, "_id", model.id)
        instance._table_parts_loaded = not entity_class._meta.table_parts
        return instance

    def _read_entities(
        self, sess: Session, query: Any, entity_class: type[TEntity], include_table_parts: bool,
    ) -> list[TEntity]:
        parts = entity_class._meta.table_parts if include_table_parts else {}
        if include_table_parts and (parts or entity_class.__owner_field__) and self._write_state.get() is None:
            # SQLite's default transaction mode does not start a transaction on SELECT.
            sess.connection().exec_driver_sql("BEGIN")
        # Protected defaults and custom field converters may consult the application registry.
        with self.registry.activate():
            entities = [self._model_to_entity(model, entity_class) for model in query.all()]
            if parts and entities:
                self._load_table_parts(sess, entity_class, entities)
        return entities

    def _load_table_parts(self, sess: Session, entity_class: type[TEntity], entities: list[TEntity]) -> None:
        from .entity import LineItemsCollection

        by_id = {entity.id: entity for entity in entities}
        ids = list(by_id)
        masked = self.masked_fields(entity_class)
        for name, part in entity_class._meta.table_parts.items():
            model = self._get_tp_model(entity_class, name)
            for entity in entities:
                entity._table_data[name] = LineItemsCollection(parent=entity, tp_meta=part)
            if model is None:
                continue
            # Keep IN lists within SQLite's bind-parameter limit.
            for batch in _chunked(ids, 500):
                rows = sess.query(model).filter(model.parent_id.in_(batch)).order_by(model.id)
                for row in rows:
                    by_id[row.parent_id]._table_data[name].append({
                        field_name: (
                            None if f"{name}.{field_name}" in masked
                            else _coerce_from_db(field, getattr(row, field_name))
                        )
                        for field_name, field in part.fields.items()
                    })
        for entity in entities:
            entity._table_parts_loaded = True

    def save(
        self, entity: TEntity, *, validate: bool = False, _workflow_action: str | None = None,
        _assigning_workflow: bool = False, _approval_only: bool = False, _draft_only: bool = False,
    ) -> TEntity:
        """Persist an entity (insert if new, update if existing)."""
        self._check_ready()
        self._require_permission(type(entity), "read" if _approval_only else ("create" if entity._id is None else "update"))
        self._require_full_entity(entity)
        model_class = self._require_entity_model(type(entity))
        if validate:
            with self.registry.activate():
                errs = entity.validate()
            if errs:
                raise ValueError("\n".join(errs))

        workflow = entity.__workflow__
        original_state = getattr(entity, "_workflow_state", None)

        try:
            with self._write_transaction() as sess:
                self._remember_entity_for_rollback(entity)
                creating = entity._id is None
                if creating:
                    model = model_class()
                else:
                    model = self._visible_query(
                        sess, type(entity), model_class, write=not _approval_only,
                    ).filter_by(id=entity._id).first()
                    if model is None:
                        if entity.__owner_field__:
                            raise PermissionError("Запись недоступна для текущего пользователя.")
                        raise ValueError(f"Запись {type(entity).__name__} с id={entity._id} не найдена.")
                was_posted = entity._meta.is_document and not creating and bool(model.posted)
                if _draft_only and was_posted:
                    raise ValueError("Документ проведён. Перепроведите его или отмените проведение перед сохранением.")
                previous_links = {} if creating else {
                    rule.link: getattr(model, rule.link) for rule in entity.__parent_rollups__
                }
                if _approval_only:
                    account = current_account()
                    if (
                        creating or workflow is None or not workflow.uses_assignment
                        or not account or getattr(model, workflow.assignee_field) != account.login
                        or not any(step.assigned_only and step.label == _workflow_action
                                   for step in workflow.actions(getattr(model, workflow.field)))
                    ):
                        raise PermissionError("В карточке доступен только назначенный переход.")
                owner = entity.__owner_field__
                if owner is not None:
                    account = current_account()
                    if account is None:
                        raise PermissionError("Войдите в приложение, чтобы сохранить запись.")
                    saved_owner = account.login if creating else getattr(model, owner)
                    entity._data[owner] = saved_owner
                derived = {name: (0 if creating else getattr(model, name)) for name in entity.__derived_fields__}
                entity._data.update(derived)
                if not _approval_only:
                    self._check_field_changes(entity, model, sess, creating=creating)
                entity.before_save(self)
                entity._data.update(derived)
                if owner is not None:
                    entity._data[owner] = saved_owner
                if entity._meta.is_document and not _approval_only:
                    if _draft_only and entity._data.get("posted"):
                        raise ValueError("Для проведения документа используйте кнопку «Провести».")
                    if bool(entity._data.get("posted")) != was_posted:
                        if self.masked_fields(type(entity)):
                            raise PermissionError("Закрытые реквизиты документа не позволяют провести его.")
                        self._require_permission(type(entity), "post")
                self._assign_number(entity, sess)
                workflow_event: tuple[str | None, str] | None = None
                event_action = _workflow_action
                role = current_role()
                account = current_account()
                login = account.login if account else None
                if workflow is not None:
                    persisted = workflow.initial if creating else workflow.state(getattr(model, workflow.field))
                    if original_state is not None and not creating and original_state != persisted:
                        raise ValueError("Статус записи изменился. Откройте запись заново.")
                    new_state = workflow.state(entity._data.get(workflow.field))
                    assignee = None
                    if workflow.uses_assignment:
                        assignee = None if creating else getattr(model, workflow.assignee_field)
                        desired = entity._data.get(workflow.assignee_field)
                        if desired != assignee and not (
                            _assigning_workflow and account is not None and account.role == "admin"
                            and new_state == persisted and not creating
                        ):
                            raise PermissionError("Назначение меняет администратор через действие согласования.")
                        if desired != assignee:
                            workflow_event = (persisted, persisted)
                            event_action = f"Назначен согласующий: {desired}"
                    workflow.validate_change(
                        persisted, new_state, creating=creating, role=role, action=_workflow_action,
                        login=login, assignee=assignee,
                    )
                    if creating or new_state != persisted:
                        workflow_event = (None if creating else persisted, new_state)
                    if workflow.post_states and entity._data.get("posted") and new_state not in workflow.post_states:
                        raise ValueError(f"Проведение недоступно в статусе «{new_state}».")
                    entity._data[workflow.field] = new_state
                    object.__setattr__(entity, "_workflow_state", new_state)
                if _approval_only and workflow is not None:
                    setattr(model, workflow.field, new_state)
                else:
                    self._entity_to_model(entity, model)
                if creating:
                    sess.add(model)
                    sess.flush()
                    object.__setattr__(entity, "_id", model.id)
                if not _approval_only:
                    self._save_table_parts(entity, sess, creating=creating)
                if workflow_event is not None:
                    previous, target = workflow_event
                    entity_table = self._models.tables[type(entity)]
                    sess.execute(self._workflow_events_table.insert().values(
                        entity=entity_table, entity_id=entity._id,
                        occurred_at=datetime.datetime.now(datetime.UTC).replace(tzinfo=None),
                        source=previous, target=target, action=event_action, role=role, login=login,
                    ))
                sess.flush()
                entity.after_save(self)
                self._update_parent_rollups(sess, entity, model, previous_links)
        except SQLAlchemyError as exc:
            raise _translate_sql_error("сохранении", exc) from exc
        masked = self.masked_fields(type(entity))
        if masked:
            object.__setattr__(entity, "_masked_fields", masked)
            for path in masked:
                part, separator, name = path.partition(".")
                if separator:
                    for row in entity._table_data.get(part, []):
                        row[name] = None
                else:
                    entity._data[part] = None
        return entity

    def transition(self, entity: TEntity, label: str) -> TEntity:
        """Apply a named workflow action to a saved record."""
        workflow = entity.__workflow__
        if workflow is None or entity._id is None:
            raise ValueError("Сначала сохраните запись с маршрутом согласования.")
        previous = entity._data.get(workflow.field)
        try:
            with self.transaction():
                current = self.get(type(entity), entity._id)
                if current is None or current._data.get(workflow.field) != workflow.state(previous):
                    raise ValueError("Статус записи изменился. Откройте запись заново.")
                step = next((item for item in workflow.actions(previous) if item.label == label), None)
                if step is None:
                    raise ValueError(f"Действие «{label}» недоступно для текущего статуса.")
                account = current_account()
                assignee = current._data.get(workflow.assignee_field) if workflow.uses_assignment else None
                if not step.allows(current_role(), account.login if account else None, assignee):
                    raise PermissionError("Действие недоступно текущему пользователю.")
                state = self._write_state.get()
                assert state is not None
                state[1].append(lambda: entity._data.__setitem__(workflow.field, previous))
                if not self.can_edit(current):
                    current._data[workflow.field] = step.target
                    return self.save(current, validate=True, _workflow_action=label, _approval_only=True)
                entity._data[workflow.field] = step.target
                return self.save(entity, validate=True, _workflow_action=label)
        except Exception:
            entity._data[workflow.field] = previous
            raise

    def assign_workflow(self, entity: TEntity, login: str) -> TEntity:
        workflow = entity.__workflow__
        account = current_account()
        if account is None or account.role != "admin":
            raise PermissionError("Назначать согласующего может администратор.")
        if workflow is None or not workflow.uses_assignment or entity._id is None:
            raise ValueError("Сначала сохраните запись с назначаемым согласованием.")
        login = login.strip().casefold()
        with self.transaction():
            if login not in {item.login for item in AccountStore(self).list_accounts()}:
                raise ValueError("Учётная запись согласующего не найдена.")
            field = workflow.assignee_field
            previous = entity._data.get(field)
            state = self._write_state.get()
            assert state is not None
            state[1].append(lambda: entity._data.__setitem__(field, previous))
            entity._data[field] = login
            return self.save(entity, validate=True, _assigning_workflow=True)

    def workflow_history(self, entity: Entity) -> list[WorkflowEvent]:
        """Return the current record's workflow history, latest event first."""
        self._check_ready()
        if entity._id is None or entity.__workflow__ is None:
            return []
        model = self._require_entity_model(type(entity))
        workflow_events = self._workflow_events_table
        events = workflow_events.c
        entity_table = self._models.tables[type(entity)]
        record = (events.entity == entity_table, events.entity_id == entity._id)
        start = (
            select(func.coalesce(func.max(events.id), 0))
            .where(*record, events.source.is_(None))
            .scalar_subquery()
        )
        # A creation event separates records if SQLite reuses a deleted row's id.
        query = select(workflow_events).where(*record, events.id >= start).order_by(events.id.desc())
        condition = self._read_condition(type(entity), model)
        if condition is not None:
            query = query.where(events.entity_id.in_(select(model.id).where(condition)))
        try:
            with self.session() as session:
                return [
                    WorkflowEvent(
                        event.occurred_at.replace(tzinfo=datetime.UTC), event.source, event.target, event.action, event.role, event.login,
                    )
                    for event in session.execute(query)
                ]
        except SQLAlchemyError as exc:
            raise _translate_sql_error("чтении истории согласования", exc) from exc

    def _save_table_parts(self, entity: Entity, sess: Session, *, creating: bool) -> None:
        masked = self.masked_fields(type(entity)) if not creating else set()
        for tp_name, tp in entity._meta.table_parts.items():
            model_class = self._get_tp_model(type(entity), tp_name)
            if model_class is None:
                continue
            parent_id = entity._id
            query = sess.query(model_class).filter_by(parent_id=parent_id)
            hidden_columns = [name for name in tp.fields if f"{tp_name}.{name}" in masked]
            preserved = []
            if hidden_columns:
                preserved = [{name: getattr(row, name) for name in hidden_columns}
                             for row in query.order_by(model_class.id).all()]
            query.delete()
            rows = entity._table_data.get(tp_name, [])
            for index, row_data in enumerate(rows):
                row = model_class(parent_id=parent_id)
                for name, fdef in tp.fields.items():
                    val = (preserved[index][name] if index < len(preserved) and name in hidden_columns
                           else _coerce_to_db(fdef, row_data.get(name)))
                    setattr(row, name, val)
                sess.add(row)

    def _assign_number(self, entity: Entity, session: Session) -> None:
        """Auto-assign a generated number if the entity has ``__numbering__``."""
        numbering_cfg = getattr(type(entity), "__numbering__", None)
        if not numbering_cfg or entity._id is not None:
            return
        prefix = numbering_cfg.get("prefix")
        if not prefix:
            return
        field_name = numbering_cfg.get(
            "field",
            "number" if entity._meta.is_document else "code",
        )
        pattern = numbering_cfg.get("pattern", "{seq:08d}")
        current = entity._data.get(field_name)
        if current:
            return
        period = None
        if entity._meta.is_document:
            doc_date = entity._data.get("date")
            if doc_date:
                if hasattr(doc_date, "date"):
                    doc_date = doc_date.date()
                period = doc_date
        entity._data[field_name] = self.numbering.next_number(
            prefix, pattern, period, session=session
        )

    def backup(self, destination: str | Path) -> Path:
        """Save a consistent SQLite snapshot to a new file."""
        self._check_ready()
        if self._write_state.get() is not None:
            raise RuntimeError("Завершите изменение данных перед резервным копированием.")
        path = Path(destination)
        with closing(self._engine.raw_connection()) as connection:
            source = connection.driver_connection
            protected = any(
                item.__owner_field__ or item.__permissions__ is not None or item.__field_read_roles__
                for item in self.registry.entities.values()
            )
            with closing(source.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = '_erp_accounts'"
            )) as cursor:
                protected = protected or cursor.fetchone() is not None
            account = current_account()
            if protected and (account is None or account.role != "admin"):
                raise PermissionError("Резервное копирование доступно администратору.")
            if os.path.lexists(path):
                raise FileExistsError(f"Файл уже существует: {path}")
            with TemporaryDirectory(prefix=".decui-backup-", dir=path.parent) as directory:
                temporary = Path(directory) / "snapshot.sqlite3"
                with closing(sqlite3.connect(temporary)) as target:
                    copy_sqlite(source, target)
                temporary.chmod(0o600)
                publish_new_file(temporary, path)
        return path

    def _check_ready(self) -> None:
        if self._closed:
            raise RuntimeError("База данных закрыта.")
        if not self._ready:
            raise RuntimeError(
                f"База данных не инициализирована: {self._last_error or 'неизвестная ошибка'}"
            )

    def get(self, entity_class: type[TEntity], id: int) -> TEntity | None:
        """Load a single entity by primary key (includes table part rows)."""
        self._check_ready()
        model_class = self._require_entity_model(entity_class)
        try:
            with self.session() as sess:
                query = self._visible_query(sess, entity_class, model_class).filter_by(id=id).limit(1)
                entities = self._read_entities(sess, query, entity_class, include_table_parts=True)
                return entities[0] if entities else None
        except SQLAlchemyError as exc:
            raise _translate_sql_error("загрузке", exc) from exc

    def list(self, entity_class: type[TEntity], *, include_table_parts: bool = False) -> list[TEntity]:
        """Return all visible entities, optionally including table part rows."""
        self._check_ready()
        model_class = self._require_entity_model(entity_class)
        try:
            with self.session() as sess:
                query = self._visible_query(sess, entity_class, model_class)
                return self._read_entities(sess, query, entity_class, include_table_parts)
        except SQLAlchemyError as exc:
            raise _translate_sql_error("чтении списка", exc) from exc

    def filter(
        self,
        entity_class: type[TEntity],
        *,
        order_by: str | None = None,
        limit: int | None = None,
        include_table_parts: bool = False,
        **kwargs: Any,
    ) -> list[TEntity]:
        """Return entities matching criteria.

        Supports Django-style lookup suffixes:
          ``__gt``, ``__gte``, ``__lt``, ``__lte``, ``__ne``,
          ``__in``, ``__contains``, ``__icontains``, ``__isnull``, ``__between=(lower, upper)``.
        Use ``__date_range=(start, end)`` for inclusive calendar dates on Date or DateTime fields.
        Either bound may be None. Set ``include_table_parts=True`` to load table part rows.
        """
        self._check_ready()
        model_class = self._require_entity_model(entity_class)
        try:
            with self.session() as sess:
                query = self._visible_query(sess, entity_class, model_class)
                query = apply_filters(
                    query, entity_class, model_class, kwargs,
                    can_read=self.can_read_field, order_by=order_by, limit=limit,
                )
                return self._read_entities(sess, query, entity_class, include_table_parts)
        except SQLAlchemyError as exc:
            raise _translate_sql_error("фильтрации", exc) from exc

    def initialize(self, setup: Callable[[Database], None]) -> bool:
        """Run a first-launch callback once per database, in one transaction."""
        with self.transaction(), self.session() as session:
            conn = session.connection()
            if conn.exec_driver_sql("PRAGMA user_version").scalar():
                return False
            setup(self)
            conn.exec_driver_sql("PRAGMA user_version = 1")
        return True

    def seed(self, entities: list[TEntity]) -> list[TEntity]:
        """Save a batch list of entities atomically in one transaction."""
        self._check_ready()
        if not entities:
            return []
        with self._write_transaction():
            return [self.save(e) for e in entities]

    def delete(self, entity: Entity) -> None:
        """Delete an entity and run its hooks in the same transaction."""
        self._check_ready()
        if entity._id is None:
            return
        self._require_permission(type(entity), "delete")
        model_class = self._require_entity_model(type(entity))
        try:
            with self._write_transaction() as sess:
                model = self._visible_query(sess, type(entity), model_class, write=True).filter_by(id=entity._id).first()
                if model is None and entity.__owner_field__:
                    raise PermissionError("Запись недоступна для текущего пользователя.")
                if model is not None:
                    entity.before_delete(self)
                    if entity._meta.is_document:
                        for register in self.registry.registers.values():
                            movement = self._get_register_model(register)
                            if movement is not None:
                                sess.query(movement).filter_by(doc_id=entity._id, doc_type=type(entity).__name__).delete()
                    sess.delete(model)
                    sess.flush()
                    entity.after_delete(self)
                    self._update_parent_rollups(sess, entity, model, {})
                    for child in self._cascade_rollup_sources(type(entity)):
                        for rule in child.__parent_rollups__:
                            self._refresh_parent_rollup(sess, child, rule)
        except SQLAlchemyError as exc:
            raise _translate_sql_error("удалении", exc) from exc

    def delete_by_id(self, entity_class: type[TEntity], id: int) -> None:
        """Delete an entity by primary key, including its business hooks."""
        entity = self.get(entity_class, id)
        if entity is not None:
            self.delete(entity)
