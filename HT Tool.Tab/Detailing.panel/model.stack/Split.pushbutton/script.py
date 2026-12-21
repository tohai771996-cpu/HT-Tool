# -*- coding: utf-8 -*-
from pyrevit import forms
try:
    import sys
    import os
    import clr
    clr.AddReference('RevitAPI')
    from Autodesk.Revit.DB import *
    from pyrevit import revit

    doc = revit.doc
    uidoc = revit.uidoc

    def is_valid_element(elem):
        if not elem: return False
        if not isinstance(elem, (Wall, FamilyInstance)): return False
        cat = getattr(elem, 'Category', None)
        if not cat: return False
        name = cat.Name
        return "Wall" in name or "Column" in name or "Tường" in name or "Cột" in name

    def main():
        pre_selected = []
        sel_ids = uidoc.Selection.GetElementIds()
        if sel_ids:
            for eid in sel_ids:
                elem = doc.GetElement(eid)
                if is_valid_element(elem):
                    pre_selected.append(elem)

        if not pre_selected:
            forms.alert(u"Vui lòng chọn Tường hoặc Cột trước khi chạy lệnh Tách (Split)!", exitscript=True)

        shared_ui_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), 'shared_ui')
        if shared_ui_path not in sys.path:
            sys.path.append(shared_ui_path)
            
        from split_merge_view import SplitMergeView
        ui = SplitMergeView(os.path.join(shared_ui_path, 'split_merge_ui.xaml'), pre_selected, "split")
        ui.ShowDialog()
        
        if not ui.is_accepted:
            return

        all_levels = FilteredElementCollector(doc).OfClass(Level).WhereElementIsNotElementType().ToElements()
        levels_sorted = sorted(all_levels, key=lambda l: l.Elevation)
        processed_count = 0

        with revit.Transaction("Cắt Element & Giữ Nguyên Offset"):
            for el in pre_selected:
                bbox = el.get_BoundingBox(None)
                if not bbox: continue

                if isinstance(el, Wall):
                    orig_base_offset = el.get_Parameter(BuiltInParameter.WALL_BASE_OFFSET).AsDouble()
                    orig_top_offset = el.get_Parameter(BuiltInParameter.WALL_TOP_OFFSET).AsDouble()
                    orig_base_lvl_id = el.get_Parameter(BuiltInParameter.WALL_BASE_CONSTRAINT).AsElementId()
                    orig_top_lvl_id = el.get_Parameter(BuiltInParameter.WALL_HEIGHT_TYPE).AsElementId()
                else:
                    orig_base_offset = el.get_Parameter(BuiltInParameter.FAMILY_BASE_LEVEL_OFFSET_PARAM).AsDouble()
                    orig_top_offset = el.get_Parameter(BuiltInParameter.FAMILY_TOP_LEVEL_OFFSET_PARAM).AsDouble()
                    orig_base_lvl_id = el.get_Parameter(BuiltInParameter.FAMILY_BASE_LEVEL_PARAM).AsElementId()
                    orig_top_lvl_id = el.get_Parameter(BuiltInParameter.FAMILY_TOP_LEVEL_PARAM).AsElementId()

                orig_base_lvl = doc.GetElement(orig_base_lvl_id)
                orig_top_lvl = doc.GetElement(orig_top_lvl_id)

                if orig_base_lvl and orig_top_lvl:
                    z_start = min(orig_base_lvl.Elevation, orig_top_lvl.Elevation)
                    z_end = max(orig_base_lvl.Elevation, orig_top_lvl.Elevation)
                    intersecting_levels = [l for l in levels_sorted if (z_start - 0.01) <= l.Elevation <= (z_end + 0.01)]
                else:
                    z_min = bbox.Min.Z
                    z_max = bbox.Max.Z
                    intersecting_levels = [l for l in levels_sorted if (z_min - 0.05) <= l.Elevation <= (z_max + 0.05)]

                if len(intersecting_levels) < 2:
                    continue

                success_cuts = 0
                for i in range(len(intersecting_levels) - 1):
                    bottom_level = intersecting_levels[i]
                    top_level = intersecting_levels[i+1]

                    is_first_piece = (i == 0)
                    is_last_piece = (i == len(intersecting_levels) - 2)

                    target_base_offset = orig_base_offset if is_first_piece else 0.0
                    target_top_offset = orig_top_offset if is_last_piece else 0.0

                    try:
                        new_el_ids = ElementTransformUtils.CopyElement(doc, el.Id, XYZ.Zero)
                        new_el = doc.GetElement(new_el_ids[0])

                        if isinstance(new_el, Wall):
                            p_base = new_el.get_Parameter(BuiltInParameter.WALL_BASE_CONSTRAINT)
                            p_top = new_el.get_Parameter(BuiltInParameter.WALL_HEIGHT_TYPE)
                            p_base_offset = new_el.get_Parameter(BuiltInParameter.WALL_BASE_OFFSET)
                            p_top_offset = new_el.get_Parameter(BuiltInParameter.WALL_TOP_OFFSET)
                        else:
                            p_base = new_el.get_Parameter(BuiltInParameter.FAMILY_BASE_LEVEL_PARAM)
                            p_top = new_el.get_Parameter(BuiltInParameter.FAMILY_TOP_LEVEL_PARAM)
                            p_base_offset = new_el.get_Parameter(BuiltInParameter.FAMILY_BASE_LEVEL_OFFSET_PARAM)
                            p_top_offset = new_el.get_Parameter(BuiltInParameter.FAMILY_TOP_LEVEL_OFFSET_PARAM)

                        if p_base_offset and not p_base_offset.IsReadOnly: p_base_offset.Set(0.0)
                        if p_top_offset and not p_top_offset.IsReadOnly: p_top_offset.Set(0.0)

                        current_base_lvl = doc.GetElement(p_base.AsElementId())
                        if current_base_lvl and bottom_level.Elevation >= current_base_lvl.Elevation:
                            if p_top and not p_top.IsReadOnly: p_top.Set(top_level.Id)
                            if p_base and not p_base.IsReadOnly: p_base.Set(bottom_level.Id)
                        else:
                            if p_base and not p_base.IsReadOnly: p_base.Set(bottom_level.Id)
                            if p_top and not p_top.IsReadOnly: p_top.Set(top_level.Id)

                        if p_base_offset and not p_base_offset.IsReadOnly: p_base_offset.Set(target_base_offset)
                        if p_top_offset and not p_top_offset.IsReadOnly: p_top_offset.Set(target_top_offset)
                        success_cuts += 1
                    except:
                        continue

                if success_cuts > 0:
                    try:
                        doc.Delete(el.Id)
                        processed_count += 1
                    except:
                        pass

        if processed_count > 0:
            forms.toast(u"Đã tách thành công {} đối tượng gốc.".format(processed_count), title=u"Hoàn tất")
        else:
            forms.alert(u"Không có đối tượng nào phù hợp để tách (có thể chúng đã bị tách rồi hoặc không giao cắt với nhiều Level).", title=u"Thông báo")

    if __name__ == '__main__':
        main()

except Exception as e:
    import traceback
    forms.alert("Fatal Error:\n" + traceback.format_exc())