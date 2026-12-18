# -*- coding: utf-8 -*-
"""Set Top and Bottom Elevations of Precast Panels (Walls) with Diff Report.

- Dynamically scans writable String/Double parameters across all target walls.
- Supports Coordinate System Base (Survey Point / Shared AHD/RL, Project Base Point, Internal Origin).
- Supports customizable Prefix and Suffix for Top and Bottom elevations.
- Evaluates Old vs New values per wall: skips unchanged parameters (0 wasted writes)
  and displays a full interactive WPF report (Changed / Unchanged / Error),
  with Preview mode, Revit Selection/Zoom, and CSV Export.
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
clr.AddReference("WindowsBase")

from Autodesk.Revit import DB
from System.Collections.Generic import List
from System.Windows import Visibility
from System.Windows.Media import BrushConverter
from Microsoft.Win32 import SaveFileDialog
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


TOLERANCE_FT = 1e-6  # ~0.0003 mm floating-point tolerance for Double elevation params

STATUS_CHANGED   = "CHANGED"
STATUS_UNCHANGED = "UNCHANGED"
STATUS_ERROR     = "ERROR"

_BRUSH_CONVERTER = BrushConverter()


def _make_brush(hex_color):
    try:
        b = _BRUSH_CONVERTER.ConvertFromString(hex_color)
        if b and b.CanFreeze:
            b.Freeze()
        return b
    except Exception:
        return None


BRUSH_MAP = {
    STATUS_CHANGED:   (_make_brush("#DCFCE7"), _make_brush("#166534")),
    STATUS_UNCHANGED: (_make_brush("#F1F5F9"), _make_brush("#475569")),
    STATUS_ERROR:     (_make_brush("#FEE2E2"), _make_brush("#991B1B")),
    "PREVIEW_CHANGE": (_make_brush("#FEF3C7"), _make_brush("#92400E")),
}


def get_element_type_name(elem):
    """RULE 14: Safe ElementType name reader in IronPython (avoids AttributeError: Name)."""
    if not elem:
        return u""
    try:
        val = DB.Element.Name.__get__(elem)
        if val:
            return val
    except Exception:
        pass
    for bip in (
        DB.BuiltInParameter.ALL_MODEL_TYPE_NAME,
        DB.BuiltInParameter.SYMBOL_NAME_PARAM,
    ):
        try:
            p = elem.get_Parameter(bip)
            if p and p.AsString():
                return p.AsString()
        except Exception:
            pass
    try:
        return elem.Name or u""
    except Exception:
        return u""


def get_id_val(eid):
    """Cross-version Revit ElementId integer accessor (Revit 2022-2026 safe)."""
    try:
        return int(eid.Value)
    except Exception:
        return int(eid.IntegerValue)


def get_wall_identity(doc, wall):
    """Extract readable Assembly Name, Mark, Type Name, and combined label."""
    wall_id_int = get_id_val(wall.Id)
    mark_val = u""
    try:
        p_mark = wall.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
        if p_mark and p_mark.AsString():
            mark_val = p_mark.AsString().strip()
    except Exception:
        pass

    asm_val = u""
    try:
        asm_id = wall.AssemblyInstanceId
        if asm_id and asm_id != DB.ElementId.InvalidElementId:
            asm = doc.GetElement(asm_id)
            if asm:
                try:
                    asm_val = (asm.AssemblyTypeName or u"").strip()
                except Exception:
                    pass
                if not asm_val:
                    try:
                        asm_type = doc.GetElement(asm.GetTypeId())
                        asm_val = (get_element_type_name(asm_type) or u"").strip()
                    except Exception:
                        pass
                if not asm_val:
                    try:
                        p_amark = asm.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
                        if p_amark and p_amark.AsString():
                            asm_val = p_amark.AsString().strip()
                    except Exception:
                        pass
    except Exception:
        pass

    type_name = u""
    try:
        wt = doc.GetElement(wall.GetTypeId())
        type_name = (get_element_type_name(wt) or u"").strip()
    except Exception:
        pass

    if asm_val and mark_val and asm_val != mark_val:
        panel_label = u"{} | {}".format(asm_val, mark_val)
    elif asm_val:
        panel_label = asm_val
    elif mark_val:
        panel_label = mark_val
    else:
        panel_label = u"(Chưa có Mark/Asm)"

    return {
        "id_obj": wall.Id,
        "id_int": wall_id_int,
        "id_str": str(wall_id_int),
        "assembly": asm_val,
        "mark": mark_val,
        "type_name": type_name,
        "panel_label": panel_label,
    }


def get_elev_ft(doc, pt, coord_base):
    """Calculate Z elevation (feet) relative to chosen Coordinate System Base."""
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
    return pt.Z


def format_elev_str(val_ft):
    """Convert internal feet to meters rounded to 3 decimal places with +/- sign."""
    val_m = val_ft * 0.3048
    val_m_rounded = round(val_m, 3)
    if abs(val_m_rounded) < 0.0001:
        return u"±0.000"
    return u"{:+.3f}".format(val_m_rounded)


def collect_writable_param_names(walls):
    """Gather union of writable Double/String instance parameter names across all walls."""
    param_names = set()
    for wall in walls:
        try:
            for p in wall.Parameters:
                if p and p.Definition and not p.IsReadOnly and (
                    p.StorageType == DB.StorageType.Double
                    or p.StorageType == DB.StorageType.String
                ):
                    param_names.add(p.Definition.Name)
        except Exception:
            pass
    return sorted(list(param_names))


def evaluate_single_param(wall, param_name, target_ft, prefix, suffix):
    """Read current parameter value and compare against target value without modifying model."""
    p = wall.LookupParameter(param_name)
    if not p:
        return {
            "status": STATUS_ERROR,
            "reason": u"Thiếu Param '{}'".format(param_name),
            "old_display": u"(Thiếu Param)",
            "new_display": u"-",
            "new_val": None,
            "storage_type": None,
            "param": None,
        }
    if p.IsReadOnly:
        return {
            "status": STATUS_ERROR,
            "reason": u"Param '{}' bị ReadOnly".format(param_name),
            "old_display": u"(ReadOnly)",
            "new_display": u"-",
            "new_val": None,
            "storage_type": p.StorageType,
            "param": p,
        }

    if p.StorageType == DB.StorageType.Double:
        new_disp = u"{} m".format(format_elev_str(target_ft))
        has_val = bool(p.HasValue)
        if not has_val:
            return {
                "status": STATUS_CHANGED,
                "reason": u"Trống -> Mới",
                "old_display": u"(Trống)",
                "new_display": new_disp,
                "new_val": target_ft,
                "storage_type": DB.StorageType.Double,
                "param": p,
            }
        old_ft = p.AsDouble()
        old_disp = u"{} m".format(format_elev_str(old_ft))
        if abs(old_ft - target_ft) < TOLERANCE_FT:
            return {
                "status": STATUS_UNCHANGED,
                "reason": u"Khớp giá trị",
                "old_display": old_disp,
                "new_display": new_disp,
                "new_val": target_ft,
                "storage_type": DB.StorageType.Double,
                "param": p,
            }
        return {
            "status": STATUS_CHANGED,
            "reason": u"Chênh lệch cao độ",
            "old_display": old_disp,
            "new_display": new_disp,
            "new_val": target_ft,
            "storage_type": DB.StorageType.Double,
            "param": p,
        }

    if p.StorageType == DB.StorageType.String:
        raw_str = format_elev_str(target_ft)
        new_str = u"{}{}{}".format(prefix, raw_str, suffix)
        old_raw = p.AsString()
        old_str = old_raw if old_raw is not None else u""
        old_disp = old_str if old_str != u"" else u"(Trống)"
        if old_str == new_str:
            return {
                "status": STATUS_UNCHANGED,
                "reason": u"Khớp chuỗi",
                "old_display": old_disp,
                "new_display": new_str,
                "new_val": new_str,
                "storage_type": DB.StorageType.String,
                "param": p,
            }
        return {
            "status": STATUS_CHANGED,
            "reason": u"Khác giá trị",
            "old_display": old_disp,
            "new_display": new_str,
            "new_val": new_str,
            "storage_type": DB.StorageType.String,
            "param": p,
        }

    return {
        "status": STATUS_ERROR,
        "reason": u"Kiểu Param không hỗ trợ",
        "old_display": u"(Unsupported)",
        "new_display": u"-",
        "new_val": None,
        "storage_type": p.StorageType,
        "param": p,
    }


def _format_side_summary(side_res, enabled):
    if not enabled:
        return u"(Không cập nhật)"
    if not side_res:
        return u"-"
    st = side_res["status"]
    if st == STATUS_CHANGED:
        return u"{}  \u2192  {}".format(side_res["old_display"], side_res["new_display"])
    if st == STATUS_UNCHANGED:
        return u"Giữ: {}".format(side_res["old_display"])
    return side_res["reason"]


class WallResultRow(object):
    """Bindable row item for DataGrid in ElevReportWindow."""
    def __init__(self, idx, ident, overall_status, badge_text, bg_brush, fg_brush,
                 detail_text, top_res, bot_res, top_summary, bot_summary,
                 search_blob, wall_elem):
        self.Index = idx
        self.ElementId = ident["id_obj"]
        self.ElementIdInt = ident["id_int"]
        self.ElementIdStr = ident["id_str"]
        self.AssemblyName = ident["assembly"]
        self.Mark = ident["mark"]
        self.PanelLabel = ident["panel_label"]
        self.WallType = ident["type_name"]
        self.OverallStatus = overall_status
        self.StatusBadgeText = badge_text
        self.StatusBg = bg_brush
        self.StatusFg = fg_brush
        self.DetailText = detail_text
        self.TopRes = top_res
        self.BotRes = bot_res
        self.TopSummary = top_summary
        self.BottomSummary = bot_summary
        self.SearchBlob = search_blob.lower()
        self.WallElem = wall_elem


def analyze_walls(doc, walls, settings, is_preview=False):
    """Analyze every wall without mutating Revit DB; return list of WallResultRow."""
    top_enabled = settings["top_enabled"]
    bot_enabled = settings["bottom_enabled"]
    top_param   = settings["top_param"]
    bot_param   = settings["bottom_param"]
    top_prefix  = settings["top_prefix"]
    top_suffix  = settings["top_suffix"]
    bot_prefix  = settings["bottom_prefix"]
    bot_suffix  = settings["bottom_suffix"]
    coord_base  = settings["coord_base"]

    # Deterministic, human-friendly sort by Assembly/Mark then Id
    raw_records = []
    for wall in walls:
        ident = get_wall_identity(doc, wall)
        bbox = wall.get_BoundingBox(None)
        if not bbox and doc.ActiveView:
            bbox = wall.get_BoundingBox(doc.ActiveView)

        if not bbox:
            top_res = None
            bot_res = None
            overall = STATUS_ERROR
            detail = u"Không lấy được BoundingBox"
            top_sum = u"Lỗi BBox" if top_enabled else u"(Không cập nhật)"
            bot_sum = u"Lỗi BBox" if bot_enabled else u"(Không cập nhật)"
        else:
            cx = (bbox.Min.X + bbox.Max.X) * 0.5
            cy = (bbox.Min.Y + bbox.Max.Y) * 0.5
            pt_bot = DB.XYZ(cx, cy, bbox.Min.Z)
            pt_top = DB.XYZ(cx, cy, bbox.Max.Z)

            top_z = get_elev_ft(doc, pt_top, coord_base)
            bot_z = get_elev_ft(doc, pt_bot, coord_base)

            top_res = evaluate_single_param(wall, top_param, top_z, top_prefix, top_suffix) if (top_enabled and top_param) else None
            bot_res = evaluate_single_param(wall, bot_param, bot_z, bot_prefix, bot_suffix) if (bot_enabled and bot_param) else None

            t_st = top_res["status"] if top_res else None
            b_st = bot_res["status"] if bot_res else None
            statuses = [s for s in (t_st, b_st) if s is not None]

            if STATUS_CHANGED in statuses:
                overall = STATUS_CHANGED
                if t_st == STATUS_CHANGED and b_st == STATUS_CHANGED:
                    detail = u"Sẽ đổi cả Top & Bot" if is_preview else u"Đổi cả Top & Bot"
                elif t_st == STATUS_CHANGED:
                    if b_st == STATUS_ERROR:
                        detail = u"Đổi Top (Bot lỗi)"
                    elif b_st == STATUS_UNCHANGED:
                        detail = u"Chỉ đổi Top (Bot giữ)"
                    else:
                        detail = u"Đổi Top"
                else:
                    if t_st == STATUS_ERROR:
                        detail = u"Đổi Bot (Top lỗi)"
                    elif t_st == STATUS_UNCHANGED:
                        detail = u"Chỉ đổi Bot (Top giữ)"
                    else:
                        detail = u"Đổi Bottom"
            elif STATUS_ERROR in statuses:
                overall = STATUS_ERROR
                errs = []
                if t_st == STATUS_ERROR:
                    errs.append(u"Top: " + top_res["reason"])
                if b_st == STATUS_ERROR:
                    errs.append(u"Bot: " + bot_res["reason"])
                detail = u"; ".join(errs)
            else:
                overall = STATUS_UNCHANGED
                detail = u"Khớp sẵn giá trị"

            top_sum = _format_side_summary(top_res, top_enabled)
            bot_sum = _format_side_summary(bot_res, bot_enabled)

        raw_records.append((ident, overall, detail, top_res, bot_res, top_sum, bot_sum, wall))

    # Sort: CHANGED -> ERROR -> UNCHANGED, then PanelLabel, then ID
    order_rank = {STATUS_CHANGED: 0, STATUS_ERROR: 1, STATUS_UNCHANGED: 2}
    raw_records.sort(key=lambda item: (
        order_rank.get(item[1], 9),
        item[0]["panel_label"].lower(),
        item[0]["id_int"],
    ))

    results = []
    for idx, (ident, overall, detail, top_res, bot_res, top_sum, bot_sum, wall) in enumerate(raw_records, 1):
        if overall == STATUS_CHANGED:
            if is_preview:
                badge = u"SẼ THAY ĐỔI"
                bg, fg = BRUSH_MAP["PREVIEW_CHANGE"]
            else:
                badge = u"ĐÃ THAY ĐỔI"
                bg, fg = BRUSH_MAP[STATUS_CHANGED]
        elif overall == STATUS_UNCHANGED:
            badge = u"GIỮ NGUYÊN"
            bg, fg = BRUSH_MAP[STATUS_UNCHANGED]
        else:
            badge = u"LỖI / BỎ QUA"
            bg, fg = BRUSH_MAP[STATUS_ERROR]

        blob = u"{} {} {} {} {} {} {} {}".format(
            ident["id_str"], ident["assembly"], ident["mark"], ident["type_name"],
            badge, detail, top_sum, bot_sum
        )
        results.append(WallResultRow(
            idx=idx,
            ident=ident,
            overall_status=overall,
            badge_text=badge,
            bg_brush=bg,
            fg_brush=fg,
            detail_text=detail,
            top_res=top_res,
            bot_res=bot_res,
            top_summary=top_sum,
            bot_summary=bot_sum,
            search_blob=blob,
            wall_elem=wall,
        ))
    return results


def apply_changes(doc, uidoc, results):
    """Write ONLY parameters marked CHANGED inside a single Transaction."""
    param_writes = []
    for row in results:
        for side_label, res in (("Top", row.TopRes), ("Bottom", row.BotRes)):
            if res and res["status"] == STATUS_CHANGED and res["param"] is not None:
                param_writes.append((row, side_label, res))

    if not param_writes:
        return 0, 0

    writes_ok = 0
    write_errs = 0
    with revit.Transaction("Update Panel Elevations"):
        for row, side_label, res in param_writes:
            try:
                p = res["param"]
                p.Set(res["new_val"])
                writes_ok += 1
            except Exception as ex:
                write_errs += 1
                res["status"] = STATUS_ERROR
                res["reason"] = u"Lỗi ghi: {}".format(str(ex))
                row.DetailText = u"{} | Lỗi ghi {}".format(row.DetailText, side_label)
                if side_label == "Top":
                    row.TopSummary = res["reason"]
                else:
                    row.BottomSummary = res["reason"]
                row.OverallStatus = STATUS_ERROR
                row.StatusBadgeText = u"LỖI / BỎ QUA"
                row.StatusBg, row.StatusFg = BRUSH_MAP[STATUS_ERROR]

        # RULE 7: Regenerate canvas before commit
        doc.Regenerate()

    if uidoc:
        uidoc.RefreshActiveView()

    return writes_ok, write_errs


def _csv_escape(val):
    s = u"" if val is None else u"{}".format(val)
    if any(ch in s for ch in (u",", u'"', u"\n", u"\r")):
        s = u'"' + s.replace(u'"', u'""') + u'"'
    return s


def export_results_csv(filepath, results, mode_label, coord_label):
    headers = [
        u"STT", u"ElementId", u"Assembly", u"Mark", u"WallType",
        u"TrangThai", u"ChiTiet", u"Top_Cu", u"Top_Moi", u"Bottom_Cu", u"Bottom_Moi",
        u"CheDo", u"MocCaoDo",
    ]
    with codecs.open(filepath, "w", "utf-8-sig") as f:
        f.write(u",".join([_csv_escape(h) for h in headers]) + u"\n")
        for r in results:
            t_old = r.TopRes["old_display"] if r.TopRes else r.TopSummary
            t_new = r.TopRes["new_display"] if r.TopRes else r.TopSummary
            b_old = r.BotRes["old_display"] if r.BotRes else r.BottomSummary
            b_new = r.BotRes["new_display"] if r.BotRes else r.BottomSummary
            line_vals = [
                r.Index, r.ElementIdStr, r.AssemblyName, r.Mark, r.WallType,
                r.StatusBadgeText, r.DetailText, t_old, t_new, b_old, b_new,
                mode_label, coord_label,
            ]
            f.write(u",".join([_csv_escape(v) for v in line_vals]) + u"\n")


def _load_xaml_clean(xaml_path):
    """RULE 12: Clean UTF-8 No BOM load without trailing garbage."""
    with codecs.open(xaml_path, "r", "utf-8-sig") as f:
        xaml_str = f.read().strip()
    if xaml_str.startswith(u"\ufeff"):
        xaml_str = xaml_str[1:]
    return xaml_str


class ElevConfigWindow(forms.WPFWindow):
    def __init__(self, doc, xaml_path, param_names, wall_count, config):
        forms.WPFWindow.__init__(self, _load_xaml_clean(xaml_path), literal_string=True)

        self.action = None  # "RUN" | "PREVIEW" | None
        self.lblWallCountBadge.Text = u"{} tường đang xử lý".format(wall_count)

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
            ("internal", u"Internal Origin (Gốc nội bộ Revit)"),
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
        self.cboTopParam.ItemsSource = param_names
        self.cboBottomParam.ItemsSource = param_names

        self.chkTop.IsChecked = config.get_option("set_elev_top_enabled", True)
        self.chkBottom.IsChecked = config.get_option("set_elev_bottom_enabled", True)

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

        self.txtTopPrefix.Text = config.get_option("set_elev_top_prefix", "T.O.P ")
        self.txtTopSuffix.Text = config.get_option("set_elev_top_suffix", "")
        self.txtBottomPrefix.Text = config.get_option("set_elev_bottom_prefix", "B.O.P ")
        self.txtBottomSuffix.Text = config.get_option("set_elev_bottom_suffix", "")

        # Events
        self.btnCancel.Click += self._on_cancel
        self.btnPreview.Click += self._on_preview
        self.btnRun.Click += self._on_run

    def _collect_and_validate(self):
        sel_idx = self.cboCoordBase.SelectedIndex
        if 0 <= sel_idx < len(self.coord_modes):
            coord_base, coord_label = self.coord_modes[sel_idx]
        else:
            coord_base, coord_label = self.coord_modes[0]

        top_enabled = bool(self.chkTop.IsChecked)
        bottom_enabled = bool(self.chkBottom.IsChecked)
        top_param = self.cboTopParam.SelectedItem
        bottom_param = self.cboBottomParam.SelectedItem

        if not top_enabled and not bottom_enabled:
            forms.alert(u"Bạn chưa tick chọn cập nhật Đỉnh (Top) hay Đáy (Bottom).", title=u"Thiếu lựa chọn")
            return None

        if top_enabled and bottom_enabled and top_param and bottom_param and top_param == bottom_param:
            forms.alert(
                u"Parameter cho Đỉnh (Top) và Đáy (Bottom) đang trùng nhau ('{}').\n"
                u"Vui lòng chọn 2 Parameter khác nhau!".format(top_param),
                title=u"Trùng Parameter",
                warn_icon=True,
            )
            return None

        return {
            "coord_base": coord_base,
            "coord_label": coord_label,
            "top_enabled": top_enabled,
            "bottom_enabled": bottom_enabled,
            "top_param": top_param,
            "bottom_param": bottom_param,
            "top_prefix": self.txtTopPrefix.Text if self.txtTopPrefix.Text is not None else u"",
            "top_suffix": self.txtTopSuffix.Text if self.txtTopSuffix.Text is not None else u"",
            "bottom_prefix": self.txtBottomPrefix.Text if self.txtBottomPrefix.Text is not None else u"",
            "bottom_suffix": self.txtBottomSuffix.Text if self.txtBottomSuffix.Text is not None else u"",
        }

    def _on_cancel(self, sender, e):
        self.action = None
        self.Close()

    def _on_preview(self, sender, e):
        s = self._collect_and_validate()
        if not s:
            return
        self.settings = s
        self.action = "PREVIEW"
        self.Close()

    def _on_run(self, sender, e):
        s = self._collect_and_validate()
        if not s:
            return
        self.settings = s
        self.action = "RUN"
        self.Close()


class ElevReportWindow(forms.WPFWindow):
    def __init__(self, uidoc, xaml_path, results, settings, is_preview=False, writes_ok=0):
        forms.WPFWindow.__init__(self, _load_xaml_clean(xaml_path), literal_string=True)

        self.uidoc = uidoc
        self.results = results
        self.settings = settings
        self.is_preview = is_preview
        self.next_action = None  # "BACK" | "APPLY" | None
        self.current_filter = "ALL"

        total_n = len(results)
        changed_n = sum(1 for r in results if r.OverallStatus == STATUS_CHANGED)
        unchanged_n = sum(1 for r in results if r.OverallStatus == STATUS_UNCHANGED)
        error_n = sum(1 for r in results if r.OverallStatus == STATUS_ERROR)

        # Header & Badges
        if is_preview:
            self.lblReportTitle.Text = u"Xem Trước Thay Đổi Cao Độ Tấm Tường (Preview)"
            self.lblModeBadge.Text = u"XEM TRƯỚC (CHƯA GHI VÀO MODEL)"
            self.bdrModeBadge.Background = _make_brush("#FEF3C7")
            self.lblModeBadge.Foreground = _make_brush("#92400E")
            self.lblChangedKpiTitle.Text = u"Sẽ thay đổi"
            self.btnBackToConfig.Visibility = Visibility.Visible
            if changed_n > 0:
                self.btnApplyNow.Visibility = Visibility.Visible
                self.btnApplyNow.Content = u"Áp dụng cập nhật ({} tấm)".format(changed_n)
            else:
                self.btnApplyNow.Visibility = Visibility.Collapsed
        else:
            self.lblReportTitle.Text = u"Báo Cáo Kết Quả Cập Nhật Cao Độ Tấm Tường"
            if changed_n == 0 and error_n == 0:
                self.lblModeBadge.Text = u"KHÔNG CÓ THAY ĐỔI (0 GHI ĐÈ)"
                self.bdrModeBadge.Background = _make_brush("#F1F5F9")
                self.lblModeBadge.Foreground = _make_brush("#475569")
            else:
                self.lblModeBadge.Text = u"ĐÃ CẬP NHẬT ({} LƯỢT GHI)".format(writes_ok)
                self.bdrModeBadge.Background = _make_brush("#DCFCE7")
                self.lblModeBadge.Foreground = _make_brush("#166534")
            self.lblChangedKpiTitle.Text = u"Đã thay đổi"
            self.btnBackToConfig.Visibility = Visibility.Collapsed
            self.btnApplyNow.Visibility = Visibility.Collapsed

        top_info = settings["top_param"] if settings["top_enabled"] else u"(Tắt)"
        bot_info = settings["bottom_param"] if settings["bottom_enabled"] else u"(Tắt)"
        self.lblSubInfo.Text = u"Mốc đo: {}   |   Top → {}   |   Bottom → {}".format(
            settings["coord_label"], top_info, bot_info
        )

        # KPI counts
        self.lblTotalCount.Text = str(total_n)
        self.lblChangedCount.Text = str(changed_n)
        self.lblUnchangedCount.Text = str(unchanged_n)
        self.lblErrorCount.Text = str(error_n)

        if changed_n == 0:
            self.btnSelectChanged.IsEnabled = False

        # Populate Filter ComboBox
        self._filter_keys = ["ALL", STATUS_CHANGED, STATUS_UNCHANGED, STATUS_ERROR]
        cbo_labels = [
            u"Tất cả ({})".format(total_n),
            (u"Sẽ thay đổi ({})" if is_preview else u"Đã thay đổi ({})").format(changed_n),
            u"Giữ nguyên ({})".format(unchanged_n),
            u"Lỗi / Bỏ qua ({})".format(error_n),
        ]
        for lbl in cbo_labels:
            self.cboFilter.Items.Add(lbl)
        self.cboFilter.SelectedIndex = 0

        # Events
        self.btnKpiAll.Click += self._on_kpi_all
        self.btnKpiChanged.Click += self._on_kpi_changed
        self.btnKpiUnchanged.Click += self._on_kpi_unchanged
        self.btnKpiError.Click += self._on_kpi_error
        self.cboFilter.SelectionChanged += self._on_filter_changed
        self.txtSearch.TextChanged += self._on_search_changed
        self.btnClearSearch.Click += self._on_clear_search
        self.dgResults.MouseDoubleClick += self._on_row_double_click

        self.btnExportCsv.Click += self._on_export_csv
        self.btnSelectChanged.Click += self._on_select_changed
        self.btnZoomRow.Click += self._on_zoom_row
        self.btnBackToConfig.Click += self._on_back
        self.btnApplyNow.Click += self._on_apply
        self.btnClose.Click += self._on_close

        self._refresh_grid()

    def _set_filter(self, filter_key):
        self.current_filter = filter_key
        if filter_key in self._filter_keys:
            idx = self._filter_keys.index(filter_key)
            if self.cboFilter.SelectedIndex != idx:
                self.cboFilter.SelectedIndex = idx
        self._refresh_grid()

    def _on_kpi_all(self, sender, e):
        self._set_filter("ALL")

    def _on_kpi_changed(self, sender, e):
        self._set_filter(STATUS_CHANGED)

    def _on_kpi_unchanged(self, sender, e):
        self._set_filter(STATUS_UNCHANGED)

    def _on_kpi_error(self, sender, e):
        self._set_filter(STATUS_ERROR)

    def _on_filter_changed(self, sender, e):
        idx = self.cboFilter.SelectedIndex
        if 0 <= idx < len(self._filter_keys):
            self.current_filter = self._filter_keys[idx]
            self._refresh_grid()

    def _on_search_changed(self, sender, e):
        self._refresh_grid()

    def _on_clear_search(self, sender, e):
        self.txtSearch.Text = u""

    def _refresh_grid(self):
        q = (self.txtSearch.Text or u"").strip().lower()
        filtered = []
        for r in self.results:
            if self.current_filter != "ALL" and r.OverallStatus != self.current_filter:
                continue
            if q and q not in r.SearchBlob:
                continue
            filtered.append(r)

        self.dgResults.ItemsSource = filtered
        self.lblShowingCount.Text = u"Đang hiển thị: {} / {} tấm".format(len(filtered), len(self.results))

    def _select_ids_in_revit(self, elem_ids, zoom=False):
        if not self.uidoc or not elem_ids:
            return
        try:
            id_list = List[DB.ElementId]()
            for eid in elem_ids:
                id_list.Add(eid)
            self.uidoc.Selection.SetElementIds(id_list)
            if zoom:
                self.uidoc.ShowElements(id_list)
        except Exception as ex:
            forms.alert(u"Không thể chọn/zoom đối tượng trên Revit:\n{}".format(str(ex)), warn_icon=True)

    def _on_row_double_click(self, sender, e):
        row = self.dgResults.SelectedItem
        if row is not None:
            self._select_ids_in_revit([row.ElementId], zoom=True)

    def _on_zoom_row(self, sender, e):
        selected_items = list(self.dgResults.SelectedItems) if self.dgResults.SelectedItems else []
        if not selected_items:
            forms.alert(u"Hãy click chọn ít nhất 1 dòng trong bảng trước khi bấm Zoom.", title=u"Thông báo")
            return
        self._select_ids_in_revit([r.ElementId for r in selected_items], zoom=True)

    def _on_select_changed(self, sender, e):
        changed_ids = [r.ElementId for r in self.results if r.OverallStatus == STATUS_CHANGED]
        if not changed_ids:
            return
        self._select_ids_in_revit(changed_ids, zoom=False)
        self.next_action = None
        self.Close()

    def _on_export_csv(self, sender, e):
        dlg = SaveFileDialog()
        dlg.Title = u"Lưu báo cáo đối chiếu cao độ tấm tường"
        dlg.Filter = u"CSV (UTF-8 Excel)|*.csv"
        dlg.FileName = u"Set_Panel_Elev_Report.csv"
        if dlg.ShowDialog():
            try:
                mode_lbl = u"Preview" if self.is_preview else u"Applied"
                export_results_csv(dlg.FileName, self.results, mode_lbl, self.settings["coord_label"])
                forms.alert(u"Đã xuất file báo cáo thành công:\n{}".format(dlg.FileName), title=u"Xuất CSV")
            except Exception as ex:
                forms.alert(u"Lỗi khi lưu file CSV:\n{}".format(str(ex)), warn_icon=True)

    def _on_back(self, sender, e):
        self.next_action = "BACK"
        self.Close()

    def _on_apply(self, sender, e):
        self.next_action = "APPLY"
        self.Close()

    def _on_close(self, sender, e):
        self.next_action = None
        self.Close()


def _save_config_from_settings(config, s):
    config.set_option("set_elev_coord_base", s["coord_base"])
    config.set_option("set_elev_top_enabled", s["top_enabled"])
    config.set_option("set_elev_bottom_enabled", s["bottom_enabled"])
    config.set_option("set_elev_top_param", s["top_param"])
    config.set_option("set_elev_bottom_param", s["bottom_param"])
    config.set_option("set_elev_top_prefix", s["top_prefix"])
    config.set_option("set_elev_top_suffix", s["top_suffix"])
    config.set_option("set_elev_bottom_prefix", s["bottom_prefix"])
    config.set_option("set_elev_bottom_suffix", s["bottom_suffix"])
    script.save_config()


def main():
    doc = revit.doc
    uidoc = revit.uidoc
    if not doc:
        forms.alert(u"Không tìm thấy tài liệu Revit đang mở!", exitscript=True)

    # 1. Get walls
    selection = revit.get_selection()
    walls = [el for el in selection if isinstance(el, DB.Wall)]

    if not walls:
        res = forms.alert(
            u"Không có Tường (Wall) nào đang được chọn.\n\n"
            u"Bạn có muốn quét toàn bộ tường trong dự án không?",
            options=[u"Có, quét toàn bộ", u"Không, để tôi tự chọn lại"],
        )
        if res == u"Có, quét toàn bộ":
            walls = list(
                DB.FilteredElementCollector(doc)
                .OfCategory(DB.BuiltInCategory.OST_Walls)
                .WhereElementIsNotElementType()
                .ToElements()
            )
        else:
            return

    if not walls:
        forms.alert(u"Không tìm thấy bức tường nào trong dự án!", exitscript=True)

    # 2. Extract writable parameters across ALL selected walls
    param_names = collect_writable_param_names(walls)
    if not param_names:
        forms.alert(
            u"Không tìm thấy Parameter nào có thể ghi dữ liệu (String/Double) trên tường.",
            exitscript=True,
        )

    config = script.get_config()
    base_dir = os.path.dirname(__file__)
    cfg_xaml_path = os.path.join(base_dir, "ui.xaml")
    rpt_xaml_path = os.path.join(base_dir, "report_ui.xaml")

    # 3. Interactive Config -> Preview/Run Loop (safe Transaction boundary outside WPF dialog)
    while True:
        win = ElevConfigWindow(doc, cfg_xaml_path, param_names, len(walls), config)
        win.ShowDialog()

        if not win.action:
            return

        settings = win.settings
        _save_config_from_settings(config, settings)

        if win.action == "PREVIEW":
            preview_results = analyze_walls(doc, walls, settings, is_preview=True)
            rpt = ElevReportWindow(uidoc, rpt_xaml_path, preview_results, settings, is_preview=True)
            rpt.ShowDialog()

            if rpt.next_action == "BACK":
                continue
            elif rpt.next_action == "APPLY":
                # Re-analyze cleanly, write only CHANGED params, then show final applied report
                apply_results = analyze_walls(doc, walls, settings, is_preview=False)
                writes_ok, _ = apply_changes(doc, uidoc, apply_results)
                final_rpt = ElevReportWindow(
                    uidoc, rpt_xaml_path, apply_results, settings,
                    is_preview=False, writes_ok=writes_ok
                )
                final_rpt.ShowDialog()
                return
            else:
                return

        elif win.action == "RUN":
            apply_results = analyze_walls(doc, walls, settings, is_preview=False)
            writes_ok, _ = apply_changes(doc, uidoc, apply_results)
            final_rpt = ElevReportWindow(
                uidoc, rpt_xaml_path, apply_results, settings,
                is_preview=False, writes_ok=writes_ok
            )
            final_rpt.ShowDialog()
            return


if __name__ == "__main__":
    main()
