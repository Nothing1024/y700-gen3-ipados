#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Compatibility archive hook wrapper forwarding to build-tb321fu-ipados27.py."""
from pathlib import Path
import runpy

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).resolve().with_name("build-tb321fu-ipados27.py")), run_name="__main__")
