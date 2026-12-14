"""
Detection layers on top of the streaming aggregation.

The modules here import the `pipeline` package by its top-level name, so the
project root must be importable. It always is when `detection` itself was
imported, but the explicit append below also covers launchers that put only
this folder on `sys.path`.
"""
import sys
from pathlib import Path

_ROOT = str(Path(__file__).resolve().parent.parent)
if _ROOT not in sys.path:
    sys.path.append(_ROOT)
