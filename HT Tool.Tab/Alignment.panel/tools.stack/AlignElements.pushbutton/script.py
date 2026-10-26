# -*- coding: utf-8 -*-
import sys
import os
from Autodesk.Revit.DB import XYZ, ElementTransformUtils, BoundingBoxXYZ
from Autodesk.Revit.UI.Selection import ObjectType
from Autodesk.Revit.Exceptions import OperationCanceledException
from pyrevit import revit, DB, UI, forms, script

logger = script.get_logger()
doc = revit.doc
uidoc = revit.uidoc
active_view = doc.ActiveView

def get_view_bounding_box(elem, view):
    bbox = elem.get_BoundingBox(view)
    if not bbox:
        bbox = elem.get_BoundingBox(None)
    if not bbox:
        return None

    min_pt = bbox.Min
    max_pt = bbox.Max

    corners = [
        XYZ(min_pt.X, min_pt.Y, min_pt.Z),
        XYZ(max_pt.X, min_pt.Y, min_pt.Z),
        XYZ(min_pt.X, max_pt.Y, min_pt.Z),
        XYZ(max_pt.X, max_pt.Y, min_pt.Z),
        XYZ(min_pt.X, min_pt.Y, max_pt.Z),
        XYZ(max_pt.X, min_pt.Y, max_pt.Z),
        XYZ(min_pt.X, max_pt.Y, max_pt.Z),
        XYZ(max_pt.X, max_pt.Y, max_pt.Z),
    ]

    right_dir = view.RightDirection
    up_dir = view.UpDirection
    origin = view.Origin

    u_coords = [(pt - origin).DotProduct(right_dir) for pt in corners]
    v_coords = [(pt - origin).DotProduct(up_dir) for pt in corners]

    return {
        'min_u': min(u_coords),
        'max_u': max(u_coords),
        'min_v': min(v_coords),
        'max_v': max(v_coords),
        'center_u': (min(u_coords) + max(u_coords)) / 2.0,
        'center_v': (min(v_coords) + max(v_coords)) / 2.0,
    }

def main():
    if not active_view:
        forms.alert(u"Vui lòng mở một View để thực hiện căn chỉnh!", exitscript=True)

    try:
        ref_refs = uidoc.Selection.PickObjects(
            ObjectType.Element, 
            u"1. Chọn (các) đối tượng GỐC LÀM CHUẨN -> Bấm Finish ở thanh Options Bar"
        )
    except OperationCanceledException:
        return

    if not ref_refs:
        forms.alert(u"Bạn chưa chọn đối tượng chuẩn nào!", exitscript=True)

    ref_elements = [doc.GetElement(r.ElementId) for r in ref_refs]
    ref_bounds_list = []

    for elem in ref_elements:
        b = get_view_bounding_box(elem, active_view)
        if b:
            ref_bounds_list.append(b)

    if not ref_bounds_list:
        forms.alert(u"Không thể xác định BoundingBox của đối tượng chuẩn đã chọn!", exitscript=True)

    overall_ref = {
        'min_u': min(b['min_u'] for b in ref_bounds_list),
        'max_u': max(b['max_u'] for b in ref_bounds_list),
        'min_v': min(b['min_v'] for b in ref_bounds_list),
        'max_v': max(b['max_v'] for b in ref_bounds_list),
    }
    overall_ref['center_u'] = (overall_ref['min_u'] + overall_ref['max_u']) / 2.0
    overall_ref['center_v'] = (overall_ref['min_v'] + overall_ref['max_v']) / 2.0

    try:
        target_refs = uidoc.Selection.PickObjects(
            ObjectType.Element, 
            u"2. Chọn các đối tượng CẦN CĂN CHỈNH -> Bấm Finish ở thanh Options Bar"
        )
    except OperationCanceledException:
        return

    if not target_refs:
        forms.alert(u"Bạn chưa chọn đối tượng nào cần căn chỉnh!", exitscript=True)

    ref_ids = set(r.ElementId for r in ref_refs)
    target_elements = [doc.GetElement(r.ElementId) for r in target_refs if r.ElementId not in ref_ids]

    if not target_elements:
        forms.alert(u"Các đối tượng được chọn để căn chỉnh trùng hoàn toàn với đối tượng chuẩn!", exitscript=True)

    ALIGN_TOP = u"Căn Trên (Top)"
    ALIGN_BOTTOM = u"Căn Dưới (Bottom)"
    ALIGN_LEFT = u"Căn Trái (Left)"
    ALIGN_RIGHT = u"Căn Phải (Right)"
    ALIGN_CENTER_H = u"Căn Giữa Ngang (Center H)"
    ALIGN_CENTER_V = u"Căn Giữa Dọc (Center V)"

    shared_ui_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'shared_ui')
    if shared_ui_path not in sys.path:
        sys.path.append(shared_ui_path)
    
    from align_view import AlignView
    ui = AlignView(os.path.join(shared_ui_path, 'align_ui.xaml'))
    ui.ShowDialog()
    
    selected_mode = ui.selected_mode

    if not selected_mode:
        return

    right_dir = active_view.RightDirection
    up_dir = active_view.UpDirection

    success_count = 0
    pinned_count = 0
    error_count = 0

    with revit.Transaction("Align Elements"):
        for target_elem in target_elements:
            if target_elem.Pinned:
                pinned_count += 1
                continue

            target_bounds = get_view_bounding_box(target_elem, active_view)
            if not target_bounds:
                error_count += 1
                continue

            move_vec = XYZ.Zero

            if selected_mode == ALIGN_TOP:
                delta_v = overall_ref['max_v'] - target_bounds['max_v']
                move_vec = up_dir * delta_v
            elif selected_mode == ALIGN_BOTTOM:
                delta_v = overall_ref['min_v'] - target_bounds['min_v']
                move_vec = up_dir * delta_v
            elif selected_mode == ALIGN_LEFT:
                delta_u = overall_ref['min_u'] - target_bounds['min_u']
                move_vec = right_dir * delta_u
            elif selected_mode == ALIGN_RIGHT:
                delta_u = overall_ref['max_u'] - target_bounds['max_u']
                move_vec = right_dir * delta_u
            elif selected_mode == ALIGN_CENTER_H:
                delta_u = overall_ref['center_u'] - target_bounds['center_u']
                move_vec = right_dir * delta_u
            elif selected_mode == ALIGN_CENTER_V:
                delta_v = overall_ref['center_v'] - target_bounds['center_v']
                move_vec = up_dir * delta_v

            if not move_vec.IsZeroLength():
                try:
                    ElementTransformUtils.MoveElement(doc, target_elem.Id, move_vec)
                    success_count += 1
                except Exception as e:
                    error_count += 1
            else:
                success_count += 1

    msg = u"Đã căn chỉnh thành công {} đối tượng ({})!".format(success_count, selected_mode)
    if pinned_count > 0:
        msg += u"\n⚠ Bỏ qua {} đối tượng do bị Ghim (Pinned).".format(pinned_count)
    if error_count > 0:
        msg += u"\n❌ Lỗi/Không xác định được {} đối tượng.".format(error_count)

    forms.toast(msg, title=u"Căn chỉnh pyRevit")

if __name__ == "__main__":
    main()