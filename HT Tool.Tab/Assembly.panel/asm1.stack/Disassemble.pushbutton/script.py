# -*- coding: utf-8 -*-
__title__ = "Disassemble"
__doc__ = """Phân rã các Assembly được chọn."""

from pyrevit import revit, DB, UI
from System.Collections.Generic import List
import sys

doc = revit.doc
uidoc = revit.uidoc

selection = revit.get_selection()
assemblies = [el for el in selection if isinstance(el, DB.AssemblyInstance)]

if not assemblies:
    UI.TaskDialog.Show("Lỗi", "Vui lòng chọn ít nhất một Assembly để phân rã.")
    sys.exit()

with revit.Transaction("Disassemble Assemblies"):
    disassembled_ids = List[DB.ElementId]()
    for assembly in assemblies:
        try:
            member_ids = assembly.Disassemble()
            disassembled_ids.AddRange(member_ids)
        except Exception as e:
            print("Lỗi khi phân rã Assembly {}: {}".format(assembly.Id, e))
    
    if disassembled_ids.Count > 0:
        uidoc.Selection.SetElementIds(disassembled_ids)
