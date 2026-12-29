"""Compatibility shim: moved to `decui_studio.seeds`."""

import sys as _sys
import decui_studio.seeds as _impl

_sys.modules[__name__] = _impl
