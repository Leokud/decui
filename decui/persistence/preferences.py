"""Owner-scoped persistence shared by list settings and named list/report variants."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlalchemy import Table, select
from sqlalchemy.dialects.sqlite import insert

from ..accounts import current_account

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


class PreferenceStore:
    """Bind a settings table once. The caller owns the transaction and session."""

    def __init__(self, table: Table, scope: str, payload: str) -> None:
        self._table = table
        self._scope = scope
        self._payload = payload

    def _key(self, target: str, name: str | None = None) -> dict[str, str]:
        account = current_account()
        key = {"owner": account.login if account else "", self._scope: target}
        if name is not None:
            key["name"] = name
        return key

    def load(self, session: Session, target: str) -> dict[str, Any] | None:
        query = select(self._table.c[self._payload]).filter_by(**self._key(target))
        return session.scalar(query)

    def variants(self, session: Session, target: str) -> dict[str, dict[str, Any]]:
        columns = self._table.c
        query = select(columns.name, columns[self._payload]).filter_by(**self._key(target)).order_by(columns.name)
        return {name: values for name, values in session.execute(query)}

    def save(self, session: Session, target: str, values: dict[str, Any], *, name: str | None = None) -> None:
        key = self._key(target, name)
        statement = insert(self._table).values({**key, self._payload: values})
        session.execute(statement.on_conflict_do_update(
            index_elements=list(key), set_={self._payload: statement.excluded[self._payload]},
        ))

    def delete(self, session: Session, target: str, name: str) -> None:
        session.execute(self._table.delete().filter_by(**self._key(target), name=name))
