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

# --- Check if element is a VOID family (Recess, opening, void cuts) ---
def get_type_name(elem):
    """Lấy tên Type an toàn tuyệt đối trong Revit API / IronPython.
    Khắc phục triệt để lỗi AttributeError: Name do ElementType.Name ẩn property getter."""
    if not elem:
        return ""
    try:
        val = DB.Element.Name.__get__(elem)
        if val:
            return val
    except Exception:
        pass
    try:
        p = elem.get_Parameter(DB.BuiltInParameter.ALL_MODEL_TYPE_NAME)
        if p and p.AsString():
            return p.AsString()
    except Exception:
        pass
    try:
        p = elem.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
        if p and p.AsString():
            return p.AsString()
    except Exception:
        pass
    try:
        return elem.Name
    except Exception:
        return ""

def is_void_family(elem):
    """Kiểm tra xem đối tượng có phải là Family VOID (khoét lỗ, cắt rãnh) hay không.
    Bỏ qua void tube (ống luồn / ống gen grout đúc sẵn được giữ lại làm cấu kiện thật)."""
    try:
        if elem.Category is None:
            return False
            
        names = []
        if isinstance(elem, DB.FamilyInstance):
            sym = elem.Symbol
            if sym:
                try:
                    fam = sym.Family
                    if fam and fam.Name:
                        names.append(fam.Name)
                except Exception:
                    pass
                s_name = get_type_name(sym)
                if s_name:
                    names.append(s_name)
                    
        type_elem = doc.GetElement(elem.GetTypeId())
        if type_elem:
            names.append(getattr(type_elem, "FamilyName", "") or "")
            t_name = get_type_name(type_elem)
            if t_name:
                names.append(t_name)
            
        if elem.Name:
            names.append(elem.Name)
            
        p_fam = elem.get_Parameter(DB.BuiltInParameter.ALL_MODEL_FAMILY_NAME)
        if p_fam and p_fam.AsString():
            names.append(p_fam.AsString())
            
        p_type = elem.get_Parameter(DB.BuiltInParameter.ALL_MODEL_TYPE_NAME)
        if p_type and p_type.AsString():
            names.append(p_type.AsString())
            
        combined_text = " ".join(names).lower()
        if "void" in combined_text:
            if "tube" in combined_text:
                return False
            return True
            
        return False
    except Exception:
        return False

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
    # 4. Bo qua cac Family VOID (Recess, opening, cut)
    if is_void_family(el):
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
