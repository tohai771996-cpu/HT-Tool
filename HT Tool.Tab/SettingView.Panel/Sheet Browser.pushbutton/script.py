# -*- coding: utf-8 -*-
"""Toggle Dockable Sheet Browser Panel (with floating fallback before Revit restart)."""

import os
import sys

__title__ = "Sheet\nBrowser"
__author__ = "Hai To"

_cur = os.path.dirname(os.path.abspath(__file__))
_shared = os.path.normpath(os.path.join(_cur, "..", "shared_ui"))
if _shared not in sys.path:
    sys.path.insert(0, _shared)

import sheet_browser_core


if __name__ == "__main__":
    sheet_browser_core.toggle_or_open_sheet_browser()
