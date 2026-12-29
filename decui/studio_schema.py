"""Compatibility shim: moved to `decui_studio.schema`."""

import sys as _sys
import decui_studio.schema as _impl

_sys.modules[__name__] = _impl
