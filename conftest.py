"""
Make the project root importable for every test entry point.

`pytest` reads this file, and `python -m unittest` already has the root on
`sys.path` when it runs from here. Keeping the fix in one place means the
tests never depend on the working directory.
"""
import sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parent)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
