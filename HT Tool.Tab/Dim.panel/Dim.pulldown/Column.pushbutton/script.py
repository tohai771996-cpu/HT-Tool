# -*- coding: utf-8 -*-
"""
TKTools | DimColumn (1 Single Dim per Direction)
================================================
Auto-dimensions Structural Columns relative to Grid lines in a Plan View with 1 single continuous dimension line per direction (X and Y).
"""

__title__  = "DimColumn\n1 Dim Per Axis"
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

doc    = revit.doc
uidoc  = revit.uidoc
output = script.get_output()

TOLERANCE = 1e-5
BUFFER_FT = 0.5

_COLS_EID  = ElementId(BuiltInCategory.OST_StructuralColumns)
_GRIDS_EID = ElementId(BuiltInCategory.OST_Grids)

def _is_col(e):
    try:
        return e.Category is not None and e.Category.Id == _COLS_EID
    except Exception:
        return False

def _is_grid(e):
    try:
        return e.Category is not None and e.Category.Id == _GRIDS_EID
    except Exception:
        return False

active_view = doc.ActiveView
if active_view.ViewType not in (ViewType.FloorPlan, ViewType.EngineeringPlan):
    forms.alert(
        "Công cụ này chỉ hỗ trợ trên góc nhìn Mặt bằng.\nVui lòng thử lại.",
        exitscript=True,
    )

try:
    VIEW_Z = active_view.GenLevel.ProjectElevation
except Exception:
    VIEW_Z = active_view.Origin.Z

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
    
    xaml_file = os.path.join(shared_dir, 'dim_ui.xaml')
    ui = DimView(xaml_file, linear_dim_types)
    ui.show_dialog()

    if not ui.is_start:
        script.exit()

    GLOBAL_DIM_TYPE = ui.selected_dim_type
    OFFSET_FT = ui.offset_mm / 304.8
except Exception as e:
    forms.alert("Lỗi khởi tạo UI: " + str(e), exitscript=True)

try:
    selected = list(uidoc.Selection.PickElementsByRectangle(
        "Quét chọn Cột + Grid → Nhấn Finish"
    ))
except OperationCanceledException:
    script.exit()

columns = [e for e in selected if _is_col(e)]
grids   = [e for e in selected if _is_grid(e)]

if not columns or not grids:
    forms.alert("Vui lòng quét chọn cả Cột và Lưới trục (Grid).", exitscript=True)

right_dir = active_view.RightDirection
up_dir = active_view.UpDirection

vertical_grids   = []
horizontal_grids = []

for g in grids:
    c = g.Curve
    if not isinstance(c, Line): continue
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
        if ref is not None: return ref
    except Exception: pass
    try: return Reference(g)
    except Exception: return None

def get_column_face_refs(col):
    best = {
        "left"  : [None, -1.0],
        "right" : [None, -1.0],
        "bottom": [None, -1.0],
        "top"   : [None, -1.0],
    }

    def _classify_face(face, transform=None):
        try:
            orig_ref = face.Reference
            if orig_ref is None: return
            
            n = face.FaceNormal
            if transform:
                n = transform.OfVector(n).Normalize()
                
            nx, ny, nz = round(n.X, 5), round(n.Y, 5), round(n.Z, 5)
            if abs(nz) > 0.5: return

            if abs(nx) >= abs(ny):
                key = "left" if nx < 0.0 else "right"
            else:
                key = "bottom" if ny < 0.0 else "top"

            if transform:
                try:
                    stable_repr = orig_ref.ConvertToStableRepresentation(doc)
                    instance_repr = "{}:0:INSTANCE:{}".format(col.UniqueId, stable_repr)
                    ref = Reference.ParseFromStableRepresentation(doc, instance_repr)
                except Exception:
                    ref = orig_ref
            else:
                ref = orig_ref

            area = face.Area
            if area > best[key][1]:
                best[key] = [ref, area]
        except Exception:
            pass

    def _parse_geom(geom_elements):
        for obj in geom_elements:
            if isinstance(obj, Solid):
                if obj.Volume > TOLERANCE:
                    for face in obj.Faces:
                        if isinstance(face, PlanarFace):
                            _classify_face(face)
            elif isinstance(obj, GeometryInstance):
                sym_geom = obj.GetSymbolGeometry()
                for sub in sym_geom:
                    if isinstance(sub, Solid) and sub.Volume > TOLERANCE:
                        for face in sub.Faces:
                            if isinstance(face, PlanarFace):
                                _classify_face(face, obj.Transform)

    opt = Options()
    opt.ComputeReferences = True
    opt.IncludeNonVisibleObjects = False
    opt.View = active_view
    geom = col.get_Geometry(opt)
    if geom:
        _parse_geom(geom)
    
    if not any(best[k][0] for k in best):
        opt_fallback = Options()
        opt_fallback.ComputeReferences = True
        opt_fallback.IncludeNonVisibleObjects = True
        geom_fallback = col.get_Geometry(opt_fallback)
        if geom_fallback:
            _parse_geom(geom_fallback)

    return {k: v[0] for k, v in best.items()}

def _process_column(col):
    col_id  = col.Id.Value if hasattr(col.Id, 'Value') else col.Id.IntegerValue
    created = 0

    bbox = col.get_BoundingBox(active_view) or col.get_BoundingBox(None)
    if bbox is None:
        return 0

    mn_x, mx_x = bbox.Min.X, bbox.Max.X
    mn_y, mx_y = bbox.Min.Y, bbox.Max.Y

    faces      = get_column_face_refs(col)
    left_ref   = faces.get("left")
    right_ref  = faces.get("right")
    bottom_ref = faces.get("bottom")
    top_ref    = faces.get("top")

    cx = (mn_x + mx_x) / 2.0
    cy = (mn_y + mx_y) / 2.0

    # ----------------------------------------------------
    # PHƯƠNG NGANG X: 1 ĐƯỜNG DIM CHUỖI DUY NHẤT
    # ----------------------------------------------------
    if left_ref and right_ref and vertical_grids:
        x_items = [(mn_x, left_ref), (mx_x, right_ref)]

        v_sorted = sorted(vertical_grids, key=lambda g: _gx(g))
        g_left = None
        for g in reversed(v_sorted):
            if _gx(g) <= mn_x + 0.05:
                g_left = g
                break
        if not g_left and v_sorted: g_left = v_sorted[0]

        g_right = None
        for g in v_sorted:
            if _gx(g) >= mx_x - 0.05:
                g_right = g
                break
        if not g_right and v_sorted: g_right = v_sorted[-1]

        if g_left and _grid_ref(g_left):
            x_items.append((_gx(g_left), _grid_ref(g_left)))
        if g_right and g_right != g_left and _grid_ref(g_right):
            x_items.append((_gx(g_right), _grid_ref(g_right)))

        x_items.sort(key=lambda item: item[0])

        ra_x = ReferenceArray()
        added_x = []
        for p_val, r in x_items:
            if not any(abs(p_val - ex) < 0.001 for ex in added_x):
                ra_x.Append(r)
                added_x.append(p_val)

        if ra_x.Size >= 2:
            y_pos = mx_y + (OFFSET_FT if getattr(ui, 'is_top', True) else -OFFSET_FT)
            dim_line_x = Line.CreateBound(XYZ(x_items[0][0] - 1.0, y_pos, VIEW_Z), XYZ(x_items[-1][0] + 1.0, y_pos, VIEW_Z))
            try:
                (doc.Create.NewDimension(active_view, dim_line_x, ra_x, GLOBAL_DIM_TYPE) if GLOBAL_DIM_TYPE else doc.Create.NewDimension(active_view, dim_line_x, ra_x))
                created += 1
            except Exception: pass

    # ----------------------------------------------------
    # PHƯƠNG DỌC Y: 1 ĐƯỜNG DIM CHUỖI DUY NHẤT
    # ----------------------------------------------------
    if bottom_ref and top_ref and horizontal_grids:
        y_items = [(mn_y, bottom_ref), (mx_y, top_ref)]

        h_sorted = sorted(horizontal_grids, key=lambda g: _gy(g))
        g_bot = None
        for g in reversed(h_sorted):
            if _gy(g) <= mn_y + 0.05:
                g_bot = g
                break
        if not g_bot and h_sorted: g_bot = h_sorted[0]

        g_top = None
        for g in h_sorted:
            if _gy(g) >= mx_y - 0.05:
                g_top = g
                break
        if not g_top and h_sorted: g_top = h_sorted[-1]

        if g_bot and _grid_ref(g_bot):
            y_items.append((_gy(g_bot), _grid_ref(g_bot)))
        if g_top and g_top != g_bot and _grid_ref(g_top):
            y_items.append((_gy(g_top), _grid_ref(g_top)))

        y_items.sort(key=lambda item: item[0])

        ra_y = ReferenceArray()
        added_y = []
        for p_val, r in y_items:
            if not any(abs(p_val - ex) < 0.001 for ex in added_y):
                ra_y.Append(r)
                added_y.append(p_val)

        if ra_y.Size >= 2:
            x_pos = mx_x + (OFFSET_FT if getattr(ui, 'is_right', True) else -OFFSET_FT)
            dim_line_y = Line.CreateBound(XYZ(x_pos, y_items[0][0] - 1.0, VIEW_Z), XYZ(x_pos, y_items[-1][0] + 1.0, VIEW_Z))
            try:
                (doc.Create.NewDimension(active_view, dim_line_y, ra_y, GLOBAL_DIM_TYPE) if GLOBAL_DIM_TYPE else doc.Create.NewDimension(active_view, dim_line_y, ra_y))
                created += 1
            except Exception: pass

    return created

total_dims  = 0
failed_cols = []

with revit.Transaction("TKTools – Single Chain Dim Columns"):
    for col in columns:
        try:
            total_dims += _process_column(col)
        except Exception as ex:
            cid = col.Id.Value if hasattr(col.Id, 'Value') else col.Id.IntegerValue
            failed_cols.append(cid)

output.print_md("---")
output.print_md("## ✅ Auto Single Chain Dim Columns (1 Đường Dim duy nhất cho mỗi phương)")
output.print_md("* Số Cột xử lý: **{}**".format(len(columns)))
output.print_md("* Số Dim tạo thành công: **{}**".format(total_dims))