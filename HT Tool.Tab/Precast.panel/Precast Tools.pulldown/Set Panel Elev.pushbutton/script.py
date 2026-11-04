# -*- coding: utf-8 -*-
"""Set Top and Bottom Elevations of Precast Panels (Walls).

- Dynamically selects Parameter mapping via UI.
- Supports customizable Prefix and Suffix for Top and Bottom elevations.
- Supports Coordinate System Base (Survey Point / Shared AHD/RL, Project Base Point, Internal Origin).
- Writes bottom and top Z-coordinates to specified String or Double parameters.
- Remembers user configurations.
"""

__title__  = "Set Panel\nElev"
__author__ = "Hai To"

import os
import sys
import codecs
import clr

clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")
clr.AddReference("PresentationCore")
clr.AddReference("PresentationFramework")

from Autodesk.Revit import DB
from pyrevit import forms, revit, script

# --- RULE 10: Multi-workstation Self-Healing WPF Window Monkey-Patch ---
try:
    if hasattr(forms, "WPFWindow"):
        _orig_contrast = getattr(forms.WPFWindow, "apply_contrast_foregrounds", None)
        if _orig_contrast:
            def _safe_contrast(self):
                try:
                    res = self.Resources
                    if res:
                        fg = res["pyRevitWindowForegroundBrush"]
                        bg = res["pyRevitWindowBackgroundBrush"]
                        if fg is None or not hasattr(fg, "Color") or bg is None or not hasattr(bg, "Color"):
                            return
                        _orig_contrast(self)
                except Exception:
                    pass
            forms.WPFWindow.apply_contrast_foregrounds = _safe_contrast
except Exception:
    pass

doc = revit.doc
uidoc = revit.uidoc


def get_elev_ft(doc, pt, coord_base):
    """Tính toán cao độ Z (feet) theo mốc tọa độ đã chọn.
    - "shared": Survey Point / Shared Coordinates (AHD / RL)
    - "pbp": Project Base Point
    - "internal": Internal Origin (Gốc nội bộ Revit)
    """
    if coord_base == "shared":
        try:
            pos = doc.ActiveProjectLocation.GetProjectPosition(pt)
            return pos.Elevation
        except Exception:
            pass
    elif coord_base == "pbp":
        try:
            bp = (
                DB.FilteredElementCollector(doc)
                .OfCategory(DB.BuiltInCategory.OST_ProjectBasePoint)
                .FirstElement()
            )
            if bp:
                bbox_bp = bp.get_BoundingBox(None)
                if bbox_bp:
                    return pt.Z - bbox_bp.Min.Z
        except Exception:
            pass
    # Mặc định / Internal Origin
    return pt.Z


class ElevConfigWindow(forms.WPFWindow):
    def __init__(self, xaml_path, param_names, config):
        # RULE 12: Clean UTF-8 No BOM load
        with codecs.open(xaml_path, "r", "utf-8-sig") as f:
            xaml_str = f.read().strip()
        if xaml_str.startswith(u"\ufeff"):
            xaml_str = xaml_str[1:]
        forms.WPFWindow.__init__(self, xaml_str, literal_string=True)

        self.confirmed = False

        # 1. Populate Coordinate Base ComboBox
        survey_offset_m = 0.0
        try:
            pos0 = doc.ActiveProjectLocation.GetProjectPosition(DB.XYZ.Zero)
            survey_offset_m = pos0.Elevation * 0.3048
        except Exception:
            pass

        self.coord_modes = [
            ("shared", u"Survey Point / Shared (AHD / RL) [Offset: {:+.3f}m]".format(survey_offset_m)),
            ("pbp", u"Project Base Point"),
            ("internal", u"Internal Origin (Gốc nội bộ Revit)")
        ]

        for _, label in self.coord_modes:
            self.cboCoordBase.Items.Add(label)

        saved_coord = config.get_option("set_elev_coord_base", "shared")
        sel_idx = 0
        for idx, (mode_key, _) in enumerate(self.coord_modes):
            if mode_key == saved_coord:
                sel_idx = idx
                break
        self.cboCoordBase.SelectedIndex = sel_idx

        # 2. Populate Param Comboboxes
        param_names = sorted(list(param_names))
        self.cboTopParam.ItemsSource = param_names
        self.cboBottomParam.ItemsSource = param_names

        # Load Enabled CheckBoxes
        self.chkTop.IsChecked = config.get_option("set_elev_top_enabled", True)
        self.chkBottom.IsChecked = config.get_option("set_elev_bottom_enabled", True)

        # Load Selected Parameters
        saved_top = config.get_option("set_elev_top_param", "")
        if saved_top in param_names:
            self.cboTopParam.SelectedItem = saved_top
        elif param_names:
            self.cboTopParam.SelectedIndex = 0

        saved_bottom = config.get_option("set_elev_bottom_param", "")
        if saved_bottom in param_names:
            self.cboBottomParam.SelectedItem = saved_bottom
        elif param_names:
            self.cboBottomParam.SelectedIndex = 0

        # Load Prefix & Suffix
        self.txtTopPrefix.Text = config.get_option("set_elev_top_prefix", "T.O.P ")
        self.txtTopSuffix.Text = config.get_option("set_elev_top_suffix", "")
        self.txtBottomPrefix.Text = config.get_option("set_elev_bottom_prefix", "B.O.P ")
        self.txtBottomSuffix.Text = config.get_option("set_elev_bottom_suffix", "")

        # Events
        self.btnCancel.Click += self._on_cancel
        self.btnRun.Click += self._on_run

    def _on_cancel(self, sender, e):
        self.Close()

    def _on_run(self, sender, e):
        sel_idx = self.cboCoordBase.SelectedIndex
        if 0 <= sel_idx < len(self.coord_modes):
            self.coord_base = self.coord_modes[sel_idx][0]
        else:
            self.coord_base = "shared"

        self.top_enabled = bool(self.chkTop.IsChecked)
        self.bottom_enabled = bool(self.chkBottom.IsChecked)
        self.top_param = self.cboTopParam.SelectedItem
        self.bottom_param = self.cboBottomParam.SelectedItem

        self.top_prefix = self.txtTopPrefix.Text if self.txtTopPrefix.Text is not None else ""
        self.top_suffix = self.txtTopSuffix.Text if self.txtTopSuffix.Text is not None else ""
        self.bottom_prefix = self.txtBottomPrefix.Text if self.txtBottomPrefix.Text is not None else ""
        self.bottom_suffix = self.txtBottomSuffix.Text if self.txtBottomSuffix.Text is not None else ""

        self.confirmed = True
        self.Close()


def format_elev_str(val_ft):
    # Quy đổi từ Feet sang Mét (1 foot = 0.3048 m)
    val_m = val_ft * 0.3048

    # Làm tròn 3 chữ số thập phân
    val_m_rounded = round(val_m, 3)

    if abs(val_m_rounded) < 0.0001:
        return u"±0.000"
    else:
        # Tự động điền dấu + hoặc - và luôn lấy 3 số lẻ (vd: +22.570)
        return u"{:+.3f}".format(val_m_rounded)


def main():
    # 1. Get walls
    selection = revit.get_selection()
    walls = [el for el in selection if isinstance(el, DB.Wall)]

    if not walls:
        res = forms.alert(
            "Không có Tường (Wall) nào đang được chọn.\n\n"
            "Bạn có muốn cập nhật cao độ cho TOÀN BỘ tường trong dự án không?",
            options=["Có, quét toàn bộ", "Không, để tôi tự chọn lại"],
        )
        if res == "Có, quét toàn bộ":
            walls = (
                DB.FilteredElementCollector(doc)
                .OfCategory(DB.BuiltInCategory.OST_Walls)
                .WhereElementIsNotElementType()
                .ToElements()
            )
        else:
            return

    if not walls:
        forms.alert("Không tìm thấy bức tường nào trong dự án!", exitscript=True)

    # 2. Extract available parameters from the first wall to populate UI
    sample_wall = walls[0]
    param_names = set()
    for p in sample_wall.Parameters:
        if p and p.Definition and not p.IsReadOnly and (
            p.StorageType == DB.StorageType.Double or p.StorageType == DB.StorageType.String
        ):
            param_names.add(p.Definition.Name)

    if not param_names:
        forms.alert(
            "Không tìm thấy Parameter nào có thể ghi dữ liệu (String/Double) trên tường.",
            exitscript=True,
        )

    # 3. Show UI
    config = script.get_config()
    xaml_path = os.path.join(os.path.dirname(__file__), "ui.xaml")
    win = ElevConfigWindow(xaml_path, param_names, config)
    win.ShowDialog()

    if not win.confirmed:
        return

    # 4. Save Config
    config.set_option("set_elev_coord_base", win.coord_base)
    config.set_option("set_elev_top_enabled", win.top_enabled)
    config.set_option("set_elev_bottom_enabled", win.bottom_enabled)
    config.set_option("set_elev_top_param", win.top_param)
    config.set_option("set_elev_bottom_param", win.bottom_param)
    config.set_option("set_elev_top_prefix", win.top_prefix)
    config.set_option("set_elev_top_suffix", win.top_suffix)
    config.set_option("set_elev_bottom_prefix", win.bottom_prefix)
    config.set_option("set_elev_bottom_suffix", win.bottom_suffix)
    script.save_config()

    # 5. Process
    if not win.top_enabled and not win.bottom_enabled:
        forms.alert("Bạn chưa chọn cập nhật Đỉnh hay Đáy. Tool đã hủy.", title="Notice")
        return

    updated_count = 0
    missing_param_count = 0

    with revit.Transaction("Update Panel Elevations"):
        for wall in walls:
            bbox = wall.get_BoundingBox(None)
            if not bbox and doc.ActiveView:
                bbox = wall.get_BoundingBox(doc.ActiveView)
            if not bbox:
                continue

            pt_bottom = DB.XYZ(
                (bbox.Min.X + bbox.Max.X) * 0.5,
                (bbox.Min.Y + bbox.Max.Y) * 0.5,
                bbox.Min.Z
            )
            pt_top = DB.XYZ(
                (bbox.Min.X + bbox.Max.X) * 0.5,
                (bbox.Min.Y + bbox.Max.Y) * 0.5,
                bbox.Max.Z
            )

            # Tính cao độ Z theo hệ tọa độ đã chọn
            bottom_z = get_elev_ft(doc, pt_bottom, win.coord_base)
            top_z = get_elev_ft(doc, pt_top, win.coord_base)

            wall_updated = False

            # Update Top
            if win.top_enabled and win.top_param:
                p_top = wall.LookupParameter(win.top_param)
                if p_top and not p_top.IsReadOnly:
                    if p_top.StorageType == DB.StorageType.Double:
                        p_top.Set(top_z)
                        wall_updated = True
                    elif p_top.StorageType == DB.StorageType.String:
                        raw_str = format_elev_str(top_z)
                        full_str = u"{}{}{}".format(win.top_prefix, raw_str, win.top_suffix)
                        p_top.Set(full_str)
                        wall_updated = True
                else:
                    missing_param_count += 1

            # Update Bottom
            if win.bottom_enabled and win.bottom_param:
                p_bot = wall.LookupParameter(win.bottom_param)
                if p_bot and not p_bot.IsReadOnly:
                    if p_bot.StorageType == DB.StorageType.Double:
                        p_bot.Set(bottom_z)
                        wall_updated = True
                    elif p_bot.StorageType == DB.StorageType.String:
                        raw_str = format_elev_str(bottom_z)
                        full_str = u"{}{}{}".format(win.bottom_prefix, raw_str, win.bottom_suffix)
                        p_bot.Set(full_str)
                        wall_updated = True
                else:
                    missing_param_count += 1

            if wall_updated:
                updated_count += 1

        # RULE 7: Regenerate canvas
        doc.Regenerate()

    if uidoc:
        uidoc.RefreshActiveView()

    # 6. Report
    if missing_param_count > 0:
        forms.alert(
            "Đã update thành công {} tường.\n\n"
            "CẢNH BÁO: Có {} lượt tường bị thiếu Parameter hoặc Parameter bị khóa (ReadOnly). "
            "Vui lòng kiểm tra lại!".format(updated_count, missing_param_count),
            warn_icon=True,
        )
    else:
        forms.alert("Ngon lành! Đã update cao độ cho {} tường.".format(updated_count))


if __name__ == "__main__":
    main()
