# -*- coding: utf-8 -*-
"""Startup script for HT Tool extension.
1. Protects pyRevit v7.0.0 WPFWindow & WPFPanel dialogs across all workstations.
2. Registers the dockable Sheet Browser pane alongside Project Browser.
"""

import os
import sys


def patch_pyrevit_contrast_engine():
    try:
        ext_dir = os.path.dirname(os.path.abspath(__file__))
        lib_dir = os.path.join(ext_dir, "lib")
        if lib_dir not in sys.path:
            sys.path.insert(0, lib_dir)
        from ht_core import wpf_utils
        wpf_utils.patch_pyrevit_contrast()
    except Exception:
        pass


def init_sheet_browser_dockable_pane():
    try:
        ext_dir = os.path.dirname(os.path.abspath(__file__))
        shared_dir = os.path.join(ext_dir, "HT Tool.Tab", "SettingView.Panel", "shared_ui")
        if shared_dir not in sys.path:
            sys.path.insert(0, shared_dir)
        import sheet_browser_core
        sheet_browser_core.register_or_refresh_dockable_pane()
    except Exception as ex:
        try:
            from pyrevit import script
            script.get_logger().warning("HT Tool Sheet Browser startup skipped: {}".format(ex))
        except Exception:
            pass


if __name__ == "__main__":
    patch_pyrevit_contrast_engine()
    init_sheet_browser_dockable_pane()
