# -*- coding: utf-8 -*-
"""
TKTools | DimFoundation
====================
Auto-dimensions Structural Foundations (with or without lean concrete) relative to Grids.

X-direction (horizontal dim lines, placed BELOW foundation):
  DIM-X Inner: Center Grid → Main Foundation Faces (e.g. 625 | 625)
  DIM-X Outer: Lean Edge → Main Edge → Main Edge → Lean Edge (e.g. 100 | 1250 | 100) OR Total Dim (1250)

Y-direction (vertical dim lines, placed LEFT of foundation):
  DIM-Y Inner: Center Grid → Main Foundation Faces (e.g. 625 | 625)
  DIM-Y Outer: Lean Edge → Main Edge → Main Edge → Lean Edge (e.g. 100 | 1250 | 100) OR Total Dim (1250)
"""

__title__  = "DimFoundation"
__author__ = "Hai To"

import clr
clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")

from Autodesk.Revit.DB import (
    BuiltInCategory,
    ElementId,
    GeometryInstance,
    Line,
    Options,
    PlanarFace,
    Reference,
    ReferenceArray,
    Solid,
    ViewType,
    XYZ,
)
from Autodesk.Revit.Exceptions import OperationCanceledException

from pyrevit import forms, revit, script

# ──────────────────────────────────────────────────────────────────────────────
# GLOBALS & SETUP
# ──────────────────────────────────────────────────────────────────────────────
doc    = revit.doc
uidoc  = revit.uidoc
output = script.get_output()

TOLERANCE = 1e-5   
BUFFER_FT = 1.0    # extra length added to dimension lines

_FND_EID   = ElementId(BuiltInCategory.OST_StructuralFoundation)
_GRIDS_EID = ElementId(BuiltInCategory.OST_Grids)

def _is_fnd(e):
    try:
        return e.Category is not None and e.Category.Id == _FND_EID
    except Exception:
        return False

def _is_grid(e):
    try:
        return e.Category is not None and e.Category.Id == _GRIDS_EID
    except Exception:
        return False

# ══════════════════════════════════════════════════════════════════════════════
# STEP 1 – VIEW VALIDATION
# ══════════════════════════════════════════════════════════════════════════════
active_view = doc.ActiveView

if active_view.ViewType not in (ViewType.FloorPlan, ViewType.EngineeringPlan):
    forms.alert("Vui lòng chạy tool trên mặt bằng (Plan View).", exitscript=True)

try:
    VIEW_Z = active_view.GenLevel.ProjectElevation
except Exception:
    VIEW_Z = active_view.Origin.Z

# ==========================================
# GIAO DIỆN WPF UI
# ==========================================
import sys
import os
dim_panel_dir = os.path.dirname(os.path.abspath(__file__))
while dim_panel_dir and not dim_panel_dir.lower().endswith('.panel'):
    parent = os.path.dirname(dim_panel_dir)
    if parent == dim_panel_dir:
        break
    dim_panel_dir = parent
shared_dir = os.path.join(dim_panel_dir, 'shared_ui')
if shared_dir not in sys.path:
    sys.path.append(shared_dir)
from dim_view import DimView

from Autodesk.Revit import DB
try:
    dim_types = list(DB.FilteredElementCollector(doc).OfClass(DB.DimensionType).ToElements())
    linear_dim_types = [dt for dt in dim_types if dt.StyleType == DB.DimensionStyleType.Linear]
    pass

    xaml_file = os.path.join(shared_dir, 'dim_ui.xaml')
    ui = DimView(xaml_file, linear_dim_types)
    ui.show_dialog()

    if not ui.is_start:
        script.exit()

    GLOBAL_DIM_TYPE = ui.selected_dim_type
    OFFSET_FT = ui.offset_mm / 304.8
except Exception as e:
    forms.alert("Lỗi khởi tạo UI: " + str(e), exitscript=True)

# ══════════════════════════════════════════════════════════════════════════════
# STEP 2 – SELECTION
# ══════════════════════════════════════════════════════════════════════════════
try:
    selected = list(uidoc.Selection.PickElementsByRectangle(
        "Quét chọn Móng (Foundation) + Trục (Grids)  →  Nhấn Finish"
    ))
except OperationCanceledException:
    script.exit()
except Exception as ex:
    forms.alert("Lỗi chọn đối tượng:\n{}".format(ex), exitscript=True)

foundations = [e for e in selected if _is_fnd(e)]
grids       = [e for e in selected if _is_grid(e)]

if not foundations:
    forms.alert("Không tìm thấy Móng (Structural Foundation) trong vùng chọn.", exitscript=True)
if not grids:
    forms.alert("Không tìm thấy Trục (Grids) trong vùng chọn.", exitscript=True)

# ══════════════════════════════════════════════════════════════════════════════
# STEP 4 – GRID PROCESSING
# ══════════════════════════════════════════════════════════════════════════════
vertical_grids   = []   
horizontal_grids = []   

for g in grids:
    c = g.Curve
    d = (c.GetEndPoint(1) - c.GetEndPoint(0)).Normalize()
    if abs(d.Y) >= abs(d.X):
        vertical_grids.append(g)
    else:
        horizontal_grids.append(g)

def _gx(g): return g.Curve.GetEndPoint(0).X
def _gy(g): return g.Curve.GetEndPoint(0).Y

def _grid_ref(g):
    try:
        ref = g.GetReference()
        if ref: return ref
    except Exception:
        pass
    try: return Reference(g)
    except Exception: return None

# ══════════════════════════════════════════════════════════════════════════════
# STEP 5 – GEOMETRY EXTRACTION (FIXED FOR ALL FAMILY TYPES)
# ══════════════════════════════════════════════════════════════════════════════
def get_foundation_face_refs(fnd):
    x_faces = {} 
    y_faces = {} 

    def _process_solid(solid, transform=None):
        if solid.Volume < TOLERANCE: return
        for face in solid.Faces:
            if not isinstance(face, PlanarFace): continue
            
            orig_ref = face.Reference
            if not orig_ref: continue
            
            # Tính toán hướng mặt phẳng và điểm gốc theo hệ tọa độ tổng (Global)
            if transform:
                n = transform.OfVector(face.FaceNormal).Normalize()
                pt = transform.OfPoint(face.Origin)
                
                # SỬA LỖI: Tạo chuỗi Stable Representation bền vững kết nối từ Symbol sang Instance
                try:
                    stable_repr = orig_ref.ConvertToStableRepresentation(doc)
                    instance_repr = "{}:0:INSTANCE:{}".format(fnd.UniqueId, stable_repr)
                    ref = Reference.ParseFromStableRepresentation(doc, instance_repr)
                except Exception:
                    ref = orig_ref
            else:
                n = face.FaceNormal.Normalize()
                pt = face.Origin
                ref = orig_ref
            
            nx, ny, nz = round(n.X, 4), round(n.Y, 4), round(n.Z, 4)
            if abs(nz) > 0.5: continue  # Bỏ qua mặt phẳng ngang nằm ngang (Top/Bottom)
            
            area = face.Area
            
            # X-Faces: Mặt đứng vuông góc trục X
            if abs(nx) > 0.9:
                x_val = round(pt.X, 3)
                if x_val not in x_faces or area > x_faces[x_val][1]:
                    x_faces[x_val] = (ref, area)
            
            # Y-Faces: Mặt đứng vuông góc trục Y
            elif abs(ny) > 0.9:
                y_val = round(pt.Y, 3)
                if y_val not in y_faces or area > y_faces[y_val][1]:
                    y_faces[y_val] = (ref, area)

    def _parse_geometry(geom_element):
        for obj in geom_element:
            if isinstance(obj, Solid):
                _process_solid(obj)
            elif isinstance(obj, GeometryInstance):
                # SỬA LỖI: Sử dụng GetSymbolGeometry() thay vì GetInstanceGeometry()
                # để đảm bảo Face luôn mang Reference hợp lệ, không bị trả về None
                symbol_geom = obj.GetSymbolGeometry()
                for sub in symbol_geom:
                    if isinstance(sub, Solid):
                        _process_solid(sub, obj.Transform)

    # BƯỚC 1: Quét hình học theo thiết lập View hiện hành
    opt = Options()
    opt.ComputeReferences = True
    opt.IncludeNonVisibleObjects = False
    opt.View = active_view

    geom = fnd.get_Geometry(opt)
    if geom:
        _parse_geometry(geom)

    # BƯỚC 2 (FALLBACK): Nếu móng bị ẩn khối 3D trên Plan View (chỉ hiện nét ẩn 2D),
    # ép Revit mở rộng tìm kiếm không phụ thuộc View để bóc tách khối Solid 3D gốc.
    if not x_faces and not y_faces:
        opt_fallback = Options()
        opt_fallback.ComputeReferences = True
        opt_fallback.IncludeNonVisibleObjects = True
        geom_fallback = fnd.get_Geometry(opt_fallback)
        if geom_fallback:
            _parse_geometry(geom_fallback)

    x_data = [(k, x_faces[k][0]) for k in sorted(x_faces.keys())]
    y_data = [(k, y_faces[k][0]) for k in sorted(y_faces.keys())]
    
    return x_data, y_data

# ══════════════════════════════════════════════════════════════════════════════
# STEP 6 – DIMENSION CREATION LOGIC
# ══════════════════════════════════════════════════════════════════════════════
def _h_line(x_start, x_end, y_pos):
    return Line.CreateBound(XYZ(x_start, y_pos, VIEW_Z), XYZ(x_end, y_pos, VIEW_Z))

def _v_line(x_pos, y_start, y_end):
    return Line.CreateBound(XYZ(x_pos, y_start, VIEW_Z), XYZ(x_pos, y_end, VIEW_Z))

def _make_dim(line, refs):
    if not line or len(refs) < 2: return None
    ra = ReferenceArray()
    for r in refs: ra.Append(r)
    try:
        if GLOBAL_DIM_TYPE:
            return doc.Create.NewDimension(active_view, line, ra, GLOBAL_DIM_TYPE)
        else:
            return doc.Create.NewDimension(active_view, line, ra)
    except Exception:
        return None

def _process_foundation(fnd):
    created = 0

    bbox = fnd.get_BoundingBox(active_view) or fnd.get_BoundingBox(None)
    if not bbox: return 0

    mn_x, mx_x = bbox.Min.X, bbox.Max.X
    mn_y, mx_y = bbox.Min.Y, bbox.Max.Y

    x_data, y_data = get_foundation_face_refs(fnd)

    # Tìm trục gần nhất cắt qua BoundingBox
    x_grid, x_grid_ref = None, None
    for g in vertical_grids:
        gx = _gx(g)
        if mn_x - TOLERANCE <= gx <= mx_x + TOLERANCE:
            x_grid, x_grid_ref = g, _grid_ref(g)
            break

    y_grid, y_grid_ref = None, None
    for g in horizontal_grids:
        gy = _gy(g)
        if mn_y - TOLERANCE <= gy <= mx_y + TOLERANCE:
            y_grid, y_grid_ref = g, _grid_ref(g)
            break

    # ══════════════════════════════════════════════════════════════
    # X-DIRECTION (Horizontal Dims placed BELOW the foundation)
    # ══════════════════════════════════════════════════════════════
    if len(x_data) >= 2:
        if len(x_data) >= 4:
            oL, iL, iR, oR = x_data[0], x_data[1], x_data[-2], x_data[-1]
            outer_refs_data = [oL, iL, iR, oR]
        else: 
            iL, iR = x_data[0], x_data[-1]
            outer_refs_data = [iL, iR] 

        # Inner Dims
        inner_refs_data = [iL, iR]
        if x_grid_ref:
            gx = _gx(x_grid)
            if iL[0] + TOLERANCE < gx < iR[0] - TOLERANCE:
                inner_refs_data.append((gx, x_grid_ref))
        
        inner_refs_data.sort(key=lambda t: t[0])
        inner_refs = [t[1] for t in inner_refs_data]
        
        if outer_refs_data:
            outer_refs_data.sort(key=lambda t: t[0])
            outer_refs = [t[1] for t in outer_refs_data]
        else:
            outer_refs = None

        if getattr(ui, 'is_bottom', True):
            y_inner = mn_y - OFFSET_FT
            line_in = _h_line(mn_x - BUFFER_FT, mx_x + BUFFER_FT, y_inner)
            if _make_dim(line_in, inner_refs): created += 1

            if outer_refs:
                y_outer = mn_y - 2.0 * OFFSET_FT
                line_out = _h_line(mn_x - BUFFER_FT, mx_x + BUFFER_FT, y_outer)
                if _make_dim(line_out, outer_refs): created += 1
                
        if getattr(ui, 'is_top', False):
            y_inner = mx_y + OFFSET_FT
            line_in = _h_line(mn_x - BUFFER_FT, mx_x + BUFFER_FT, y_inner)
            if _make_dim(line_in, inner_refs): created += 1

            if outer_refs:
                y_outer = mx_y + 2.0 * OFFSET_FT
                line_out = _h_line(mn_x - BUFFER_FT, mx_x + BUFFER_FT, y_outer)
                if _make_dim(line_out, outer_refs): created += 1

    # ══════════════════════════════════════════════════════════════
    # Y-DIRECTION (Vertical Dims placed to the LEFT of the foundation)
    # ══════════════════════════════════════════════════════════════
    if len(y_data) >= 2:
        if len(y_data) >= 4:
            oB, iB, iT, oT = y_data[0], y_data[1], y_data[-2], y_data[-1]
            outer_refs_data = [oB, iB, iT, oT]
        else:
            iB, iT = y_data[0], y_data[-1]
            outer_refs_data = [iB, iT] 

        # Inner Dims
        inner_refs_data = [iB, iT]
        if y_grid_ref:
            gy = _gy(y_grid)
            if iB[0] + TOLERANCE < gy < iT[0] - TOLERANCE:
                inner_refs_data.append((gy, y_grid_ref))
                
        inner_refs_data.sort(key=lambda t: t[0])
        inner_refs = [t[1] for t in inner_refs_data]
        
        if outer_refs_data:
            outer_refs_data.sort(key=lambda t: t[0])
            outer_refs = [t[1] for t in outer_refs_data]
        else:
            outer_refs = None
            
        if getattr(ui, 'is_left', True):
            x_inner = mn_x - OFFSET_FT
            line_in = _v_line(x_inner, mn_y - BUFFER_FT, mx_y + BUFFER_FT)
            if _make_dim(line_in, inner_refs): created += 1
            if outer_refs:
                x_outer = mn_x - 2.0 * OFFSET_FT
                line_out = _v_line(x_outer, mn_y - BUFFER_FT, mx_y + BUFFER_FT)
                if _make_dim(line_out, outer_refs): created += 1
                
        if getattr(ui, 'is_right', False):
            x_inner = mx_x + OFFSET_FT
            line_in = _v_line(x_inner, mn_y - BUFFER_FT, mx_y + BUFFER_FT)
            if _make_dim(line_in, inner_refs): created += 1
            if outer_refs:
                x_outer = mx_x + 2.0 * OFFSET_FT
                line_out = _v_line(x_outer, mn_y - BUFFER_FT, mx_y + BUFFER_FT)
                if _make_dim(line_out, outer_refs): created += 1

    return created

# ══════════════════════════════════════════════════════════════════════════════
# MAIN EXECUTION
# ══════════════════════════════════════════════════════════════════════════════
total_dims = 0
failed_ids = []

with revit.Transaction("TKTools - Dim Foundation"):
    for fnd in foundations:
        try:
            total_dims += _process_foundation(fnd)
        except Exception as ex:
            failed_ids.append(fnd.Id.Value)

output.print_md("---")
output.print_md("## ✅ DimFoundation — Complete (Robust Fixed Version)")
output.print_md("| Item | Count |")
output.print_md("| --- | --- |")
output.print_md("| Móng đã xử lý | **{}** |".format(len(foundations)))
output.print_md("| Dim đã tạo | **{}** |".format(total_dims))
if failed_ids:
    output.print_md("| ❌ Móng lỗi (ID) | {} |".format(", ".join(str(i) for i in failed_ids)))
output.print_md("---")