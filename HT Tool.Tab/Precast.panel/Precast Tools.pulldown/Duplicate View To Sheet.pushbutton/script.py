# -*- coding: utf-8 -*-
__title__ = "Duplicate\nView To Sheet"
__doc__ = "Nhân bản (Duplicate thường) các View đang chọn và tự động đưa vào giữa Sheet của Assembly."

import sys
from pyrevit import revit, DB, UI, forms

doc = revit.doc
uidoc = revit.uidoc

def get_views_from_selection():
    selected_elements = revit.get_selection().elements
    views = []
    for el in selected_elements:
        # Nếu chọn View trong Project Browser
        if isinstance(el, DB.View) and not isinstance(el, DB.ViewSheet):
            views.append(el)
        # Nếu chọn Viewport trực tiếp trên Sheet
        elif isinstance(el, DB.Viewport):
            view = doc.GetElement(el.ViewId)
            if view:
                views.append(view)
    return views

def main():
    views_to_duplicate = get_views_from_selection()
    
    # Nếu không chọn view nào, thử lấy Active View
    if not views_to_duplicate:
        active_view = doc.ActiveView
        if not isinstance(active_view, DB.ViewSheet):
            views_to_duplicate.append(active_view)
            
    if not views_to_duplicate:
        forms.alert("Vui lòng chọn ít nhất một View trong Project Browser!", exitscript=True)

    placed_count = 0
    results = []
    errors = []
    with revit.Transaction("Duplicate and Place on Sheet"):
        for view in views_to_duplicate:
            assembly_id = view.AssociatedAssemblyInstanceId
            if assembly_id == DB.ElementId.InvalidElementId:
                errors.append("Bỏ qua '{}': Không thuộc Assembly nào.".format(view.Name))
                continue
                
            # Tìm Sheet của Assembly này
            assembly_sheets = []
            for sheet in DB.FilteredElementCollector(doc).OfClass(DB.ViewSheet).ToElements():
                if hasattr(sheet, "AssociatedAssemblyInstanceId") and sheet.AssociatedAssemblyInstanceId == assembly_id:
                    assembly_sheets.append(sheet)
                    
            if not assembly_sheets:
                errors.append("Bỏ qua '{}': Không tìm thấy Sheet của Assembly.".format(view.Name))
                continue
                
            target_sheet = assembly_sheets[0]
            
            # Nhân bản View (Duplicate thường)
            try:
                new_view_id = view.Duplicate(DB.ViewDuplicateOption.Duplicate)
                new_view = doc.GetElement(new_view_id)
            except Exception as e:
                errors.append("Lỗi nhân bản '{}': {}".format(view.Name, e))
                continue

            # Tính toán tâm Title Block
            outline = target_sheet.Outline
            center_u = (outline.Max.U + outline.Min.U) / 2.0
            center_v = (outline.Max.V + outline.Min.V) / 2.0
            
            # Offset xíu nếu tạo nhiều view để không đè khít lên nhau
            offset = placed_count * 0.5
            center_pt = DB.XYZ(center_u + offset, center_v, 0)
            
            # Đặt vào Sheet
            try:
                DB.Viewport.Create(doc, target_sheet.Id, new_view_id, center_pt)
                results.append("'{}' ➔ Sheet '{}'".format(new_view.Name, target_sheet.SheetNumber))
                placed_count += 1
            except Exception as e:
                errors.append("Lỗi khi đặt '{}' vào Sheet: {}".format(new_view.Name, e))

    if placed_count > 0:
        msg = "Thành công: Đã nhân bản và đặt {} View vào Sheet:\n• {}".format(
            placed_count, "\n• ".join(results)
        )
        if errors:
            msg += "\n\n(Lưu ý: Bỏ qua {} trường hợp:\n• {})".format(len(errors), "\n• ".join(errors))
        forms.alert(msg, title="Duplicate View To Sheet")
    else:
        err_msg = "Không có View nào được xử lý."
        if errors:
            err_msg += "\n\nNguyên nhân:\n• " + "\n• ".join(errors)
        forms.alert(err_msg, title="Duplicate View To Sheet")

if __name__ == '__main__':
    main()
