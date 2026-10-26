# -*- coding: utf-8 -*-
__title__ = "Create Assembly"
__doc__ = """Tạo Assembly từ các đối tượng được chọn và tự động đặt tên theo tham biến Mark.
Ưu tiên lấy Mark từ Cột (Structural Column) hoặc Tường (Wall)."""

from pyrevit import revit, DB, UI
from System.Collections.Generic import List
import sys
import re

doc = revit.doc
uidoc = revit.uidoc

selection = revit.get_selection()
if not selection:
    UI.TaskDialog.Show("Lỗi", "Vui lòng chọn các đối tượng để tạo Assembly.")
    sys.exit()

valid_element_ids = List[DB.ElementId]()
valid_elements = []

for el in selection:
    if el.AssemblyInstanceId != DB.ElementId.InvalidElementId:
        continue
    if el.Category is None:
        continue
    if el.Category.CategoryType != DB.CategoryType.Model:
        continue
        
    valid_element_ids.Add(el.Id)
    valid_elements.append(el)

if valid_element_ids.Count == 0:
    UI.TaskDialog.Show("Lỗi", "Tất cả đối tượng bạn chọn đều không hợp lệ.")
    sys.exit()

category_id = DB.ElementId.InvalidElementId
main_element = None

priority_category_ids = [
    DB.ElementId(DB.BuiltInCategory.OST_StructuralColumns).IntegerValue,
    DB.ElementId(DB.BuiltInCategory.OST_Columns).IntegerValue,
    DB.ElementId(DB.BuiltInCategory.OST_Walls).IntegerValue
]

for el in valid_elements:
    if el.Category is not None and el.Category.Id.IntegerValue in priority_category_ids:
        if DB.AssemblyInstance.IsValidNamingCategory(doc, el.Category.Id, valid_element_ids):
            category_id = el.Category.Id
            main_element = el
            break

if main_element is None:
    for el in valid_elements:
        if DB.AssemblyInstance.IsValidNamingCategory(doc, el.Category.Id, valid_element_ids):
            category_id = el.Category.Id
            main_element = el
            break

if category_id == DB.ElementId.InvalidElementId:
    UI.TaskDialog.Show("Lỗi", "Các đối tượng hợp lệ không thể tạo thành Assembly. (Thiếu danh mục định danh).")
    sys.exit()

mark_value = ""
if main_element:
    mark_param = main_element.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
    if mark_param and mark_param.AsString():
        raw_mark = mark_param.AsString().strip()
        mark_value = re.sub(r'[\\:\{\}\[\]\|;<>?\´`~]', '_', raw_mark)

try:
    # Sử dụng TransactionGroup nguyên bản của Revit API để nhóm các bước lại thành 1 lệnh Undo duy nhất
    tg = DB.TransactionGroup(doc, "Create Assembly")
    tg.Start()
    
    # BƯỚC 1: Tạo Assembly và BẮT BUỘC ĐÓNG TRANSACTION
    # Điều này ép Revit đưa dữ liệu vào Database, sinh ra ID thật cho AssemblyType
    t1 = DB.Transaction(doc, "Create Instance")
    t1.Start()
    assembly = DB.AssemblyInstance.Create(doc, valid_element_ids, category_id)
    t1.Commit()
    
    # BƯỚC 2: Mở Transaction mới để đổi tên Type
    if mark_value:
        t2 = DB.Transaction(doc, "Rename Type")
        t2.Start()
        
        # Lúc này assembly.GetTypeId() mới trả về kết quả thật (không còn bị None)
        assembly_type = doc.GetElement(assembly.GetTypeId())
        if assembly_type:
            new_name = mark_value
            counter = 1
            while True:
                try:
                    assembly_type.Name = new_name
                    break
                except Exception as ex:
                    new_name = "{} ({})".format(mark_value, counter)
                    counter += 1
                    if counter > 50:
                        print("Không thể đổi tên thành {}. Lỗi: {}".format(mark_value, str(ex)))
                        break
        t2.Commit()
    
    # Chọn Assembly vừa tạo
    uidoc.Selection.SetElementIds(List[DB.ElementId]([assembly.Id]))
    
    # Gom 2 transaction lại thành 1
    tg.Assimilate()
    
    skipped = len(selection) - valid_element_ids.Count
    if skipped > 0:
        print("Lưu ý: Đã bỏ qua {} đối tượng do không hợp lệ.".format(skipped))

except Exception as e:
    import traceback
    error_info = traceback.format_exc()
    print(error_info)
    UI.TaskDialog.Show("Lỗi", "Đã xảy ra lỗi, xem chi tiết ở cửa sổ Output.")
