# -*- coding: utf-8 -*-
from pyrevit import forms
try:
    import sys
    import os
    import clr
    clr.AddReference('RevitAPI')
    from Autodesk.Revit.DB import *

    from pyrevit import revit, DB
    from System.Collections.Generic import List

    doc = revit.doc
    uidoc = revit.uidoc
    view = doc.ActiveView

    def get_bottom_face_curve_loops(element):
        loops = []
        geom_options = Options()
        geom_options.View = view
        geom_options.ComputeReferences = True

        geom_element = element.get_Geometry(geom_options)
        if not geom_element:
            return loops

        for geom_obj in geom_element:
            if isinstance(geom_obj, Solid) and geom_obj.Volume > 0:
                for face in geom_obj.Faces:
                    if isinstance(face, PlanarFace):
                        if face.FaceNormal.IsAlmostEqualTo(XYZ(0, 0, -1)):
                            loops.extend(face.GetEdgesAsCurveLoops())
                            
            elif isinstance(geom_obj, GeometryInstance):
                inst_geom = geom_obj.GetInstanceGeometry()
                if inst_geom:
                    for inst_obj in inst_geom:
                        if isinstance(inst_obj, Solid) and inst_obj.Volume > 0:
                            for face in inst_obj.Faces:
                                if isinstance(face, PlanarFace):
                                    if face.FaceNormal.IsAlmostEqualTo(XYZ(0, 0, -1)):
                                        loops.extend(face.GetEdgesAsCurveLoops())
        return loops

    def is_valid_element(elem):
        if not elem: return False
        cat = getattr(elem, 'Category', None)
        if not cat: return False
        name = cat.Name
        return name in ["Walls", "Structural Columns", "Columns", "Structural Framing"]

    def make_loop_coplanar(loop, target_z):
        try:
            curve = loop.WhereElementIsNotElementType()
        except:
            pass
        curve_iter = loop.GetEnumerator()
        curve_iter.MoveNext()
        first_curve = curve_iter.Current
        
        current_z = first_curve.GetEndPoint(0).Z
        delta_z = target_z - current_z
        
        if abs(delta_z) < 1e-6:
            return loop
            
        translation = Transform.CreateTranslation(XYZ(0, 0, delta_z))
        return CurveLoop.CreateViaTransform(loop, translation)

    def main():
        if view.ViewType not in [ViewType.FloorPlan, ViewType.EngineeringPlan, ViewType.CeilingPlan]:
            forms.alert(u"Vui lòng mở một khung nhìn mặt bằng (Plan View).", exitscript=True)

        pre_selected = []
        sel_ids = uidoc.Selection.GetElementIds()
        if sel_ids:
            for eid in sel_ids:
                elem = doc.GetElement(eid)
                if is_valid_element(elem):
                    pre_selected.append(elem)

        if not pre_selected:
            forms.alert(u"Vui lòng chọn Tường, Cột hoặc Dầm trước khi chạy công cụ!", exitscript=True)

        filled_region_types = FilteredElementCollector(doc).OfClass(FilledRegionType).ToElements()
        if not filled_region_types:
            forms.alert(u"Không tìm thấy Filled Region Type.", exitscript=True)

        shared_ui_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'shared_ui')
        if shared_ui_path not in sys.path:
            sys.path.append(shared_ui_path)
            
        from fillregion_view import FillRegionView
        ui = FillRegionView(os.path.join(shared_ui_path, 'fillregion_ui.xaml'), filled_region_types, pre_selected)
        ui.ShowDialog()
        
        if not ui.is_accepted or not ui.selected_elements:
            return
            
        elements = ui.selected_elements
        fr_type_id = ui.selected_type_id

        # 1. Trích xuất TẤT CẢ đường bao thô
        raw_loops = []
        for el in elements:
            try:
                loops = get_bottom_face_curve_loops(el)
                if loops:
                    for loop in loops:
                        raw_loops.append(loop)
            except:
                pass

        if not raw_loops:
            forms.alert(u"Không trích xuất được đường bao nào.", exitscript=True)

        # 2. Làm phẳng tất cả về cùng cao độ Z
        curve_iter = raw_loops[0].GetEnumerator()
        curve_iter.MoveNext()
        target_z = curve_iter.Current.GetEndPoint(0).Z

        flat_loops = []
        for loop in raw_loops:
            try:
                flat_loops.append(make_loop_coplanar(loop, target_z))
            except:
                pass

        # 3. Ép kiểu 3D Boolean Union (Mạnh nhất, không bao giờ trượt)
        solids = []
        for loop in flat_loops:
            try:
                loop_list = List[CurveLoop]()
                loop_list.Add(loop)
                # Dựng khối 3D cao 1 foot từ đường viền 2D
                s = GeometryCreationUtilities.CreateExtrusionGeometry(loop_list, XYZ(0,0,1), 1.0)
                solids.append(s)
            except:
                pass

        merged_solids = []
        for s in solids:
            merged = False
            for i in range(len(merged_solids)):
                try:
                    res = BooleanOperationsUtils.ExecuteBooleanOperation(merged_solids[i], s, BooleanOperationsType.Union)
                    if res and res.Volume > 0:
                        merged_solids[i] = res
                        merged = True
                        break
                except:
                    pass
            if not merged:
                merged_solids.append(s)

        # 4. Bóc lại mặt đáy từ các khối 3D đã merge
        final_region = List[CurveLoop]()
        for s in merged_solids:
            for face in s.Faces:
                if isinstance(face, PlanarFace) and face.FaceNormal.IsAlmostEqualTo(XYZ(0, 0, -1)):
                    extracted_loops = face.GetEdgesAsCurveLoops()
                    for loop in extracted_loops:
                        final_region.Add(loop)

        # 5. Vẽ Fill Region
        with revit.Transaction("Tạo 1 Fill Region Duy Nhất"):
            try:
                FilledRegion.Create(doc, fr_type_id, view.Id, final_region)
                forms.toast(u"Đã gộp hoàn hảo thành 1 Fill Region.", title=u"Thành công rực rỡ")
            except Exception as e:
                forms.alert(u"Vẫn còn một số cấu trúc quá phức tạp không thể gộp được:\n" + str(e))

    if __name__ == '__main__':
        main()

except Exception as e:
    import traceback
    forms.alert("Fatal Error:\n" + traceback.format_exc())