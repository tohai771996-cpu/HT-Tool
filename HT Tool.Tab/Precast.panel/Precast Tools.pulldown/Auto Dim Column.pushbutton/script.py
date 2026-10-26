# -*- coding: utf-8 -*-
"""Auto-dimension Precast Column elements in Active View.

Hunter Precast / Toyo Construction Standards.
Supports Column Elevation/Section Views:
- Dynamic scanning of families present in the active view/assembly.
- Precise reference binding to avoid cross-referencing between families.
"""

__title__  = "Auto Dim\nColumn"
__author__ = "Hai To"

import os
import clr
clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")
clr.AddReference("PresentationCore")
clr.AddReference("PresentationFramework")

from System.Collections.Generic import List
from Autodesk.Revit import DB
from Autodesk.Revit.DB import (
    BuiltInCategory, BuiltInParameter, ElementId, FilteredElementCollector,
    DimensionType, DimensionStyleType, Line, XYZ, Reference, ReferenceArray,
    FamilyInstance, FamilyInstanceReferenceType, Wall, Solid, PlanarFace,
    GeometryInstance, Options, Point, CylindricalFace, Arc
)
from pyrevit import forms, revit, script
from pyrevit.forms import WPFWindow

doc   = revit.doc
uidoc = revit.uidoc

MM_TO_FEET = 1.0 / 304.8

def safe_create_dim(doc, view, line, ref_arr, dim_type, is_overall=False):
    if ref_arr.Size < 2: return None
    try:
        return doc.Create.NewDimension(view, line, ref_arr, dim_type)
    except Exception:
        return None

def get_wall_boundary_references(wall, view):
    view_dir = view.ViewDirection
    view_up = view.UpDirection
    view_right = view.RightDirection
    
    opt = Options()
    opt.View = view
    opt.ComputeReferences = True
    
    geom = wall.get_Geometry(opt)
    if not geom: return None, None, None, None
    
    left_ref, right_ref, top_ref, bottom_ref = None, None, None, None
    min_h, max_h, min_v, max_v = float('inf'), float('-inf'), float('inf'), float('-inf')
    
    for g in geom:
        if isinstance(g, Solid) and g.Faces.Size > 0:
            for face in g.Faces:
                if isinstance(face, PlanarFace):
                    normal = face.FaceNormal
                    if abs(normal.DotProduct(view_dir)) > 0.9: continue
                    
                    pt = face.Origin
                    h_val = pt.DotProduct(view_right)
                    v_val = pt.DotProduct(view_up)
                    
                    if normal.IsAlmostEqualTo(-view_right):
                        if h_val < min_h: min_h = h_val; left_ref = face.Reference
                    elif normal.IsAlmostEqualTo(view_right):
                        if h_val > max_h: max_h = h_val; right_ref = face.Reference
                    elif normal.IsAlmostEqualTo(view_up):
                        if v_val > max_v: max_v = v_val; top_ref = face.Reference
                    elif normal.IsAlmostEqualTo(-view_up):
                        if v_val < min_v: min_v = v_val; bottom_ref = face.Reference
                        
    return left_ref, right_ref, top_ref, bottom_ref, min_h, max_h, min_v, max_v

def get_geom_reference(inst, view, is_x_axis):
    opt = Options()
    opt.View = view
    opt.ComputeReferences = True
    opt.IncludeNonVisibleObjects = False # CRITICAL: Ignore invisible origin planes, only scan physical geometry
    geom = inst.get_Geometry(opt)
    if not geom: return None
    
    line_dir = view.UpDirection if is_x_axis else view.RightDirection
    normal_dir = view.RightDirection if is_x_axis else view.UpDirection
    view_dir = view.ViewDirection
    
    def check_obj(obj):
        if not hasattr(obj, 'Reference') or not obj.Reference: return None
        if isinstance(obj, Line):
            if abs(abs(obj.Direction.DotProduct(line_dir)) - 1.0) < 0.05 or abs(abs(obj.Direction.DotProduct(view_dir)) - 1.0) < 0.05:
                return obj.Reference
        elif isinstance(obj, PlanarFace):
            if abs(abs(obj.FaceNormal.DotProduct(normal_dir)) - 1.0) < 0.05:
                return obj.Reference
        elif isinstance(obj, CylindricalFace):
            if abs(obj.Axis.DotProduct(normal_dir)) < 0.05:
                return obj.Reference
        elif isinstance(obj, Arc):
            if abs(obj.Normal.DotProduct(normal_dir)) < 0.05 or abs(obj.Normal.DotProduct(view_dir)) > 0.95:
                return obj.Reference
        elif isinstance(obj, Point):
            return obj.Reference
        return None

    for g in geom:
        if isinstance(g, GeometryInstance):
            for obj in g.GetInstanceGeometry():
                if isinstance(obj, Solid) and obj.Faces.Size > 0:
                    for face in obj.Faces:
                        r = check_obj(face)
                        if r: return r
                else:
                    r = check_obj(obj)
                    if r: return r
        else:
            if isinstance(g, Solid) and g.Faces.Size > 0:
                for face in g.Faces:
                    r = check_obj(face)
                    if r: return r
            else:
                r = check_obj(g)
                if r: return r
    return None

def get_x_reference(inst, view):
    fname = ""
    if inst.Symbol and inst.Symbol.Family:
        fname = inst.Symbol.Family.Name.lower()
        
    if "void tube" in fname or "grout tube" in fname or "ferrule" in fname:
        refs = inst.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
        if refs and len(refs) > 0: return refs[0]
        
    elif "lifter" in fname:
        # User confirmed: Face Lifter horizontal uses CenterLeftRight
        refs = inst.GetReferences(FamilyInstanceReferenceType.CenterLeftRight)
        if refs and len(refs) > 0: return refs[0]
        
    elif "g central panel" in fname:
        refs = inst.GetReferences(FamilyInstanceReferenceType.CenterLeftRight)
        if refs and len(refs) > 0: return refs[0]
        refs = inst.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
        if refs and len(refs) > 0: return refs[0]
        
    # Generic fallback
    refs = inst.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
    if refs and len(refs) > 0: return refs[0]
    refs = inst.GetReferences(FamilyInstanceReferenceType.CenterLeftRight)
    if refs and len(refs) > 0: return refs[0]
    return get_geom_reference(inst, view, is_x_axis=True)

def get_y_reference(inst, view):
    fname = ""
    if inst.Symbol and inst.Symbol.Family:
        fname = inst.Symbol.Family.Name.lower()
        
    if "lifter" in fname:
        # User confirmed: Face Lifter vertical uses CenterFrontBack
        refs = inst.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
        if refs and len(refs) > 0: return refs[0]
        refs = inst.GetReferences(FamilyInstanceReferenceType.CenterElevation)
        if refs and len(refs) > 0: return refs[0]
        
    elif "g central panel" in fname:
        refs = inst.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
        if refs and len(refs) > 0: return refs[0]
        refs = inst.GetReferences(FamilyInstanceReferenceType.CenterElevation)
        if refs and len(refs) > 0: return refs[0]
        
    # Generic fallback
    refs = inst.GetReferences(FamilyInstanceReferenceType.CenterElevation)
    if refs and len(refs) > 0: return refs[0]
    refs = inst.GetReferences(FamilyInstanceReferenceType.Top)
    if refs and len(refs) > 0: return refs[0]
    refs = inst.GetReferences(FamilyInstanceReferenceType.Bottom)
    if refs and len(refs) > 0: return refs[0]
    return get_geom_reference(inst, view, is_x_axis=False)

class FamilyItemViewModel(object):
    def __init__(self, family_name, elements, is_checked=True):
        self.FamilyName = family_name
        self.Elements = elements
        self.Count = len(elements)
        self.DisplayName = "{} ({} instances)".format(family_name, self.Count)
        self.IsChecked = is_checked

class AutoDimColumnConfig(WPFWindow):
    def __init__(self, xaml_file_name, doc, family_items):
        WPFWindow.__init__(self, xaml_file_name)
        self.result = None
        self.family_items = family_items
        
        dim_types = FilteredElementCollector(doc).OfClass(DimensionType).ToElements()
        self.linear_types = [dt for dt in dim_types if dt.StyleType == DimensionStyleType.Linear]
        def get_dt_name(dt):
            p = dt.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
            return p.AsString() if p else getattr(dt, 'Name', 'Linear Dim')
            
        self.overall_type = None
        for dt in self.linear_types:
            name = get_dt_name(dt)
            if "4.0 ARIAL NARROW" in name.upper():
                self.overall_type = dt
                
        self.cboDimType.ItemsSource = [get_dt_name(dt) for dt in self.linear_types]
        if self.linear_types: self.cboDimType.SelectedIndex = 0
        
        self.lstFamilies.ItemsSource = self.family_items
        
        self.btnSelectAll.Click += self.select_all
        self.btnSelectNone.Click += self.select_none
        self.btnRun.Click += self.btn_run_click
        self.btnCancel.Click += self.btn_cancel_click
        
    def select_all(self, sender, e):
        for item in self.family_items:
            item.IsChecked = True
        self.lstFamilies.Items.Refresh()
        
    def select_none(self, sender, e):
        for item in self.family_items:
            item.IsChecked = False
        self.lstFamilies.Items.Refresh()
        
    def btn_run_click(self, sender, e):
        try:
            self.result = {
                "top_offset": float(self.txtTopOffset.Text),
                "bottom_offset": float(self.txtBottomOffset.Text),
                "left_offset": float(self.txtLeftOffset.Text),
                "layer_spacing": float(self.txtLayerSpacing.Text),
                "dim_type": self.linear_types[self.cboDimType.SelectedIndex],
                "overall_dim_type": self.overall_type,
                "include_overall": bool(self.chkOverallDims.IsChecked)
            }
            self.Close()
        except Exception as ex:
            forms.alert("Please input valid numbers.\nError: {}".format(ex))
            
    def btn_cancel_click(self, sender, e):
        self.Close()


def main():
    active_view = doc.ActiveView
    if not active_view or active_view.IsTemplate:
        forms.alert("Please run tool in an active Project View.", title="Notice")
        return

    # Check if inside Assembly
    assembly_id = active_view.AssociatedAssemblyInstanceId
    if assembly_id == ElementId.InvalidElementId:
        forms.alert("Current view does not belong to an Assembly.", title="Assembly Error")
        return

    assembly = doc.GetElement(assembly_id)
    member_ids = assembly.GetMemberIds()
    
    walls = [doc.GetElement(m) for m in member_ids if isinstance(doc.GetElement(m), Wall)]
    if not walls:
        forms.alert("No Wall/Column elements found in this Assembly.", title="No Wall Found")
        return
        
    main_wall = walls[0]
    left_ref, right_ref, top_ref, bottom_ref, min_h, max_h, min_v, max_v = get_wall_boundary_references(main_wall, active_view)
    
    if not all([left_ref, right_ref, top_ref, bottom_ref]):
        forms.alert("Cannot get boundary faces of the Column. Check your Family.", title="Reference Error")
        return

    # Gather all instances
    all_instances = [doc.GetElement(m) for m in member_ids if isinstance(doc.GetElement(m), FamilyInstance)]
    # Also look for G central panel (could be added to view directly, not assembly)
    view_instances = FilteredElementCollector(doc, active_view.Id).OfClass(FamilyInstance).ToElements()
    for vi in view_instances:
        if vi.Id not in member_ids:
            all_instances.append(vi)

    fam_dict = {}
    for inst in all_instances:
        if inst.Symbol and inst.Symbol.Family:
            fname = inst.Symbol.Family.Name
            if fname not in fam_dict:
                fam_dict[fname] = []
            fam_dict[fname].append(inst)
            
    fam_view_models = []
    for fname in sorted(fam_dict.keys()):
        fam_view_models.append(FamilyItemViewModel(fname, fam_dict[fname]))

    xaml_path = os.path.join(os.path.dirname(__file__), "ui.xaml")
    win = AutoDimColumnConfig(xaml_path, doc, fam_view_models)
    win.ShowDialog()
    
    if not win.result:
        return
        
    cfg = win.result
    dim_type = cfg["dim_type"]
    overall_dim_type = cfg["overall_dim_type"] if cfg["overall_dim_type"] else dim_type
    ls_ft = cfg["layer_spacing"] * MM_TO_FEET
    include_overall = cfg["include_overall"]
    
    selected_instances = []
    for item in win.family_items:
        if item.IsChecked:
            selected_instances.extend(item.Elements)

    # Classify instances
    void_tubes = []
    grout_tubes = []
    ferrules_bracing = []
    lifters_10t = []
    face_lifters = []
    g_panel = None
    
    view_right = active_view.RightDirection
    view_up = active_view.UpDirection

    for inst in selected_instances:
        fname = ""
        if inst.Symbol and inst.Symbol.Family:
            fname = inst.Symbol.Family.Name.lower()
            
        pt = inst.Location.Point if hasattr(inst.Location, 'Point') else None
        if not pt: continue
        
        h_val = pt.DotProduct(view_right)
        v_val = pt.DotProduct(view_up)
        item = (inst, h_val, v_val)
        
        if "void tube" in fname:
            void_tubes.append(item)
        elif "grout tube" in fname:
            grout_tubes.append(item)
        elif "ferrule" in fname and "bracing" in fname:
            ferrules_bracing.append(item)
        elif "face lifter" in fname:
            face_lifters.append(item)
        elif "lifter" in fname and "10t" in fname:
            lifters_10t.append(item)
        elif "g central panel" in fname:
            g_panel = inst

    # Sort items by X (h_val) or Y (v_val)
    void_tubes.sort(key=lambda x: x[1])
    grout_tubes.sort(key=lambda x: x[1])
    ferrules_bracing.sort(key=lambda x: x[1])
    face_lifters.sort(key=lambda x: x[2])
    lifters_10t.sort(key=lambda x: x[2])
    
    created_dims = []
    corner_pt = active_view.Origin
    
    # ---------------- DIMENSIONING LOGIC ----------------
    with revit.Transaction("Auto Dim Column"):
        
        # 1. Void Tubes (Top Horizontal - Layer 1)
        if void_tubes:
            ref_arr = ReferenceArray()
            ref_arr.Append(left_ref)
            for inst, h, v in void_tubes:
                ref = get_x_reference(inst, active_view)
                if ref: ref_arr.Append(ref)
            ref_arr.Append(right_ref)
            
            if ref_arr.Size > 2:
                v_pos = max_v + (cfg["top_offset"] * MM_TO_FEET)
                p1 = corner_pt + view_right * (min_h - 1.0) + view_up * (v_pos - corner_pt.DotProduct(view_up))
                p2 = corner_pt + view_right * (max_h + 1.0) + view_up * (v_pos - corner_pt.DotProduct(view_up))
                dim_line = Line.CreateBound(p1, p2)
                d = safe_create_dim(doc, active_view, dim_line, ref_arr, dim_type)
                if d: created_dims.append(d)

        # 2. Grout Tubes (Bottom Horizontal - Layer 1)
        if grout_tubes:
            ref_arr = ReferenceArray()
            ref_arr.Append(left_ref)
            for inst, h, v in grout_tubes:
                ref = get_x_reference(inst, active_view)
                if ref: ref_arr.Append(ref)
            ref_arr.Append(right_ref)
            
            if ref_arr.Size > 2:
                v_pos = min_v - (cfg["bottom_offset"] * MM_TO_FEET)
                p1 = corner_pt + view_right * (min_h - 1.0) + view_up * (v_pos - corner_pt.DotProduct(view_up))
                p2 = corner_pt + view_right * (max_h + 1.0) + view_up * (v_pos - corner_pt.DotProduct(view_up))
                dim_line = Line.CreateBound(p1, p2)
                d = safe_create_dim(doc, active_view, dim_line, ref_arr, dim_type)
                if d: created_dims.append(d)
                
        # 3. Overall Width (Top Layer 2)
        if include_overall:
            ref_arr_w = ReferenceArray()
            ref_arr_w.Append(left_ref)
            ref_arr_w.Append(right_ref)
            
            # Top Layer 2
            v_pos = max_v + (cfg["top_offset"] * MM_TO_FEET) + ls_ft
            p1 = corner_pt + view_right * (min_h - 1.0) + view_up * (v_pos - corner_pt.DotProduct(view_up))
            p2 = corner_pt + view_right * (max_h + 1.0) + view_up * (v_pos - corner_pt.DotProduct(view_up))
            dim_line = Line.CreateBound(p1, p2)
            d = safe_create_dim(doc, active_view, dim_line, ref_arr_w, overall_dim_type)
            if d: created_dims.append(d)
            
        # ==========================================
        # VERTICAL DIMENSIONS & INTERNAL HORIZONTAL
        # ==========================================

        # Helper: Get G central panel references
        g_ref_x = None
        g_ref_y = None
        if g_panel:
            g_ref_x = get_x_reference(g_panel, active_view)
            g_ref_y = get_y_reference(g_panel, active_view)

        # 4. Face Lifters (Horizontal Internal)
        if face_lifters:
            groups = []
            for item in face_lifters:
                v = item[2]
                placed = False
                for g in groups:
                    if abs(g['y'] - v) < (50.0 * MM_TO_FEET):
                        g['items'].append(item)
                        placed = True
                        break
                if not placed:
                    groups.append({'y': v, 'items': [item]})
            
            for g in groups:
                ref_arr_h = ReferenceArray()
                ref_arr_h.Append(left_ref)
                
                items = sorted(g['items'], key=lambda x: x[1])
                for inst, h, v in items:
                    ref = get_x_reference(inst, active_view)
                    if ref: ref_arr_h.Append(ref)
                    
                if g_ref_x:
                    ref_arr_h.Append(g_ref_x)
                    
                ref_arr_h.Append(right_ref)
                
                if ref_arr_h.Size > 2:
                    dim_v = g['y']
                    p1 = corner_pt + view_right * (min_h - 1.0) + view_up * (dim_v - corner_pt.DotProduct(view_up))
                    p2 = corner_pt + view_right * (max_h + 1.0) + view_up * (dim_v - corner_pt.DotProduct(view_up))
                    dim_line = Line.CreateBound(p1, p2)
                    d = safe_create_dim(doc, active_view, dim_line, ref_arr_h, dim_type)
                    if d: created_dims.append(d)

        # 5. Bracing Ferrules (Horizontal Internal & Vertical Right Layer 3)
        if ferrules_bracing:
            ref_arr_h = ReferenceArray()
            ref_arr_h.Append(left_ref)
            for inst, h, v in ferrules_bracing:
                ref = get_x_reference(inst, active_view)
                if ref: ref_arr_h.Append(ref)
            ref_arr_h.Append(right_ref)
            
            if ref_arr_h.Size > 2:
                avg_v = sum([x[2] for x in ferrules_bracing]) / len(ferrules_bracing)
                dim_v = avg_v - (300.0 * MM_TO_FEET) # Place below ferrules
                p1 = corner_pt + view_right * (min_h - 1.0) + view_up * (dim_v - corner_pt.DotProduct(view_up))
                p2 = corner_pt + view_right * (max_h + 1.0) + view_up * (dim_v - corner_pt.DotProduct(view_up))
                dim_line = Line.CreateBound(p1, p2)
                d = safe_create_dim(doc, active_view, dim_line, ref_arr_h, dim_type)
                if d: created_dims.append(d)
                
            # Vertical Right Layer 3 (Bottom -> Bracing)
            ref_arr_v = ReferenceArray()
            ref_arr_v.Append(bottom_ref)
            first_inst = ferrules_bracing[0][0]
            ref = get_y_reference(first_inst, active_view)
            if ref: ref_arr_v.Append(ref)
            
            if ref_arr_v.Size == 2:
                h_pos = max_h + (cfg["left_offset"] * MM_TO_FEET) + (ls_ft * 2)
                p1 = corner_pt + view_right * (h_pos - corner_pt.DotProduct(view_right)) + view_up * (min_v - 1.0)
                p2 = corner_pt + view_right * (h_pos - corner_pt.DotProduct(view_right)) + view_up * (max_v + 1.0)
                dim_line = Line.CreateBound(p1, p2)
                d = safe_create_dim(doc, active_view, dim_line, ref_arr_v, dim_type)
                if d: created_dims.append(d)

        # 6. ALL Lifters (Vertical: Left Layer 1 & Right Layer 2)
        all_lifters = lifters_10t + face_lifters
        if all_lifters:
            lifter_y_groups = []
            for item in all_lifters:
                v = item[2]
                placed = False
                for g in lifter_y_groups:
                    if abs(g['y'] - v) < (50.0 * MM_TO_FEET):
                        g['items'].append(item)
                        placed = True
                        break
                if not placed:
                    lifter_y_groups.append({'y': v, 'items': [item]})
                    
            ref_arr_lifter_v = ReferenceArray()
            ref_arr_lifter_v.Append(top_ref)
            for g in lifter_y_groups:
                inst = g['items'][0][0]
                ref = get_y_reference(inst, active_view)
                if ref: ref_arr_lifter_v.Append(ref)
                
            if ref_arr_lifter_v.Size >= 2:
                # Left Layer 1
                h_pos_l1 = min_h - (cfg["left_offset"] * MM_TO_FEET)
                p1 = corner_pt + view_right * (h_pos_l1 - corner_pt.DotProduct(view_right)) + view_up * (min_v - 1.0)
                p2 = corner_pt + view_right * (h_pos_l1 - corner_pt.DotProduct(view_right)) + view_up * (max_v + 1.0)
                dim_line = Line.CreateBound(p1, p2)
                d = safe_create_dim(doc, active_view, dim_line, ref_arr_lifter_v, dim_type)
                if d: created_dims.append(d)
                
                # Right Layer 2
                h_pos_r2 = max_h + (cfg["left_offset"] * MM_TO_FEET) + ls_ft
                p1 = corner_pt + view_right * (h_pos_r2 - corner_pt.DotProduct(view_right)) + view_up * (min_v - 1.0)
                p2 = corner_pt + view_right * (h_pos_r2 - corner_pt.DotProduct(view_right)) + view_up * (max_v + 1.0)
                dim_line = Line.CreateBound(p1, p2)
                d = safe_create_dim(doc, active_view, dim_line, ref_arr_lifter_v, dim_type)
                if d: created_dims.append(d)

        # 7. Void Tube Height (Vertical: Right Layer 1)
        if void_tubes:
            ref_arr_vt = ReferenceArray()
            ref_arr_vt.Append(top_ref)
            vt_ref = None
            for inst, h, v in void_tubes:
                refs = inst.GetReferences(FamilyInstanceReferenceType.Bottom)
                if refs and len(refs) > 0:
                    vt_ref = refs[0]
                    break
            if not vt_ref:
                for inst, h, v in void_tubes:
                    refs = inst.GetReferences(FamilyInstanceReferenceType.CenterElevation)
                    if refs and len(refs) > 0:
                        vt_ref = refs[0]
                        break
            
            if vt_ref:
                ref_arr_vt.Append(vt_ref)
                h_pos_r1 = max_h + (cfg["left_offset"] * MM_TO_FEET)
                p1 = corner_pt + view_right * (h_pos_r1 - corner_pt.DotProduct(view_right)) + view_up * (min_v - 1.0)
                p2 = corner_pt + view_right * (h_pos_r1 - corner_pt.DotProduct(view_right)) + view_up * (max_v + 1.0)
                dim_line = Line.CreateBound(p1, p2)
                d = safe_create_dim(doc, active_view, dim_line, ref_arr_vt, dim_type)
                if d: created_dims.append(d)

        # 8. Overall Height (Left Layer 2)
        if include_overall:
            ref_arr_h_ov = ReferenceArray()
            ref_arr_h_ov.Append(bottom_ref)
            ref_arr_h_ov.Append(top_ref)
            
            h_pos_ov = min_h - (cfg["left_offset"] * MM_TO_FEET) - ls_ft
            p1 = corner_pt + view_right * (h_pos_ov - corner_pt.DotProduct(view_right)) + view_up * (min_v - 1.0)
            p2 = corner_pt + view_right * (h_pos_ov - corner_pt.DotProduct(view_right)) + view_up * (max_v + 1.0)
            dim_line = Line.CreateBound(p1, p2)
            d = safe_create_dim(doc, active_view, dim_line, ref_arr_h_ov, overall_dim_type)
            if d: created_dims.append(d)

    forms.alert("Auto Dim created successfully!", title="Success")

if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        import traceback, os
        desktop = os.path.join(os.environ['USERPROFILE'], 'Desktop')
        with open(os.path.join(desktop, 'pyrevit_error_log.txt'), 'w') as f:
            f.write(traceback.format_exc())

