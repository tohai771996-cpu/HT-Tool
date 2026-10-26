# -*- coding: utf-8 -*-
import clr
import traceback

clr.AddReference('RevitAPI')
clr.AddReference('RevitAPIUI')

from Autodesk.Revit.DB import *
from Autodesk.Revit.UI.Selection import ObjectType, ISelectionFilter
from Autodesk.Revit.Exceptions import OperationCanceledException

from pyrevit import revit, script, forms

doc = revit.doc
uidoc = revit.uidoc

class SolidElementFilter(ISelectionFilter):
    def AllowElement(self, elem):
        # Allow elements that have a category (filter out abstract objects)
        return elem.Category is not None
    def AllowReference(self, ref, pos):
        return False

def get_element_cg(element):
    opt = Options()
    opt.DetailLevel = ViewDetailLevel.Fine
    geom_elem = element.get_Geometry(opt)
    if not geom_elem: return None
    
    total_volume = 0
    cg = XYZ.Zero
    
    for geom_obj in geom_elem:
        if isinstance(geom_obj, Solid) and geom_obj.Volume > 0:
            vol = geom_obj.Volume
            total_volume += vol
            cg += geom_obj.ComputeCentroid() * vol
        elif isinstance(geom_obj, GeometryInstance):
            inst_geom = geom_obj.GetInstanceGeometry()
            for inst_obj in inst_geom:
                if isinstance(inst_obj, Solid) and inst_obj.Volume > 0:
                    vol = inst_obj.Volume
                    total_volume += vol
                    cg += inst_obj.ComputeCentroid() * vol
                    
    if total_volume > 0:
        return cg / total_volume
    return None

def place_cg_annotation():
    try:
        family_name = "G central panel"
        
        # Check if family exists
        symbol = None
        collector = FilteredElementCollector(doc).OfClass(FamilySymbol).OfCategory(BuiltInCategory.OST_GenericAnnotation)
        for fs in collector:
            try:
                sym_name = fs.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM).AsString()
                fam_name = ""
                if hasattr(fs, 'FamilyName'):
                    fam_name = fs.FamilyName
                elif hasattr(fs, 'Family') and fs.Family:
                    fam_name = fs.Family.Name
                    
                if fam_name == family_name or sym_name == family_name:
                    symbol = fs
                    break
            except:
                pass
                
        if not symbol:
            forms.alert(u"Không tìm thấy Generic Annotation có tên: '{}'. Vui lòng load family vào dự án trước.".format(family_name))
            return
            
        count = 0
        with revit.TransactionGroup("Place CG Annotation"):
            try:
                while True:
                    ref = uidoc.Selection.PickObject(ObjectType.Element, SolidElementFilter(), u"Chọn tấm tường/đối tượng để lấy trọng tâm (Bấm ESC để hoàn thành)")
                    element = doc.GetElement(ref.ElementId)
                    
                    cg = get_element_cg(element)
                    if not cg:
                        forms.alert(u"Không thể trích xuất hình khối 3D để tính toán trọng tâm của cấu kiện này.")
                        continue
                        
                    with revit.Transaction("Place CG"):
                        if not symbol.IsActive:
                            symbol.Activate()
                            doc.Regenerate()
                            
                        # Place annotation at the calculated CG
                        inst = doc.Create.NewFamilyInstance(cg, symbol, doc.ActiveView)
                        count += 1
            except OperationCanceledException:
                pass
            except Exception as e:
                forms.alert("Lỗi CG Panel: " + traceback.format_exc())
        
        if 'count' in locals() and count > 0:
            forms.toast(
                u"Đã đặt {} ký hiệu trọng tâm.".format(count),
                title=u"CG Panel"
            )
    except Exception as e:
        forms.alert("Lỗi không mong muốn: " + traceback.format_exc())

if __name__ == '__main__':
    place_cg_annotation()
