# -*- coding: utf-8 -*-
__title__ = "Auto Embeds"
__doc__ = """Tự động tìm kiếm và bổ sung toàn bộ bản mã, phụ kiện kết nối, cốt thép lân cận vào các Assembly được chọn.
Cách dùng: Chọn 1 hoặc nhiều Assembly, sau đó bấm nút này."""

from pyrevit import revit, DB, UI, forms
from System.Collections.Generic import List
import sys

doc = revit.doc
uidoc = revit.uidoc

# --- Check if element is physically inside/touching host wall prism ---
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

def is_element_in_wall_zone(elem, host_wall, tol_ft):
    try:
        cand_box = elem.get_BoundingBox(None)
        wall_box = host_wall.get_BoundingBox(None)
        if not cand_box or not wall_box:
            return False

        # 1. Coarse AABB check
        if (cand_box.Max.X < wall_box.Min.X - tol_ft) or (cand_box.Min.X > wall_box.Max.X + tol_ft):
            return False
        if (cand_box.Max.Y < wall_box.Min.Y - tol_ft) or (cand_box.Min.Y > wall_box.Max.Y + tol_ft):
            return False
        tol_z = max(tol_ft, 0.0)
        if (cand_box.Max.Z < wall_box.Min.Z - tol_z) or (cand_box.Min.Z > wall_box.Max.Z + tol_z):
            return False

        # 2. Precise analytical vector projection for Walls
        if isinstance(host_wall, DB.Wall) and hasattr(host_wall, "Location") and hasattr(host_wall.Location, "Curve"):
            curve = host_wall.Location.Curve
            if isinstance(curve, DB.Line):
                p1 = curve.GetEndPoint(0)
                p2 = curve.GetEndPoint(1)
                dx = p2.X - p1.X
                dy = p2.Y - p1.Y
                length = (dx * dx + dy * dy) ** 0.5
                if length > 1e-6:
                    ux = dx / length
                    uy = dy / length
                    nx = -uy
                    ny = ux
                    half_width = (host_wall.Width / 2.0) if hasattr(host_wall, "Width") else 0.5

                    cand_cx = (cand_box.Min.X + cand_box.Max.X) / 2.0
                    cand_cy = (cand_box.Min.Y + cand_box.Max.Y) / 2.0
                    vx = cand_cx - p1.X
                    vy = cand_cy - p1.Y

                    d_along = vx * ux + vy * uy
                    d_perp = abs(vx * nx + vy * ny)

                    cand_hx = (cand_box.Max.X - cand_box.Min.X) / 2.0
                    cand_hy = (cand_box.Max.Y - cand_box.Min.Y) / 2.0
                    extent_along = abs(cand_hx * ux) + abs(cand_hy * uy)
                    extent_perp = abs(cand_hx * nx) + abs(cand_hy * ny)

                    # Check along wall
                    min_along = d_along - extent_along
                    max_along = d_along + extent_along
                    if max_along < -tol_ft or min_along > length + tol_ft:
                        return False

                    # Check perpendicular to wall
                    min_perp = d_perp - extent_perp
                    if min_perp > half_width + tol_ft:
                        return False

        return True
    except Exception:
        return False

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
                    
                host_wall = None
                min_x, min_y, min_z = float("inf"), float("inf"), float("inf")
                max_x, max_y, max_z = float("-inf"), float("-inf"), float("-inf")
                has_box = False
                
                for m_id in member_ids:
                    m = doc.GetElement(m_id)
                    if m:
                        if not host_wall and m.Category and m.Category.Id.IntegerValue == DB.ElementId(DB.BuiltInCategory.OST_Walls).IntegerValue:
                            host_wall = m
                            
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
                        
                    # Geometric check if host wall exists
                    if is_void_family(cand):
                        continue
                    if host_wall and not is_element_in_wall_zone(cand, host_wall, tol_ft):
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
