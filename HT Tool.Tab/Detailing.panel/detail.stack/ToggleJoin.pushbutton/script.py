# -*- coding: utf-8 -*-
"""
pyRevit Script: Allow / Disallow Join (Tường, Cột, Dầm)
Tác giả: Antigravity AI
Chức năng: Bật / Tắt chế độ tự động nối (Allow/Disallow Join) và Unjoin Geometry cho Tường, Dầm, Cột (Hỗ trợ Revit 2024 - 2026+ và tự động lưu cài đặt).
"""

import os
import sys
import json
import clr

clr.AddReference('RevitAPI')
clr.AddReference('RevitAPIUI')

from Autodesk.Revit.DB import (
    FilteredElementCollector,
    BuiltInCategory,
    Wall,
    WallUtils,
    FamilyInstance,
    JoinGeometryUtils,
    View,
    ElementId,
    Transaction
)
from Autodesk.Revit.DB.Structure import StructuralFramingUtils
from Autodesk.Revit.UI.Selection import ObjectType, ISelectionFilter
from Autodesk.Revit.Exceptions import OperationCanceledException

from pyrevit import revit, DB, UI, forms, script

logger = script.get_logger()
doc = revit.doc
uidoc = revit.uidoc

current_dir = os.path.dirname(os.path.abspath(__file__))
xaml_file = os.path.join(current_dir, "ui.xaml")
settings_file = os.path.join(current_dir, "settings.json")

def load_settings():
    defaults = {
        "check_wall": True,
        "check_beam": True,
        "check_column": True,
        "action": "disallow",
        "unjoin_geom": True,
        "end_choice": "both",
        "scope": "selection"
    }
    try:
        from ht_core import user_config
        return user_config.load_config("ToggleJoin", defaults=defaults, default_json_path=settings_file)
    except Exception:
        if os.path.exists(settings_file):
            try:
                with open(settings_file, "r") as f:
                    defaults.update(json.load(f))
            except Exception:
                pass
        return defaults

def save_settings(data):
    try:
        from ht_core import user_config
        user_config.save_config("ToggleJoin", data)
    except Exception as ex:
        logger.warning(u"Không thể lưu settings: {}".format(ex))

OST_BEAM = int(BuiltInCategory.OST_StructuralFraming)
OST_STR_COL = int(BuiltInCategory.OST_StructuralColumns)
OST_COL = int(BuiltInCategory.OST_Columns)

def get_id_value(elem_or_id):
    if not elem_or_id:
        return -1
    eid = elem_or_id.Id if hasattr(elem_or_id, 'Id') else elem_or_id
    if hasattr(eid, 'Value'):
        return int(eid.Value)
    elif hasattr(eid, 'IntegerValue'):
        return int(eid.IntegerValue)
    return int(eid)

def is_beam_element(elem):
    if isinstance(elem, FamilyInstance) and elem.Category:
        return get_id_value(elem.Category) == OST_BEAM
    return False

def is_column_element(elem):
    if isinstance(elem, FamilyInstance) and elem.Category:
        c_id = get_id_value(elem.Category)
        return c_id in [OST_STR_COL, OST_COL]
    return False

class ElementSelectionFilter(ISelectionFilter):
    def __init__(self, check_wall, check_beam, check_column):
        self.check_wall = check_wall
        self.check_beam = check_beam
        self.check_column = check_column

    def AllowElement(self, elem):
        if not elem:
            return False
        if self.check_wall and isinstance(elem, Wall):
            return True
        if self.check_beam and is_beam_element(elem):
            return True
        if self.check_column and is_column_element(elem):
            return True
        return False

    def AllowReference(self, ref, pos):
        return False

class ToggleJoinView(forms.WPFWindow):
    def __init__(self, xaml_path, settings):
        forms.WPFWindow.__init__(self, xaml_path)
        self.is_accepted = False

        # Restore saved settings
        try:
            self.ChkWall.IsChecked = settings.get("check_wall", True)
            self.ChkBeam.IsChecked = settings.get("check_beam", True)
            self.ChkColumn.IsChecked = settings.get("check_column", True)

            if settings.get("action", "disallow") == "disallow":
                self.RadioDisallow.IsChecked = True
            else:
                self.RadioAllow.IsChecked = True

            self.ChkUnjoinGeom.IsChecked = settings.get("unjoin_geom", True)

            end = settings.get("end_choice", "both")
            if end == "end0":
                self.RadioEnd0.IsChecked = True
            elif end == "end1":
                self.RadioEnd1.IsChecked = True
            else:
                self.RadioEndBoth.IsChecked = True

            if settings.get("scope", "selection") == "selection":
                self.RadioScopeSelection.IsChecked = True
            else:
                self.RadioScopeActiveView.IsChecked = True
        except Exception as ex:
            logger.warning(u"Lỗi khôi phục tùy chọn ToggleJoin: {}".format(ex))

        self.BtnExecute.Click += self.on_execute
        self.BtnCancel.Click += self.on_cancel

    def on_execute(self, sender, args):
        self.is_accepted = True
        self.Close()

    def on_cancel(self, sender, args):
        self.Close()

def apply_join_action(elem, action, end_choice, unjoin_geom):
    modified = False

    # 1. Tường (Wall)
    if isinstance(elem, Wall):
        if action == 'disallow':
            if end_choice in ['both', 'end0']:
                if WallUtils.IsWallJoinAllowedAtEnd(elem, 0):
                    WallUtils.DisallowWallJoinAtEnd(elem, 0)
                    modified = True
            if end_choice in ['both', 'end1']:
                if WallUtils.IsWallJoinAllowedAtEnd(elem, 1):
                    WallUtils.DisallowWallJoinAtEnd(elem, 1)
                    modified = True
        elif action == 'allow':
            if end_choice in ['both', 'end0']:
                if not WallUtils.IsWallJoinAllowedAtEnd(elem, 0):
                    WallUtils.AllowWallJoinAtEnd(elem, 0)
                    modified = True
            if end_choice in ['both', 'end1']:
                if not WallUtils.IsWallJoinAllowedAtEnd(elem, 1):
                    WallUtils.AllowWallJoinAtEnd(elem, 1)
                    modified = True

    # 2. Dầm (Structural Framing / Beam)
    elif is_beam_element(elem):
        try:
            if action == 'disallow':
                if end_choice in ['both', 'end0']:
                    if StructuralFramingUtils.IsJoinAllowedAtEnd(elem, 0):
                        StructuralFramingUtils.DisallowJoinAtEnd(elem, 0)
                        modified = True
                if end_choice in ['both', 'end1']:
                    if StructuralFramingUtils.IsJoinAllowedAtEnd(elem, 1):
                        StructuralFramingUtils.DisallowJoinAtEnd(elem, 1)
                        modified = True
            elif action == 'allow':
                if end_choice in ['both', 'end0']:
                    if not StructuralFramingUtils.IsJoinAllowedAtEnd(elem, 0):
                        StructuralFramingUtils.AllowJoinAtEnd(elem, 0)
                        modified = True
                if end_choice in ['both', 'end1']:
                    if not StructuralFramingUtils.IsJoinAllowedAtEnd(elem, 1):
                        StructuralFramingUtils.AllowJoinAtEnd(elem, 1)
                        modified = True
        except Exception as ex:
            logger.warning(u"Lỗi khi xử lý dầm ID {}: {}".format(elem.Id, ex))

    # 3. Unjoin / Join Geometry hình học cho Cột, Tường, Dầm
    if unjoin_geom:
        try:
            joined_ids = JoinGeometryUtils.GetJoinedElements(doc, elem)
            if joined_ids:
                for j_id in joined_ids:
                    other_elem = doc.GetElement(j_id)
                    if other_elem:
                        if action == 'disallow':
                            if JoinGeometryUtils.AreElementsJoined(doc, elem, other_elem):
                                JoinGeometryUtils.UnjoinGeometry(doc, elem, other_elem)
                                modified = True
                        elif action == 'allow':
                            if not JoinGeometryUtils.AreElementsJoined(doc, elem, other_elem):
                                try:
                                    JoinGeometryUtils.JoinGeometry(doc, elem, other_elem)
                                    modified = True
                                except Exception:
                                    pass
        except Exception:
            pass

    return modified

def main():
    if not os.path.exists(xaml_file):
        forms.alert(u"Không tìm thấy tệp giao diện ui.xaml!", exitscript=True)

    saved_settings = load_settings()

    try:
        ui = ToggleJoinView(xaml_file, saved_settings)
        ui.show_dialog()
    except Exception as ex:
        logger.error(u"Lỗi khi tải giao diện ui.xaml: {}".format(ex))
        forms.alert(u"Lỗi khi tải giao diện ui.xaml:\n{}".format(ex), exitscript=True)

    if not ui.is_accepted:
        script.exit()

    check_wall = ui.ChkWall.IsChecked
    check_beam = ui.ChkBeam.IsChecked
    check_column = ui.ChkColumn.IsChecked

    if not check_wall and not check_beam and not check_column:
        forms.alert(u"Bạn chưa chọn loại đối tượng nào (Tường, Dầm hoặc Cột)!", exitscript=True)

    action = 'disallow' if ui.RadioDisallow.IsChecked else 'allow'
    unjoin_geom = ui.ChkUnjoinGeom.IsChecked

    end_choice = 'both'
    if ui.RadioEnd0.IsChecked:
        end_choice = 'end0'
    elif ui.RadioEnd1.IsChecked:
        end_choice = 'end1'

    scope = 'selection' if ui.RadioScopeSelection.IsChecked else 'active_view'

    # Save user choices for next time
    new_settings = {
        "check_wall": bool(check_wall),
        "check_beam": bool(check_beam),
        "check_column": bool(check_column),
        "action": action,
        "unjoin_geom": bool(unjoin_geom),
        "end_choice": end_choice,
        "scope": scope
    }
    save_settings(new_settings)

    elements_to_process = []

    if scope == 'selection':
        sel_filter = ElementSelectionFilter(check_wall, check_beam, check_column)
        
        selected_ids = uidoc.Selection.GetElementIds()
        if selected_ids:
            for eid in selected_ids:
                el = doc.GetElement(eid)
                if sel_filter.AllowElement(el):
                    elements_to_process.append(el)

        if not elements_to_process:
            try:
                refs = uidoc.Selection.PickObjects(
                    ObjectType.Element,
                    sel_filter,
                    u"Quét chọn các đối tượng Tường, Cột, Dầm để xử lý Join (Nhấn Finish/ESC khi chọn xong)..."
                )
                for r in refs:
                    el = doc.GetElement(r)
                    if el:
                        elements_to_process.append(el)
            except OperationCanceledException:
                script.exit()

    elif scope == 'active_view':
        collector = FilteredElementCollector(doc, doc.ActiveView.Id).WhereElementIsNotElementType()
        for el in collector:
            if check_wall and isinstance(el, Wall):
                elements_to_process.append(el)
            elif check_beam and is_beam_element(el):
                elements_to_process.append(el)
            elif check_column and is_column_element(el):
                elements_to_process.append(el)

    if not elements_to_process:
        forms.alert(u"Không tìm thấy đối tượng hợp lệ nào để xử lý!", exitscript=True)

    modified_count = 0
    tx_name = u"Disallow Join Elements" if action == 'disallow' else u"Allow Join Elements"

    with revit.Transaction(tx_name):
        for elem in elements_to_process:
            if apply_join_action(elem, action, end_choice, unjoin_geom):
                modified_count += 1

    act_text = u"Disallow Join (Ngắt nối)" if action == 'disallow' else u"Allow Join (Bật nối)"
    result_msg = u"HOÀN TẤT THAO TÁC:\n-------------------------\n📌 Thao tác: {}\n🎯 Đã xử lý: {} đối tượng.".format(act_text, len(elements_to_process))
    
    print(result_msg)
    forms.toast(result_msg, title="Allow/Disallow Join")

if __name__ == '__main__':
    main()
