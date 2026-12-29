"""Compatibility shim: moved to `decui_studio.reports`."""

import sys as _sys
import decui_studio.reports as _impl

_sys.modules[__name__] = _impl
