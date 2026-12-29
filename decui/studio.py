"""Compatibility shim: moved to `decui_studio.app`."""

import sys as _sys
import decui_studio.app as _impl

_sys.modules[__name__] = _impl
