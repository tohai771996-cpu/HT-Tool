# -*- coding: utf-8 -*-
"""Auto-dimension Precast Assembly elements in Active View.

Hunter Precast / Toyo Construction Standards.
Supports Assembly Detail/Elevation/Section Views:
- Dynamic scanning of families present in the active view/assembly.
- WPF UI selection dialog with remember-choice config.
- Precise reference binding to avoid cross-referencing between families:
  * Void Tubes (HPCE - Void Tube) -> CenterFrontBack (:4:SURFACE)
  * Grout Tubes (HPCE - Grout Tube - Dowel as built) -> CenterFrontBack (:4:SURFACE)
  * Bracing Ferrules (HPCE_FERRULE-PROP W BRACING_V2) -> CenterFrontBack and Height
  * Lifters (HPCE - Lifter - 10T / HPCE - Face Lifter) -> Top Lifters and Side Lifters
  * Wall Overall Dimensions (Width and Height)
- Layered auto-offset placement.

100% English UI and author metadata standard: author = "TK Tools".
"""

__title__  = "Auto Dim\nAssembly"
__author__ = "Hai To"

import os
import clr
clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")
clr.AddReference("PresentationCore")
clr.AddReference("PresentationFramework")

from System.Collections.Generic import List
from Autodesk.Revit.DB import (
    BuiltInCategory, BuiltInParameter, ElementId, FilteredElementCollector,
    DimensionType, DimensionStyleType, Line, XYZ, Reference, ReferenceArray,
    FamilyInstance, FamilyInstanceReferenceType, Wall, Solid, PlanarFace,
    GeometryInstance, Options
)
from pyrevit import forms, revit, script

doc   = revit.doc
uidoc = revit.uidoc

MM_TO_FEET = 1.0 / 304.8
FEET_TO_MM = 304.8


class FamilyItemViewModel(object):
    def __init__(self, family_name, elements, is_checked=True):
        self.FamilyName = family_name
        self.Elements = elements
        self.Count = len(elements)
        self.DisplayName = "{} ({} instances)".format(family_name, self.Count)
        self.IsChecked = is_checked


class AutoDimAssemblyWindow(forms.WPFWindow):
    def __init__(self, xaml_path, view_name, assembly_name, family_items, dim_types, spot_types, config):
        forms.WPFWindow.__init__(self, xaml_path)
        self.confirmed = False
        self.family_items = family_items
        self.dim_types = dim_types
        self.spot_types = spot_types
        self.selected_dim_type = None
        self.selected_spot_type = None
        self.include_overall = True
        self.auto_spot_elev = True

        self.lblSubTitle.Text = "Assembly: {} | View: {}".format(assembly_name, view_name)
        
        # Apply saved checked state if available
        saved_checked = config.get_option("family_checked", {})
        if saved_checked and isinstance(saved_checked, dict):
            for item in self.family_items:
                if item.FamilyName in saved_checked:
                    item.IsChecked = bool(saved_checked[item.FamilyName])

        # Apply saved offsets
        saved_offsets = config.get_option("dim_offsets", {})
        self.txtTopOffset.Text = str(saved_offsets.get("top", 450.0))
        self.txtBottomOffset.Text = str(saved_offsets.get("bottom", 450.0))
        self.txtLeftOffset.Text = str(saved_offsets.get("left", 600.0))
        self.txtLayerSpacing.Text = str(saved_offsets.get("spacing", 250.0))

        self.lstFamilies.ItemsSource = self.family_items

        # Populate Dim Types
        type_names = [name for name, dt in self.dim_types]
        self.cboDimType.ItemsSource = type_names
        default_idx = 0
        for i, name in enumerate(type_names):
            if "2.5 MS ARIAL NARROW" in name:
                default_idx = i
                break
        self.cboDimType.SelectedIndex = default_idx

        # Populate Spot Elevation Types
        spot_names = [name for name, dt in self.spot_types]
        self.cboSpotTypeTop.ItemsSource = spot_names
        self.cboSpotTypeBottom.ItemsSource = spot_names
        def_spot_idx = 0
        for i, n in enumerate(spot_names):
            if "RL - SD" in n:
                def_spot_idx = i
                break
        if spot_names:
            self.cboSpotTypeTop.SelectedIndex = def_spot_idx
            self.cboSpotTypeBottom.SelectedIndex = def_spot_idx
            
        self.chkSpotElevTop.IsChecked = config.get_option("spot_elev_top", True)
        self.chkSpotElevBottom.IsChecked = config.get_option("spot_elev_bottom", True)

        # Event wiring
        self.btnSelectAll.Click += self._on_select_all
        self.btnSelectNone.Click += self._on_select_none
        self.btnCancel.Click += self._on_cancel
        self.btnRun.Click += self._on_run

    def _on_select_all(self, sender, e):
        for item in self.family_items:
            item.IsChecked = True
        self.lstFamilies.Items.Refresh()

    def _on_select_none(self, sender, e):
        for item in self.family_items:
            item.IsChecked = False
        self.lstFamilies.Items.Refresh()

    def _on_cancel(self, sender, e):
        self.Close()

    def _on_run(self, sender, e):
        sel_name = self.cboDimType.SelectedItem
        for name, dt in self.dim_types:
            if name == sel_name:
                self.selected_dim_type = dt
                break
                
        self.selected_spot_type_top = None
        sel_spot_top = self.cboSpotTypeTop.SelectedItem
        for name, st in self.spot_types:
            if name == sel_spot_top:
                self.selected_spot_type_top = st
                break

        self.selected_spot_type_bottom = None
        sel_spot_bottom = self.cboSpotTypeBottom.SelectedItem
        for name, st in self.spot_types:
            if name == sel_spot_bottom:
                self.selected_spot_type_bottom = st
                break

        try:
            self.top_offset = float(self.txtTopOffset.Text)
        except ValueError:
            self.top_offset = 450.0
            
        try:
            self.bottom_offset = float(self.txtBottomOffset.Text)
        except ValueError:
            self.bottom_offset = 450.0

        try:
            self.left_offset = float(self.txtLeftOffset.Text)
        except ValueError:
            self.left_offset = 600.0

        try:
            self.layer_spacing = float(self.txtLayerSpacing.Text)
        except ValueError:
            self.layer_spacing = 250.0

        self.include_overall = bool(self.chkOverallDims.IsChecked)
        self.spot_elev_top = bool(self.chkSpotElevTop.IsChecked)
        self.spot_elev_bottom = bool(self.chkSpotElevBottom.IsChecked)
        
        self.confirmed = True
        self.Close()



def get_wall_boundary_edges(wall, view):
    """Extract front-facing boundary vertical and horizontal edges of Wall."""
    view_dir = view.ViewDirection
    view_right = view.RightDirection
    view_up = view.UpDirection

    opt = Options()
    opt.View = view
    opt.ComputeReferences = True
    opt.IncludeNonVisibleObjects = False

    geom = wall.get_Geometry(opt)
    if not geom:
        return None

    front_vert_edges = []
    front_horiz_edges = []

    # Get wall center point
    w_bb = wall.get_BoundingBox(view)
    w_mid = (w_bb.Min + w_bb.Max) * 0.5 if w_bb else XYZ.Zero

    for obj in geom:
        if isinstance(obj, Solid) and obj.Faces.Size > 0:
            for e in obj.Edges:
                if not (hasattr(e, 'Reference') and e.Reference):
                    continue
                c = e.AsCurve()
                p0, p1 = c.GetEndPoint(0), c.GetEndPoint(1)
                vec = (p1 - p0).Normalize()
                mid_pt = (p0 + p1) * 0.5

                # Check if facing towards camera/front (positive along view_dir or closest to front)
                dot_front = (mid_pt - w_mid).DotProduct(view_dir)
                if dot_front < -0.01:
                    continue

                # Check vertical (along view_up)
                if abs(abs(vec.DotProduct(view_up)) - 1.0) < 0.02:
                    h_pos = mid_pt.DotProduct(view_right)
                    front_vert_edges.append((c, e.Reference, h_pos, mid_pt))

                # Check horizontal (along view_right)
                elif abs(abs(vec.DotProduct(view_right)) - 1.0) < 0.02:
                    v_pos = mid_pt.DotProduct(view_up)
                    front_horiz_edges.append((c, e.Reference, v_pos, mid_pt))

    if not front_vert_edges or not front_horiz_edges:
        return None

    front_vert_edges.sort(key=lambda item: item[2])
    front_horiz_edges.sort(key=lambda item: item[2])

    left_ref = front_vert_edges[0][1]
    right_ref = front_vert_edges[-1][1]
    min_h = front_vert_edges[0][2]
    max_h = front_vert_edges[-1][2]

    bottom_ref = front_horiz_edges[0][1]
    top_ref = front_horiz_edges[-1][1]
    min_v = front_horiz_edges[0][2]
    max_v = front_horiz_edges[-1][2]

    # Reference point on wall front plane
    front_pt = front_vert_edges[0][3]

    return {
        "left_ref": left_ref,
        "right_ref": right_ref,
        "min_h": min_h,
        "max_h": max_h,
        "bottom_ref": bottom_ref,
        "top_ref": top_ref,
        "min_v": min_v,
        "max_v": max_v,
        "front_pt": front_pt
    }


def get_side_lifter_reference(instance, view):
    """Extract centerline reference from side lifter symbol geometry."""
    view_right = view.RightDirection
    opt = Options()
    opt.View = view
    opt.ComputeReferences = True
    opt.IncludeNonVisibleObjects = True

    geom = instance.get_Geometry(opt)
    if not geom:
        return None

    for g in geom:
        if isinstance(g, GeometryInstance):
            for obj in g.GetInstanceGeometry():
                if isinstance(obj, Line) and obj.Reference:
                    rep = obj.Reference.ConvertToStableRepresentation(doc)
                    vec = obj.Direction
                    if ":10:LINEAR" in rep or abs(abs(vec.DotProduct(view_right)) - 1.0) < 0.05:
                        inst_rep = "{}:0:INSTANCE:{}".format(instance.UniqueId, rep)
                        try:
                            return Reference.ParseFromStableRepresentation(doc, inst_rep)
                        except Exception:
                            pass
    return None


def get_horizontal_reference(instance, view, prefer_top=True):
    """Extract top or bottom horizontal reference from symbol geometry."""
    view_up = view.UpDirection
    opt = Options()
    opt.View = view
    opt.ComputeReferences = True
    opt.IncludeNonVisibleObjects = True

    geom = instance.get_Geometry(opt)
    if not geom: return None
    
    candidates = []
    for g in geom:
        if isinstance(g, GeometryInstance):
            for obj in g.GetInstanceGeometry():
                if isinstance(obj, Line) and hasattr(obj, 'Reference') and obj.Reference:
                    vec = obj.Direction
                    if abs(vec.DotProduct(view_up)) < 0.05:
                        p = obj.GetEndPoint(0)
                        v_pos = p.DotProduct(view_up)
                        candidates.append((v_pos, obj.Reference))
                elif isinstance(obj, Solid) and obj.Faces.Size > 0:
                    for face in obj.Faces:
                        if isinstance(face, PlanarFace) and hasattr(face, 'Reference') and face.Reference:
                            if abs(abs(face.FaceNormal.DotProduct(view_up)) - 1.0) < 0.05:
                                p = face.Origin
                                v_pos = p.DotProduct(view_up)
                                candidates.append((v_pos, face.Reference))

    if candidates:
        candidates.sort(key=lambda x: x[0])
        ref = candidates[-1][1] if prefer_top else candidates[0][1]
        rep = ref.ConvertToStableRepresentation(doc)
        if ":INSTANCE:" not in rep:
            inst_rep = "{}:0:INSTANCE:{}".format(instance.UniqueId, rep)
            try:
                return Reference.ParseFromStableRepresentation(doc, inst_rep)
            except Exception:
                return ref
        return ref
    return None


def get_vertical_reference(instance, view):
    """Extract a vertical reference (Left/Right) from symbol geometry."""
    view_right = view.RightDirection
    opt = Options()
    opt.View = view
    opt.ComputeReferences = True
    opt.IncludeNonVisibleObjects = True

    geom = instance.get_Geometry(opt)
    if not geom: return None
    
    candidates = []
    loc_pt = instance.Location.Point if hasattr(instance.Location, 'Point') else XYZ.Zero
    loc_h = loc_pt.DotProduct(view_right)

    for g in geom:
        if isinstance(g, GeometryInstance):
            for obj in g.GetInstanceGeometry():
                if isinstance(obj, Line) and hasattr(obj, 'Reference') and obj.Reference:
                    vec = obj.Direction
                    if abs(vec.DotProduct(view_right)) < 0.05:
                        p = obj.GetEndPoint(0)
                        h_pos = p.DotProduct(view_right)
                        candidates.append((h_pos, obj.Reference))
                elif isinstance(obj, Solid) and obj.Faces.Size > 0:
                    for face in obj.Faces:
                        if isinstance(face, PlanarFace) and hasattr(face, 'Reference') and face.Reference:
                            if abs(abs(face.FaceNormal.DotProduct(view_right)) - 1.0) < 0.05:
                                p = face.Origin
                                h_pos = p.DotProduct(view_right)
                                candidates.append((h_pos, face.Reference))

    if candidates:
        candidates.sort(key=lambda x: abs(x[0] - loc_h))
        ref = candidates[0][1]
        rep = ref.ConvertToStableRepresentation(doc)
        if ":INSTANCE:" not in rep:
            inst_rep = "{}:0:INSTANCE:{}".format(instance.UniqueId, rep)
            try:
                return Reference.ParseFromStableRepresentation(doc, inst_rep)
            except Exception:
                return ref
        return ref
    return None


def get_wall_openings_from_geometry(wall, view):
    view_dir = view.ViewDirection
    view_right = view.RightDirection
    view_up = view.UpDirection

    opt = Options()
    opt.View = view
    opt.ComputeReferences = True
    opt.IncludeNonVisibleObjects = False

    geom = wall.get_Geometry(opt)
    if not geom:
        return []

    front_face = None
    for obj in geom:
        if isinstance(obj, Solid) and obj.Faces.Size > 0:
            for face in obj.Faces:
                if isinstance(face, PlanarFace):
                    if face.FaceNormal.IsAlmostEqualTo(view_dir):
                        front_face = face
                        break
            if front_face:
                break

    if not front_face:
        return []

    openings = []
    # EdgeLoops[0] is outer loop, EdgeLoops[1:] are inner loops (holes)
    if front_face.EdgeLoops.Size > 1:
        for i in range(1, front_face.EdgeLoops.Size):
            loop = front_face.EdgeLoops.get_Item(i)
            left_ref = None
            right_ref = None
            bottom_ref = None
            top_ref = None
            min_h = float('inf')
            max_h = float('-inf')
            min_v = float('inf')
            max_v = float('-inf')
            
            for e in loop:
                if not (hasattr(e, 'Reference') and e.Reference):
                    continue
                c = e.AsCurve()
                p0, p1 = c.GetEndPoint(0), c.GetEndPoint(1)
                vec = (p1 - p0).Normalize()
                mid_pt = (p0 + p1) * 0.5
                
                # vertical edge check
                if abs(abs(vec.DotProduct(view_up)) - 1.0) < 0.02:
                    h_pos = mid_pt.DotProduct(view_right)
                    if h_pos < min_h:
                        min_h = h_pos
                        left_ref = e.Reference
                    if h_pos > max_h:
                        max_h = h_pos
                        right_ref = e.Reference
                        
                # horizontal edge check
                elif abs(abs(vec.DotProduct(view_right)) - 1.0) < 0.02:
                    v_pos = mid_pt.DotProduct(view_up)
                    if v_pos < min_v:
                        min_v = v_pos
                        bottom_ref = e.Reference
                    if v_pos > max_v:
                        max_v = v_pos
                        top_ref = e.Reference
            
            if left_ref and right_ref and top_ref and bottom_ref:
                openings.append({
                    "left_ref": left_ref,
                    "right_ref": right_ref,
                    "bottom_ref": bottom_ref,
                    "top_ref": top_ref,
                    "center_h": (min_h + max_h) * 0.5,
                    "center_v": (min_v + max_v) * 0.5
                })
    return openings


def safe_create_dim(doc, view, line, ref_arr, dim_type, is_overall=False):
    try:
        d = doc.Create.NewDimension(view, line, ref_arr, dim_type)
        if not is_overall and d.References.Size <= 2:
            doc.Delete(d.Id)
            return None
        return d
    except Exception:
        return None

def main():
    active_view = doc.ActiveView
    if not active_view or active_view.IsTemplate:
        forms.alert("Please run tool in an active Project View.", title="Notice", warn_icon=True)
        return

    # Check assembly association
    assembly_name = "None"
    assembly_inst = None
    param_a = active_view.get_Parameter(BuiltInParameter.VIEW_ASSOCIATED_ASSEMBLY_INSTANCE_ID)
    if param_a and param_a.AsElementId() != ElementId.InvalidElementId:
        assembly_inst = doc.GetElement(param_a.AsElementId())
        if assembly_inst:
            assembly_name = getattr(assembly_inst, 'AssemblyTypeName', 'Assembly')

    # Collect elements in assembly or active view
    all_elements = []
    if assembly_inst:
        for mid in assembly_inst.GetMemberIds():
            e = doc.GetElement(mid)
            if e:
                all_elements.append(e)
    else:
        # Fallback to elements visible in view
        walls_col = FilteredElementCollector(doc, active_view.Id).OfCategory(BuiltInCategory.OST_Walls).WhereElementIsNotElementType().ToElements()
        fams_col = FilteredElementCollector(doc, active_view.Id).OfClass(FamilyInstance).ToElements()
        all_elements = list(walls_col) + list(fams_col)

    # Separate walls and family instances
    walls = [e for e in all_elements if isinstance(e, Wall)]
    if not walls:
        forms.alert("No Wall element found in the current assembly/view.", title="Notice", warn_icon=True)
        return

    target_wall = walls[0]

    # Group FamilyInstances by family name
    fam_dict = {}
    for e in all_elements:
        if isinstance(e, FamilyInstance):
            sym = e.Symbol
            fname = sym.FamilyName if sym else "Unknown"
            if fname not in fam_dict:
                fam_dict[fname] = []
            fam_dict[fname].append(e)

    if not fam_dict:
        forms.alert("No Family Instances found in the current assembly/view to dimension.", title="Notice", warn_icon=True)
        return

    # Prepare ViewModels
    config = script.get_config()
    saved_checked = config.get_option("family_checked", {})

    fam_view_models = []
    for fname in sorted(fam_dict.keys()):
        fam_view_models.append(FamilyItemViewModel(fname, fam_dict[fname]))

    # Collect Linear Dimension Types
    dt_collector = FilteredElementCollector(doc).OfClass(DimensionType).ToElements()
    dim_types = []
    overall_dim_type = None

    for dt in dt_collector:
        if dt.StyleType == DimensionStyleType.Linear:
            p = dt.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
            dt_name = p.AsString() if p else getattr(dt, 'Name', 'Linear Dim')
            if dt_name:
                dim_types.append((dt_name, dt))
                if "4.0 ARIAL NARROW" in dt_name:
                    overall_dim_type = dt

    dim_types.sort(key=lambda item: item[0])

    # Collect Spot Elevation Types (Bulletproof method)
    spot_types = []
    
    try:
        from Autodesk.Revit.DB import SpotDimensionType
        spot_collector = FilteredElementCollector(doc).OfClass(SpotDimensionType).ToElements()
        for st in spot_collector:
            st_name = getattr(st, 'Name', '')
            if not st_name:
                p = st.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
                if p: st_name = p.AsString()
            if st_name:
                spot_types.append((st_name, st))
    except Exception:
        pass

    try:
        for dt in dt_collector:
            if hasattr(dt, 'StyleType') and str(dt.StyleType) == 'SpotElevation':
                dt_name = getattr(dt, 'Name', '')
                if not dt_name:
                    p = dt.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
                    if p: dt_name = p.AsString()
                if dt_name and not any(n == dt_name for n, _ in spot_types):
                    spot_types.append((dt_name, dt))
    except Exception:
        pass

    spot_types.sort(key=lambda item: item[0])

    # Show UI
    xaml_path = os.path.join(os.path.dirname(__file__), "ui.xaml")
    win = AutoDimAssemblyWindow(xaml_path, active_view.Name, assembly_name, fam_view_models, dim_types, spot_types, config)
    win.ShowDialog()

    if not win.confirmed:
        return

    # Save selection state and offsets
    new_saved = {}
    for vm in fam_view_models:
        new_saved[vm.FamilyName] = vm.IsChecked
    config.set_option("family_checked", new_saved)
    config.set_option("spot_elev_top", win.spot_elev_top)
    config.set_option("spot_elev_bottom", win.spot_elev_bottom)
    
    new_offsets = {
        "top": win.top_offset,
        "bottom": win.bottom_offset,
        "left": win.left_offset,
        "spacing": win.layer_spacing
    }
    config.set_option("dim_offsets", new_offsets)
    script.save_config()

    # Extract wall boundaries
    boundary_info = get_wall_boundary_edges(target_wall, active_view)
    if not boundary_info:
        forms.alert("Failed to extract Wall boundary edges for dimensioning.", title="Error", warn_icon=True)
        return

    left_ref = boundary_info["left_ref"]
    right_ref = boundary_info["right_ref"]
    bottom_ref = boundary_info["bottom_ref"]
    top_ref = boundary_info["top_ref"]
    min_h = boundary_info["min_h"]
    max_h = boundary_info["max_h"]
    min_v = boundary_info["min_v"]
    max_v = boundary_info["max_v"]
    front_pt = boundary_info["front_pt"]

    view_right = active_view.RightDirection
    view_up = active_view.UpDirection
    view_dir = active_view.ViewDirection

    origin_proj = front_pt

    sel_dim_type = win.selected_dim_type or (dim_types[0][1] if dim_types else None)
    if not overall_dim_type:
        overall_dim_type = sel_dim_type

    # Offset layers (in mm)
    top_offset_mm = win.top_offset
    bottom_offset_mm = win.bottom_offset
    left_offset_mm = win.left_offset
    layer_spacing_mm = win.layer_spacing

    created_dims = []

    with revit.Transaction("Auto Dim Assembly Elements"):
        # Auto-dimension Wall Topology Openings
        wall_openings = get_wall_openings_from_geometry(target_wall, active_view)
        for op in wall_openings:
            # Horizontal dim through center of opening
            ref_arr_h = ReferenceArray()
            ref_arr_h.Append(left_ref)
            ref_arr_h.Append(op["left_ref"])
            ref_arr_h.Append(op["right_ref"])
            ref_arr_h.Append(right_ref)
            
            p1_h = origin_proj + view_right * (min_h - 1.0) + view_up * (op["center_v"] - origin_proj.DotProduct(view_up))
            p2_h = origin_proj + view_right * (max_h + 1.0) + view_up * (op["center_v"] - origin_proj.DotProduct(view_up))
            dim_line_h = Line.CreateBound(p1_h, p2_h)
            try:
                d = doc.Create.NewDimension(active_view, dim_line_h, ref_arr_h, sel_dim_type)
                created_dims.append(d)
            except Exception:
                pass
                
            # Vertical dim through center of opening
            ref_arr_v = ReferenceArray()
            ref_arr_v.Append(bottom_ref)
            ref_arr_v.Append(op["bottom_ref"])
            ref_arr_v.Append(op["top_ref"])
            ref_arr_v.Append(top_ref)
            
            p1_v = origin_proj + view_right * (op["center_h"] - origin_proj.DotProduct(view_right)) + view_up * (min_v - 1.0)
            p2_v = origin_proj + view_right * (op["center_h"] - origin_proj.DotProduct(view_right)) + view_up * (max_v + 1.0)
            dim_line_v = Line.CreateBound(p1_v, p2_v)
            try:
                d = doc.Create.NewDimension(active_view, dim_line_v, ref_arr_v, sel_dim_type)
                created_dims.append(d)
            except Exception:
                pass

        # Process each selected family
        for vm in fam_view_models:
            if not vm.IsChecked:
                continue

            fname = vm.FamilyName
            instances = vm.Elements
            fname_lower = fname.lower()

            # 1. Void Tubes
            if "void tube" in fname_lower:
                tubes = []
                for inst in instances:
                    pt = inst.Location.Point if hasattr(inst.Location, 'Point') else None
                    if pt:
                        h_val = pt.DotProduct(view_right)
                        tubes.append((inst, h_val))
                tubes.sort(key=lambda item: item[1])

                ref_arr = ReferenceArray()
                ref_arr.Append(left_ref)
                has_tube_ref = False
                for inst, h in tubes:
                    refs = inst.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
                    if not refs:
                        refs = inst.GetReferences(FamilyInstanceReferenceType.CenterLeftRight)
                    if refs and len(refs) > 0:
                        ref_arr.Append(refs[0])
                        has_tube_ref = True
                ref_arr.Append(right_ref)

                if has_tube_ref:
                    v_pos = max_v + win.top_offset * MM_TO_FEET
                    p1 = origin_proj + view_right * (min_h - 1.0) + view_up * (v_pos - origin_proj.DotProduct(view_up))
                    p2 = origin_proj + view_right * (max_h - 1.0) + view_up * (v_pos - origin_proj.DotProduct(view_up))
                    dim_line = Line.CreateBound(p1, p2)
                    try:
                        d = doc.Create.NewDimension(active_view, dim_line, ref_arr, sel_dim_type)
                        if d and d.References.Size > 2:
                            created_dims.append(d)
                        elif d:
                            doc.Delete(d.Id)
                    except Exception:
                        pass
                
                # --- DIM CHIỀU CAO VOID TUBE ---
                if tubes:
                    first_tube = tubes[0][0]
                    bottom_ref_tube = get_horizontal_reference(first_tube, active_view, prefer_top=False)
                    if not bottom_ref_tube:
                        refs = first_tube.GetReferences(FamilyInstanceReferenceType.Bottom)
                        if not refs: refs = first_tube.GetReferences(FamilyInstanceReferenceType.CenterElevation)
                        if not refs: refs = first_tube.GetReferences(FamilyInstanceReferenceType.Top)
                        if refs: bottom_ref_tube = refs[0]
                    if bottom_ref_tube:
                        ref_arr_v = ReferenceArray()
                        ref_arr_v.Append(top_ref)  # Đỉnh tường
                        ref_arr_v.Append(bottom_ref_tube) # Đáy ống Void
                        
                        h_pos = min_h - left_offset_mm * MM_TO_FEET
                        p1 = origin_proj + view_right * (h_pos - origin_proj.DotProduct(view_right)) + view_up * (min_v - 1.0)
                        p2 = origin_proj + view_right * (h_pos - origin_proj.DotProduct(view_right)) + view_up * (max_v + 1.0)
                        dim_line_v = Line.CreateBound(p1, p2)
                        try:
                            d = doc.Create.NewDimension(active_view, dim_line_v, ref_arr_v, sel_dim_type)
                            created_dims.append(d)
                        except Exception:
                            pass

            # 2. Grout Tubes
            elif "grout tube" in fname_lower:
                tubes = []
                for inst in instances:
                    pt = inst.Location.Point if hasattr(inst.Location, 'Point') else None
                    if pt:
                        h_val = pt.DotProduct(view_right)
                        tubes.append((inst, h_val))
                tubes.sort(key=lambda item: item[1])

                ref_arr = ReferenceArray()
                ref_arr.Append(left_ref)
                has_tube_ref = False
                for inst, h in tubes:
                    refs = inst.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
                    if not refs:
                        refs = inst.GetReferences(FamilyInstanceReferenceType.CenterLeftRight)
                    if refs and len(refs) > 0:
                        ref_arr.Append(refs[0])
                        has_tube_ref = True
                ref_arr.Append(right_ref)

                if has_tube_ref:
                    v_pos = min_v - bottom_offset_mm * MM_TO_FEET
                    p1 = origin_proj + view_right * (min_h - 1.0) + view_up * (v_pos - origin_proj.DotProduct(view_up))
                    p2 = origin_proj + view_right * (max_h + 1.0) + view_up * (v_pos - origin_proj.DotProduct(view_up))
                    dim_line = Line.CreateBound(p1, p2)
                    try:
                        d = doc.Create.NewDimension(active_view, dim_line, ref_arr, sel_dim_type)
                        if d and d.References.Size > 2:
                            created_dims.append(d)
                            bottom_offset_mm += layer_spacing_mm
                        elif d:
                            doc.Delete(d.Id)
                    except Exception:
                        pass
                
                # --- DIM CHIỀU CAO GROUT TUBE ---
                if tubes:
                    first_tube = tubes[0][0]
                    top_ref_tube = get_horizontal_reference(first_tube, active_view, prefer_top=True)
                    if not top_ref_tube:
                        refs = first_tube.GetReferences(FamilyInstanceReferenceType.Top)
                        if refs: top_ref_tube = refs[0]
                    if top_ref_tube:
                        ref_arr_v = ReferenceArray()
                        ref_arr_v.Append(bottom_ref)  # Đáy tường
                        ref_arr_v.Append(top_ref_tube) # Đỉnh ống Grout
                        
                        h_pos = min_h - left_offset_mm * MM_TO_FEET
                        p1 = origin_proj + view_right * (h_pos - origin_proj.DotProduct(view_right)) + view_up * (min_v - 1.0)
                        p2 = origin_proj + view_right * (h_pos - origin_proj.DotProduct(view_right)) + view_up * (max_v + 1.0)
                        dim_line_v = Line.CreateBound(p1, p2)
                        try:
                            d = doc.Create.NewDimension(active_view, dim_line_v, ref_arr_v, sel_dim_type)
                            created_dims.append(d)
                        except Exception:
                            pass

            # 3. Ferrule with Bracing
            elif "ferrule" in fname_lower and "bracing" in fname_lower:
                ferrules = []
                for inst in instances:
                    pt = inst.Location.Point if hasattr(inst.Location, 'Point') else None
                    if pt:
                        h_val = pt.DotProduct(view_right)
                        v_val = pt.DotProduct(view_up)
                        ferrules.append((inst, h_val, v_val))
                ferrules.sort(key=lambda item: item[1])

                # A. Horizontal dim across ferrules
                ref_arr_h = ReferenceArray()
                ref_arr_h.Append(left_ref)
                avg_v = sum([item[2] for item in ferrules]) / float(len(ferrules))
                for inst, h, v in ferrules:
                    refs = inst.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
                    if refs and len(refs) > 0:
                        ref_arr_h.Append(refs[0])
                ref_arr_h.Append(right_ref)

                if ref_arr_h.Size >= 2:
                    dim_v = avg_v - 350.0 * MM_TO_FEET
                    p1 = origin_proj + view_right * (min_h - 1.0) + view_up * (dim_v - origin_proj.DotProduct(view_up))
                    p2 = origin_proj + view_right * (max_h + 1.0) + view_up * (dim_v - origin_proj.DotProduct(view_up))
                    dim_line_h = Line.CreateBound(p1, p2)
                    try:
                        d = doc.Create.NewDimension(active_view, dim_line_h, ref_arr_h, sel_dim_type)
                        created_dims.append(d)
                    except Exception:
                        pass

                # B. Vertical height dim from bottom of wall to ferrule
                if ferrules:
                    first_inst = ferrules[0][0]
                    fe_refs = first_inst.GetReferences(FamilyInstanceReferenceType.CenterLeftRight)
                    if not fe_refs:
                        fe_refs = first_inst.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
                    if fe_refs and len(fe_refs) > 0:
                        ref_arr_v = ReferenceArray()
                        ref_arr_v.Append(bottom_ref)
                        ref_arr_v.Append(fe_refs[0])

                        h_pos = min_h - (win.left_offset + layer_spacing_mm) * MM_TO_FEET
                        p1 = origin_proj + view_right * (h_pos - origin_proj.DotProduct(view_right)) + view_up * (min_v - 1.0)
                        p2 = origin_proj + view_right * (h_pos - origin_proj.DotProduct(view_right)) + view_up * (avg_v + 1.0)
                        dim_line_v = Line.CreateBound(p1, p2)
                        try:
                            d = doc.Create.NewDimension(active_view, dim_line_v, ref_arr_v, sel_dim_type)
                            created_dims.append(d)
                        except Exception:
                            pass

            # 4. Standard Ferrule (without bracing)
            elif "ferrule" in fname_lower:
                ferrules = []
                for inst in instances:
                    pt = inst.Location.Point if hasattr(inst.Location, 'Point') else None
                    if pt:
                        h_val = pt.DotProduct(view_right)
                        v_val = pt.DotProduct(view_up)
                        ferrules.append((inst, h_val, v_val))
                ferrules.sort(key=lambda item: item[1])

                if ferrules:
                    # Calculate average vertical position of ferrules for placing the dimension line
                    avg_v = sum([item[2] for item in ferrules]) / float(len(ferrules))
                    
                    # --- HORIZONTAL DIMENSION ---
                    dim_v = avg_v + (600.0 * MM_TO_FEET)
                    p1 = origin_proj + view_right * (min_h - 1.0) + view_up * (dim_v - origin_proj.DotProduct(view_up))
                    p2 = origin_proj + view_right * (max_h + 1.0) + view_up * (dim_v - origin_proj.DotProduct(view_up))
                    dim_line_h = Line.CreateBound(p1, p2)

                    ref_arr_h = ReferenceArray()
                    ref_arr_h.Append(left_ref)
                    has_ref = False
                    
                    for i, (inst, h, v) in enumerate(ferrules):
                        # Smart Geometric Reference extraction
                        ref = get_vertical_reference(inst, active_view)
                        if not ref:
                            # Fallback to predefined planes
                            refs = inst.GetReferences(FamilyInstanceReferenceType.CenterLeftRight)
                            if refs: ref = refs[0]
                            if not ref:
                                refs = inst.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
                                if refs: ref = refs[0]
                        if ref:
                            ref_arr_h.Append(ref)
                            has_ref = True
                            
                    ref_arr_h.Append(right_ref)

                    if has_ref and ref_arr_h.Size >= 3:
                        try:
                            d = doc.Create.NewDimension(active_view, dim_line_h, ref_arr_h, sel_dim_type)
                            created_dims.append(d)
                        except Exception:
                            pass

            # 4. Lifters (Top Lifters and Side Lifters)
            elif "lifter" in fname_lower:
                top_lifters = []
                side_lifters = []

                for inst in instances:
                    pt = inst.Location.Point if hasattr(inst.Location, 'Point') else None
                    if pt:
                        v_val = pt.DotProduct(view_up)
                        h_val = pt.DotProduct(view_right)
                        # Check if within 550mm of wall top
                        if (max_v - v_val) < 550.0 * MM_TO_FEET:
                            top_lifters.append((inst, h_val))
                        else:
                            side_lifters.append((inst, v_val))

                # Top Lifters Horizontal Dim
                if top_lifters:
                    top_lifters.sort(key=lambda item: item[1])
                    ref_arr_tl = ReferenceArray()
                    ref_arr_tl.Append(left_ref)
                    has_tl_ref = False
                    for inst, h in top_lifters:
                        refs = inst.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
                        if not refs:
                            refs = inst.GetReferences(FamilyInstanceReferenceType.CenterLeftRight)
                        if refs and len(refs) > 0:
                            ref_arr_tl.Append(refs[0])
                            has_tl_ref = True
                    ref_arr_tl.Append(right_ref)

                    if has_tl_ref:
                        v_pos = max_v + (win.top_offset + layer_spacing_mm) * MM_TO_FEET
                        p1 = origin_proj + view_right * (min_h - 1.0) + view_up * (v_pos - origin_proj.DotProduct(view_up))
                        p2 = origin_proj + view_right * (max_h + 1.0) + view_up * (v_pos - origin_proj.DotProduct(view_up))
                        dim_line = Line.CreateBound(p1, p2)
                        d = safe_create_dim(doc, active_view, dim_line, ref_arr_tl, sel_dim_type, is_overall=False)
                        if d:
                            created_dims.append(d)

                # Side Lifters Vertical Dim
                if side_lifters:
                    side_lifters.sort(key=lambda item: item[1])
                    ref_arr_sl = ReferenceArray()
                    ref_arr_sl.Append(bottom_ref)
                    for inst, v in side_lifters:
                        sl_ref = get_side_lifter_reference(inst, active_view)
                        if sl_ref:
                            ref_arr_sl.Append(sl_ref)
                    ref_arr_sl.Append(top_ref)

                    if ref_arr_sl.Size >= 2:
                        h_pos_sl = min_h - (win.left_offset + 2 * layer_spacing_mm) * MM_TO_FEET
                        p1 = origin_proj + view_right * (h_pos_sl - origin_proj.DotProduct(view_right)) + view_up * (min_v - 1.0)
                        p2 = origin_proj + view_right * (h_pos_sl - origin_proj.DotProduct(view_right)) + view_up * (max_v + 1.0)
                        dim_line = Line.CreateBound(p1, p2)
                        try:
                            d = doc.Create.NewDimension(active_view, dim_line, ref_arr_sl, sel_dim_type)
                            created_dims.append(d)
                        except Exception:
                            pass



            # 6. Generic Family Fallback
            else:
                gen_items = []
                for inst in instances:
                    pt = inst.Location.Point if hasattr(inst.Location, 'Point') else None
                    if pt:
                        h_val = pt.DotProduct(view_right)
                        gen_items.append((inst, h_val))
                gen_items.sort(key=lambda item: item[1])

                ref_arr_gen = ReferenceArray()
                ref_arr_gen.Append(left_ref)
                has_gen_ref = False
                for inst, h in gen_items:
                    refs = inst.GetReferences(FamilyInstanceReferenceType.CenterFrontBack)
                    if not refs:
                        refs = inst.GetReferences(FamilyInstanceReferenceType.CenterLeftRight)
                    if refs and len(refs) > 0:
                        ref_arr_gen.Append(refs[0])
                        has_gen_ref = True
                ref_arr_gen.Append(right_ref)

                if has_gen_ref:
                    v_pos = max_v + top_offset_mm * MM_TO_FEET
                    p1 = origin_proj + view_right * (min_h - 1.0) + view_up * (v_pos - origin_proj.DotProduct(view_up))
                    p2 = origin_proj + view_right * (max_h + 1.0) + view_up * (v_pos - origin_proj.DotProduct(view_up))
                    dim_line = Line.CreateBound(p1, p2)
                    d = safe_create_dim(doc, active_view, dim_line, ref_arr_gen, sel_dim_type, is_overall=False)
                    if d:
                        created_dims.append(d)
                        top_offset_mm += layer_spacing_mm

        # Overall Wall Dimensions (Width & Height)
        if win.include_overall:
            # Overall Width
            ref_arr_ow = ReferenceArray()
            ref_arr_ow.Append(left_ref)
            ref_arr_ow.Append(right_ref)
            v_pos = max_v + (win.top_offset + 2 * layer_spacing_mm) * MM_TO_FEET
            p1 = origin_proj + view_right * (min_h - 1.0) + view_up * (v_pos - origin_proj.DotProduct(view_up))
            p2 = origin_proj + view_right * (max_h + 1.0) + view_up * (v_pos - origin_proj.DotProduct(view_up))
            line_ow = Line.CreateBound(p1, p2)
            try:
                d = doc.Create.NewDimension(active_view, line_ow, ref_arr_ow, overall_dim_type)
                created_dims.append(d)
            except Exception:
                pass

            # Overall Height
            ref_arr_oh = ReferenceArray()
            ref_arr_oh.Append(bottom_ref)
            ref_arr_oh.Append(top_ref)
            h_pos = min_h - (win.left_offset + 3 * layer_spacing_mm) * MM_TO_FEET
            p1 = origin_proj + view_right * (h_pos - origin_proj.DotProduct(view_right)) + view_up * (min_v - 1.0)
            p2 = origin_proj + view_right * (h_pos - origin_proj.DotProduct(view_right)) + view_up * (max_v + 1.0)
            line_oh = Line.CreateBound(p1, p2)
            try:
                d = doc.Create.NewDimension(active_view, line_oh, ref_arr_oh, overall_dim_type)
                created_dims.append(d)
            except Exception:
                pass

        # Spot Elevations
        if win.spot_elev_top or win.spot_elev_bottom:
            # Move spot leader further left than overall dim (5.5 * layer_spacing_mm)
            spot_x_offset_ft = (win.left_offset + 5.5 * layer_spacing_mm) * MM_TO_FEET
            leader_ext_ft = 0.5 * layer_spacing_mm * MM_TO_FEET
            
            spot_bend_h = min_h - spot_x_offset_ft
            spot_end_h = spot_bend_h - leader_ext_ft
            
            # Top Spot
            if win.spot_elev_top and win.selected_spot_type_top:
                try:
                    pt_top = origin_proj + view_right * (min_h - origin_proj.DotProduct(view_right)) + view_up * (max_v - origin_proj.DotProduct(view_up))
                    bend_top = origin_proj + view_right * (spot_bend_h - origin_proj.DotProduct(view_right)) + view_up * (max_v - origin_proj.DotProduct(view_up))
                    end_top = origin_proj + view_right * (spot_end_h - origin_proj.DotProduct(view_right)) + view_up * (max_v - origin_proj.DotProduct(view_up))
                    
                    s1 = doc.Create.NewSpotElevation(active_view, top_ref, pt_top, bend_top, end_top, pt_top, True)
                    if s1:
                        s1.ChangeTypeId(win.selected_spot_type_top.Id)
                except Exception:
                    pass
                
            # Bottom Spot
            if win.spot_elev_bottom and win.selected_spot_type_bottom:
                try:
                    pt_bot = origin_proj + view_right * (min_h - origin_proj.DotProduct(view_right)) + view_up * (min_v - origin_proj.DotProduct(view_up))
                    bend_bot = origin_proj + view_right * (spot_bend_h - origin_proj.DotProduct(view_right)) + view_up * (min_v - origin_proj.DotProduct(view_up))
                    end_bot = origin_proj + view_right * (spot_end_h - origin_proj.DotProduct(view_right)) + view_up * (min_v - origin_proj.DotProduct(view_up))
                    
                    s2 = doc.Create.NewSpotElevation(active_view, bottom_ref, pt_bot, bend_bot, end_bot, pt_bot, True)
                    if s2:
                        s2.ChangeTypeId(win.selected_spot_type_bottom.Id)
                except Exception:
                    pass

    if created_dims:
        forms.alert("Successfully created {} dimension chains.".format(len(created_dims)), title="Success")
    else:
        forms.alert("No dimensions could be created. Please check view and selection.", title="Notice", warn_icon=True)


if __name__ == '__main__':
    main()
