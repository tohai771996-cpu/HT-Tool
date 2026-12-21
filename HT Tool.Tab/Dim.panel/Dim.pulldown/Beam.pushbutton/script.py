# -*- coding: utf-8 -*-
"""
TKTools | DimBeam (Fixed Cylindrical Face)
====================
Tự động đặt kích thước (Dimension) cho Dầm dựa trên Lưới song song gần nhất.
"""

__title__  = "DimBeam"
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
    PlanarFace,  # Import thêm lớp PlanarFace để lọc mặt phẳng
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
_BEAMS_EID = ElementId(BuiltInCategory.OST_StructuralFraming)
_GRIDS_EID = ElementId(BuiltInCategory.OST_Grids)

def _is_beam(e):
    try: return e.Category is not None and e.Category.Id == _BEAMS_EID
    except: return False

def _is_grid(e):
    try: return e.Category is not None and e.Category.Id == _GRIDS_EID
    except: return False

# ══════════════════════════════════════════════════════════════════════════════
# BƯỚC 1 – KIỂM TRA VIEW
# ══════════════════════════════════════════════════════════════════════════════
active_view = doc.ActiveView
if active_view.ViewType not in (ViewType.FloorPlan, ViewType.EngineeringPlan):
    forms.alert("Vui lòng kích hoạt mặt bằng và thử lại.", exitscript=True)

try: VIEW_Z = active_view.GenLevel.ProjectElevation
except: VIEW_Z = active_view.Origin.Z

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
# BƯỚC 2 & 3 – QUÉT CHỌN VÀ LỌC ĐỐI TƯỢNG
# ══════════════════════════════════════════════════════════════════════════════
try:
    selected = list(uidoc.Selection.PickElementsByRectangle("Quét chọn Dầm + Lưới trục  →  Nhấn Finish"))
except OperationCanceledException:
    script.exit()

beams = [e for e in selected if _is_beam(e)]
grids = [e for e in selected if _is_grid(e)]

if not beams or not grids:
    forms.alert("Không tìm thấy đủ Dầm hoặc Lưới trong vùng quét.", exitscript=True)

# ══════════════════════════════════════════════════════════════════════════════
# HÀM HỖ TRỢ HÌNH HỌC - ĐÃ FIX LỖI CYLINDRICAL FACE
# ══════════════════════════════════════════════════════════════════════════════
def get_beam_geometry_info(beam):
    loc = getattr(beam, "Location", None)
    loc_curve = loc.Curve if (loc and hasattr(loc, "Curve")) else None
    if not loc_curve: return None
        
    p0 = loc_curve.GetEndPoint(0)
    p1 = loc_curve.GetEndPoint(1)
    beam_dir = (p1 - p0).Normalize()
    mid_pt = loc_curve.Evaluate(0.5, True)
    
    expected_dim_dir = XYZ(-beam_dir.Y, beam_dir.X, 0).Normalize()

    opt = Options()
    opt.ComputeReferences = True
    opt.IncludeNonVisibleObjects = False
    opt.View = active_view

    best_face_pos = [None, -1.0, None]
    best_face_neg = [None, -1.0, None]

    def _process_solid(solid):
        if solid.Volume < TOLERANCE: return
        for face in solid.Faces:
            # SỬA LỖI: Chỉ chấp nhận mặt phẳng (PlanarFace), bỏ qua CylindricalFace hoặc mặt cong khác
            if not isinstance(face, PlanarFace): 
                continue
                
            ref = face.Reference
            if ref is None: continue
            
            normal = face.FaceNormal
            if abs(normal.Z) > 0.5: continue # Bỏ qua mặt nằm ngang Top/Bottom
            
            dot = normal.DotProduct(expected_dim_dir)
            if dot > 0.5 and face.Area > best_face_pos[1]:
                best_face_pos[0], best_face_pos[1], best_face_pos[2] = ref, face.Area, normal
            elif dot < -0.5 and face.Area > best_face_neg[1]:
                best_face_neg[0], best_face_neg[1], best_face_neg[2] = ref, face.Area, normal

    geom = beam.get_Geometry(opt)
    if geom:
        for obj in geom:
            if isinstance(obj, Solid): _process_solid(obj)
            elif isinstance(obj, GeometryInstance):
                for sub in obj.GetInstanceGeometry():
                    if isinstance(sub, Solid): _process_solid(sub)

    if not best_face_pos[0] or not best_face_neg[0]:
        return None

    actual_dim_dir = best_face_pos[2].Normalize()

    return {
        "mid_pt": mid_pt,
        "beam_dir": beam_dir,
        "dim_dir": actual_dim_dir, 
        "face_pos_ref": best_face_pos[0],
        "face_neg_ref": best_face_neg[0]
    }

def find_nearest_parallel_grid(mid_pt, beam_dir):
    nearest_grid = None
    min_dist = float('inf')
    for g in grids:
        try:
            g_curve = g.Curve
            g_dir = (g_curve.GetEndPoint(1) - g_curve.GetEndPoint(0)).Normalize()
            if abs(g_dir.DotProduct(beam_dir)) > 0.95:
                dist = g_curve.Distance(mid_pt)
                if dist < min_dist:
                    min_dist = dist
                    nearest_grid = g
        except: pass
    if nearest_grid:
        try: return nearest_grid.GetReference()
        except: return Reference(nearest_grid)
    return None

# ══════════════════════════════════════════════════════════════════════════════
# BƯỚC 5 – THỰC THI TRANSACTION
# ══════════════════════════════════════════════════════════════════════════════
dims_created = 0
failed_beams = []

with revit.Transaction("TKTools – Auto Dimension Beams"):
    for beam in beams:
        b_id = beam.Id.Value
        try:
            geo_info = get_beam_geometry_info(beam)
            if not geo_info:
                failed_beams.append((b_id, "Không tìm thấy đủ mặt đứng phẳng bên dầm (Có thể do bị cắt bởi cấu kiện khác)"))
                continue
            
            mid_pt       = geo_info["mid_pt"]
            beam_dir     = geo_info["beam_dir"]
            dim_dir      = geo_info["dim_dir"] 
            face_pos_ref = geo_info["face_pos_ref"]
            face_neg_ref = geo_info["face_neg_ref"]
            
            grid_ref = find_nearest_parallel_grid(mid_pt, beam_dir)
            if not grid_ref:
                failed_beams.append((b_id, "Không tìm thấy Lưới trục nào song song ở gần dầm này"))
                continue
            
            pt_center = XYZ(mid_pt.X, mid_pt.Y, VIEW_Z)
            
            # Dim 1: Chi tiết liên tục (Mặt bên 1 - Lưới - Mặt bên 2)
            dim_line_inner = Line.CreateBound(pt_center - dim_dir * 10, pt_center + dim_dir * 10)
            ra_inner = ReferenceArray()
            ra_inner.Append(face_neg_ref)
            ra_inner.Append(grid_ref)
            ra_inner.Append(face_pos_ref)
            
            try:
                (doc.Create.NewDimension(active_view, dim_line_inner, ra_inner, GLOBAL_DIM_TYPE) if GLOBAL_DIM_TYPE else doc.Create.NewDimension(active_view, dim_line_inner, ra_inner))
                dims_created += 1
            except Exception as e_dim1:
                failed_beams.append((b_id, "Lỗi tạo Dim liên tục: {}".format(str(e_dim1))))
                continue

            # Dim 2: Tổng chiều rộng dầm (Dịch chuyển dọc theo dầm để tránh đè)
            # Dịch theo chiều dương (Top/Right)
            if getattr(ui, 'is_top', True) or getattr(ui, 'is_right', True):
                pt_outer_pos = pt_center + beam_dir * OFFSET_FT
                dim_line_outer_pos = Line.CreateBound(pt_outer_pos - dim_dir * 10, pt_outer_pos + dim_dir * 10)
                ra_outer_pos = ReferenceArray()
                ra_outer_pos.Append(face_neg_ref)
                ra_outer_pos.Append(face_pos_ref)
                try:
                    (doc.Create.NewDimension(active_view, dim_line_outer_pos, ra_outer_pos, GLOBAL_DIM_TYPE) if GLOBAL_DIM_TYPE else doc.Create.NewDimension(active_view, dim_line_outer_pos, ra_outer_pos))
                    dims_created += 1
                except Exception as e_dim2:
                    failed_beams.append((b_id, "Lỗi tạo Dim tổng (+): {}".format(str(e_dim2))))
                    
            # Dịch theo chiều âm (Bottom/Left)
            if getattr(ui, 'is_bottom', False) or getattr(ui, 'is_left', False):
                pt_outer_neg = pt_center - beam_dir * OFFSET_FT
                dim_line_outer_neg = Line.CreateBound(pt_outer_neg - dim_dir * 10, pt_outer_neg + dim_dir * 10)
                ra_outer_neg = ReferenceArray()
                ra_outer_neg.Append(face_neg_ref)
                ra_outer_neg.Append(face_pos_ref)
                try:
                    (doc.Create.NewDimension(active_view, dim_line_outer_neg, ra_outer_neg, GLOBAL_DIM_TYPE) if GLOBAL_DIM_TYPE else doc.Create.NewDimension(active_view, dim_line_outer_neg, ra_outer_neg))
                    dims_created += 1
                except Exception as e_dim3:
                    failed_beams.append((b_id, "Lỗi tạo Dim tổng (-): {}".format(str(e_dim3))))
                
        except Exception as ex:
            failed_beams.append((b_id, "Lỗi hệ thống không xác định: {}".format(str(ex))))

# ──────────────────────────────────────────────────────────────────────────────
# BÁO CÁO KẾT QUẢ KHI CHẠY XONG
# ──────────────────────────────────────────────────────────────────────────────
output.print_md("---")
output.print_md("## ✅ Thống kê kết quả cấu kiện")
output.print_md("* Tổng số dầm quét xử lý: **{}**".format(len(beams)))
output.print_md("* Tổng số đường Dim tạo thành công: **{}**".format(dims_created))

if failed_beams:
    output.print_md("### ⚠️ Chi tiết các dầm không Dim được:")
    output.print_md("| ID Cấu kiện | Lý do thất bại |")
    output.print_md("| --- | --- |")
    for b_id, reason in failed_beams:
        output.print_md("| `{}` | {} |".format(b_id, reason))
output.print_md("---")