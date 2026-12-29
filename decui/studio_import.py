"""Compatibility shim: moved to `decui_studio.importer`."""

import sys as _sys
import decui_studio.importer as _impl

_sys.modules[__name__] = _impl
