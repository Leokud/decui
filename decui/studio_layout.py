"""Compatibility shim: moved to `decui_studio.layout`."""

import sys as _sys
import decui_studio.layout as _impl

_sys.modules[__name__] = _impl
