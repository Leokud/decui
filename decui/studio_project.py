"""Compatibility shim: moved to `decui_studio.project`."""

import sys as _sys
import decui_studio.project as _impl

_sys.modules[__name__] = _impl
