"""Compatibility shim: moved to `decui_studio.icons`."""

import sys as _sys
import decui_studio.icons as _impl

_sys.modules[__name__] = _impl
