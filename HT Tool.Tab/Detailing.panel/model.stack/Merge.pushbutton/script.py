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

        if len(pre_selected) < 2:
            forms.alert(u"Vui lòng chọn từ 2 Tường/Cột trở lên (cùng nằm trên một trục dọc) để thực hiện lệnh Gộp (Merge)!", exitscript=True)

        shared_ui_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), 'shared_ui')
        if shared_ui_path not in sys.path:
            sys.path.append(shared_ui_path)
            
        from split_merge_view import SplitMergeView
        ui = SplitMergeView(os.path.join(shared_ui_path, 'split_merge_ui.xaml'), pre_selected, "merge")
        ui.ShowDialog()
        
        if not ui.is_accepted:
            return

        def get_z_min(element):
            bbox = element.get_BoundingBox(None)
            return bbox.Min.Z if bbox else 0

        elements_sorted = sorted(pre_selected, key=get_z_min)
        lowest_el = elements_sorted[0]
        highest_el = elements_sorted[-1]

        with revit.Transaction("Gộp Element Theo Level"):
            try:
                if isinstance(highest_el, Wall):
                    top_lvl_id = highest_el.get_Parameter(BuiltInParameter.WALL_HEIGHT_TYPE).AsElementId()
                    top_offset = highest_el.get_Parameter(BuiltInParameter.WALL_TOP_OFFSET).AsDouble()
                else:
                    top_lvl_id = highest_el.get_Parameter(BuiltInParameter.FAMILY_TOP_LEVEL_PARAM).AsElementId()
                    top_offset = highest_el.get_Parameter(BuiltInParameter.FAMILY_TOP_LEVEL_OFFSET_PARAM).AsDouble()

                if isinstance(lowest_el, Wall):
                    p_top_lvl = lowest_el.get_Parameter(BuiltInParameter.WALL_HEIGHT_TYPE)
                    p_top_offset = lowest_el.get_Parameter(BuiltInParameter.WALL_TOP_OFFSET)
                else:
                    p_top_lvl = lowest_el.get_Parameter(BuiltInParameter.FAMILY_TOP_LEVEL_PARAM)
                    p_top_offset = lowest_el.get_Parameter(BuiltInParameter.FAMILY_TOP_LEVEL_OFFSET_PARAM)

                if p_top_lvl and not p_top_lvl.IsReadOnly:
                    p_top_lvl.Set(top_lvl_id)
                if p_top_offset and not p_top_offset.IsReadOnly:
                    p_top_offset.Set(top_offset)

                for el in elements_sorted[1:]:
                    doc.Delete(el.Id)

                forms.toast(u"Đã gộp thành công {} đối tượng thành 1.".format(len(elements_sorted)), title=u"Hoàn tất")
                
            except Exception as e:
                forms.alert(u"Có lỗi trong quá trình gộp:\n" + str(e))

    if __name__ == '__main__':
        main()

except Exception as e:
    import traceback
    forms.alert("Fatal Error:\n" + traceback.format_exc())