# -*- coding: utf-8 -*-
"""
pyRevit Script: Toggle Grid & Level Bubbles (Direction-Aware & Continuous PickBox)
- Auto-detects Left/Right (Horizontal Grids & Levels) and Top/Bottom (Vertical Grids)
  relative to each View's (RightDirection, UpDirection), independent of End0/End1 draw order.
- Continuous PickBox region loop until ESC with View-scale-aware bubble tolerance.
- Multi-view support including Active View, Views on Active Sheet, Selection, View Picker, All 2D Views.
- Protected against FloorPlan Level CER crash, pyRevit v7 WPF contrast bug, and Canvas redraw delay.
"""

__title__  = "Bật Tắt\nGrid & Level"
__author__ = "Hai To"

import os
import math
import codecs
import clr

clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")
clr.AddReference("PresentationCore")
clr.AddReference("PresentationFramework")
clr.AddReference("WindowsBase")

from Autodesk.Revit import DB
from Autodesk.Revit.DB import (
    FilteredElementCollector,
    Grid,
    Level,
    DatumEnds,
    DatumExtentType,
    View,
    ViewType,
    ViewSheet,
)
from Autodesk.Revit.UI.Selection import PickBoxStyle, ObjectType, ISelectionFilter
from Autodesk.Revit.Exceptions import OperationCanceledException
from System.Windows import Visibility, RoutedEventHandler
from System.Windows.Controls.Primitives import ToggleButton
from System.Windows.Media import BrushConverter
from pyrevit import revit, forms, script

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


ACTION_KEYS   = ["show", "hide", "toggle", "keep"]
ACTION_LABELS = [u"Bật (Show)", u"Tắt (Hide)", u"Đảo ngược (Toggle)", u"Giữ nguyên"]

VALID_2D_VIEWTYPES = set([
    ViewType.FloorPlan,
    ViewType.CeilingPlan,
    ViewType.EngineeringPlan,
    ViewType.AreaPlan,
    ViewType.Elevation,
    ViewType.Section,
    ViewType.Detail,
])

_BRUSH_CONVERTER = BrushConverter()


def _make_brush(hex_color):
    try:
        b = _BRUSH_CONVERTER.ConvertFromString(hex_color)
        if b and b.CanFreeze:
            b.Freeze()
        return b
    except Exception:
        return None


def get_id_val(eid):
    """Cross-version Revit ElementId int helper (Revit 2022-2026)."""
    try:
        return int(eid.Value)
    except Exception:
        return int(eid.IntegerValue)


def _load_xaml_clean(xaml_path):
    """RULE 12: Load XAML cleanly without UTF-8 BOM or trailing root garbage."""
    with codecs.open(xaml_path, "r", "utf-8-sig") as f:
        xaml_str = f.read().strip()
    if xaml_str.startswith(u"\ufeff"):
        xaml_str = xaml_str[1:]
    return xaml_str


def is_level_valid_for_view(view):
    """Level bubbles 2D only apply cleanly on Elevation / Section (prevents FloorPlan CER crash)."""
    if not view:
        return False
    return view.ViewType in (ViewType.Elevation, ViewType.Section)


def is_view_2d_supported(view):
    if not view or view.IsTemplate:
        return False
    return view.ViewType in VALID_2D_VIEWTYPES


def get_sheet_placed_2d_views(doc, sheet):
    """Return all valid 2D Views placed on a ViewSheet."""
    views = []
    if not isinstance(sheet, ViewSheet):
        return views
    try:
        for vid in sheet.GetAllPlacedViews():
            v = doc.GetElement(vid)
            if is_view_2d_supported(v):
                views.append(v)
    except Exception:
        pass
    return views


def get_all_valid_2d_views(doc):
    all_views = FilteredElementCollector(doc).OfClass(View).ToElements()
    return [v for v in all_views if is_view_2d_supported(v)]


def _get_curve_for_end(elem, datum_end, view):
    """Get curve in view matching the exact DatumExtentType (ViewSpecific vs Model) for datum_end."""
    curves = None
    try:
        ext_type = elem.GetDatumExtentTypeInView(datum_end, view)
        curves = elem.GetCurvesInView(ext_type, view)
    except Exception:
        pass
    if not curves or len(curves) == 0:
        try:
            curves = elem.GetCurvesInView(DatumExtentType.ViewSpecific, view)
        except Exception:
            curves = None
    if not curves or len(curves) == 0:
        try:
            curves = elem.GetCurvesInView(DatumExtentType.Model, view)
        except Exception:
            curves = None
    return curves


def _seq_count(seq):
    """Return length safely for both Python sequences and .NET IList<T> in IronPython."""
    if seq is None:
        return 0
    return seq.Count if hasattr(seq, "Count") else len(seq)


def get_datum_endpoints_in_view(elem, view):
    """Extract (p0, p1) in 3D matching DatumEnds.End0 and DatumEnds.End1 inside view."""
    try:
        c0 = _get_curve_for_end(elem, DatumEnds.End0, view)
        c1 = _get_curve_for_end(elem, DatumEnds.End1, view)
        n0 = _seq_count(c0)
        n1 = _seq_count(c1)
        if n0 == 0 or n1 == 0:
            return None
        p0 = c0[0].GetEndPoint(0)
        p1 = c1[n1 - 1].GetEndPoint(1)
        return (p0, p1)
    except Exception:
        return None


def get_datum_end_anchor_points(elem, view):
    """Return (pts_end0, pts_end1, p0, p1) including Leader.End and Leader.Elbow if any."""
    pts = get_datum_endpoints_in_view(elem, view)
    if not pts:
        return None
    p0, p1 = pts
    pts0 = [p0]
    pts1 = [p1]
    for end_enum, bucket in ((DatumEnds.End0, pts0), (DatumEnds.End1, pts1)):
        try:
            leader = elem.GetLeader(end_enum, view)
            if leader is not None:
                if hasattr(leader, "End") and leader.End is not None:
                    bucket.append(leader.End)
                if hasattr(leader, "Elbow") and leader.Elbow is not None:
                    bucket.append(leader.Elbow)
        except Exception:
            pass
    return pts0, pts1, p0, p1


def classify_datum_ends_by_screen(elem, view):
    """Project datum endpoints onto View (RightDirection, UpDirection) screen axes.

    Returns dict or None:
      - Horizontal (or Level): {'orient': 'H', 'left': End0/1, 'right': End0/1}
      - Vertical Grid:         {'orient': 'V', 'top': End0/1, 'bottom': End0/1}
    """
    pts = get_datum_endpoints_in_view(elem, view)
    if not pts:
        return None
    p0, p1 = pts
    try:
        origin = view.Origin
        right_vec = view.RightDirection.Normalize()
        up_vec = view.UpDirection.Normalize()
    except Exception:
        return None

    v0 = p0 - origin
    v1 = p1 - origin
    x0, y0 = v0.DotProduct(right_vec), v0.DotProduct(up_vec)
    x1, y1 = v1.DotProduct(right_vec), v1.DotProduct(up_vec)

    dx = abs(x1 - x0)
    dy = abs(y1 - y0)
    if dx < 1e-6 and dy < 1e-6:
        return None

    if isinstance(elem, Level) or dx >= dy:
        if x0 <= x1:
            return {"orient": "H", "left": DatumEnds.End0, "right": DatumEnds.End1}
        return {"orient": "H", "left": DatumEnds.End1, "right": DatumEnds.End0}
    else:
        if y0 >= y1:
            return {"orient": "V", "top": DatumEnds.End0, "bottom": DatumEnds.End1}
        return {"orient": "V", "top": DatumEnds.End1, "bottom": DatumEnds.End0}


def plan_end_op(elem, target_view, datum_end, action, kind):
    """Check current visibility read-only and return op tuple only if state changes."""
    if not action or action == "keep":
        return None
    if isinstance(elem, Level) and not is_level_valid_for_view(target_view):
        return None
    try:
        if not hasattr(elem, "IsBubbleVisibleInView"):
            return None
        is_vis = elem.IsBubbleVisibleInView(datum_end, target_view)
        if action == "show" and not is_vis:
            return (elem, target_view, datum_end, True, kind)
        if action == "hide" and is_vis:
            return (elem, target_view, datum_end, False, kind)
        if action == "toggle":
            return (elem, target_view, datum_end, (not is_vis), kind)
    except Exception:
        pass
    return None


def collect_direction_ops_for_elements(elements, target_view, settings):
    """Build deduplicated list of bubble state changes for elements in target_view."""
    ops = []
    if not target_view or not is_view_2d_supported(target_view):
        return ops

    do_grid_h = settings["enable_grid_h"]
    do_grid_v = settings["enable_grid_v"]
    do_level  = settings["enable_level"] and is_level_valid_for_view(target_view)

    g_left_act  = settings["grid_left"]
    g_right_act = settings["grid_right"]
    g_top_act   = settings["grid_top"]
    g_bot_act   = settings["grid_bottom"]
    l_left_act  = settings["level_left"]
    l_right_act = settings["level_right"]

    for elem in elements:
        if isinstance(elem, Grid):
            if not do_grid_h and not do_grid_v:
                continue
            info = classify_datum_ends_by_screen(elem, target_view)
            if not info:
                continue
            if info["orient"] == "H" and do_grid_h:
                op1 = plan_end_op(elem, target_view, info["left"], g_left_act, "grid")
                op2 = plan_end_op(elem, target_view, info["right"], g_right_act, "grid")
                if op1:
                    ops.append(op1)
                if op2:
                    ops.append(op2)
            elif info["orient"] == "V" and do_grid_v:
                op1 = plan_end_op(elem, target_view, info["top"], g_top_act, "grid")
                op2 = plan_end_op(elem, target_view, info["bottom"], g_bot_act, "grid")
                if op1:
                    ops.append(op1)
                if op2:
                    ops.append(op2)
        elif isinstance(elem, Level) and do_level:
            info = classify_datum_ends_by_screen(elem, target_view)
            if not info:
                continue
            op1 = plan_end_op(elem, target_view, info["left"], l_left_act, "level")
            op2 = plan_end_op(elem, target_view, info["right"], l_right_act, "level")
            if op1:
                ops.append(op1)
            if op2:
                ops.append(op2)

    return ops


def _segment_intersects_rect(ax, ay, bx, by, rx0, ry0, rx1, ry1):
    """Liang-Barsky segment vs axis-aligned 2D rectangle intersection test."""
    dx = bx - ax
    dy = by - ay
    t0, t1 = 0.0, 1.0
    for p, q in (
        (-dx, ax - rx0),
        (dx, rx1 - ax),
        (-dy, ay - ry0),
        (dy, ry1 - ay),
    ):
        if abs(p) < 1e-12:
            if q < 0:
                return False
        else:
            t = q / p
            if p < 0:
                if t > t1:
                    return False
                if t > t0:
                    t0 = t
            else:
                if t < t0:
                    return False
                if t < t1:
                    t1 = t
    return t0 <= t1


def _project_pt_2d(pt, origin, right_vec, up_vec):
    v = pt - origin
    return v.DotProduct(right_vec), v.DotProduct(up_vec)


def collect_click_op_for_element(elem, active_view, click_xyz, action):
    """Find which end (End0 or End1) is closest to click_xyz in screen space and build op."""
    kind = "grid" if isinstance(elem, Grid) else "level"
    if isinstance(elem, Level) and not is_level_valid_for_view(active_view):
        return []
    anchors = get_datum_end_anchor_points(elem, active_view)
    if not anchors:
        return []
    pts0, pts1, _, _ = anchors
    origin = active_view.Origin
    right_vec = active_view.RightDirection.Normalize()
    up_vec = active_view.UpDirection.Normalize()

    cx, cy = _project_pt_2d(click_xyz, origin, right_vec, up_vec)
    d0 = min(math.hypot(_project_pt_2d(pt, origin, right_vec, up_vec)[0] - cx,
                        _project_pt_2d(pt, origin, right_vec, up_vec)[1] - cy) for pt in pts0)
    d1 = min(math.hypot(_project_pt_2d(pt, origin, right_vec, up_vec)[0] - cx,
                        _project_pt_2d(pt, origin, right_vec, up_vec)[1] - cy) for pt in pts1)
    chosen_end = DatumEnds.End0 if d0 <= d1 else DatumEnds.End1
    op = plan_end_op(elem, active_view, chosen_end, action, kind)
    return [op] if op else []


def collect_region_ops(doc, active_view, picked_min, picked_max, enable_grid, enable_level, region_action):
    """Detect datum ends inside PickBox (8-corner AABB, Leader anchors & tail segment check)."""
    ops = []
    origin = active_view.Origin
    right_vec = active_view.RightDirection.Normalize()
    up_vec = active_view.UpDirection.Normalize()

    # Project all 8 corners of World PickedBox AABB so oblique/45-deg views never collapse an axis
    xs = []
    ys = []
    for cx_w in (picked_min.X, picked_max.X):
        for cy_w in (picked_min.Y, picked_max.Y):
            for cz_w in (picked_min.Z, picked_max.Z):
                px, py = _project_pt_2d(DB.XYZ(cx_w, cy_w, cz_w), origin, right_vec, up_vec)
                xs.append(px)
                ys.append(py)

    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    box_cx = 0.5 * (min_x + max_x)
    box_cy = 0.5 * (min_y + max_y)

    scale = getattr(active_view, "Scale", 100) or 100
    tight_tol = 0.20
    bubble_tol = max(1.0, 0.025 * float(scale))

    elements_to_check = []
    if enable_grid:
        for g in FilteredElementCollector(doc, active_view.Id).OfClass(Grid).ToElements():
            elements_to_check.append((g, "grid"))
    if enable_level and is_level_valid_for_view(active_view):
        for lv in FilteredElementCollector(doc, active_view.Id).OfClass(Level).ToElements():
            elements_to_check.append((lv, "level"))

    for elem, kind in elements_to_check:
        anchors = get_datum_end_anchor_points(elem, active_view)
        if not anchors:
            continue
        pts0, pts1, p0, p1 = anchors
        uv0_list = [_project_pt_2d(pt, origin, right_vec, up_vec) for pt in pts0]
        uv1_list = [_project_pt_2d(pt, origin, right_vec, up_vec) for pt in pts1]
        px0, py0 = uv0_list[0]
        px1, py1 = uv1_list[0]

        def _any_in(uv_list, tol):
            for ux, uy in uv_list:
                if (min_x - tol <= ux <= max_x + tol) and (min_y - tol <= uy <= max_y + tol):
                    return True
            return False

        in_tight_0 = _any_in(uv0_list, tight_tol)
        in_tight_1 = _any_in(uv1_list, tight_tol)

        # Also check intersection with outer 25% tail segment near End0 / End1 (in tight box)
        if not in_tight_0:
            t0x, t0y = px0 + 0.25 * (px1 - px0), py0 + 0.25 * (py1 - py0)
            if _segment_intersects_rect(px0, py0, t0x, t0y, min_x - tight_tol, min_y - tight_tol, max_x + tight_tol, max_y + tight_tol):
                in_tight_0 = True
        if not in_tight_1:
            t1x, t1y = px1 + 0.25 * (px0 - px1), py1 + 0.25 * (py0 - py1)
            if _segment_intersects_rect(px1, py1, t1x, t1y, min_x - tight_tol, min_y - tight_tol, max_x + tight_tol, max_y + tight_tol):
                in_tight_1 = True

        in_loose_0 = _any_in(uv0_list, bubble_tol)
        in_loose_1 = _any_in(uv1_list, bubble_tol)

        hit0 = in_tight_0
        hit1 = in_tight_1
        if not hit0 and not hit1:
            if in_loose_0 and in_loose_1:
                d0 = min(math.hypot(ux - box_cx, uy - box_cy) for ux, uy in uv0_list)
                d1 = min(math.hypot(ux - box_cx, uy - box_cy) for ux, uy in uv1_list)
                if d0 <= d1:
                    hit0 = True
                else:
                    hit1 = True
            else:
                hit0 = in_loose_0
                hit1 = in_loose_1

        if hit0:
            op = plan_end_op(elem, active_view, DatumEnds.End0, region_action, kind)
            if op:
                ops.append(op)
        if hit1:
            op = plan_end_op(elem, active_view, DatumEnds.End1, region_action, kind)
            if op:
                ops.append(op)

    return ops


def execute_planned_ops(doc, uidoc, ops, tx_title):
    """Apply planned bubble visibility changes inside a single Transaction (no-op if empty)."""
    if not ops:
        return 0, 0, []

    grid_ends = 0
    level_ends = 0
    errors = []

    with revit.Transaction(tx_title, doc=doc):
        for elem, target_view, datum_end, target_vis, kind in ops:
            try:
                if target_vis:
                    elem.ShowBubbleInView(datum_end, target_view)
                else:
                    elem.HideBubbleInView(datum_end, target_view)
                if kind == "grid":
                    grid_ends += 1
                else:
                    level_ends += 1
            except Exception as ex:
                errors.append(u"ID {}: {}".format(get_id_val(elem.Id), str(ex)))

        # RULE 7: Regenerate canvas before Commit
        doc.Regenerate()

    if uidoc:
        uidoc.RefreshActiveView()

    return grid_ends, level_ends, errors


class ViewItemVM(object):
    def __init__(self, view, is_checked=False, on_sheet=False):
        self.ViewObj = view
        self.ViewIdInt = get_id_val(view.Id)
        self.ViewType = view.ViewType
        self.ViewName = view.Name or u"(Unnamed)"
        self.OnSheet = on_sheet
        vt_short = {
            ViewType.FloorPlan: u"Floor Plan",
            ViewType.CeilingPlan: u"Ceiling Plan",
            ViewType.EngineeringPlan: u"Structural Plan",
            ViewType.AreaPlan: u"Area Plan",
            ViewType.Elevation: u"Elevation",
            ViewType.Section: u"Section",
            ViewType.Detail: u"Detail View",
        }.get(view.ViewType, str(view.ViewType))
        prefix = u"[Sheet] " if on_sheet else u""
        self.DisplayLabel = u"{}[{}] {}".format(prefix, vt_short, self.ViewName)
        self.SearchBlob = self.DisplayLabel.lower()
        self.IsChecked = is_checked


class ViewPickerWindow(forms.WPFWindow):
    def __init__(self, xaml_path, views, preselected_ids, sheet_view_ids):
        forms.WPFWindow.__init__(self, _load_xaml_clean(xaml_path), literal_string=True)

        self.confirmed = False
        self.all_items = []
        pre_set = set(preselected_ids or [])
        sh_set = set(sheet_view_ids or [])

        sorted_views = sorted(views, key=lambda v: (0 if get_id_val(v.Id) in sh_set else 1, str(v.ViewType), (v.Name or u"").lower()))
        for v in sorted_views:
            vid = get_id_val(v.Id)
            self.all_items.append(ViewItemVM(v, is_checked=(vid in pre_set), on_sheet=(vid in sh_set)))

        self._filter_keys = ["ALL", "SHEET", "PLAN", "ELEV_SEC"]
        for lbl in (
            u"Tất cả 2D Views ({})".format(len(self.all_items)),
            u"Trên Sheet đang mở ({})".format(sum(1 for it in self.all_items if it.OnSheet)),
            u"Mặt bằng (Plans)",
            u"Mặt đứng / Mặt cắt / Detail",
        ):
            self.cboViewTypeFilter.Items.Add(lbl)
        self.cboViewTypeFilter.SelectedIndex = 0

        self.txtViewSearch.TextChanged += self._on_filter_changed
        self.cboViewTypeFilter.SelectionChanged += self._on_filter_changed
        self.btnViewsSelectAll.Click += self._on_select_all
        self.btnViewsDeselectAll.Click += self._on_deselect_all
        self.btnViewsCancel.Click += self._on_cancel
        self.btnViewsOk.Click += self._on_ok
        try:
            self.lstViews.AddHandler(ToggleButton.CheckedEvent, RoutedEventHandler(self._on_item_check_changed))
            self.lstViews.AddHandler(ToggleButton.UncheckedEvent, RoutedEventHandler(self._on_item_check_changed))
        except Exception:
            pass

        self._current_filtered = []
        self._refresh_list()

    def _on_item_check_changed(self, sender, e):
        self._update_count()

    def _on_filter_changed(self, sender, e):
        self._refresh_list()

    def _refresh_list(self):
        q = (self.txtViewSearch.Text or u"").strip().lower()
        idx = self.cboViewTypeFilter.SelectedIndex
        fkey = self._filter_keys[idx] if 0 <= idx < len(self._filter_keys) else "ALL"

        filtered = []
        for it in self.all_items:
            if fkey == "SHEET" and not it.OnSheet:
                continue
            elif fkey == "PLAN" and it.ViewType not in (ViewType.FloorPlan, ViewType.CeilingPlan, ViewType.EngineeringPlan, ViewType.AreaPlan):
                continue
            elif fkey == "ELEV_SEC" and it.ViewType not in (ViewType.Elevation, ViewType.Section, ViewType.Detail):
                continue
            if q and q not in it.SearchBlob:
                continue
            filtered.append(it)

        self._current_filtered = filtered
        self.lstViews.ItemsSource = filtered
        self._update_count()

    def _update_count(self):
        cnt = sum(1 for it in self.all_items if it.IsChecked)
        self.lblViewsSelectedCount.Text = u"Đã chọn: {} Views".format(cnt)

    def _on_select_all(self, sender, e):
        for it in self._current_filtered:
            it.IsChecked = True
        self.lstViews.Items.Refresh()
        self._update_count()

    def _on_deselect_all(self, sender, e):
        for it in self._current_filtered:
            it.IsChecked = False
        self.lstViews.Items.Refresh()
        self._update_count()

    def _on_cancel(self, sender, e):
        self.confirmed = False
        self.Close()

    def _on_ok(self, sender, e):
        self.selected_ids = [it.ViewIdInt for it in self.all_items if it.IsChecked]
        self.confirmed = True
        self.Close()


class ToggleGridLevelWindow(forms.WPFWindow):
    def __init__(self, doc, uidoc, xaml_path, view_picker_xaml_path, config, last_status=None, last_status_warn=False):
        forms.WPFWindow.__init__(self, _load_xaml_clean(xaml_path), literal_string=True)

        self.doc = doc
        self.uidoc = uidoc
        self.view_picker_xaml_path = view_picker_xaml_path
        self.config = config
        self.action_mode = None  # "REGION" | "BATCH" | None
        self.picked_view_ids = list(config.get_option("picked_view_ids", []) or [])

        active_view = doc.ActiveView
        self.is_sheet = isinstance(active_view, ViewSheet)
        self.sheet_views = get_sheet_placed_2d_views(doc, active_view) if self.is_sheet else []

        # Count selected Grid/Level elements
        sel_ids = uidoc.Selection.GetElementIds() if uidoc else []
        self.sel_datum_count = 0
        for eid in sel_ids:
            if isinstance(doc.GetElement(eid), (Grid, Level)):
                self.sel_datum_count += 1

        # Header badge
        if self.is_sheet:
            sh_num = getattr(active_view, "SheetNumber", "")
            self.lblViewBadge.Text = u"Sheet {} ({} Views)".format(sh_num, len(self.sheet_views))
        elif active_view:
            self.lblViewBadge.Text = u"View: {}".format(active_view.Name)
        else:
            self.lblViewBadge.Text = u"(Không có Active View)"

        # Last run banner
        if last_status:
            self.lblLastStatus.Text = last_status
            if last_status_warn:
                self.bdrLastStatus.Background = _make_brush("#FFFBEB")
                self.bdrLastStatus.BorderBrush = _make_brush("#F59E0B")
                self.lblLastStatus.Foreground = _make_brush("#92400E")
            else:
                self.bdrLastStatus.Background = _make_brush("#ECFDF5")
                self.bdrLastStatus.BorderBrush = _make_brush("#86EFAC")
                self.lblLastStatus.Foreground = _make_brush("#166534")
            self.bdrLastStatus.Visibility = Visibility.Visible
        else:
            self.bdrLastStatus.Visibility = Visibility.Collapsed

        # Populate ComboBoxes
        self._action_combos = [
            self.cboGridLeft, self.cboGridRight,
            self.cboGridTop, self.cboGridBottom,
            self.cboLevelLeft, self.cboLevelRight,
        ]
        for cbo in self._action_combos:
            for lbl in ACTION_LABELS:
                cbo.Items.Add(lbl)

        # Scope labels
        self.radScopeSheetViews.Content = u"Các View trên Sheet đang mở ({} Views)".format(len(self.sheet_views))
        self.radScopeSheetViews.IsEnabled = self.is_sheet and len(self.sheet_views) > 0
        self.radScopeSelection.Content = u"Đối tượng đang chọn ({})".format(self.sel_datum_count)
        self._update_picked_views_label()

        # Restore saved config
        self._restore_state()

        # Events: Tab switch CTA text & PickStyle CTA text
        self.tabMode.SelectionChanged += self._on_tab_changed
        self.radPickStyleClick.Checked += self._on_tab_changed
        self.radPickStyleBox.Checked += self._on_tab_changed
        self._sync_execute_button()

        # Presets
        self.btnPresetStandard.Click  += self._on_preset_standard
        self.btnPresetAllShow.Click   += self._on_preset_all_show
        self.btnPresetAllHide.Click   += self._on_preset_all_hide
        self.btnPresetAllToggle.Click += self._on_preset_all_toggle
        self.btnPresetAllKeep.Click   += self._on_preset_all_keep

        # Quick per-group buttons
        self.btnGridHLeftOnly.Click  += lambda s, e: self._set_pair(self.chkGridH, self.cboGridLeft, "show", self.cboGridRight, "hide")
        self.btnGridHRightOnly.Click += lambda s, e: self._set_pair(self.chkGridH, self.cboGridLeft, "hide", self.cboGridRight, "show")
        self.btnGridHBoth.Click      += lambda s, e: self._set_pair(self.chkGridH, self.cboGridLeft, "show", self.cboGridRight, "show")
        self.btnGridHHideBoth.Click  += lambda s, e: self._set_pair(self.chkGridH, self.cboGridLeft, "hide", self.cboGridRight, "hide")

        self.btnGridVTopOnly.Click  += lambda s, e: self._set_pair(self.chkGridV, self.cboGridTop, "show", self.cboGridBottom, "hide")
        self.btnGridVBotOnly.Click  += lambda s, e: self._set_pair(self.chkGridV, self.cboGridTop, "hide", self.cboGridBottom, "show")
        self.btnGridVBoth.Click     += lambda s, e: self._set_pair(self.chkGridV, self.cboGridTop, "show", self.cboGridBottom, "show")
        self.btnGridVHideBoth.Click += lambda s, e: self._set_pair(self.chkGridV, self.cboGridTop, "hide", self.cboGridBottom, "hide")

        self.btnLevelLeftOnly.Click  += lambda s, e: self._set_pair(self.chkLevel, self.cboLevelLeft, "show", self.cboLevelRight, "hide")
        self.btnLevelRightOnly.Click += lambda s, e: self._set_pair(self.chkLevel, self.cboLevelLeft, "hide", self.cboLevelRight, "show")
        self.btnLevelBoth.Click      += lambda s, e: self._set_pair(self.chkLevel, self.cboLevelLeft, "show", self.cboLevelRight, "show")
        self.btnLevelHideBoth.Click  += lambda s, e: self._set_pair(self.chkLevel, self.cboLevelLeft, "hide", self.cboLevelRight, "hide")

        self.btnPickViews.Click += self._on_pick_views
        self.btnClose.Click     += self._on_close
        self.btnExecute.Click   += self._on_execute

    def _set_combo_action(self, cbo, act_key):
        idx = ACTION_KEYS.index(act_key) if act_key in ACTION_KEYS else ACTION_KEYS.index("keep")
        cbo.SelectedIndex = idx

    def _get_combo_action(self, cbo):
        idx = cbo.SelectedIndex
        if 0 <= idx < len(ACTION_KEYS):
            return ACTION_KEYS[idx]
        return "keep"

    def _set_pair(self, chk, cbo1, act1, cbo2, act2):
        chk.IsChecked = True
        self._set_combo_action(cbo1, act1)
        self._set_combo_action(cbo2, act2)

    def _update_picked_views_label(self):
        cnt = len(self.picked_view_ids)
        if cnt > 0:
            self.lblPickedViewsInfo.Text = u"(Đã chọn {} Views)".format(cnt)
            self.lblPickedViewsInfo.Foreground = _make_brush("#0369A1")
        else:
            self.lblPickedViewsInfo.Text = u"(Chưa chọn)"
            self.lblPickedViewsInfo.Foreground = _make_brush("#64748B")

    def _restore_state(self):
        c = self.config
        saved_tab = c.get_option("active_tab", "direction" if self.is_sheet else "region")
        if self.is_sheet and len(self.sheet_views) > 0:
            # Helpful UX: when opened on a Sheet, default to Direction tab with Sheet Views
            self.tabMode.SelectedIndex = 1
        else:
            self.tabMode.SelectedIndex = 0 if saved_tab == "region" else 1

        # Tab 1 (Region / Click)
        p_style = c.get_option("pick_style", "box")
        self.radPickStyleBox.IsChecked   = (p_style != "click")
        self.radPickStyleClick.IsChecked = (p_style == "click")
        self.chkRegionGrid.IsChecked  = c.get_option("region_grid", True)
        self.chkRegionLevel.IsChecked = c.get_option("region_level", True)
        r_act = c.get_option("region_action", "toggle")
        self.radRegionShow.IsChecked   = (r_act == "show")
        self.radRegionHide.IsChecked   = (r_act == "hide")
        self.radRegionToggle.IsChecked = (r_act not in ("show", "hide"))
        self.chkRegionLoop.IsChecked   = c.get_option("region_loop", True)

        # Tab 2 (Direction)
        self.chkGridH.IsChecked = c.get_option("enable_grid_h", True)
        self.chkGridV.IsChecked = c.get_option("enable_grid_v", True)
        self.chkLevel.IsChecked = c.get_option("enable_level", True)
        self._set_combo_action(self.cboGridLeft,   c.get_option("grid_left", "show"))
        self._set_combo_action(self.cboGridRight,  c.get_option("grid_right", "hide"))
        self._set_combo_action(self.cboGridTop,    c.get_option("grid_top", "show"))
        self._set_combo_action(self.cboGridBottom, c.get_option("grid_bottom", "hide"))
        self._set_combo_action(self.cboLevelLeft,  c.get_option("level_left", "show"))
        self._set_combo_action(self.cboLevelRight, c.get_option("level_right", "hide"))

        # Scope
        scope = c.get_option("batch_scope", "active_view")
        if self.is_sheet and len(self.sheet_views) > 0:
            scope = "sheet_views"
        elif self.sel_datum_count > 0 and scope == "active_view":
            # Keep user preference unless they explicitly selected scope; don't silently override saved
            pass
        self.radScopeActiveView.IsChecked = (scope == "active_view")
        self.radScopeSheetViews.IsChecked = (scope == "sheet_views" and self.radScopeSheetViews.IsEnabled)
        self.radScopeSelection.IsChecked  = (scope == "selection")
        self.radScopePickViews.IsChecked  = (scope == "pick_views")
        self.radScopeAllViews.IsChecked   = (scope == "all_views")
        if not any((
            self.radScopeActiveView.IsChecked,
            self.radScopeSheetViews.IsChecked,
            self.radScopeSelection.IsChecked,
            self.radScopePickViews.IsChecked,
            self.radScopeAllViews.IsChecked,
        )):
            self.radScopeActiveView.IsChecked = True

    def _on_tab_changed(self, sender, e):
        self._sync_execute_button()

    def _sync_execute_button(self):
        if self.tabMode.SelectedIndex == 0:
            if self.radPickStyleClick.IsChecked:
                self.btnExecute.Content = u"BẮT ĐẦU 1-CLICK ĐẦU TRỤC"
            else:
                self.btnExecute.Content = u"BẮT ĐẦU QUÉT HỘP 2 GÓC"
            self.btnExecute.Background = _make_brush("#0284C7")
        else:
            self.btnExecute.Content = u"THỰC THI CHỈNH HƯỚNG (APPLY)"
            self.btnExecute.Background = _make_brush("#16A34A")

    def _on_preset_standard(self, sender, e):
        self._set_pair(self.chkGridH, self.cboGridLeft, "show", self.cboGridRight, "hide")
        self._set_pair(self.chkGridV, self.cboGridTop, "show", self.cboGridBottom, "hide")
        self._set_pair(self.chkLevel, self.cboLevelLeft, "show", self.cboLevelRight, "hide")

    def _on_preset_all_show(self, sender, e):
        self._set_pair(self.chkGridH, self.cboGridLeft, "show", self.cboGridRight, "show")
        self._set_pair(self.chkGridV, self.cboGridTop, "show", self.cboGridBottom, "show")
        self._set_pair(self.chkLevel, self.cboLevelLeft, "show", self.cboLevelRight, "show")

    def _on_preset_all_hide(self, sender, e):
        self._set_pair(self.chkGridH, self.cboGridLeft, "hide", self.cboGridRight, "hide")
        self._set_pair(self.chkGridV, self.cboGridTop, "hide", self.cboGridBottom, "hide")
        self._set_pair(self.chkLevel, self.cboLevelLeft, "hide", self.cboLevelRight, "hide")

    def _on_preset_all_toggle(self, sender, e):
        self._set_pair(self.chkGridH, self.cboGridLeft, "toggle", self.cboGridRight, "toggle")
        self._set_pair(self.chkGridV, self.cboGridTop, "toggle", self.cboGridBottom, "toggle")
        self._set_pair(self.chkLevel, self.cboLevelLeft, "toggle", self.cboLevelRight, "toggle")

    def _on_preset_all_keep(self, sender, e):
        for cbo in self._action_combos:
            self._set_combo_action(cbo, "keep")

    def _open_view_picker(self):
        all_2d = get_all_valid_2d_views(self.doc)
        if not all_2d:
            forms.alert(u"Không tìm thấy View 2D hợp lệ nào trong dự án.", title=u"Thông báo")
            return False
        sh_ids = [get_id_val(v.Id) for v in self.sheet_views]
        picker = ViewPickerWindow(self.view_picker_xaml_path, all_2d, self.picked_view_ids, sh_ids)
        picker.ShowDialog()
        if picker.confirmed:
            self.picked_view_ids = picker.selected_ids
            self.radScopePickViews.IsChecked = True
            self._update_picked_views_label()
            return True
        return False

    def _on_pick_views(self, sender, e):
        self._open_view_picker()

    def _on_close(self, sender, e):
        self.action_mode = None
        self.Close()

    def _get_batch_scope(self):
        if self.radScopeSheetViews.IsChecked:
            return "sheet_views"
        if self.radScopeSelection.IsChecked:
            return "selection"
        if self.radScopePickViews.IsChecked:
            return "pick_views"
        if self.radScopeAllViews.IsChecked:
            return "all_views"
        return "active_view"

    def _save_settings(self):
        c = self.config
        r_act = "show" if self.radRegionShow.IsChecked else ("hide" if self.radRegionHide.IsChecked else "toggle")
        p_style = "box" if self.radPickStyleBox.IsChecked else "click"
        c.set_option("active_tab", "region" if self.tabMode.SelectedIndex == 0 else "direction")
        c.set_option("pick_style", p_style)
        c.set_option("region_grid", bool(self.chkRegionGrid.IsChecked))
        c.set_option("region_level", bool(self.chkRegionLevel.IsChecked))
        c.set_option("region_action", r_act)
        c.set_option("region_loop", bool(self.chkRegionLoop.IsChecked))

        c.set_option("enable_grid_h", bool(self.chkGridH.IsChecked))
        c.set_option("enable_grid_v", bool(self.chkGridV.IsChecked))
        c.set_option("enable_level", bool(self.chkLevel.IsChecked))
        c.set_option("grid_left", self._get_combo_action(self.cboGridLeft))
        c.set_option("grid_right", self._get_combo_action(self.cboGridRight))
        c.set_option("grid_top", self._get_combo_action(self.cboGridTop))
        c.set_option("grid_bottom", self._get_combo_action(self.cboGridBottom))
        c.set_option("level_left", self._get_combo_action(self.cboLevelLeft))
        c.set_option("level_right", self._get_combo_action(self.cboLevelRight))
        c.set_option("batch_scope", self._get_batch_scope())
        c.set_option("picked_view_ids", self.picked_view_ids)
        script.save_config()

    def _on_execute(self, sender, e):
        active_view = self.doc.ActiveView

        if self.tabMode.SelectedIndex == 0:
            # Region mode validations
            if not self.chkRegionGrid.IsChecked and not self.chkRegionLevel.IsChecked:
                forms.alert(u"Hãy tích chọn ít nhất Grid hoặc Level trước khi quét!", title=u"Thiếu đối tượng")
                return
            if self.is_sheet or not is_view_2d_supported(active_view):
                forms.alert(
                    u"Chế độ Quét Vùng chỉ chạy trực tiếp trên View 2D (Mặt bằng / Mặt cắt / Mặt đứng).\n\n"
                    u"Nếu đang ở trang Sheet, anh hãy click đúp vào Viewport cần chỉnh HOẶC chuyển sang tab 'Chỉnh Hàng Loạt Theo Hướng' -> chọn 'Các View trên Sheet đang mở'!",
                    title=u"Không thể quét trên View hiện tại",
                    warn_icon=True,
                )
                return

            self._save_settings()
            self.region_settings = {
                "pick_style": "box" if self.radPickStyleBox.IsChecked else "click",
                "enable_grid": bool(self.chkRegionGrid.IsChecked),
                "enable_level": bool(self.chkRegionLevel.IsChecked),
                "region_action": "show" if self.radRegionShow.IsChecked else ("hide" if self.radRegionHide.IsChecked else "toggle"),
                "loop": bool(self.chkRegionLoop.IsChecked),
            }
            self.action_mode = "REGION"
            self.Close()
            return

        # Direction / Batch mode validations
        batch_settings = {
            "enable_grid_h": bool(self.chkGridH.IsChecked),
            "enable_grid_v": bool(self.chkGridV.IsChecked),
            "enable_level":  bool(self.chkLevel.IsChecked),
            "grid_left":     self._get_combo_action(self.cboGridLeft),
            "grid_right":    self._get_combo_action(self.cboGridRight),
            "grid_top":      self._get_combo_action(self.cboGridTop),
            "grid_bottom":   self._get_combo_action(self.cboGridBottom),
            "level_left":    self._get_combo_action(self.cboLevelLeft),
            "level_right":   self._get_combo_action(self.cboLevelRight),
        }
        if not any((batch_settings["enable_grid_h"], batch_settings["enable_grid_v"], batch_settings["enable_level"])):
            forms.alert(u"Hãy tích chọn ít nhất 1 nhóm (Grid Ngang, Grid Dọc hoặc Level)!", title=u"Thiếu đối tượng")
            return

        scope = self._get_batch_scope()
        if scope in ("active_view", "selection") and (self.is_sheet or not is_view_2d_supported(active_view)):
            forms.alert(
                u"Bạn đang đứng ở View '{}' không hỗ trợ xử lý trực tiếp.\n"
                u"Hãy chọn phạm vi 'Các View trên Sheet đang mở' hoặc 'Chọn danh sách Views...'!".format(
                    active_view.Name if active_view else "?"
                ),
                title=u"View không hợp lệ",
                warn_icon=True,
            )
            return

        if scope == "selection" and self.sel_datum_count == 0:
            forms.alert(u"Bạn chưa chọn Grid hoặc Level nào trên màn hình!", title=u"Chưa chọn đối tượng")
            return

        if scope == "pick_views" and not self.picked_view_ids:
            ok = self._open_view_picker()
            if not ok or not self.picked_view_ids:
                return

        self._save_settings()
        self.batch_settings = batch_settings
        self.batch_scope = scope
        self.action_mode = "BATCH"
        self.Close()


class DatumSelectionFilter(ISelectionFilter):
    def __init__(self, allow_grid, allow_level, active_view):
        self.allow_grid = allow_grid
        self.allow_level = allow_level
        self.allow_level_in_view = is_level_valid_for_view(active_view)

    def AllowElement(self, elem):
        if self.allow_grid and isinstance(elem, Grid):
            return True
        if self.allow_level and self.allow_level_in_view and isinstance(elem, Level):
            return True
        return False

    def AllowReference(self, reference, position):
        return True


def _check_host_datums_exist(doc, active_view, enable_grid, enable_level):
    """Warn user early if View contains 0 host Grid/Level elements (e.g. Grids live in Revit Link)."""
    g_n = len(FilteredElementCollector(doc, active_view.Id).OfClass(Grid).ToElements()) if enable_grid else 0
    l_n = len(FilteredElementCollector(doc, active_view.Id).OfClass(Level).ToElements()) if (enable_level and is_level_valid_for_view(active_view)) else 0
    return (g_n + l_n) > 0


def run_click_pick_loop(doc, uidoc, rset):
    """1-Click mode: click once near any Grid/Level end to toggle/show/hide immediately."""
    active_view = doc.ActiveView
    enable_grid = rset["enable_grid"]
    enable_level = rset["enable_level"]
    act = rset["region_action"]
    loop = rset["loop"]

    if not _check_host_datums_exist(doc, active_view, enable_grid, enable_level):
        forms.alert(
            u"Không tìm thấy Grid hoặc Level (file hiện hành) đang hiển thị trong View '{}'.\n\n"
            u"Lưu ý: Nếu trục Grid đang nằm trong file Link Revit (RVT Link), Revit không cho phép bật/tắt bong bóng từ file Host.".format(active_view.Name),
            title=u"Không có đối tượng hợp lệ",
            warn_icon=True,
        )
        return 0, 0, 0, [u"View không có Grid/Level host."]

    sel_filter = DatumSelectionFilter(enable_grid, enable_level, active_view)
    act_vn = u"BẬT" if act == "show" else (u"TẮT" if act == "hide" else u"ĐẢO NGƯỢC")
    rounds = 0
    total_grid = 0
    total_level = 0
    all_errors = []
    last_feedback = u""

    while True:
        prefix = (last_feedback + u" | ") if last_feedback else u""
        prompt = u"[{} | 1-CLICK] {}Click vào gần đầu Grid/Level cần đổi (Lần {}{})".format(
            act_vn,
            prefix,
            rounds + 1,
            u" | ESC = xong" if loop else u"",
        )
        try:
            picked_ref = uidoc.Selection.PickObject(ObjectType.PointOnElement, sel_filter, prompt)
        except OperationCanceledException:
            break
        except Exception as ex:
            all_errors.append(str(ex))
            forms.alert(u"Không thể chọn đối tượng trên View này:\n{}".format(str(ex)), warn_icon=True)
            break

        elem = doc.GetElement(picked_ref.ElementId)
        click_pt = picked_ref.GlobalPoint
        if click_pt is None:
            try:
                click_pt = uidoc.Selection.PickPoint(u"Click điểm gần đầu trục muốn chỉnh...")
            except OperationCanceledException:
                break
            except Exception as ex:
                all_errors.append(u"Không lấy được tọa độ điểm click: {}".format(ex))
                break

        ops = collect_click_op_for_element(elem, active_view, click_pt, act)
        g_cnt, l_cnt, errs = execute_planned_ops(doc, uidoc, ops, "Toggle Grid & Level Click")
        rounds += 1
        total_grid += g_cnt
        total_level += l_cnt
        if errs:
            all_errors.extend(errs)
            forms.alert(u"Revit từ chối thay đổi:\n" + u"\n".join(errs[:3]), warn_icon=True)
            break

        if (g_cnt + l_cnt) > 0:
            last_feedback = u"Vừa đổi {} đầu (Tổng: {} Grid, {} Level)".format(g_cnt + l_cnt, total_grid, total_level)
        else:
            last_feedback = u"Đầu trục vừa bấm đã ở sẵn trạng thái này"

        if not loop:
            break

    return rounds, total_grid, total_level, all_errors


def run_region_pick_loop(doc, uidoc, rset):
    """Allow continuous 2-corner PickBox selection until ESC; live-updates view after each drag."""
    active_view = doc.ActiveView
    enable_grid = rset["enable_grid"]
    enable_level = rset["enable_level"]
    act = rset["region_action"]
    loop = rset["loop"]

    if not _check_host_datums_exist(doc, active_view, enable_grid, enable_level):
        forms.alert(
            u"Không tìm thấy Grid hoặc Level (file hiện hành) đang hiển thị trong View '{}'.\n\n"
            u"Lưu ý: Nếu trục Grid đang nằm trong file Link Revit (RVT Link), Revit không cho phép bật/tắt bong bóng từ file Host.".format(active_view.Name),
            title=u"Không có đối tượng hợp lệ",
            warn_icon=True,
        )
        return 0, 0, 0, [u"View không có Grid/Level host."]

    act_vn = u"BẬT" if act == "show" else (u"TẮT" if act == "hide" else u"ĐẢO NGƯỢC")
    rounds = 0
    total_grid = 0
    total_level = 0
    all_errors = []
    last_feedback = u""

    while True:
        prefix = (last_feedback + u" | ") if last_feedback else u""
        prompt = u"[{} | QUÉT HỘP] {}Quét hộp quanh đầu trục (Lần {}{})".format(
            act_vn,
            prefix,
            rounds + 1,
            u" | ESC = xong" if loop else u"",
        )
        try:
            picked_box = uidoc.Selection.PickBox(PickBoxStyle.Enclosing, prompt)
        except OperationCanceledException:
            break
        except Exception as ex:
            all_errors.append(str(ex))
            forms.alert(u"Không thể quét vùng trên View này:\n{}".format(str(ex)), warn_icon=True)
            break

        ops = collect_region_ops(doc, active_view, picked_box.Min, picked_box.Max, enable_grid, enable_level, act)
        g_cnt, l_cnt, errs = execute_planned_ops(doc, uidoc, ops, "Toggle Grid & Level Region")
        rounds += 1
        total_grid += g_cnt
        total_level += l_cnt
        if errs:
            all_errors.extend(errs)
            forms.alert(u"Revit từ chối thay đổi:\n" + u"\n".join(errs[:3]), warn_icon=True)
            break

        if (g_cnt + l_cnt) > 0:
            last_feedback = u"Vừa đổi {} Grid + {} Level (Tổng: {} Grid, {} Level)".format(
                g_cnt, l_cnt, total_grid, total_level
            )
        else:
            last_feedback = u"Hộp vừa quét không chạm đầu trục nào cần đổi"

        if not loop:
            break

    return rounds, total_grid, total_level, all_errors


def run_batch_direction(doc, uidoc, bset, scope, picked_view_ids):
    """Execute Direction-aware changes across chosen Scope cleanly in a single Transaction."""
    active_view = doc.ActiveView
    planned_ops = []
    view_count = 0

    if scope == "selection":
        sel_elems = []
        for eid in uidoc.Selection.GetElementIds():
            el = doc.GetElement(eid)
            if isinstance(el, (Grid, Level)):
                sel_elems.append(el)
        planned_ops.extend(collect_direction_ops_for_elements(sel_elems, active_view, bset))
        view_count = 1
    else:
        if scope == "active_view":
            target_views = [active_view]
        elif scope == "sheet_views":
            target_views = get_sheet_placed_2d_views(doc, active_view)
        elif scope == "pick_views":
            id_set = set(picked_view_ids or [])
            target_views = [v for v in get_all_valid_2d_views(doc) if get_id_val(v.Id) in id_set]
        else:
            target_views = get_all_valid_2d_views(doc)
            if len(target_views) > 15:
                confirm = forms.alert(
                    u"Bạn đang chọn áp dụng cho TẤT CẢ {} 2D Views trong dự án.\n"
                    u"Bạn có chắc chắn muốn tiếp tục không?".format(len(target_views)),
                    options=[u"Tiếp tục thực thi", u"Hủy"],
                )
                if confirm != u"Tiếp tục thực thi":
                    return None

        view_count = len(target_views)
        want_grid = bset["enable_grid_h"] or bset["enable_grid_v"]
        want_level = bset["enable_level"]
        for v in target_views:
            elems = []
            if want_grid:
                elems.extend(FilteredElementCollector(doc, v.Id).OfClass(Grid).ToElements())
            if want_level and is_level_valid_for_view(v):
                elems.extend(FilteredElementCollector(doc, v.Id).OfClass(Level).ToElements())
            planned_ops.extend(collect_direction_ops_for_elements(elems, v, bset))

    g_cnt, l_cnt, errs = execute_planned_ops(doc, uidoc, planned_ops, "Toggle Grid & Level Directions")
    return view_count, g_cnt, l_cnt, errs


def main():
    doc = revit.doc
    uidoc = revit.uidoc
    if not doc or not uidoc:
        forms.alert(u"Không tìm thấy tài liệu Revit đang mở!", exitscript=True)

    base_dir = os.path.dirname(os.path.abspath(__file__))
    xaml_path = os.path.join(base_dir, "ui.xaml")
    view_picker_xaml_path = os.path.join(base_dir, "view_picker.xaml")

    if not os.path.exists(xaml_path):
        forms.alert(u"Không tìm thấy file giao diện ui.xaml!", exitscript=True)

    config = script.get_config()
    last_status = None
    last_status_warn = False

    # RULE 3: Interactive while True loop allowing continuous Pick -> return to UI cleanly
    while True:
        ui = ToggleGridLevelWindow(
            doc, uidoc, xaml_path, view_picker_xaml_path, config,
            last_status=last_status, last_status_warn=last_status_warn
        )
        ui.ShowDialog()

        if not ui.action_mode:
            return

        if ui.action_mode == "REGION":
            rset = ui.region_settings
            if rset["pick_style"] == "box":
                rounds, g_cnt, l_cnt, errs = run_region_pick_loop(doc, uidoc, rset)
            else:
                rounds, g_cnt, l_cnt, errs = run_click_pick_loop(doc, uidoc, rset)

            if not rset["loop"]:
                if errs:
                    forms.alert(u"Có lỗi khi xử lý:\n" + u"\n".join(errs[:3]), warn_icon=True)
                elif rounds == 0:
                    forms.toast(u"Đã hủy chọn bằng ESC trước khi chọn đầu trục.", title=u"Toggle Grid & Level")
                elif g_cnt == 0 and l_cnt == 0:
                    forms.toast(u"Không có đầu trục nào thay đổi trong vùng/vị trí vừa chọn.", title=u"Toggle Grid & Level")
                else:
                    forms.toast(u"Đã chỉnh {} đầu Grid và {} đầu Level.".format(g_cnt, l_cnt), title=u"Toggle Grid & Level")
                return

            if errs:
                last_status = u"Phát sinh lỗi khi xử lý: {}".format(errs[0])
                last_status_warn = True
            elif rounds == 0:
                if rset["pick_style"] == "box":
                    last_status = u"Đã bấm ESC trước khi hoàn tất hộp 2 góc (Lưu ý: cần Click Góc 1 rồi Click Góc 2, không kéo thả giữ chuột — hoặc chuyển sang '1-Click trực tiếp')."
                else:
                    last_status = u"Đã dừng 1-Click (chưa chọn trục nào)."
                last_status_warn = True
            elif g_cnt == 0 and l_cnt == 0:
                last_status = u"Đã thực hiện {} lượt nhưng 0 đầu trục khớp/cần đổi trạng thái.".format(rounds)
                last_status_warn = True
            else:
                last_status = u"Hoàn tất {} lượt: đã cập nhật {} đầu Grid, {} đầu Level.".format(
                    rounds, g_cnt, l_cnt
                )
                last_status_warn = False
            continue

        elif ui.action_mode == "BATCH":
            res = run_batch_direction(doc, uidoc, ui.batch_settings, ui.batch_scope, ui.picked_view_ids)
            if res is None:
                last_status = u"Đã hủy thao tác chạy hàng loạt."
                last_status_warn = True
                continue
            view_count, g_cnt, l_cnt, errs = res
            if errs:
                forms.alert(
                    u"Đã cập nhật {} Grid, {} Level trên {} Views, nhưng gặp {} lỗi:\n{}".format(
                        g_cnt, l_cnt, view_count, len(errs), u"\n".join(errs[:5])
                    ),
                    warn_icon=True,
                )
            elif g_cnt == 0 and l_cnt == 0:
                forms.toast(
                    u"Tất cả đầu trục trên {} Views đã khớp trạng thái mong muốn (0 ghi đè).".format(view_count),
                    title=u"Toggle Grid & Level",
                )
            else:
                forms.toast(
                    u"Đã cập nhật {} đầu Grid, {} đầu Level trên {} Views.".format(g_cnt, l_cnt, view_count),
                    title=u"Toggle Grid & Level",
                )
            return


if __name__ == "__main__":
    main()
