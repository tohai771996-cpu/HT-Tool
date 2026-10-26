# -*- coding: utf-8 -*-
"""Startup script for HT Tool extension.
Automatically protects all pyRevit v7.0.0 dialogs from contrast engine AttributeError across all network workstations.
"""

def patch_pyrevit_contrast_engine():
    try:
        from pyrevit import forms
        if hasattr(forms, "WPFWindow"):
            _orig_contrast = getattr(forms.WPFWindow, "apply_contrast_foregrounds", None)
            if _orig_contrast:
                def _safe_apply_contrast_foregrounds(self):
                    try:
                        res = self.Resources
                        if not res:
                            return
                        fg = res["pyRevitWindowForegroundBrush"]
                        bg = res["pyRevitWindowBackgroundBrush"]
                        if fg is None or not hasattr(fg, "Color") or bg is None or not hasattr(bg, "Color"):
                            return
                        _orig_contrast(self)
                    except Exception:
                        pass

                forms.WPFWindow.apply_contrast_foregrounds = _safe_apply_contrast_foregrounds
    except Exception:
        pass

if __name__ == "__main__":
    patch_pyrevit_contrast_engine()
