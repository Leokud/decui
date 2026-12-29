"""Reference resolution shared by entity fields, register dimensions and report filters."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .registry import Registry


class Reference:
    target: type | str

    def resolve_target(self, registry: Registry | None = None) -> type:
        """Resolve forward references without caching an application-specific class."""
        if not isinstance(self.target, str):
            return self.target
        if registry is None:
            from .registry import current_registry

            registry = current_registry()
        return registry.get_entity(self.target)
