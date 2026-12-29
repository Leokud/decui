"""Compatibility shim: moved to `decui_studio.model`."""

import sys as _sys
import decui_studio.model as _impl

_sys.modules[__name__] = _impl
