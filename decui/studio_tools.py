"""Compatibility shim: moved to `decui_studio.tools`."""

import sys as _sys
import decui_studio.tools as _impl

_sys.modules[__name__] = _impl
