# -*- coding: utf-8 -*-
__title__ = "Add Members"
__doc__ = """Thêm các đối tượng được chọn vào Assembly được chọn.
Cách dùng: Chọn 1 Assembly và các đối tượng cần thêm cùng lúc, sau đó nhấn nút này."""

from pyrevit import revit, DB, UI
from System.Collections.Generic import List
import sys

doc = revit.doc
uidoc = revit.uidoc

selection = revit.get_selection()

assemblies = [el for el in selection if isinstance(el, DB.AssemblyInstance)]
if len(assemblies) != 1:
    UI.TaskDialog.Show("Lỗi", "Vui lòng chọn ĐÚNG 1 Assembly và các đối tượng cần thêm.")
    sys.exit()

assembly = assemblies[0]

# Lọc các cấu kiện hợp lệ để đưa vào Assembly
valid_element_ids = List[DB.ElementId]()
elements_to_add = [el for el in selection if not isinstance(el, DB.AssemblyInstance)]

for el in elements_to_add:
    # 1. Bỏ qua các đối tượng đã nằm trong Assembly khác
    if el.AssemblyInstanceId != DB.ElementId.InvalidElementId:
        continue
    # 2. Bỏ qua các đối tượng không có Category
    if el.Category is None:
        continue
    # 3. Bỏ qua các đối tượng 2D/Annotation, chỉ lấy cấu kiện Model 3D
    if el.Category.CategoryType != DB.CategoryType.Model:
        continue
        
    valid_element_ids.Add(el.Id)

if valid_element_ids.Count == 0:
    UI.TaskDialog.Show("Lỗi", "Tất cả các đối tượng bạn chọn thêm đều không hợp lệ (có thể chúng đã thuộc Assembly khác, hoặc là đối tượng 2D/ghi chú).")
    sys.exit()

with revit.Transaction("Add Members to Assembly"):
    try:
        assembly.AddMemberIds(valid_element_ids)
        uidoc.Selection.SetElementIds(List[DB.ElementId]([assembly.Id]))
        
        skipped = len(elements_to_add) - valid_element_ids.Count
        if skipped > 0:
            print("Lưu ý: Đã bỏ qua {} đối tượng do không hợp lệ (là đối tượng 2D hoặc đã nằm trong Assembly khác).".format(skipped))
            
    except Exception as e:
        UI.TaskDialog.Show("Lỗi", "Không thể thêm đối tượng vào Assembly.\nChi tiết lỗi: " + str(e))
