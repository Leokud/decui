"""Compatibility shim: moved to `decui_studio.lsp`."""

import sys as _sys
import decui_studio.lsp as _impl

_sys.modules[__name__] = _impl
