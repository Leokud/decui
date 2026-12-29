"""Compatibility shim: moved to `decui_studio.runner`."""

import decui_studio.runner as _impl
from decui_studio.runner import *  # noqa: F401, F403

if __name__ == "__main__":
    raise SystemExit(_impl.main())
