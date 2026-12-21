# -*- coding: utf-8 -*-
"""WPF & XAML helpers compatible with pyRevit v7.0.0 across all workstations."""

import codecs


def load_xaml_string(xaml_path, replacements=None):
    """Read XAML as UTF-8, strip BOM and trailing whitespace, and apply token replacements."""
    with codecs.open(xaml_path, "r", "utf-8-sig") as f:
        xaml_str = f.read()
    if xaml_str.startswith(u"\ufeff"):
        xaml_str = xaml_str[1:]
    if replacements:
        for old, new in replacements.items():
            xaml_str = xaml_str.replace(old, new)
    return xaml_str.strip()


def patch_pyrevit_contrast():
    """Idempotent runtime safety patch for pyRevit v7.0.0 apply_contrast_foregrounds."""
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


def attach_listview_checkbox_click(listview, handler):
    """Attach ButtonBase.ClickEvent (user clicks only) to avoid CheckedEvent refresh loops."""
    import System.Windows as SW
    import System.Windows.Controls.Primitives as Primitives
    listview.AddHandler(
        Primitives.ButtonBase.ClickEvent,
        SW.RoutedEventHandler(handler),
    )


def show_error_dialog(title, message, detail=None):
    """Show Revit native TaskDialog error message (falls back to print outside Revit)."""
    try:
        from Autodesk.Revit.UI import TaskDialog
        dlg = TaskDialog(title or u"HT Tool")
        dlg.MainInstruction = message or u""
        if detail:
            dlg.ExpandedContent = detail
        dlg.Show()
    except Exception:
        print(u"[{}] {}".format(title, message))
        if detail:
            print(detail)
