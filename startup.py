# -*- coding: utf-8 -*-
"""Startup script for HT Tool extension.
1. Protects pyRevit v7.0.0 WPFWindow & WPFPanel dialogs across all workstations.
2. Registers the dockable Sheet Browser pane alongside Project Browser.
"""

import os
import sys


def patch_pyrevit_contrast_engine():
    try:
        from pyrevit import forms
        for cls_name in ("WPFWindow", "WPFPanel", "_WPFMixin"):
            cls = getattr(forms, cls_name, None)
            if not cls:
                continue
            orig_contrast = getattr(cls, "apply_contrast_foregrounds", None)
            if not orig_contrast or getattr(orig_contrast, "_ht_patched", False):
                continue

            def _make_safe(fn):
                def _safe_apply_contrast_foregrounds(self):
                    try:
                        res = self.Resources
                        if not res:
                            return
                        fg = res["pyRevitWindowForegroundBrush"]
                        bg = res["pyRevitWindowBackgroundBrush"]
                        if fg is None or not hasattr(fg, "Color") or bg is None or not hasattr(bg, "Color"):
                            return
                        fn(self)
                    except Exception:
                        pass
                _safe_apply_contrast_foregrounds._ht_patched = True
                return _safe_apply_contrast_foregrounds

            setattr(cls, "apply_contrast_foregrounds", _make_safe(orig_contrast))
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
