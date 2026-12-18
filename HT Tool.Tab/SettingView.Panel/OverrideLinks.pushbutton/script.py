# -*- coding: utf-8 -*-
"""
Override File Links (Revit, IFC, CAD)
Author: Hai To (HPCE Pty Ltd)
Extension: HT Tool
"""
import sys
import os
import traceback
import clr

clr.AddReference('RevitAPI')
clr.AddReference('RevitAPIUI')

from Autodesk.Revit.DB import (
    FilteredElementCollector,
    RevitLinkInstance,
    ImportInstance,
    View,
    ViewType,
    OverrideGraphicSettings,
    LinePatternElement,
    BuiltInParameter,
    ElementId
)
from System.Collections.Generic import List
from pyrevit import revit, forms

doc = revit.doc
uidoc = revit.uidoc

# Add shared_ui to sys.path
shared_ui_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'shared_ui')
if shared_ui_dir not in sys.path:
    sys.path.insert(0, shared_ui_dir)

from override_links_view import OverrideLinksView, LinkItemWrapper, ViewItemWrapper


def get_link_display_name(doc, link_elem, is_cad=False):
    """Lấy tên hiển thị trực quan và thân thiện nhất cho file Link."""
    try:
        type_id = link_elem.GetTypeId()
        type_elem = doc.GetElement(type_id) if type_id and type_id != ElementId.InvalidElementId else None

        if is_cad:
            if type_elem:
                p = type_elem.get_Parameter(BuiltInParameter.IMPORT_SYMBOL_NAME)
                if p and p.AsString():
                    return p.AsString()
                if hasattr(type_elem, "Name") and type_elem.Name:
                    return type_elem.Name
            cat = link_elem.Category
            if cat and cat.Name:
                return cat.Name
            return u"CAD File (ID: {})".format(link_elem.Id.IntegerValue)
        else:
            # Revit / IFC Link
            if type_elem:
                p = type_elem.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
                if p and p.AsString():
                    return p.AsString()
                if hasattr(type_elem, "Name") and type_elem.Name:
                    return type_elem.Name
            if hasattr(link_elem, "Name") and link_elem.Name:
                return link_elem.Name
            return u"Link Instance (ID: {})".format(link_elem.Id.IntegerValue)
    except Exception:
        return u"Link Item (ID: {})".format(link_elem.Id.IntegerValue)


def collect_file_links(doc):
    """Thu thập toàn bộ Revit Links, IFC Links và CAD Links/Imports."""
    link_items = []
    seen_ids = set()

    # 1. Revit Links & IFC Links
    revit_links = FilteredElementCollector(doc).OfClass(RevitLinkInstance).WhereElementIsNotElementType().ToElements()
    for rl in revit_links:
        if rl.Id.IntegerValue in seen_ids:
            continue
        seen_ids.add(rl.Id.IntegerValue)

        raw_name = get_link_display_name(doc, rl, is_cad=False)
        name_lower = raw_name.lower()

        # Nhận diện IFC vs Revit Link thuần túy
        if ".ifc" in name_lower:
            cat_tag = "[IFC]"
            badge_hex = "#059669"  # Emerald green
        else:
            cat_tag = "[RVT]"
            badge_hex = "#2563EB"  # Royal blue

        display_name = u"{} {}".format(cat_tag, raw_name)
        full_name = u"Revit/IFC Link: {} (ElementId: {})".format(raw_name, rl.Id.IntegerValue)
        link_items.append(LinkItemWrapper(display_name, full_name, rl.Id, cat_tag, badge_hex, is_selected=True))

    # 2. CAD Links & Imports
    cad_instances = FilteredElementCollector(doc).OfClass(ImportInstance).WhereElementIsNotElementType().ToElements()
    for ci in cad_instances:
        if ci.Id.IntegerValue in seen_ids:
            continue
        seen_ids.add(ci.Id.IntegerValue)

        raw_name = get_link_display_name(doc, ci, is_cad=True)
        if getattr(ci, "IsLinked", False):
            cat_tag = "[CAD-Link]"
            badge_hex = "#D97706"  # Amber
        else:
            cat_tag = "[CAD-Import]"
            badge_hex = "#9333EA"  # Purple

        display_name = u"{} {}".format(cat_tag, raw_name)
        full_name = u"CAD Instance: {} (ElementId: {})".format(raw_name, ci.Id.IntegerValue)
        link_items.append(LinkItemWrapper(display_name, full_name, ci.Id, cat_tag, badge_hex, is_selected=True))

    return sorted(link_items, key=lambda x: (x.CategoryTag, x.DisplayName))


def collect_views(doc):
    """Thu thập danh sách Views hợp lệ và View Templates."""
    view_items = []
    all_views = FilteredElementCollector(doc).OfClass(View).WhereElementIsNotElementType().ToElements()

    type_mapping = {
        ViewType.FloorPlan: ("[Plan]", "#0284C7"),
        ViewType.EngineeringPlan: ("[Struct-Plan]", "#0284C7"),
        ViewType.CeilingPlan: ("[Ceiling]", "#0284C7"),
        ViewType.ThreeD: ("[3D]", "#EA580C"),
        ViewType.Section: ("[Section]", "#16A34A"),
        ViewType.Elevation: ("[Elevation]", "#475569"),
        ViewType.Detail: ("[Detail]", "#0D9488"),
        ViewType.AreaPlan: ("[Area]", "#0284C7"),
    }

    for v in all_views:
        # Bỏ qua view nội bộ không hỗ trợ Graphic Override
        if v.ViewType in [ViewType.Legend, ViewType.Schedule, ViewType.DrawingSheet, 
                          ViewType.SystemBrowser, ViewType.ProjectBrowser, ViewType.Internal]:
            continue

        if v.IsTemplate:
            view_items.append(ViewItemWrapper(u"[Template] " + v.Name, v, "[Template]", "#7C3AED", is_selected=False))
            continue

        tag, color = type_mapping.get(v.ViewType, ("[View]", "#64748B"))
        view_items.append(ViewItemWrapper(u"{} {}".format(tag, v.Name), v, tag, color, is_selected=False))

    return sorted(view_items, key=lambda x: (x.ViewTypeTag != "[Template]", x.ViewTypeTag, x.DisplayName))


def main():
    if not doc:
        forms.alert(u"Không tìm thấy tài liệu Revit đang mở!", exitscript=True)

    link_items = collect_file_links(doc)
    if not link_items:
        forms.alert(u"Trong dự án hiện tại không có bất kỳ File Link (Revit, IFC, CAD) nào!", exitscript=True)

    view_items = collect_views(doc)
    active_view = uidoc.ActiveView if uidoc else doc.ActiveView
    line_patterns = FilteredElementCollector(doc).OfClass(LinePatternElement).ToElements()

    xaml_path = os.path.join(shared_ui_dir, 'override_links_ui.xaml')
    if not os.path.exists(xaml_path):
        forms.alert(u"Không tìm thấy file giao diện:\n" + xaml_path, exitscript=True)

    ui = OverrideLinksView(xaml_path, link_items, view_items, active_view, line_patterns)
    ui.ShowDialog()

    if not ui.is_accepted:
        return

    selected_links = ui.selected_links
    selected_views = ui.selected_views

    if not selected_links or not selected_views:
        return

    solid_lp_id = LinePatternElement.GetSolidPatternId()

    # Build Overrides Settings if not reset
    ogs = None
    vis_mode = ui.CboVisibility.SelectedIndex  # 0: Keep, 1: Unhide, 2: Hide

    if not ui.is_reset:
        ogs = OverrideGraphicSettings()

        # Halftone
        if ui.ChkHalftone.IsChecked:
            ogs.SetHalftone(True)

        # Transparency
        trans = int(ui.SldTransparency.Value)
        if trans > 0:
            ogs.SetSurfaceTransparency(trans)

        # Projection Line Weight
        pw = ui.CboProjLineWeight.SelectedItem
        if pw and pw.Id > 0:
            ogs.SetProjectionLineWeight(pw.Id)

        # Projection Line Color
        if ui.proj_line_color:
            ogs.SetProjectionLineColor(ui.proj_line_color)

        # Projection Line Pattern
        plp = ui.CboProjLinePattern.SelectedItem
        if plp:
            if plp.Id == -1:
                ogs.SetProjectionLinePatternId(solid_lp_id)
            elif plp.Id:
                ogs.SetProjectionLinePatternId(plp.Id)

        # Cut Line Weight
        cw = ui.CboCutLineWeight.SelectedItem
        if cw and cw.Id > 0:
            ogs.SetCutLineWeight(cw.Id)

        # Cut Line Color
        if ui.cut_line_color:
            ogs.SetCutLineColor(ui.cut_line_color)

        # Cut Line Pattern
        clp = ui.CboCutLinePattern.SelectedItem
        if clp:
            if clp.Id == -1:
                ogs.SetCutLinePatternId(solid_lp_id)
            elif clp.Id:
                ogs.SetCutLinePatternId(clp.Id)

    # EXECUTE TRANSACTION
    tx_name = "Reset Link Graphic Overrides" if ui.is_reset else "Override File Link Graphics"
    success_count = 0

    with revit.Transaction(tx_name):
        for v in selected_views:
            for link_item in selected_links:
                eid = link_item.Id
                try:
                    if ui.is_reset:
                        # Clear Element Overrides
                        clean_ogs = OverrideGraphicSettings()
                        v.SetElementOverrides(eid, clean_ogs)
                        # Unhide if it was hidden
                        if v.IsElementHidden(eid):
                            v.UnhideElements(List[ElementId]([eid]))
                        success_count += 1
                    else:
                        # Apply Element Overrides
                        v.SetElementOverrides(eid, ogs)

                        # Handle Visibility
                        if vis_mode == 1:  # Unhide
                            if v.IsElementHidden(eid):
                                v.UnhideElements(List[ElementId]([eid]))
                        elif vis_mode == 2:  # Hide
                            if not v.IsElementHidden(eid) and v.CanCategoryBeHidden(v.Document.GetElement(eid).Category.Id):
                                v.HideElements(List[ElementId]([eid]))

                        success_count += 1
                except Exception:
                    # Ignore single locked view or un-overridable link quietly
                    pass

        # Rule 7: Force Regenerate before commit and Refresh Canvas Viewport
        try:
            doc.Regenerate()
        except Exception:
            pass

    try:
        if uidoc:
            uidoc.RefreshActiveView()
    except Exception:
        pass

    action_text = u"Reset về mặc định" if ui.is_reset else u"Áp dụng Override"
    msg = u"Đã {} thành công cho {} file link trên {} views/templates!".format(
        action_text, len(selected_links), len(selected_views)
    )
    forms.toast(msg, title="HPCE HT Tool")


if __name__ == '__main__':
    try:
        main()
    except Exception as ex:
        forms.alert(u"Lỗi thực thi Override Links:\n" + traceback.format_exc())
