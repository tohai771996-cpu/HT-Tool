# -*- coding: utf-8 -*-
"""
TKTools | DimWall to Grids (Single Continuous Chain per Direction)
===================================================================
Tự động đánh kích thước (Dim) Tường: Mỗi phương (Ngang X, Dọc Y) tạo ĐÚNG 1 ĐƯỜNG DIM CHUỖI DUY NHẤT nối từ Grid 1 -> Mặt 1 -> Mặt 2 -> Grid 2.
"""

__title__  = "DimWall\n1 Dim Per Axis"
__author__ = "Hai To"

import clr
clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")

from Autodesk.Revit.DB import (
    BuiltInCategory, ElementId, GeometryInstance, Grid, Line,
    Options, PlanarFace, Reference, ReferenceArray, Solid,
    ViewType, XYZ
)
from Autodesk.Revit.Exceptions import OperationCanceledException
from pyrevit import forms, revit, script

doc    = revit.doc
uidoc  = revit.uidoc
output = script.get_output()

TOLERANCE = 1e-5
_WALLS_EID = ElementId(BuiltInCategory.OST_Walls)
MIN_THICKNESS_MM = 30.0 

def _is_wall(e):
    try: 
        return e.Category is not None and e.Category.Id == _WALLS_EID
    except: 
        return False

# BƯỚC 1 – KIỂM TRA VIEW HIỆN HÀNH
active_view = doc.ActiveView
if active_view.ViewType not in (ViewType.FloorPlan, ViewType.EngineeringPlan):
    forms.alert(
        "Công cụ này chỉ hỗ trợ trên góc nhìn Mặt bằng.\nVui lòng thử lại.", 
        exitscript=True
    )

try: 
    VIEW_Z = active_view.GenLevel.ProjectElevation
except: 
    VIEW_Z = active_view.Origin.Z

# GIAO DIỆN WPF UI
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

# BƯỚC 2 – QUÉT CHỌN VÀ LỌC TƯỜNG & GRID
try:
    prompt_msg = "Quét chọn Tường và Grid → Nhấn Finish"
    selected = list(uidoc.Selection.PickElementsByRectangle(prompt_msg))
except OperationCanceledException:
    script.exit()

walls = [e for e in selected if _is_wall(e)]
grids = [e for e in selected if isinstance(e, Grid)]

if not walls:
    forms.alert("Không tìm thấy Tường trong vùng quét!", exitscript=True)
if not grids:
    forms.alert("Không tìm thấy Lưới trục (Grid) trong vùng quét!", exitscript=True)

# HÀM PHÂN LOẠI 4 MẶT TƯỜNG (TOP, BOTTOM, LEFT, RIGHT) THEO HỆ TỌA ĐỘ VIEW
def get_wall_faces_in_view(wall, active_view):
    right_dir = active_view.RightDirection  # Vector X trong View
    up_dir = active_view.UpDirection        # Vector Y trong View

    opt = Options()
    opt.ComputeReferences = True
    opt.IncludeNonVisibleObjects = False
    opt.View = active_view

    best = {
        "top":    [None, -1.0, None], # [Reference, Area, CenterPoint]
        "bottom": [None, -1.0, None],
        "left":   [None, -1.0, None],
        "right":  [None, -1.0, None]
    }

    def _process_solid(solid):
        if solid.Volume < TOLERANCE: return
        for face in solid.Faces:
            if not isinstance(face, PlanarFace): continue
            ref = face.Reference
            if ref is None: continue
            
            normal = face.FaceNormal
            if abs(normal.Z) > 0.5: continue  # Bỏ qua mặt nằm ngang

            dot_right = normal.DotProduct(right_dir)
            dot_up = normal.DotProduct(up_dir)

            loc = getattr(wall, "Location", None)
            loc_c = loc.Curve if (loc and hasattr(loc, "Curve")) else None
            center_pt = face.Origin if hasattr(face, 'Origin') else (loc_c.Evaluate(0.5, True) if loc_c else active_view.Origin)

            if dot_up > 0.5 and face.Area > best["top"][1]:
                best["top"] = [ref, face.Area, center_pt]
            elif dot_up < -0.5 and face.Area > best["bottom"][1]:
                best["bottom"] = [ref, face.Area, center_pt]

            if dot_right > 0.5 and face.Area > best["right"][1]:
                best["right"] = [ref, face.Area, center_pt]
            elif dot_right < -0.5 and face.Area > best["left"][1]:
                best["left"] = [ref, face.Area, center_pt]

    geom = wall.get_Geometry(opt)
    if geom:
        for obj in geom:
            if isinstance(obj, Solid): 
                _process_solid(obj)
            elif isinstance(obj, GeometryInstance):
                for sub in obj.GetInstanceGeometry():
                    if isinstance(sub, Solid): 
                        _process_solid(sub)

    return {k: v[0] for k, v in best.items()}, {k: v[2] for k, v in best.items()}

# BƯỚC 3 – PHÂN LOẠI LƯỚI TRỤC (GRID DỌC & GRID NGANG)
right_dir = active_view.RightDirection
up_dir = active_view.UpDirection

vert_grids = []   # Trục dọc (chạy dọc Y, phân bố theo X)
horiz_grids = []  # Trục ngang (chạy ngang X, phân bố theo Y)

for g in grids:
    c = g.Curve
    if not isinstance(c, Line): continue
    g_dir = (c.GetEndPoint(1) - c.GetEndPoint(0)).Normalize()
    if abs(g_dir.DotProduct(up_dir)) > 0.7:
        vert_grids.append(g)
    elif abs(g_dir.DotProduct(right_dir)) > 0.7:
        horiz_grids.append(g)

# BƯỚC 4 – THỰC THI DIM 1 ĐƯỜNG DUY NHẤT CHO MỖI PHƯƠNG (NGANG X & DỌC Y)
dims_created = 0
failed_walls = []
skipped_by_thickness = 0

with revit.Transaction("Auto Dim Wall Single Chain per Direction"):
    for wall in walls:
        w_id = wall.Id.Value if hasattr(wall.Id, 'Value') else wall.Id.IntegerValue
        try:
            # 1. KIỂM TRA CHIỀU DÀY TƯỜNG
            wall_type = doc.GetElement(wall.GetTypeId())
            thickness_mm = wall_type.Width * 304.8
            if thickness_mm < MIN_THICKNESS_MM:
                skipped_by_thickness += 1
                failed_walls.append((w_id, "Tường dày {:.1f}mm (< {}mm)".format(thickness_mm, MIN_THICKNESS_MM)))
                continue

            # 2. LẤY 4 MẶT TƯỜNG & ĐIỂM TRUNG TÂM
            faces, face_pts = get_wall_faces_in_view(wall, active_view)
            
            top_ref, bottom_ref = faces.get("top"), faces.get("bottom")
            left_ref, right_ref = faces.get("left"), faces.get("right")

            top_pt, bottom_pt = face_pts.get("top"), face_pts.get("bottom")
            left_pt, right_pt = face_pts.get("left"), face_pts.get("right")

            loc = getattr(wall, "Location", None)
            loc_curve = loc.Curve if (loc and hasattr(loc, "Curve")) else None
            mid_pt = loc_curve.Evaluate(0.5, True) if loc_curve else active_view.Origin
            pt_center = XYZ(mid_pt.X, mid_pt.Y, VIEW_Z)

            # ----------------------------------------------------
            # PHƯƠNG NGANG X: 1 ĐƯỜNG DIM CHUỖI DUY NHẤT
            # (Grid Trái -> Mặt Trái -> Mặt Phải -> Grid Phải)
            # ----------------------------------------------------
            if left_ref and right_ref and vert_grids:
                x_items = []
                x_left_val = left_pt.DotProduct(right_dir) if left_pt else pt_center.DotProduct(right_dir) - (thickness_mm / 609.6)
                x_right_val = right_pt.DotProduct(right_dir) if right_pt else pt_center.DotProduct(right_dir) + (thickness_mm / 609.6)

                x_items.append((x_left_val, left_ref))
                x_items.append((x_right_val, right_ref))

                # Tìm Grid Dọc bên Trái & Phải
                v_grids_sorted = sorted(vert_grids, key=lambda g: g.Curve.GetEndPoint(0).DotProduct(right_dir))
                
                # Trục Dọc bên Trái gần nhất
                g_left = None
                for g in reversed(v_grids_sorted):
                    if g.Curve.GetEndPoint(0).DotProduct(right_dir) <= x_left_val + 0.05:
                        g_left = g
                        break
                if not g_left and v_grids_sorted:
                    g_left = v_grids_sorted[0]

                # Trục Dọc bên Phải gần nhất
                g_right = None
                for g in v_grids_sorted:
                    if g.Curve.GetEndPoint(0).DotProduct(right_dir) >= x_right_val - 0.05:
                        g_right = g
                        break
                if not g_right and v_grids_sorted:
                    g_right = v_grids_sorted[-1]

                if g_left and (g_left != g_right):
                    try:
                        x_items.append((g_left.Curve.GetEndPoint(0).DotProduct(right_dir), Reference(g_left)))
                    except Exception: pass
                if g_right:
                    try:
                        x_items.append((g_right.Curve.GetEndPoint(0).DotProduct(right_dir), Reference(g_right)))
                    except Exception: pass

                # Sắp xếp tọa độ X tăng dần
                x_items.sort(key=lambda item: item[0])

                # Loại bỏ reference lặp
                ra_x = ReferenceArray()
                added_pt = []
                for p_val, r in x_items:
                    if not any(abs(p_val - p_existing) < 0.001 for p_existing in added_pt):
                        ra_x.Append(r)
                        added_pt.append(p_val)

                if ra_x.Size >= 2:
                    y_dim_pos = pt_center.Y + (OFFSET_FT if getattr(ui, 'is_top', True) else -OFFSET_FT)
                    min_x = x_items[0][0] - 1.0
                    max_x = x_items[-1][0] + 1.0
                    dim_line_x = Line.CreateBound(XYZ(min_x, y_dim_pos, VIEW_Z), XYZ(max_x, y_dim_pos, VIEW_Z))

                    try:
                        (doc.Create.NewDimension(active_view, dim_line_x, ra_x, GLOBAL_DIM_TYPE) if GLOBAL_DIM_TYPE else doc.Create.NewDimension(active_view, dim_line_x, ra_x))
                        dims_created += 1
                    except Exception as ex_x:
                        pass

            # ----------------------------------------------------
            # PHƯƠNG DỌC Y: 1 ĐƯỜNG DIM CHUỖI DUY NHẤT
            # (Grid Dưới -> Mặt Dưới -> Mặt Trên -> Grid Trên)
            # ----------------------------------------------------
            if top_ref and bottom_ref and horiz_grids:
                y_items = []
                y_bottom_val = bottom_pt.DotProduct(up_dir) if bottom_pt else pt_center.DotProduct(up_dir) - (thickness_mm / 609.6)
                y_top_val = top_pt.DotProduct(up_dir) if top_pt else pt_center.DotProduct(up_dir) + (thickness_mm / 609.6)

                y_items.append((y_bottom_val, bottom_ref))
                y_items.append((y_top_val, top_ref))

                # Tìm Grid Ngang bên Dưới & Trên
                h_grids_sorted = sorted(horiz_grids, key=lambda g: g.Curve.GetEndPoint(0).DotProduct(up_dir))
                
                # Trục Ngang bên Dưới gần nhất
                g_bottom = None
                for g in reversed(h_grids_sorted):
                    if g.Curve.GetEndPoint(0).DotProduct(up_dir) <= y_bottom_val + 0.05:
                        g_bottom = g
                        break
                if not g_bottom and h_grids_sorted:
                    g_bottom = h_grids_sorted[0]

                # Trục Ngang bên Trên gần nhất
                g_top = None
                for g in h_grids_sorted:
                    if g.Curve.GetEndPoint(0).DotProduct(up_dir) >= y_top_val - 0.05:
                        g_top = g
                        break
                if not g_top and h_grids_sorted:
                    g_top = h_grids_sorted[-1]

                if g_bottom and (g_bottom != g_top):
                    try:
                        y_items.append((g_bottom.Curve.GetEndPoint(0).DotProduct(up_dir), Reference(g_bottom)))
                    except Exception: pass
                if g_top:
                    try:
                        y_items.append((g_top.Curve.GetEndPoint(0).DotProduct(up_dir), Reference(g_top)))
                    except Exception: pass

                # Sắp xếp tọa độ Y tăng dần
                y_items.sort(key=lambda item: item[0])

                ra_y = ReferenceArray()
                added_pt_y = []
                for p_val, r in y_items:
                    if not any(abs(p_val - p_existing) < 0.001 for p_existing in added_pt_y):
                        ra_y.Append(r)
                        added_pt_y.append(p_val)

                if ra_y.Size >= 2:
                    x_dim_pos = pt_center.X + (OFFSET_FT if getattr(ui, 'is_right', True) else -OFFSET_FT)
                    min_y = y_items[0][0] - 1.0
                    max_y = y_items[-1][0] + 1.0
                    dim_line_y = Line.CreateBound(XYZ(x_dim_pos, min_y, VIEW_Z), XYZ(x_dim_pos, max_y, VIEW_Z))

                    try:
                        (doc.Create.NewDimension(active_view, dim_line_y, ra_y, GLOBAL_DIM_TYPE) if GLOBAL_DIM_TYPE else doc.Create.NewDimension(active_view, dim_line_y, ra_y))
                        dims_created += 1
                    except Exception as ex_y:
                        pass

        except Exception as ex:
            failed_walls.append((w_id, "Lỗi hệ thống: " + str(ex)))

# BÁO CÁO KẾT QUẢ
output.print_md("---")
output.print_md("## ✅ Thống kê kết quả Dimension Tường (1 Đường Dim duy nhất cho mỗi phương)")
output.print_md("* Số Tường xử lý: **{}**".format(len(walls)))
output.print_md("* Số Lưới trục (Grid): **{}**".format(len(grids)))
output.print_md("* Bị loại do mỏng: **{}**".format(skipped_by_thickness))
output.print_md("* Số Dim tạo thành công: **{}**".format(dims_created))

if failed_walls:
    output.print_md("### 📊 Chi tiết lỗi:")
    output.print_md("| ID Tường | Lý do chi tiết |")
    output.print_md("| --- | --- |")
    for w_id, reason in failed_walls:
        output.print_md("| `{}` | {} |".format(w_id, reason))