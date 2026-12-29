"""Compatibility shim: moved to `decui_studio.rules`."""

import sys as _sys
import decui_studio.rules as _impl

_sys.modules[__name__] = _impl
