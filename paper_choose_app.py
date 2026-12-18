"""Start the local Paper Choose window."""

from __future__ import annotations

import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))

from desktop.server import main

if __name__ == "__main__":
    main()
