# -*- coding: utf-8 -*-
"""
pyRevit Script: Toggle Grid & Level Bubbles (Auto Detect Region & CER Protection)
Tác giả: Antigravity AI
Chức năng: Bật / Tắt đầu trục Lưới (Grid) và Cao độ (Level) an toàn tuyệt đối, chống lỗi văng phần mềm CER.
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
    Grid,
    Level,
    DatumEnds,
    DatumExtentType,
    View,
    ViewType
)
from Autodesk.Revit.UI.Selection import PickBoxStyle
from Autodesk.Revit.Exceptions import OperationCanceledException

from pyrevit import revit, DB, UI, forms, script

logger = script.get_logger()
doc = revit.doc
uidoc = revit.uidoc

current_dir = os.path.dirname(os.path.abspath(__file__))
xaml_file = os.path.join(current_dir, "ui.xaml")
config_file = os.path.join(current_dir, "user_config.json")

def load_user_config():
    default_config = {
        'enable_grid': True,
        'grid_end0': 'show',
        'grid_end1': 'hide',
        'enable_level': True,
        'level_end0': 'keep',
        'level_end1': 'keep',
        'scope': 'region'
    }
    if os.path.exists(config_file):
        try:
            with open(config_file, 'r') as f:
                data = json.load(f)
                default_config.update(data)
        except Exception:
            pass
    return default_config

def save_user_config(config_dict):
    try:
        with open(config_file, 'w') as f:
            json.dump(config_dict, f, indent=2)
    except Exception as ex:
        logger.warning(u"Khong the luu cau hinh nguoi dung: {}".format(ex))

def get_action(radio_show, radio_hide, radio_toggle):
    if radio_show.IsChecked:
        return 'show'
    elif radio_hide.IsChecked:
        return 'hide'
    elif radio_toggle.IsChecked:
        return 'toggle'
    return 'keep'

def set_action_radios(action_val, radio_show, radio_hide, radio_toggle, radio_keep):
    radio_show.IsChecked = (action_val == 'show')
    radio_hide.IsChecked = (action_val == 'hide')
    radio_toggle.IsChecked = (action_val == 'toggle')
    radio_keep.IsChecked = (action_val == 'keep' or action_val not in ['show', 'hide', 'toggle'])

class ToggleGridLevelView(forms.WPFWindow):
    def __init__(self, xaml_path):
        forms.WPFWindow.__init__(self, xaml_path)
        self.is_accepted = False

        # Restore User Configuration
        self.config = load_user_config()
        self.restore_ui_state()

        # Grid Preset Events
        self.BtnGridBothShow.Click += self.on_grid_both_show
        self.BtnGridBothHide.Click += self.on_grid_both_hide
        self.BtnGridEnd0Only.Click += self.on_grid_end0_only
        self.BtnGridEnd1Only.Click += self.on_grid_end1_only

        # Level Preset Events
        self.BtnLevelBothShow.Click += self.on_level_both_show
        self.BtnLevelBothHide.Click += self.on_level_both_hide
        self.BtnLevelEnd0Only.Click += self.on_level_end0_only
        self.BtnLevelEnd1Only.Click += self.on_level_end1_only

        # Execute Event
        self.BtnExecute.Click += self.on_execute

    def restore_ui_state(self):
        cfg = self.config
        
        # Grid settings
        self.ChkEnableGrid.IsChecked = cfg.get('enable_grid', True)
        set_action_radios(cfg.get('grid_end0', 'show'), self.RadioGridEnd0Show, self.RadioGridEnd0Hide, self.RadioGridEnd0Toggle, self.RadioGridEnd0Keep)
        set_action_radios(cfg.get('grid_end1', 'hide'), self.RadioGridEnd1Show, self.RadioGridEnd1Hide, self.RadioGridEnd1Toggle, self.RadioGridEnd1Keep)

        # Level settings
        self.ChkEnableLevel.IsChecked = cfg.get('enable_level', True)
        set_action_radios(cfg.get('level_end0', 'keep'), self.RadioLevelEnd0Show, self.RadioLevelEnd0Hide, self.RadioLevelEnd0Toggle, self.RadioLevelEnd0Keep)
        set_action_radios(cfg.get('level_end1', 'keep'), self.RadioLevelEnd1Show, self.RadioLevelEnd1Hide, self.RadioLevelEnd1Toggle, self.RadioLevelEnd1Keep)

        # Scope settings
        scope_val = cfg.get('scope', 'region')
        self.RadioScopeRegion.IsChecked = (scope_val == 'region')
        self.RadioScopeActiveView.IsChecked = (scope_val == 'active_view')
        self.RadioScopeSelection.IsChecked = (scope_val == 'selection')
        self.RadioScopeAllViews.IsChecked = (scope_val == 'all_views')

    def on_grid_both_show(self, sender, args):
        self.RadioGridEnd0Show.IsChecked = True
        self.RadioGridEnd1Show.IsChecked = True

    def on_grid_both_hide(self, sender, args):
        self.RadioGridEnd0Hide.IsChecked = True
        self.RadioGridEnd1Hide.IsChecked = True

    def on_grid_end0_only(self, sender, args):
        self.RadioGridEnd0Show.IsChecked = True
        self.RadioGridEnd1Hide.IsChecked = True

    def on_grid_end1_only(self, sender, args):
        self.RadioGridEnd0Hide.IsChecked = True
        self.RadioGridEnd1Show.IsChecked = True

    def on_level_both_show(self, sender, args):
        self.RadioLevelEnd0Show.IsChecked = True
        self.RadioLevelEnd1Show.IsChecked = True

    def on_level_both_hide(self, sender, args):
        self.RadioLevelEnd0Hide.IsChecked = True
        self.RadioLevelEnd1Hide.IsChecked = True

    def on_level_end0_only(self, sender, args):
        self.RadioLevelEnd0Show.IsChecked = True
        self.RadioLevelEnd1Hide.IsChecked = True

    def on_level_end1_only(self, sender, args):
        self.RadioLevelEnd0Hide.IsChecked = True
        self.RadioLevelEnd1Show.IsChecked = True

    def on_execute(self, sender, args):
        scope_val = 'region'
        if self.RadioScopeActiveView.IsChecked:
            scope_val = 'active_view'
        elif self.RadioScopeSelection.IsChecked:
            scope_val = 'selection'
        elif self.RadioScopeAllViews.IsChecked:
            scope_val = 'all_views'

        # Save Current Options for Next Time
        save_user_config({
            'enable_grid': self.ChkEnableGrid.IsChecked,
            'grid_end0': get_action(self.RadioGridEnd0Show, self.RadioGridEnd0Hide, self.RadioGridEnd0Toggle),
            'grid_end1': get_action(self.RadioGridEnd1Show, self.RadioGridEnd1Hide, self.RadioGridEnd1Toggle),
            'enable_level': self.ChkEnableLevel.IsChecked,
            'level_end0': get_action(self.RadioLevelEnd0Show, self.RadioLevelEnd0Hide, self.RadioLevelEnd0Toggle),
            'level_end1': get_action(self.RadioLevelEnd1Show, self.RadioLevelEnd1Hide, self.RadioLevelEnd1Toggle),
            'scope': scope_val
        })

        self.is_accepted = True
        self.Close()

def is_level_valid_for_view(view):
    """Level chỉ hiển thị ký hiệu 2D trên Mặt đứng (Elevation), Mặt cắt (Section) hoặc 3D."""
    return view.ViewType in {
        ViewType.Elevation,
        ViewType.Section,
        ViewType.ThreeD
    }

def apply_end_action(elem, target_view, datum_end, action):
    if action == 'keep':
        return False

    # Chống crash C++ (CER Exception) khi xử lý Level trên Mặt bằng (FloorPlan)
    if isinstance(elem, Level) and not is_level_valid_for_view(target_view):
        return False

    try:
        if hasattr(elem, "IsBubbleVisibleInView"):
            is_visible = elem.IsBubbleVisibleInView(datum_end, target_view)
            if action == 'show' and not is_visible:
                elem.ShowBubbleInView(datum_end, target_view)
                return True
            elif action == 'hide' and is_visible:
                elem.HideBubbleInView(datum_end, target_view)
                return True
            elif action == 'toggle':
                if is_visible:
                    elem.HideBubbleInView(datum_end, target_view)
                else:
                    elem.ShowBubbleInView(datum_end, target_view)
                return True
    except Exception as ex:
        logger.warning(u"Loi kiem tra/doi trang thai dau truc ID {}: {}".format(elem.Id, ex))
    return False

def process_datum_bubbles(elem, target_view, end0_action, end1_action):
    modified = False
    if end0_action != 'keep':
        if apply_end_action(elem, target_view, DatumEnds.End0, end0_action):
            modified = True
    if end1_action != 'keep':
        if apply_end_action(elem, target_view, DatumEnds.End1, end1_action):
            modified = True
    return modified

def get_valid_2d_views():
    all_views = FilteredElementCollector(doc).OfClass(View).ToElements()
    valid_types = {
        ViewType.FloorPlan,
        ViewType.CeilingPlan,
        ViewType.Elevation,
        ViewType.Section,
        ViewType.EngineeringPlan,
        ViewType.AreaPlan
    }
    return [v for v in all_views if not v.IsTemplate and v.ViewType in valid_types]

def main():
    if not os.path.exists(xaml_file):
        forms.alert(u"Khong tim thay tep giao dien ui.xaml!", exitscript=True)

    ui = ToggleGridLevelView(xaml_file)
    ui.show_dialog()

    if not ui.is_accepted:
        script.exit()

    enable_grid = ui.ChkEnableGrid.IsChecked
    grid_end0_action = get_action(ui.RadioGridEnd0Show, ui.RadioGridEnd0Hide, ui.RadioGridEnd0Toggle)
    grid_end1_action = get_action(ui.RadioGridEnd1Show, ui.RadioGridEnd1Hide, ui.RadioGridEnd1Toggle)

    enable_level = ui.ChkEnableLevel.IsChecked
    level_end0_action = get_action(ui.RadioLevelEnd0Show, ui.RadioLevelEnd0Hide, ui.RadioLevelEnd0Toggle)
    level_end1_action = get_action(ui.RadioLevelEnd1Show, ui.RadioLevelEnd1Hide, ui.RadioLevelEnd1Toggle)

    if not enable_grid and not enable_level:
        forms.alert(u"Ban chua chon loai doi tuong nao (Grid hoac Level) de xu ly!", exitscript=True)

    scope = 'region'
    if ui.RadioScopeActiveView.IsChecked:
        scope = 'active_view'
    elif ui.RadioScopeSelection.IsChecked:
        scope = 'selection'
    elif ui.RadioScopeAllViews.IsChecked:
        scope = 'all_views'

    grid_modified_count = 0
    level_modified_count = 0

    # -------------------------------------------------------------
    # CHẾ ĐỘ 1: QUÉT CHỌN VÙNG TRÊN VIEW (AUTO DETECT REGION)
    # -------------------------------------------------------------
    if scope == 'region':
        if grid_end0_action == 'keep' and grid_end1_action == 'keep':
            grid_end0_action = 'show'
            grid_end1_action = 'show'
        if level_end0_action == 'keep' and level_end1_action == 'keep':
            level_end0_action = 'show'
            level_end1_action = 'show'

        try:
            picked_box = uidoc.Selection.PickBox(
                PickBoxStyle.Enclosing,
                u"Quet quat tao 1 vuong tren View de tu nhan dien va bat/tat dau truc..."
            )
        except OperationCanceledException:
            script.exit()

        active_view = doc.ActiveView
        right_vec = active_view.RightDirection
        up_vec = active_view.UpDirection
        origin = active_view.Origin

        v_min = picked_box.Min - origin
        v_max = picked_box.Max - origin

        x1 = v_min.DotProduct(right_vec)
        x2 = v_max.DotProduct(right_vec)
        box_min_x = min(x1, x2)
        box_max_x = max(x1, x2)

        y1 = v_min.DotProduct(up_vec)
        y2 = v_max.DotProduct(up_vec)
        box_min_y = min(y1, y2)
        box_max_y = max(y1, y2)

        tolerance = 1.0

        with revit.Transaction("Toggle Grid & Level Region"):
            elements_to_check = []
            if enable_grid:
                grids = FilteredElementCollector(doc, active_view.Id).OfClass(Grid).ToElements()
                for g in grids:
                    elements_to_check.append((g, 'grid'))
            if enable_level and is_level_valid_for_view(active_view):
                levels = FilteredElementCollector(doc, active_view.Id).OfClass(Level).ToElements()
                for l in levels:
                    elements_to_check.append((l, 'level'))

            for elem, elem_type in elements_to_check:
                try:
                    curves = elem.GetCurvesInView(DatumExtentType.ViewSpecific, active_view)
                    if not curves:
                        curves = elem.GetCurvesInView(DatumExtentType.Model, active_view)
                    
                    if curves:
                        curve = curves[0]
                        p0 = curve.GetEndPoint(0)
                        p1 = curve.GetEndPoint(1)

                        v0 = p0 - origin
                        p0_x = v0.DotProduct(right_vec)
                        p0_y = v0.DotProduct(up_vec)
                        p0_inside = (box_min_x - tolerance <= p0_x <= box_max_x + tolerance) and \
                                    (box_min_y - tolerance <= p0_y <= box_max_y + tolerance)

                        v1 = p1 - origin
                        p1_x = v1.DotProduct(right_vec)
                        p1_y = v1.DotProduct(up_vec)
                        p1_inside = (box_min_x - tolerance <= p1_x <= box_max_x + tolerance) and \
                                    (box_min_y - tolerance <= p1_y <= box_max_y + tolerance)

                        e0_act = (grid_end0_action if elem_type == 'grid' else level_end0_action)
                        e1_act = (grid_end1_action if elem_type == 'grid' else level_end1_action)

                        mod0 = False
                        mod1 = False

                        if p0_inside and e0_act != 'keep':
                            mod0 = apply_end_action(elem, active_view, DatumEnds.End0, e0_act)
                        if p1_inside and e1_act != 'keep':
                            mod1 = apply_end_action(elem, active_view, DatumEnds.End1, e1_act)

                        if mod0 or mod1:
                            if elem_type == 'grid':
                                grid_modified_count += 1
                            else:
                                level_modified_count += 1

                except Exception as ex:
                    logger.warning(u"Loi xu ly phan vung cho ID {}: {}".format(elem.Id, ex))

    # -------------------------------------------------------------
    # CHẾ ĐỘ 2: CÁC PHẠM VI KHÁC (ACTIVE VIEW / SELECTION / ALL VIEWS)
    # -------------------------------------------------------------
    else:
        with revit.Transaction("Toggle Grid & Level Bubbles"):
            if scope == 'selection':
                sel_ids = uidoc.Selection.GetElementIds()
                if not sel_ids:
                    forms.alert(u"Bạn chưa chọn Grid hoặc Level nào trên màn hình!", exitscript=True)

                target_view = doc.ActiveView
                for eid in sel_ids:
                    elem = doc.GetElement(eid)
                    if enable_grid and isinstance(elem, Grid):
                        if process_datum_bubbles(elem, target_view, grid_end0_action, grid_end1_action):
                            grid_modified_count += 1
                    elif enable_level and isinstance(elem, Level) and is_level_valid_for_view(target_view):
                        if process_datum_bubbles(elem, target_view, level_end0_action, level_end1_action):
                            level_modified_count += 1

            elif scope == 'active_view':
                target_view = doc.ActiveView
                if enable_grid:
                    grids = FilteredElementCollector(doc, target_view.Id).OfClass(Grid).ToElements()
                    for g in grids:
                        if process_datum_bubbles(g, target_view, grid_end0_action, grid_end1_action):
                            grid_modified_count += 1

                if enable_level and is_level_valid_for_view(target_view):
                    levels = FilteredElementCollector(doc, target_view.Id).OfClass(Level).ToElements()
                    for l in levels:
                        if process_datum_bubbles(l, target_view, level_end0_action, level_end1_action):
                            level_modified_count += 1

            elif scope == 'all_views':
                target_views = get_valid_2d_views()
                all_grids = FilteredElementCollector(doc).OfClass(Grid).ToElements() if enable_grid else []
                all_levels = FilteredElementCollector(doc).OfClass(Level).ToElements() if enable_level else []

                for v in target_views:
                    if enable_grid:
                        for g in all_grids:
                            if process_datum_bubbles(g, v, grid_end0_action, grid_end1_action):
                                grid_modified_count += 1

                    if enable_level and is_level_valid_for_view(v):
                        for l in all_levels:
                            if process_datum_bubbles(l, v, level_end0_action, level_end1_action):
                                level_modified_count += 1

    scope_name = u"Quet vung tu nhan dien" if scope == 'region' else \
                 (u"View hien hanh" if scope == 'active_view' else \
                 (u"Doi tuong chon" if scope == 'selection' else u"Tat ca 2D Views"))

    result_summary = (
        u"KET QUA BAT/TAT DAU TRUC GRID & LEVEL:\n"
        u"----------------------------------------\n"
        u"📌 Grid da dieu chinh:  {} luot\n"
        u"📏 Level da dieu chinh: {} luot\n"
        u"🎯 Pham vi: {}"
    ).format(grid_modified_count, level_modified_count, scope_name)

    print(result_summary)
    forms.toast(result_summary, title="Toggle Grid & Level")

if __name__ == "__main__":
    main()
