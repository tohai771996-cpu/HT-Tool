# -*- coding: utf-8 -*-
__title__ = "Place Section\nOn Sheet"
__doc__ = "Đưa các mặt cắt Assembly đã chọn vào giữa Sheet tương ứng."

import sys
from pyrevit import revit, DB, UI, forms

doc = revit.doc
uidoc = revit.uidoc

def get_views_from_selection():
    selected_elements = revit.get_selection().elements
    views = []
    
    if not selected_elements:
        forms.alert("Vui lòng chọn đường mặt cắt (Section line) trước khi chạy lệnh!", exitscript=True)
        
    for el in selected_elements:
        # Nếu user chọn thẳng View trong Project Browser
        if isinstance(el, DB.View) and not isinstance(el, DB.ViewSheet):
            views.append(el)
        # Nếu user chọn đường Section Marker trên mặt bằng
        elif el.Category and el.Category.Id.IntegerValue == int(DB.BuiltInCategory.OST_Viewers):
            # Tìm view có tên trùng với tên của Section Marker
            all_views = DB.FilteredElementCollector(doc).OfClass(DB.View).ToElements()
            for v in all_views:
                if v.Name == el.Name and not isinstance(v, DB.ViewSheet):
                    views.append(v)
                    break
    return views

def main():
    views_to_place = get_views_from_selection()
    if not views_to_place:
        forms.alert("Không tìm thấy View nào từ các đối tượng bạn đã chọn!", exitscript=True)

    placed_count = 0
    results = []
    errors = []
    with revit.Transaction("Place Assembly Section on Sheet"):
        for view in views_to_place:
            assembly_id = view.AssociatedAssemblyInstanceId
            if assembly_id == DB.ElementId.InvalidElementId:
                errors.append("Bỏ qua '{}': Không phải là một Assembly View.".format(view.Name))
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
            
            # Kiểm tra xem View đã nằm trên Sheet chưa
            if not DB.Viewport.CanAddViewToSheet(doc, target_sheet.Id, view.Id):
                errors.append("Bỏ qua '{}': Mặt cắt này đã có trên Sheet rồi!".format(view.Name))
                continue

            # Tính toán tâm Title Block
            outline = target_sheet.Outline
            center_u = (outline.Max.U + outline.Min.U) / 2.0
            center_v = (outline.Max.V + outline.Min.V) / 2.0
            center_pt = DB.XYZ(center_u, center_v, 0)
            
            try:
                DB.Viewport.Create(doc, target_sheet.Id, view.Id, center_pt)
                results.append("'{}' ➔ Sheet '{}'".format(view.Name, target_sheet.SheetNumber))
                placed_count += 1
            except Exception as e:
                errors.append("Lỗi đặt '{}' vào Sheet: {}".format(view.Name, e))

    if placed_count > 0:
        msg = "Thành công: Đã đặt {} mặt cắt vào Sheet:\n• {}".format(
            placed_count, "\n• ".join(results)
        )
        if errors:
            msg += "\n\n(Lưu ý: Bỏ qua {} trường hợp:\n• {})".format(len(errors), "\n• ".join(errors))
        forms.alert(msg, title="Place Section On Sheet")
    else:
        err_msg = "Không có mặt cắt nào được đặt vào Sheet."
        if errors:
            err_msg += "\n\nNguyên nhân:\n• " + "\n• ".join(errors)
        forms.alert(err_msg, title="Place Section On Sheet")

if __name__ == '__main__':
    main()
