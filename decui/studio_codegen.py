"""Compatibility shim: moved to `decui_studio.codegen`."""

import sys as _sys
import decui_studio.codegen as _impl

_sys.modules[__name__] = _impl
