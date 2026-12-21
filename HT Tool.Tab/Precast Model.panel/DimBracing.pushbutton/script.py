# -*- coding: utf-8 -*-
"""
HT Tool - Dim Bracing Props
Tu dong tao he Dim dinh vi cay chong theo Luoi truc (Grid)
Ho tro Phuong an B: Ca 2 phuong (Vuong goc Truc/Mep tuong + Chuoi Base Line doc tuong)
Author: Hai To
"""

__title__ = "Dim\nBracing"
__author__ = "Hai To"

import os
import math
import json
import codecs
import clr

clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")

from Autodesk.Revit.DB import (
    FilteredElementCollector,
    BuiltInCategory,
    BuiltInParameter,
    FamilyInstance,
    FamilyInstanceReferenceType,
    DimensionType,
    DimensionStyleType,
    Wall,
    Grid,
    XYZ,
    Line,
    Reference,
    ReferenceArray,
    Transaction,
    HostObjectUtils,
    ShellLayerType,
    Element,
    ViewSheet,
)
from Autodesk.Revit.UI import TaskDialog
from Autodesk.Revit.UI.Selection import ObjectType, ISelectionFilter
from pyrevit import revit, forms
from pyrevit.forms import WPFWindow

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

SCRIPT_DIR = os.path.dirname(__file__)
CONFIG_PATH = os.path.join(SCRIPT_DIR, "config.json")
XAML_PATH = os.path.join(SCRIPT_DIR, "ui.xaml")
MM_TO_FEET = 1.0 / 304.8


def get_type_name(elem):
    """RULE 14: Safe access to ElementType Name in IronPython"""
    if not elem:
        return ""
    try:
        val = Element.Name.__get__(elem)
        if val:
            return val
    except Exception:
        pass
    try:
        p = elem.get_Parameter(BuiltInParameter.ALL_MODEL_TYPE_NAME)
        if p and p.AsString():
            return p.AsString()
    except Exception:
        pass
    try:
        p = elem.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
        if p and p.AsString():
            return p.AsString()
    except Exception:
        pass
    try:
        return elem.Name
    except Exception:
        return ""


def load_config():
    default_config = {
        "mode": "both",  # "both", "perp", "along"
        "dim_type_name": "2.5 MS GOTHIC BASE LINE",
        "offset_ext": 2600.0,
        "offset_along": 1200.0,
        "active_view": True,
    }
    try:
        from ht_core import user_config
        return user_config.load_config("DimBracing", defaults=default_config, default_json_path=CONFIG_PATH)
    except Exception:
        if os.path.exists(CONFIG_PATH):
            try:
                with codecs.open(CONFIG_PATH, "r", "utf-8") as f:
                    default_config.update(json.load(f))
            except Exception:
                pass
        return default_config


def save_config(cfg):
    try:
        from ht_core import user_config
        user_config.save_config("DimBracing", cfg)
    except Exception:
        pass


class PropSelectionFilter(ISelectionFilter):
    def AllowElement(self, element):
        if isinstance(element, FamilyInstance):
            cat = element.Category
            if cat and cat.Id.IntegerValue == int(BuiltInCategory.OST_GenericModel):
                fname = element.Symbol.FamilyName.upper()
                if "FERRULE" in fname or "PROP" in fname or "BRACING" in fname:
                    return True
        return False

    def AllowReference(self, reference, position):
        return False


def get_prop_foot_reference(prop):
    """
    Lấy reference plane tại chân cây chống (mặt phẳng song song với mép tường/Grid song song).
    Hỗ trợ cả Family V2 (:653:SURFACE, :652:SURFACE, :646:SURFACE, :17:LINEAR, :14:LINEAR)
    và Family V3 (:1023:SURFACE, :1027:LINEAR).
    """
    for r in prop.GetReferences(FamilyInstanceReferenceType.WeakReference):
        stable = r.ConvertToStableRepresentation(doc)
        if "1023:SURFACE" in stable or "653:SURFACE" in stable or "652:SURFACE" in stable:
            return r

    for r in prop.GetReferences(FamilyInstanceReferenceType.WeakReference):
        stable = r.ConvertToStableRepresentation(doc)
        if "1027:LINEAR" in stable or "17:LINEAR" in stable or "14:LINEAR" in stable:
            return r

    for r in prop.GetReferences(FamilyInstanceReferenceType.WeakReference):
        stable = r.ConvertToStableRepresentation(doc)
        if "646:SURFACE" in stable or "647:SURFACE" in stable:
            return r

    # Fallback an toàn: CenterFrontBack
    refs = prop.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
    if refs and len(refs) > 0:
        return refs[0]
    return None


def get_prop_wall_reference(prop):
    """
    Lấy reference plane cây chống song song với Grid cắt ngang (chuỗi Base Line dọc tường).
    Hỗ trợ CenterFrontBack (:4:SURFACE), WeakReference :16:LINEAR, :11:LINEAR, :1027:LINEAR.
    """
    refs = prop.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
    if refs and len(refs) > 0:
        return refs[0]

    for r in prop.GetReferences(FamilyInstanceReferenceType.WeakReference):
        stable = r.ConvertToStableRepresentation(doc)
        if (
            "4:SURFACE" in stable
            or "16:LINEAR" in stable
            or "11:LINEAR" in stable
            or "1027:LINEAR" in stable
        ):
            return r

    for rtype in [
        FamilyInstanceReferenceType.CenterLeftRight,
        FamilyInstanceReferenceType.StrongReference,
    ]:
        refs = prop.GetReferences(rtype)
        if refs and len(refs) > 0:
            return refs[0]
    return None


class DimBracingUI(WPFWindow):
    def __init__(self, xaml_file):
        # RULE 12: Clean UTF-8 No BOM load
        with codecs.open(xaml_file, "r", "utf-8-sig") as f:
            xaml_str = f.read().strip()
        if xaml_str.startswith(u"\ufeff"):
            xaml_str = xaml_str[1:]
        WPFWindow.__init__(self, xaml_str, literal_string=True)

        self.cfg = load_config()
        self.continue_action = False
        self.selected_dim_type = None
        self.mode = "both"
        self.offset_ext_mm = 2600.0
        self.offset_along_mm = 1200.0
        self.is_active_view = True

        self._populate_dim_types()
        self._load_ui_state()

        self.BtnApply.Click += self.on_apply
        self.BtnCancel.Click += self.on_cancel

    def _populate_dim_types(self):
        collector = FilteredElementCollector(doc).OfClass(DimensionType)
        linear_types = []
        for dt in collector:
            if dt.StyleType == DimensionStyleType.Linear:
                linear_types.append(dt)

        def sort_priority(dt):
            name = get_type_name(dt)
            uname = name.upper()
            if "2.5 MS GOTHIC BASE LINE" in uname:
                return (0, name)
            elif "2.5 MS ARIAL NARROW" in uname:
                return (1, name)
            elif "BASE LINE" in uname:
                return (2, name)
            return (3, name)

        linear_types.sort(key=sort_priority)

        self.dim_type_dict = {}
        for dt in linear_types:
            name = get_type_name(dt)
            if not name:
                name = str(dt.Id.IntegerValue)
            self.dim_type_dict[name] = dt
            self.CmbDimType.Items.Add(name)

    def _load_ui_state(self):
        saved_type = self.cfg.get("dim_type_name", "2.5 MS GOTHIC BASE LINE")
        matched = False
        for i in range(self.CmbDimType.Items.Count):
            item = self.CmbDimType.Items[i]
            if saved_type.upper() in str(item).upper():
                self.CmbDimType.SelectedIndex = i
                matched = True
                break
        if not matched and self.CmbDimType.Items.Count > 0:
            self.CmbDimType.SelectedIndex = 0

        self.TxtOffsetExt.Text = str(self.cfg.get("offset_ext", 2600.0))
        self.TxtOffsetAlong.Text = str(self.cfg.get("offset_along", 1200.0))

        mode = self.cfg.get("mode", "both")
        if mode == "perp":
            self.RadModePerpOnly.IsChecked = True
        elif mode == "along":
            self.RadModeAlongOnly.IsChecked = True
        else:
            self.RadModeBoth.IsChecked = True

        if self.cfg.get("active_view", True):
            self.RadActiveView.IsChecked = True
        else:
            self.RadPickSelection.IsChecked = True

    def on_apply(self, sender, e):
        try:
            self.offset_ext_mm = float(self.TxtOffsetExt.Text.strip())
            self.offset_along_mm = float(self.TxtOffsetAlong.Text.strip())
        except Exception:
            TaskDialog.Show("Lỗi", "Khoảng cách offset phải là các số thực hợp lệ (mm)!")
            return

        sel_name = str(self.CmbDimType.SelectedItem)
        self.selected_dim_type = self.dim_type_dict.get(sel_name)
        if not self.selected_dim_type:
            TaskDialog.Show("Lỗi", "Vui lòng chọn một loại Dimension Type!")
            return

        if self.RadModePerpOnly.IsChecked:
            self.mode = "perp"
        elif self.RadModeAlongOnly.IsChecked:
            self.mode = "along"
        else:
            self.mode = "both"

        self.is_active_view = bool(self.RadActiveView.IsChecked)

        save_config({
            "mode": self.mode,
            "dim_type_name": sel_name,
            "offset_ext": self.offset_ext_mm,
            "offset_along": self.offset_along_mm,
            "active_view": self.is_active_view,
        })

        self.continue_action = True
        self.Close()

    def on_cancel(self, sender, e):
        self.continue_action = False
        self.Close()


def run():
    active_view = doc.ActiveView
    if active_view and (
        active_view.ViewType == revit.DB.ViewType.DrawingSheet
        or isinstance(active_view, ViewSheet)
    ):
        plan_views = []
        for vpid in active_view.GetAllViewports():
            vp = doc.GetElement(vpid)
            v = doc.GetElement(vp.ViewId)
            if v and v.ViewType in [
                revit.DB.ViewType.FloorPlan,
                revit.DB.ViewType.EngineeringPlan,
                revit.DB.ViewType.CeilingPlan,
            ]:
                plan_views.append(v)
        if len(plan_views) == 1:
            active_view = plan_views[0]
        elif len(plan_views) > 1:
            bracing_plans = [v for v in plan_views if "BRACING" in v.Name.upper()]
            active_view = bracing_plans[0] if bracing_plans else plan_views[0]

    if not active_view or active_view.ViewType not in [
        revit.DB.ViewType.FloorPlan,
        revit.DB.ViewType.EngineeringPlan,
        revit.DB.ViewType.CeilingPlan,
    ]:
        TaskDialog.Show(
            "HT Tool",
            "Vui lòng mở một Mặt bằng (Floor Plan / Bracing Plan) trước khi chạy tool!",
        )
        return

    win = DimBracingUI(XAML_PATH)
    win.ShowDialog()

    if not win.continue_action:
        return

    # 1. Thu thập danh sách Cây chống (Props)
    props = []
    if win.is_active_view:
        collector = (
            FilteredElementCollector(doc, active_view.Id)
            .OfCategory(BuiltInCategory.OST_GenericModel)
            .WhereElementIsNotElementType()
        )
        for el in collector:
            if isinstance(el, FamilyInstance):
                fname = el.Symbol.FamilyName.upper()
                if "FERRULE" in fname or "PROP" in fname or "BRACING" in fname:
                    props.append(el)
    else:
        try:
            sel_refs = uidoc.Selection.PickObjects(
                ObjectType.Element,
                PropSelectionFilter(),
                "Chọn các cây chống (Props) cần Dim rồi bấm Finish",
            )
            for r in sel_refs:
                el = doc.GetElement(r.ElementId)
                if isinstance(el, FamilyInstance):
                    props.append(el)
        except Exception:
            return

    if not props:
        TaskDialog.Show("HT Tool", "Không tìm thấy cây chống (Props) nào để Dim!")
        return

    # 2. Gom nhóm Cây chống theo từng Tường Host
    wall_groups = {}
    all_walls = (
        FilteredElementCollector(doc, active_view.Id)
        .OfClass(Wall)
        .ToElements()
    )

    for p in props:
        h = p.Host
        if h and isinstance(h, Wall):
            wall_groups.setdefault(h.Id.IntegerValue, []).append(p)
        else:
            pt = p.Location.Point
            best_w = None
            min_d = 999.0
            for w in all_walls:
                try:
                    d = w.Location.Curve.Distance(pt)
                    if d < min_d:
                        min_d = d
                        best_w = w
                except Exception:
                    pass
            if best_w and min_d < 3.5:
                wall_groups.setdefault(best_w.Id.IntegerValue, []).append(p)

    if not wall_groups:
        TaskDialog.Show("HT Tool", "Không tìm thấy cấu kiện tường tương ứng cho các cây chống!")
        return

    all_grids = FilteredElementCollector(doc).OfClass(Grid).ToElements()

    offset_ext_ft = win.offset_ext_mm * MM_TO_FEET
    offset_along_ft = win.offset_along_mm * MM_TO_FEET
    z_lev = (
        active_view.GenLevel.ProjectElevation
        if active_view.GenLevel
        else active_view.Origin.Z
    )

    created_perp = []
    created_along = []

    t = Transaction(doc, "HT Tool: Auto Dim Bracing (Option B)")
    t.Start()

    try:
        for wid, plist in wall_groups.items():
            w = doc.GetElement(revit.DB.ElementId(wid))
            if not w or not hasattr(w, "Location") or not w.Location.Curve:
                continue

            c = w.Location.Curve
            P0 = c.GetEndPoint(0)
            P1 = c.GetEndPoint(1)
            w_dir = (P1 - P0).Normalize()
            L_wall = c.Length
            w_mid = (P0 + P1) * 0.5

            # Xác định vector pháp tuyến hướng về phía cây chống (n_props)
            w_norm_raw = XYZ(-w_dir.Y, w_dir.X, 0)
            avg_p = XYZ(0, 0, 0)
            for p in plist:
                avg_p += p.Location.Point
            avg_p = avg_p * (1.0 / len(plist))
            dn = (avg_p - P0).DotProduct(w_norm_raw)
            n_props = w_norm_raw if dn >= 0 else -w_norm_raw

            # =========================================================================
            # PHƯƠNG 1: Dim Vuông góc từ Lưới trục song song / Mép tường ra Chân chống
            # =========================================================================
            if win.mode in ["both", "perp"]:
                target_p = plist[0]
                ref_foot = get_prop_foot_reference(target_p)
                if ref_foot:
                    # 1.1 Tìm Lưới trục song song gần nhất
                    parallel_grids = []
                    for g in all_grids:
                        try:
                            gc = g.Curve
                            g_dir = (gc.GetEndPoint(1) - gc.GetEndPoint(0)).Normalize()
                            # Lưới trục song song với tường (dung sai góc <= 1 độ)
                            if abs(w_dir.DotProduct(g_dir)) > 0.98:
                                dist_to_wall = gc.Distance(w_mid)
                                if dist_to_wall < (5000.0 * MM_TO_FEET):
                                    parallel_grids.append((g, dist_to_wall, g_dir))
                        except Exception:
                            pass

                    ref_base = None
                    if parallel_grids:
                        parallel_grids.sort(key=lambda x: x[1])
                        best_par_g = parallel_grids[0][0]
                        ref_base = Reference(best_par_g)
                    else:
                        # 1.2 Fallback: Mặt ngoài của Tường (Wall Side Face)
                        # Đảm bảo chọn đúng mặt cùng phía với cây chống
                        shell_type = ShellLayerType.Exterior
                        if hasattr(w, "Orientation"):
                            if n_props.DotProduct(w.Orientation) < 0:
                                shell_type = ShellLayerType.Interior
                        try:
                            side_faces = HostObjectUtils.GetSideFaces(w, shell_type)
                            if side_faces and len(side_faces) > 0:
                                ref_base = side_faces[0]
                        except Exception:
                            pass

                    if ref_base:
                        ref_arr_perp = ReferenceArray()
                        ref_arr_perp.Append(ref_base)
                        ref_arr_perp.Append(ref_foot)

                        p_base_perp = target_p.Location.Point + w_dir * offset_along_ft
                        p_start_perp = XYZ(p_base_perp.X, p_base_perp.Y, z_lev)
                        p_end_perp = p_start_perp + n_props * 10.0
                        line_perp = Line.CreateBound(p_start_perp, p_end_perp)

                        try:
                            d_perp = doc.Create.NewDimension(
                                active_view, line_perp, ref_arr_perp, win.selected_dim_type
                            )
                            if d_perp:
                                created_perp.append(d_perp)
                        except Exception:
                            pass

            # =========================================================================
            # PHƯƠNG 2: Chuỗi Dim Base Line dọc tường phân nhánh theo Lưới trục cắt
            # =========================================================================
            if win.mode in ["both", "along"]:
                # 2.1 Tìm tất cả các Lưới trục cắt ngang qua tường (hoặc gần đầu tường)
                grid_ints = []
                for g in all_grids:
                    try:
                        gc = g.Curve
                        gdir = (gc.GetEndPoint(1) - gc.GetEndPoint(0)).Normalize()
                        # Lưới trục vuông góc với tường (dung sai góc <= 2 độ) để đảm bảo Reference planes song song
                        if abs(w_dir.DotProduct(gdir)) < 0.05:
                            denom = w_dir.X * gdir.Y - w_dir.Y * gdir.X
                            if abs(denom) > 1e-5:
                                gp0 = gc.GetEndPoint(0)
                                t_int = ((gp0.X - P0.X) * gdir.Y - (gp0.Y - P0.Y) * gdir.X) / denom
                                dist_to_seg = 0.0
                                if t_int < 0:
                                    dist_to_seg = -t_int
                                elif t_int > L_wall:
                                    dist_to_seg = t_int - L_wall
                                # Chỉ lấy các lưới trục cắt qua hoặc cách đầu tường <= 3000 mm
                                if dist_to_seg < (3000.0 * MM_TO_FEET):
                                    grid_ints.append((g, t_int, dist_to_seg))
                    except Exception:
                        pass

                if grid_ints:
                    # 2.2 Gán mỗi cây chống vào Lưới trục gần nhất
                    grid_prop_map = {}
                    for p in plist:
                        t_p = (p.Location.Point - P0).DotProduct(w_dir)
                        best_g_tuple = min(grid_ints, key=lambda x: abs(t_p - x[1]))
                        best_g = best_g_tuple[0]
                        grid_prop_map.setdefault(best_g, []).append((p, t_p, best_g_tuple[1]))

                    # 2.3 Phân nhánh Dương / Âm cho từng Lưới trục
                    for g, p_tuples in grid_prop_map.items():
                        t_grid = p_tuples[0][2]

                        pos_branch = []
                        neg_branch = []
                        for p, t_p, _ in p_tuples:
                            delta_t = t_p - t_grid
                            if delta_t >= 0:
                                pos_branch.append((p, delta_t))
                            else:
                                neg_branch.append((p, -delta_t))

                        # Sắp xếp theo khoảng cách tăng dần tính từ Lưới trục mốc
                        pos_branch.sort(key=lambda x: x[1])
                        neg_branch.sort(key=lambda x: x[1])

                        # --- Tạo chuỗi Dim Nhánh Dương (theo hướng +w_dir) ---
                        if pos_branch:
                            ref_arr_pos = ReferenceArray()
                            ref_arr_pos.Append(Reference(g))
                            valid_pos = True
                            for p, _ in pos_branch:
                                pref = get_prop_wall_reference(p)
                                if pref:
                                    ref_arr_pos.Append(pref)
                                else:
                                    valid_pos = False
                                    break

                            if valid_pos and ref_arr_pos.Size >= 2:
                                p_base_pos = P0 + w_dir * t_grid + n_props * offset_ext_ft
                                p_start_pos = XYZ(p_base_pos.X, p_base_pos.Y, z_lev)
                                p_end_pos = p_start_pos + w_dir * 10.0
                                line_pos = Line.CreateBound(p_start_pos, p_end_pos)
                                try:
                                    d_pos = doc.Create.NewDimension(
                                        active_view, line_pos, ref_arr_pos, win.selected_dim_type
                                    )
                                    if d_pos:
                                        created_along.append(d_pos)
                                except Exception:
                                    pass

                        # --- Tạo chuỗi Dim Nhánh Âm (theo hướng -w_dir) ---
                        if neg_branch:
                            ref_arr_neg = ReferenceArray()
                            ref_arr_neg.Append(Reference(g))
                            valid_neg = True
                            for p, _ in neg_branch:
                                pref = get_prop_wall_reference(p)
                                if pref:
                                    ref_arr_neg.Append(pref)
                                else:
                                    valid_neg = False
                                    break

                            if valid_neg and ref_arr_neg.Size >= 2:
                                p_base_neg = P0 + w_dir * t_grid + n_props * offset_ext_ft
                                p_start_neg = XYZ(p_base_neg.X, p_base_neg.Y, z_lev)
                                p_end_neg = p_start_neg - w_dir * 10.0
                                line_neg = Line.CreateBound(p_start_neg, p_end_neg)
                                try:
                                    d_neg = doc.Create.NewDimension(
                                        active_view, line_neg, ref_arr_neg, win.selected_dim_type
                                    )
                                    if d_neg:
                                        created_along.append(d_neg)
                                except Exception:
                                    pass

        # RULE 7: Canvas Redraw & Immediate Commit
        doc.Regenerate()
        t.Commit()

        if uidoc:
            uidoc.RefreshActiveView()

        msg = "Tạo hệ Dim định vị cây chống thành công!\n"
        if created_perp:
            msg += "\n- Phương 1 (Vuông góc Trục / Mép tường -> Chân chống): {} đường".format(len(created_perp))
        if created_along:
            msg += "\n- Phương 2 (Chuỗi Base Line dọc tường theo Trục): {} chuỗi".format(len(created_along))
        TaskDialog.Show("HT Tool - Dim Bracing", msg)

    except Exception as ex:
        if t.HasStarted() and not t.HasEnded():
            t.RollBack()
        TaskDialog.Show("HT Tool - Lỗi", "Có lỗi xảy ra: {}".format(str(ex)))


if __name__ == "__main__":
    run()
