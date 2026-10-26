# -*- coding: utf-8 -*-
__title__ = "Remove Members"
__doc__ = """Loại bỏ đối tượng khỏi Assembly.
Cách dùng: Nhấn Tab để chọn các cấu kiện nằm TRONG Assembly, sau đó nhấn nút này."""

from pyrevit import revit, DB, UI
from System.Collections.Generic import List
import sys

doc = revit.doc
uidoc = revit.uidoc

selection = revit.get_selection()

if not selection:
    UI.TaskDialog.Show("Lỗi", "Vui lòng chọn các đối tượng nằm trong Assembly cần loại bỏ.")
    sys.exit()

assembly_dict = {}

for el in selection:
    if isinstance(el, DB.AssemblyInstance):
        continue
    # Check if element belongs to an assembly
    if el.AssemblyInstanceId != DB.ElementId.InvalidElementId:
        asm_id = el.AssemblyInstanceId
        if asm_id not in assembly_dict:
            assembly_dict[asm_id] = List[DB.ElementId]()
        assembly_dict[asm_id].Add(el.Id)

if not assembly_dict:
    UI.TaskDialog.Show("Lỗi", "Các đối tượng được chọn không thuộc Assembly nào.")
    sys.exit()

with revit.Transaction("Remove Members from Assembly"):
    for asm_id, member_ids in assembly_dict.items():
        try:
            assembly = doc.GetElement(asm_id)
            assembly.RemoveMemberIds(member_ids)
        except Exception as e:
            print("Lỗi khi xóa đối tượng khỏi Assembly {}: {}".format(asm_id, e))
            
    # Clear selection after removing
    uidoc.Selection.SetElementIds(List[DB.ElementId]())
