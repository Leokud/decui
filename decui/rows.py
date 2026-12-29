"""Table part metadata and in-memory rows, independent of the database and Qt."""

from __future__ import annotations

import copy
from collections.abc import Iterable
from typing import Any, Self, SupportsIndex, overload

from .fields import Field


class TablePart:
    """Metadata container & descriptor for a table-part (line items within a document)."""

    def __init__(
        self,
        name: str,
        fields: dict[str, Field],
        verbose_name: str | None = None,
    ) -> None:
        self.name = name
        self.verbose_name = verbose_name or name
        self.fields = fields
        self.orm_model: type | None = None
        self.table_name: str = ""

    def clone(self) -> TablePart:
        cloned_fields = {k: copy.copy(v) for k, v in self.fields.items()}
        return TablePart(self.name, cloned_fields, self.verbose_name)

    @overload
    def __get__(self, instance: None, owner: Any) -> Self: ...

    @overload
    def __get__(self, instance: object, owner: Any = None) -> LineItemsCollection: ...

    def __get__(self, instance: object | None, owner: Any = None) -> Any:
        if instance is None:
            return self
        table_data = getattr(instance, "_table_data", {})
        items = table_data.get(self.name)
        if items is None:
            items = LineItemsCollection([], parent=instance, tp_meta=self)
            table_data[self.name] = items
        elif not isinstance(items, LineItemsCollection):
            items = LineItemsCollection(items, parent=instance, tp_meta=self)
            table_data[self.name] = items
        return items


class LineItemsCollection(list[dict[str, Any]]):
    """Typed rows. All insertion paths apply field defaults and conversion once."""

    def __init__(
        self,
        items: Iterable[dict[str, Any]] | None = None,
        *,
        parent: Any = None,
        tp_meta: TablePart | None = None,
    ) -> None:
        super().__init__()
        self._parent = parent
        self._tp_meta = tp_meta
        if items is not None:
            self.extend(items)

    def _normalize_row(self, raw: dict[str, Any]) -> dict[str, Any]:
        row: dict[str, Any] = {}
        if self._tp_meta is not None:
            for name, field in self._tp_meta.fields.items():
                value = raw[name] if name in raw else field.get_default()
                row[name] = field.to_python(value) if value is not None else None
        # Keep application-only columns, as append() has always done.
        for name, value in raw.items():
            row.setdefault(name, value)
        return row

    def append(self, item: dict[str, Any]) -> None:
        super().append(self._normalize_row(item))

    def extend(self, items: Iterable[dict[str, Any]]) -> None:
        # Convert the whole batch before changing the collection (including self-extension).
        super().extend([self._normalize_row(item) for item in items])

    def insert(self, index: SupportsIndex, item: dict[str, Any]) -> None:
        super().insert(index, self._normalize_row(item))

    def __iadd__(self, items: Iterable[dict[str, Any]]) -> Self:
        self.extend(items)
        return self

    @overload
    def __setitem__(self, index: SupportsIndex, value: dict[str, Any], /) -> None: ...

    @overload
    def __setitem__(self, index: slice, value: Iterable[dict[str, Any]], /) -> None: ...

    def __setitem__(self, index: SupportsIndex | slice, value: Any, /) -> None:
        if isinstance(index, slice):
            super().__setitem__(index, [self._normalize_row(item) for item in value])
        else:
            super().__setitem__(index, self._normalize_row(value))

    def add(self, **kwargs: Any) -> dict[str, Any]:
        """Add a new line item row using keyword arguments."""
        row = self._normalize_row(kwargs)
        super().append(row)
        return row

    def total(self, field: str = "amount") -> Any:
        """Sum values of a field across all line items."""
        tot: Any = 0
        for row in self:
            val = row.get(field)
            if val is not None:
                tot += val
        return tot
