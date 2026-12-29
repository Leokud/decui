"""Compatibility shim: moved to `decui_studio.templates`."""

import sys as _sys
import decui_studio.templates as _impl

_sys.modules[__name__] = _impl
