#!/usr/bin/env python3
"""Regenerate only the SVG figures (used by the README on GitHub).

    python reports/make_svg_figures.py
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

if __name__ == "__main__":
    script = Path(__file__).with_name("make_figures.py")
    raise SystemExit(subprocess.call([sys.executable, str(script), "--svg-only"]))
