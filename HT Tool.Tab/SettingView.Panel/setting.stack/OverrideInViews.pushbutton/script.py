# -*- coding: utf-8 -*-
import sys
import os
import clr
import traceback
clr.AddReference('RevitAPI')
from Autodesk.Revit.DB import *
from pyrevit import revit, forms
from System.Collections.Generic import List

doc = revit.doc
uidoc = revit.uidoc

def get_solid_fill_pattern(doc):
    fpes = FilteredElementCollector(doc).OfClass(FillPatternElement).ToElements()
    for fpe in fpes:
        if fpe.GetFillPattern().IsSolidFill:
            return fpe.Id
    return ElementId.InvalidElementId

def get_solid_line_pattern(doc):
    return LinePatternElement.GetSolidPatternId()

def main():
    sel_ids = uidoc.Selection.GetElementIds()
    if not sel_ids:
        forms.alert(u"Vui lòng quét chọn các đối tượng cần Override trước khi chạy công cụ!", exitscript=True)

    elements = [doc.GetElement(eid) for eid in sel_ids]

    # Find views where elements are visible
    all_views = FilteredElementCollector(doc).OfClass(View).WhereElementIsNotElementType().ToElements()
    valid_views = []
    
    ids_to_check = List[ElementId](sel_ids)
    filter_set = ElementIdSetFilter(ids_to_check)
    
    for v in all_views:
        if v.IsTemplate: continue
        # USER REQUEST: Bỏ qua view 3D, chỉ tìm kiếm trên view floor plan
        if v.ViewType not in [ViewType.FloorPlan, ViewType.EngineeringPlan, ViewType.CeilingPlan, ViewType.AreaPlan]:
            continue
            
        try:
            collector = FilteredElementCollector(doc, v.Id).WherePasses(filter_set)
            if collector.GetElementCount() > 0:
                valid_views.append(v)
        except:
            pass

    if not valid_views:
        forms.alert(u"Không tìm thấy Mặt Bằng nào chứa các đối tượng đang chọn.", exitscript=True)

    # Get Patterns
    line_patterns = FilteredElementCollector(doc).OfClass(LinePatternElement).ToElements()
    fill_patterns = FilteredElementCollector(doc).OfClass(FillPatternElement).ToElements()

    shared_ui_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'shared_ui')
    if shared_ui_path not in sys.path:
        sys.path.append(shared_ui_path)
        
    from override_view import OverrideView
    ui = OverrideView(os.path.join(shared_ui_path, 'override_ui.xaml'), valid_views, line_patterns, fill_patterns)
    ui.ShowDialog()

    if not ui.is_accepted and not ui.is_reset:
        return

    solid_fill_id = get_solid_fill_pattern(doc)
    solid_line_id = get_solid_line_pattern(doc)

    with revit.Transaction("Override Graphics In Floor Plans"):
        for v in ui.selected_views:
            for eid in sel_ids:
                if ui.is_reset:
                    ogs = OverrideGraphicSettings()
                    v.SetElementOverrides(eid, ogs)
                    continue

                ogs = OverrideGraphicSettings()
                
                # Projection Lines
                w = ui.CboProjLineWeight.SelectedItem
                if w and w.Id != -1: ogs.SetProjectionLineWeight(w.Id)
                if ui.proj_line_color: ogs.SetProjectionLineColor(ui.proj_line_color)
                
                lp = ui.CboProjLinePattern.SelectedItem
                if lp:
                    if lp.Id == -1: ogs.SetProjectionLinePatternId(solid_line_id)
                    elif lp.Id: ogs.SetProjectionLinePatternId(lp.Id)
                    
                # Projection Fill
                if ui.proj_fill_color: ogs.SetSurfaceForegroundPatternColor(ui.proj_fill_color)
                fp = ui.CboProjFillPattern.SelectedItem
                if fp:
                    if fp.Id == -1: ogs.SetSurfaceForegroundPatternId(solid_fill_id)
                    elif fp.Id: ogs.SetSurfaceForegroundPatternId(fp.Id)

                # Cut Lines
                cw = ui.CboCutLineWeight.SelectedItem
                if cw and cw.Id != -1: ogs.SetCutLineWeight(cw.Id)
                if ui.cut_line_color: ogs.SetCutLineColor(ui.cut_line_color)
                
                clp = ui.CboCutLinePattern.SelectedItem
                if clp:
                    if clp.Id == -1: ogs.SetCutLinePatternId(solid_line_id)
                    elif clp.Id: ogs.SetCutLinePatternId(clp.Id)

                # Cut Fill
                if ui.cut_fill_color: ogs.SetCutForegroundPatternColor(ui.cut_fill_color)
                cfp = ui.CboCutFillPattern.SelectedItem
                if cfp:
                    if cfp.Id == -1: ogs.SetCutForegroundPatternId(solid_fill_id)
                    elif cfp.Id: ogs.SetCutForegroundPatternId(cfp.Id)

                # Halftone & Transparency
                if ui.ChkHalftone.IsChecked:
                    ogs.SetHalftone(True)
                
                transparency = int(ui.SldTransparency.Value)
                if transparency > 0:
                    ogs.SetSurfaceTransparency(transparency)

                try:
                    v.SetElementOverrides(eid, ogs)
                except:
                    pass

    if ui.is_reset:
        forms.toast(u"Đã Reset Override cho {} đối tượng trên {} Floor Plan.".format(len(sel_ids), len(ui.selected_views)), title="Thành công")
    else:
        forms.toast(u"Đã Apply Override cho {} đối tượng trên {} Floor Plan.".format(len(sel_ids), len(ui.selected_views)), title="Thành công")

try:
    main()
except Exception as e:
    forms.alert("Lỗi Script:\n" + traceback.format_exc())