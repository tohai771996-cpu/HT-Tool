# -*- coding: utf-8 -*-
__title__ = "Auto Embeds"
__doc__ = """Tự động tìm kiếm và bổ sung toàn bộ bản mã, phụ kiện kết nối, cốt thép lân cận vào các Assembly được chọn.
Cách dùng: Chọn 1 hoặc nhiều Assembly, sau đó bấm nút này."""

from pyrevit import revit, DB, UI, forms
from System.Collections.Generic import List
import sys

doc = revit.doc
uidoc = revit.uidoc

def main():
    selection = revit.get_selection()
    assemblies = [el for el in selection if isinstance(el, DB.AssemblyInstance)]
    
    if not assemblies:
        try:
            sel_refs = uidoc.Selection.PickObjects(
                UI.Selection.ObjectType.Element,
                "Quét chọn các Assembly cần tự động hút phụ kiện / cốt thép..."
            )
            assemblies = [doc.GetElement(r.ElementId) for r in sel_refs if isinstance(doc.GetElement(r.ElementId), DB.AssemblyInstance)]
        except Exception:
            return

    if not assemblies:
        UI.TaskDialog.Show("Thông báo", "Vui lòng chọn ít nhất một Assembly để thực hiện.")
        return

    # Categories to look for
    cat_names = [
        "OST_StructConnections",
        "OST_StructConnectionPlates",
        "OST_StructConnectionBolts",
        "OST_StructConnectionAnchors",
        "OST_GenericModel",
        "OST_SpecialityEquipment",
        "OST_Parts",
        "OST_StructuralFraming",
        "OST_Rebar",
        "OST_FabricReinforcement"
    ]
    categories = []
    for cname in cat_names:
        bic = getattr(DB.BuiltInCategory, cname, None)
        if bic is not None:
            categories.append(bic)
    
    tol_ft = 50.0 / 304.8 # 50mm
    total_added = 0
    asm_updated_count = 0
    claimed_ids = set()

    with revit.Transaction("Auto Add Embeds to Assemblies"):
        for asm in assemblies:
            try:
                member_ids = asm.GetMemberIds()
                if not member_ids:
                    continue
                    
                # Tính BoundingBox bao quát toàn bộ assembly hiện tại
                min_x, min_y, min_z = float("inf"), float("inf"), float("inf")
                max_x, max_y, max_z = float("-inf"), float("-inf"), float("-inf")
                has_box = False
                
                for m_id in member_ids:
                    m = doc.GetElement(m_id)
                    if m:
                        b = m.get_BoundingBox(None)
                        if b:
                            has_box = True
                            if b.Min.X < min_x: min_x = b.Min.X
                            if b.Min.Y < min_y: min_y = b.Min.Y
                            if b.Min.Z < min_z: min_z = b.Min.Z
                            if b.Max.X > max_x: max_x = b.Max.X
                            if b.Max.Y > max_y: max_y = b.Max.Y
                            if b.Max.Z > max_z: max_z = b.Max.Z
                            
                if not has_box:
                    continue
                    
                outline = DB.Outline(
                    DB.XYZ(min_x - tol_ft, min_y - tol_ft, min_z - tol_ft),
                    DB.XYZ(max_x + tol_ft, max_y + tol_ft, max_z + tol_ft)
                )
                bb_filter = DB.BoundingBoxIntersectsFilter(outline)
                
                cat_ids = List[DB.ElementId]()
                for bic in categories:
                    cat_ids.Add(DB.ElementId(bic))
                cat_filter = DB.ElementMulticategoryFilter(cat_ids)
                combined = DB.LogicalAndFilter(cat_filter, bb_filter)
                
                candidates = DB.FilteredElementCollector(doc).WherePasses(combined).WhereElementIsNotElementType().ToElements()
                
                elements_to_add = List[DB.ElementId]()
                for cand in candidates:
                    if cand.Id in member_ids:
                        continue
                    if cand.Id.IntegerValue in claimed_ids:
                        continue
                    if cand.AssemblyInstanceId != DB.ElementId.InvalidElementId:
                        continue
                    if cand.Category is None or cand.Category.CategoryType != DB.CategoryType.Model:
                        continue
                        
                    elements_to_add.Add(cand.Id)
                    claimed_ids.add(cand.Id.IntegerValue)
                    
                if elements_to_add.Count > 0:
                    asm.AddMemberIds(elements_to_add)
                    total_added += elements_to_add.Count
                    asm_updated_count += 1
                    
            except Exception as e:
                print("Lỗi khi xử lý Assembly {}: {}".format(asm.Id, str(e)))

    if total_added > 0:
        UI.TaskDialog.Show(
            "Hoàn tất",
            u"Đã bổ sung thành công {} chi tiết bản mã / cốt thép vào {} Assembly!".format(total_added, asm_updated_count)
        )
    else:
        UI.TaskDialog.Show(
            "Kết quả",
            u"Không tìm thấy thêm phụ kiện hoặc cốt thép nào chưa gán quanh các Assembly được chọn."
        )

if __name__ == "__main__":
    main()
