"""Compatibility shim: moved to `decui_studio.form_designer`."""

import sys as _sys
import decui_studio.form_designer as _impl

_sys.modules[__name__] = _impl
