"""Make the Studio importable no matter where pytest is started from.

Several tests do ``from lib import ...`` or ``import server`` and a few do
``from studio.tests import ...``. Without this file those imports only work
when an earlier module happens to patch ``sys.path`` first, so running one
file alone fails while running the whole directory works. Pinning both paths
here removes that order dependency.
"""
import sys
from pathlib import Path

STUDIO = Path(__file__).resolve().parents[1]
ROOT = STUDIO.parent

for path in (str(ROOT), str(STUDIO)):
    if path not in sys.path:
        sys.path.insert(0, path)
