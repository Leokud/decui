"""Compatibility shim: moved to `decui_studio.analysis`."""

import sys as _sys
import decui_studio.analysis as _impl

_sys.modules[__name__] = _impl
