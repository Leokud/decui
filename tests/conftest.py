"""Registry fixtures shared by framework tests."""

from collections.abc import Iterator

import pytest

from decui import Registry, current_registry


@pytest.fixture(autouse=True)
def _test_registry() -> Iterator[None]:
    """Keep module-level declarations but discard additions made inside test functions."""
    with current_registry().copy().activate():
        yield


@pytest.fixture
def isolated_registry() -> Iterator[Registry]:
    """Keep declarations made by this test out of other tests and applications."""
    with Registry().activate() as registry:
        yield registry
