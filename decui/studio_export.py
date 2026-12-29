"""Compatibility shim: moved to `decui_studio.export`."""

import sys as _sys
import decui_studio.export as _impl

_sys.modules[__name__] = _impl
