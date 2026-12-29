"""Entry point for `python -m decui_studio`."""

from __future__ import annotations

import sys

from .app import run_studio

raise SystemExit(run_studio(sys.argv[1] if len(sys.argv) > 1 else None))
