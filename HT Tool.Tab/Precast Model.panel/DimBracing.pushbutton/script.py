# -*- coding: utf-8 -*-
"""
HT Tool - Dim Bracing Props
Tự động tạo hệ Dim định vị cây chống theo Lưới trục (Grid)
Hỗ trợ Phương án B: Cả 2 phương (Vuông góc Trục + Chuỗi Base Line dọc tường)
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
)
from Autodesk.Revit.UI import TaskDialog
from Autodesk.Revit.UI.Selection import ObjectType, ISelectionFilter
from pyrevit import revit
from pyrevit.forms import WPFWindow

doc = revit.doc
uidoc = revit.uidoc

SCRIPT_DIR = os.path.dirname(__file__)
CONFIG_PATH = os.path.join(SCRIPT_DIR, "config.json")
XAML_PATH = os.path.join(SCRIPT_DIR, "ui.xaml")
MM_TO_FEET = 1.0 / 304.8


def load_config():
    default_config = {
        "mode": "both",  # "both", "perp", "along"
        "dim_type_name": "2.5 MS GOTHIC BASE LINE",
        "offset_ext": 2600.0,
        "offset_along": 1200.0,
        "active_view": True,
    }
    if os.path.exists(CONFIG_PATH):
        try:
            with codecs.open(CONFIG_PATH, "r", "utf-8") as f:
                saved = json.load(f)
                default_config.update(saved)
        except Exception:
            pass
    return default_config


def save_config(cfg):
    try:
        with codecs.open(CONFIG_PATH, "w", "utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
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
    """Lấy reference plane tại chân cây chống (WeakReference :1023:SURFACE)"""
    for r in prop.GetReferences(FamilyInstanceReferenceType.WeakReference):
        stable = r.ConvertToStableRepresentation(doc)
        if "1023:SURFACE" in stable:
            return r

    for rtype in [
        FamilyInstanceReferenceType.CenterLeftRight,
        FamilyInstanceReferenceType.CenterFrontBack,
        FamilyInstanceReferenceType.StrongReference,
    ]:
        refs = prop.GetReferences(rtype)
        if refs and len(refs) > 0:
            return refs[0]
    return None


def get_prop_wall_reference(prop, wall_dir):
    """Lấy reference plane cây chống song song với Grid vuông góc (đo dọc tường)"""
    dot = abs(prop.FacingOrientation.DotProduct(wall_dir))
    if dot > 0.5:
        refs = prop.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
        if refs and len(refs) > 0:
            return refs[0]
    else:
        refs = prop.GetReferences(FamilyInstanceReferenceType.CenterLeftRight)
        if refs and len(refs) > 0:
            return refs[0]

    for rtype in [
        FamilyInstanceReferenceType.CenterFrontBack,
        FamilyInstanceReferenceType.CenterLeftRight,
    ]:
        refs = prop.GetReferences(rtype)
        if refs and len(refs) > 0:
            return refs[0]
    return None


class DimBracingUI(WPFWindow):
    def __init__(self, xaml_file):
        with codecs.open(xaml_file, "r", "utf-8") as f:
            xaml_str = f.read()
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
            p = dt.get_Parameter(BuiltInParameter.ALL_MODEL_TYPE_NAME)
            name = p.AsString() if p else ""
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
            p = dt.get_Parameter(BuiltInParameter.ALL_MODEL_TYPE_NAME)
            name = p.AsString() if p else str(dt.Id)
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
            wall_groups.setdefault(h.Id, []).append(p)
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
                wall_groups.setdefault(best_w.Id, []).append(p)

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
            w = doc.GetElement(wid)
            if not w or not hasattr(w, "Location") or not w.Location.Curve:
                continue

            c = w.Location.Curve
            P0 = c.GetEndPoint(0)
            P1 = c.GetEndPoint(1)
            w_dir = (P1 - P0).Normalize()
            w_mid = (P0 + P1) * 0.5
            w_norm_ext = (
                w.Orientation
                if hasattr(w, "Orientation")
                else XYZ(-w_dir.Y, w_dir.X, 0)
            )

            # --- PHƯƠNG 1: Dim từ Trục song song -> Chân cây chống (Vuông góc Trục) ---
            if win.mode in ["both", "perp"]:
                parallel_grids = []
                for g in all_grids:
                    try:
                        gc = g.Curve
                        g_dir = (gc.GetEndPoint(1) - gc.GetEndPoint(0)).Normalize()
                        if abs(w_dir.DotProduct(g_dir)) > 0.80:
                            parallel_grids.append((g, gc.Distance(w_mid), g_dir))
                    except Exception:
                        pass

                if parallel_grids:
                    parallel_grids.sort(key=lambda x: x[1])
                    best_par_g, min_dist, par_g_dir = parallel_grids[0]

                    target_p = plist[0]
                    ref_foot = get_prop_foot_reference(target_p)
                    if ref_foot:
                        g_norm = XYZ(-par_g_dir.Y, par_g_dir.X, 0)
                        g_p0 = best_par_g.Curve.GetEndPoint(0)
                        dim_dir = g_norm
                        if (target_p.Location.Point - g_p0).DotProduct(dim_dir) < 0:
                            dim_dir = -dim_dir

                        ref_arr1 = ReferenceArray()
                        ref_arr1.Append(Reference(best_par_g))
                        ref_arr1.Append(ref_foot)

                        p_base1 = target_p.Location.Point + w_dir * offset_along_ft
                        p_start1 = XYZ(p_base1.X, p_base1.Y, z_lev)
                        p_end1 = p_start1 + dim_dir * 10.0
                        line1 = Line.CreateBound(p_start1, p_end1)

                        try:
                            d1 = doc.Create.NewDimension(
                                active_view, line1, ref_arr1, win.selected_dim_type
                            )
                            if d1:
                                created_perp.append(d1)
                        except Exception:
                            pass

            # --- PHƯƠNG 2: Chuỗi Dim Base Line dọc tường từ Trục vuông góc ---
            if win.mode in ["both", "along"]:
                perp_grids = []
                for g in all_grids:
                    try:
                        gc = g.Curve
                        g_dir = (gc.GetEndPoint(1) - gc.GetEndPoint(0)).Normalize()
                        if abs(w_dir.DotProduct(g_dir)) < 0.20:
                            perp_grids.append((g, gc.Distance(w_mid)))
                    except Exception:
                        pass

                if perp_grids:
                    perp_grids.sort(key=lambda x: x[1])
                    best_perp_g = perp_grids[0][0]

                    # Sắp xếp các cây chống dọc theo tường tính từ P0
                    plist_sorted = sorted(
                        plist, key=lambda p: (p.Location.Point - P0).DotProduct(w_dir)
                    )

                    ref_arr2 = ReferenceArray()
                    ref_arr2.Append(Reference(best_perp_g))

                    valid_chain = True
                    for p in plist_sorted:
                        pref = get_prop_wall_reference(p, w_dir)
                        if pref:
                            ref_arr2.Append(pref)
                        else:
                            valid_chain = False
                            break

                    if valid_chain and ref_arr2.Size >= 2:
                        p_base2 = w_mid + w_norm_ext * offset_ext_ft
                        p_start2 = XYZ(p_base2.X, p_base2.Y, z_lev)
                        p_end2 = p_start2 + w_dir * 10.0
                        line2 = Line.CreateBound(p_start2, p_end2)

                        try:
                            d2 = doc.Create.NewDimension(
                                active_view, line2, ref_arr2, win.selected_dim_type
                            )
                            if d2:
                                created_along.append(d2)
                        except Exception:
                            pass

        doc.Regenerate()
        t.Commit()

        if uidoc:
            uidoc.RefreshActiveView()

        msg = "Tạo hệ Dim định vị cây chống thành công!\n"
        if created_perp:
            msg += "\n- Phương 1 (Trục -> Chân chống): {} đường".format(len(created_perp))
        if created_along:
            msg += "\n- Phương 2 (Chuỗi Base Line dọc tường): {} chuỗi".format(len(created_along))
        TaskDialog.Show("HT Tool - Dim Bracing", msg)

    except Exception as ex:
        if t.HasStarted() and not t.HasEnded():
            t.RollBack()
        TaskDialog.Show("HT Tool - Lỗi", "Có lỗi xảy ra: {}".format(str(ex)))


if __name__ == "__main__":
    run()
