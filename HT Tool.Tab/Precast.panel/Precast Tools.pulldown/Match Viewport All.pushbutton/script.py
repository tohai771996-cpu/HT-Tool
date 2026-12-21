# -*- coding: utf-8 -*-
import os
import sys
import clr

clr.AddReference('RevitAPI')
clr.AddReference('RevitAPIUI')
clr.AddReference('PresentationCore')
clr.AddReference('PresentationFramework')
clr.AddReference('WindowsBase')

from Autodesk.Revit.DB import (
    FilteredElementCollector, Viewport, ScheduleSheetInstance, 
    ElementTransformUtils, ElementId, BuiltInParameter
)
from Autodesk.Revit.UI.Selection import ObjectType, ISelectionFilter
from Autodesk.Revit.Exceptions import OperationCanceledException

from pyrevit import revit, DB, UI, forms, script
from pyrevit.forms import WPFWindow
import System.Collections.ObjectModel

# --- Safeguard pyRevit v7.0 contrast engine on unpatched workstations ---
try:
    if hasattr(forms, "WPFWindow"):
        _orig_contrast = getattr(forms.WPFWindow, "apply_contrast_foregrounds", None)
        if _orig_contrast:
            def _safe_contrast(self):
                try:
                    res = self.Resources
                    if res:
                        fg = res["pyRevitWindowForegroundBrush"]
                        bg = res["pyRevitWindowBackgroundBrush"]
                        if fg is None or not hasattr(fg, "Color") or bg is None or not hasattr(bg, "Color"):
                            return
                        _orig_contrast(self)
                except Exception:
                    pass
            forms.WPFWindow.apply_contrast_foregrounds = _safe_contrast
except Exception:
    pass
doc = revit.doc
uidoc = revit.uidoc
logger = script.get_logger()
config = script.get_config()

# --- Helpers ---
def get_cfg_bool(cfg, name, default=True):
    val = getattr(cfg, name, default)
    if isinstance(val, str):
        return val.lower() == 'true'
    # Python 2 string compatibility
    try:
        if isinstance(val, unicode):
            return val.lower() == u'true'
    except NameError:
        pass
    return bool(val)

def save_source_ids(vps, schs):
    vp_ids = [vp.vp.UniqueId for vp in vps]
    sch_ids = [s.sched.UniqueId for s in schs]
    config.SavedVPIds = ",".join(vp_ids)
    config.SavedSchIds = ",".join(sch_ids)
    script.save_config()

class ViewportSelectionFilter(ISelectionFilter):
    def AllowElement(self, elem):
        return isinstance(elem, DB.Viewport)
    def AllowReference(self, ref, pos): return False

class ScheduleSelectionFilter(ISelectionFilter):
    def AllowElement(self, elem):
        return isinstance(elem, DB.ScheduleSheetInstance)
    def AllowReference(self, ref, pos): return False

# --- Data Models for WPF Binding ---
class ViewportItem(object):
    def __init__(self, order, vp):
        self.vp = vp
        self._order = order
        self.view = doc.GetElement(vp.ViewId)
        self.sheet = doc.GetElement(vp.SheetId)
        
    @property
    def Order(self): return self._order
    
    @property
    def ViewName(self): return self.view.Name if self.view else ""
    
    @property
    def CategoryName(self): return self.view.ViewType.ToString() if self.view else ""
    
    @property
    def HasTemplate(self): 
        return "Yes" if (self.view and self.view.ViewTemplateId != ElementId.InvalidElementId) else "No"
        
    @property
    def TemplateName(self): 
        if self.view and self.view.ViewTemplateId != ElementId.InvalidElementId:
            template = doc.GetElement(self.view.ViewTemplateId)
            return template.Name if template else ""
        return ""
        
    @property
    def SheetName(self): return self.sheet.SheetNumber + " - " + self.sheet.Name if self.sheet else ""

class ScheduleItem(object):
    def __init__(self, order, sched):
        self.sched = sched
        self._order = order
        self.view = doc.GetElement(sched.ScheduleId)
        self.sheet = doc.GetElement(sched.SheetId)
        
    @property
    def Order(self): return self._order
    
    @property
    def ViewName(self): return self.view.Name if self.view else ""
    
    @property
    def CategoryName(self): return "Schedule"
    
    @property
    def HasTemplate(self): 
        return "Yes" if (self.view and self.view.ViewTemplateId != ElementId.InvalidElementId) else "No"
        
    @property
    def TemplateName(self): 
        if self.view and self.view.ViewTemplateId != ElementId.InvalidElementId:
            template = doc.GetElement(self.view.ViewTemplateId)
            return template.Name if template else ""
        return ""
        
    @property
    def SheetName(self): return self.sheet.SheetNumber + " - " + self.sheet.Name if self.sheet else ""

# --- Main Window ---
class MatchViewportWindow(WPFWindow):
    def __init__(self, xaml_source, vps, schs, msg=""):
        WPFWindow.__init__(self, xaml_source, literal_string=True)
        self.source_viewports = vps
        self.source_schedules = schs
        self.next_action = "EXIT"
        self.selected_vp = None
        self.selected_sch = None
        
        # Load user configuration securely
        self.ChkTemplate.IsChecked = get_cfg_bool(config, 'ChkTemplate', True)
        self.ChkLayout.IsChecked = get_cfg_bool(config, 'ChkLayout', True)
        self.ChkCrop.IsChecked = get_cfg_bool(config, 'ChkCrop', True)
        self.ChkPosition.IsChecked = get_cfg_bool(config, 'ChkPosition', True)
        self.ChkTitle.IsChecked = get_cfg_bool(config, 'ChkTitle', False)
        
        if getattr(self, 'ChkGrid', None):
            self.ChkGrid.IsChecked = get_cfg_bool(config, 'ChkGrid', False)
        if getattr(self, 'ChkViewName', None):
            self.ChkViewName.IsChecked = get_cfg_bool(config, 'ChkViewName', False)
        if getattr(self, 'ChkTitleOnSheet', None):
            self.ChkTitleOnSheet.IsChecked = get_cfg_bool(config, 'ChkTitleOnSheet', False)
        if getattr(self, 'ChkDetailNumber', None):
            self.ChkDetailNumber.IsChecked = get_cfg_bool(config, 'ChkDetailNumber', False)
        if getattr(self, 'ChkViewportTitle', None):
            self.ChkViewportTitle.IsChecked = get_cfg_bool(config, 'ChkViewportTitle', False)
            
        self.ViewportList.ItemsSource = self.source_viewports
        self.ScheduleList.ItemsSource = self.source_schedules
        
        if msg:
            self.StatusText.Text = msg

        # Bind checkbox clicks to immediate save
        checkboxes = [
            self.ChkTemplate, self.ChkLayout, self.ChkCrop, self.ChkPosition, self.ChkTitle,
            getattr(self, 'ChkViewName', None),
            getattr(self, 'ChkTitleOnSheet', None), getattr(self, 'ChkDetailNumber', None),
            getattr(self, 'ChkViewportTitle', None)
        ]
        for cb in checkboxes:
            if cb:
                cb.Click += self.Immediate_Save_Config

    def Immediate_Save_Config(self, sender, e):
        self.save_cfg()

    def save_cfg(self):
        config.ChkTemplate = bool(self.ChkTemplate.IsChecked)
        config.ChkLayout = bool(self.ChkLayout.IsChecked)
        config.ChkCrop = bool(self.ChkCrop.IsChecked)
        config.ChkPosition = bool(self.ChkPosition.IsChecked)
        config.ChkTitle = bool(self.ChkTitle.IsChecked)
        if getattr(self, 'ChkGrid', None):
            config.ChkGrid = bool(self.ChkGrid.IsChecked)
        if getattr(self, 'ChkViewName', None):
            config.ChkViewName = bool(self.ChkViewName.IsChecked)
        if getattr(self, 'ChkTitleOnSheet', None):
            config.ChkTitleOnSheet = bool(self.ChkTitleOnSheet.IsChecked)
        if getattr(self, 'ChkDetailNumber', None):
            config.ChkDetailNumber = bool(self.ChkDetailNumber.IsChecked)
        if getattr(self, 'ChkViewportTitle', None):
            config.ChkViewportTitle = bool(self.ChkViewportTitle.IsChecked)
        script.save_config()

    # --- Viewport Actions ---
    def btn_pick_viewport_sources_click(self, sender, e):
        self.save_cfg()
        self.next_action = "PICK_SRC_VP"
        self.Close()

    def btn_pick_viewport_targets_click(self, sender, e):
        if not self.source_viewports:
            forms.alert("Chưa chọn Viewport mẫu (Source)!")
            return
        self.save_cfg()
        self.selected_vp = self.ViewportList.SelectedItem
        self.next_action = "PICK_TGT_VP"
        self.Close()

    def btn_clear_viewport_list_click(self, sender, e):
        self.source_viewports = []
        save_source_ids(self.source_viewports, self.source_schedules)
        self.ViewportList.ItemsSource = self.source_viewports
        self.ViewportList.Items.Refresh()
        self.StatusText.Text = "Đã xóa danh sách viewport nguồn."

    def viewport_list_selection_changed(self, sender, e): pass
    def viewport_list_double_click(self, sender, e): pass

    # --- Schedule Actions ---
    def btn_pick_schedule_sources_click(self, sender, e):
        self.save_cfg()
        self.next_action = "PICK_SRC_SCH"
        self.Close()

    def btn_pick_schedule_targets_click(self, sender, e):
        if not self.source_schedules:
            forms.alert("Chưa chọn Schedule mẫu (Source)!")
            return
        self.save_cfg()
        self.selected_sch = self.ScheduleList.SelectedItem
        self.next_action = "PICK_TGT_SCH"
        self.Close()

    def btn_clear_schedule_list_click(self, sender, e):
        self.source_schedules = []
        save_source_ids(self.source_viewports, self.source_schedules)
        self.ScheduleList.ItemsSource = self.source_schedules
        self.ScheduleList.Items.Refresh()
        self.StatusText.Text = "Đã xóa danh sách schedule nguồn."

    def schedule_list_selection_changed(self, sender, e): pass
    def schedule_list_double_click(self, sender, e): pass

    # --- Common Actions ---
    def btn_row_edit_click(self, sender, e):
        forms.alert("Chức năng Edit chưa được gán.")

    def btn_row_go_to_click(self, sender, e):
        item = sender.DataContext
        if item and item.view:
            uidoc.ActiveView = item.view

    def btn_open_log_click(self, sender, e): pass
    def btn_close_click(self, sender, e):
        self.save_cfg()
        self.next_action = "EXIT"
        self.Close()


def run_app(xaml_str):
    # Load previously saved source elements
    saved_vp_ids = getattr(config, 'SavedVPIds', "")
    saved_sch_ids = getattr(config, 'SavedSchIds', "")
    
    source_vps = []
    order_vp = 1
    for uid in saved_vp_ids.split(','):
        if uid:
            try:
                el = doc.GetElement(uid)
                if el and isinstance(el, Viewport):
                    source_vps.append(ViewportItem(order_vp, el))
                    order_vp += 1
            except Exception: pass
            
    source_sch = []
    order_sch = 1
    for uid in saved_sch_ids.split(','):
        if uid:
            try:
                el = doc.GetElement(uid)
                if el and isinstance(el, ScheduleSheetInstance):
                    source_sch.append(ScheduleItem(order_sch, el))
                    order_sch += 1
            except Exception: pass

    msg = "Dữ liệu đã nạp tự động thành công!" if (source_vps or source_sch) else "Sẵn sàng."
    
    while True:
        window = MatchViewportWindow(xaml_str, source_vps, source_sch, msg)
        window.ShowDialog()
        
        action = window.next_action
        if action == "EXIT":
            break
            
        elif action == "PICK_SRC_VP":
            count = 0
            try:
                start_idx = len(source_vps) + 1
                while True:
                    r = uidoc.Selection.PickObject(ObjectType.Element, ViewportSelectionFilter(), "Pick Source Viewport {} (Press ESC to finish)".format(start_idx))
                    vp = doc.GetElement(r.ElementId)
                    if vp:
                        source_vps.append(ViewportItem(start_idx, vp))
                        start_idx += 1
                        count += 1
            except OperationCanceledException:
                pass
            save_source_ids(source_vps, source_sch)
            msg = "Đã thêm {} source viewports.".format(count)

        elif action == "PICK_TGT_VP":
            selected_source = window.selected_vp
            targets_count = 0
            with revit.TransactionGroup("Match Viewports"):
                try:
                    while True:
                        r = uidoc.Selection.PickObject(ObjectType.Element, ViewportSelectionFilter(), "Pick Target Viewport {} (Press ESC to finish)".format(targets_count + 1))
                        tvp = doc.GetElement(r.ElementId)
                        if not tvp: continue
                        
                        with revit.Transaction("Match Viewport {}".format(targets_count + 1)):
                            src_item = selected_source if selected_source else source_vps[targets_count % len(source_vps)]
                            src_vp = src_item.vp
                            src_view = src_item.view
                            t_view = doc.GetElement(tvp.ViewId)
                            
                            if t_view and src_view:
                                if get_cfg_bool(config, 'ChkTemplate', True):
                                    try: t_view.ViewTemplateId = src_view.ViewTemplateId
                                    except: pass
                                if get_cfg_bool(config, 'ChkCrop', True):
                                    try:
                                        # Quy tắc 2: Chỉ cho phép match crop nếu cùng thể loại View
                                        if src_view.ViewType == t_view.ViewType:
                                            if hasattr(t_view, 'CropBoxActive'):
                                                t_view.CropBoxActive = src_view.CropBoxActive
                                                t_view.CropBoxVisible = src_view.CropBoxVisible
                                                if src_view.CropBoxActive:
                                                    src_box = src_view.CropBox
                                                    tgt_box = t_view.CropBox
                                                    if src_box and tgt_box:
                                                        # Quy tắc 1 (2D Safe): Chỉ lấy Chiều rộng (X) và Chiều cao (Y)
                                                        src_w = src_box.Max.X - src_box.Min.X
                                                        src_h = src_box.Max.Y - src_box.Min.Y
                                                        
                                                        tgt_cx = (tgt_box.Max.X + tgt_box.Min.X) / 2.0
                                                        tgt_cy = (tgt_box.Max.Y + tgt_box.Min.Y) / 2.0
                                                        
                                                        # Giữ nguyên tuyệt đối tgt_box.Min.Z và tgt_box.Max.Z (Far Clip / View Depth)
                                                        tgt_box.Min = DB.XYZ(tgt_cx - src_w/2.0, tgt_cy - src_h/2.0, tgt_box.Min.Z)
                                                        tgt_box.Max = DB.XYZ(tgt_cx + src_w/2.0, tgt_cy + src_h/2.0, tgt_box.Max.Z)
                                                        t_view.CropBox = tgt_box
                                    except: pass
                                doc.Regenerate()
                                
                            if get_cfg_bool(config, 'ChkPosition', True):
                                tvp.SetBoxCenter(src_vp.GetBoxCenter())
                            if get_cfg_bool(config, 'ChkLayout', True):
                                try: tvp.Rotation = src_vp.Rotation
                                except: pass
                            if get_cfg_bool(config, 'ChkViewportTitle', False):
                                tvp.ChangeTypeId(src_vp.GetTypeId())
                                
                            doc.Regenerate()
                            
                            if get_cfg_bool(config, 'ChkTitle', False):
                                tvp.LabelOffset = src_vp.LabelOffset
                                tvp.LabelLineLength = src_vp.LabelLineLength
                                
                            if t_view and src_view:
                                if get_cfg_bool(config, 'ChkTitleOnSheet', False):
                                    src_title_param = src_view.get_Parameter(BuiltInParameter.VIEW_DESCRIPTION)
                                    t_title_param = t_view.get_Parameter(BuiltInParameter.VIEW_DESCRIPTION)
                                    if src_title_param and t_title_param and not t_title_param.IsReadOnly:
                                        t_title_param.Set(src_title_param.AsString() or "")
                                        
                                if get_cfg_bool(config, 'ChkViewName', False):
                                    try:
                                        new_name = src_view.Name
                                        src_ass_id = getattr(src_view, 'AssociatedAssemblyInstanceId', src_view.AssemblyInstanceId)
                                        t_ass_id = getattr(t_view, 'AssociatedAssemblyInstanceId', t_view.AssemblyInstanceId)
                                        
                                        if src_ass_id and t_ass_id and src_ass_id != ElementId.InvalidElementId and t_ass_id != ElementId.InvalidElementId:
                                            src_assembly = doc.GetElement(src_ass_id)
                                            t_assembly = doc.GetElement(t_ass_id)
                                            if src_assembly and t_assembly and src_assembly.Name in new_name:
                                                new_name = new_name.replace(src_assembly.Name, t_assembly.Name)
                                        else:
                                            src_sheet = src_item.sheet
                                            t_sheet = doc.GetElement(tvp.SheetId)
                                            if src_sheet and t_sheet and src_sheet.SheetNumber in new_name:
                                                new_name = new_name.replace(src_sheet.SheetNumber, t_sheet.SheetNumber)
                                                
                                        if new_name == src_view.Name and new_name != t_view.Name:
                                            t_sheet = doc.GetElement(tvp.SheetId)
                                            if t_sheet:
                                                new_name = src_view.Name + " - " + t_sheet.SheetNumber
                                                
                                        if new_name != t_view.Name:
                                            t_view.Name = new_name
                                    except: pass
                                
                                if get_cfg_bool(config, 'ChkDetailNumber', False):
                                    src_dn = src_vp.get_Parameter(BuiltInParameter.VIEWPORT_DETAIL_NUMBER)
                                    t_dn = tvp.get_Parameter(BuiltInParameter.VIEWPORT_DETAIL_NUMBER)
                                    if src_dn and t_dn and not t_dn.IsReadOnly:
                                        try: t_dn.Set(src_dn.AsString())
                                        except: pass
                        targets_count += 1
                except OperationCanceledException:
                    pass
                except Exception as ex:
                    msg = "Lỗi: " + str(ex)
            if not msg.startswith("Lỗi"):
                msg = "Đã đồng bộ {} target viewports.".format(targets_count)

        elif action == "PICK_SRC_SCH":
            count = 0
            try:
                start_idx = len(source_sch) + 1
                while True:
                    r = uidoc.Selection.PickObject(ObjectType.Element, ScheduleSelectionFilter(), "Pick Source Schedule {} (Press ESC to finish)".format(start_idx))
                    sched = doc.GetElement(r.ElementId)
                    if sched:
                        source_sch.append(ScheduleItem(start_idx, sched))
                        start_idx += 1
                        count += 1
            except OperationCanceledException:
                pass
            save_source_ids(source_vps, source_sch)
            msg = "Đã thêm {} source schedules.".format(count)

        elif action == "PICK_TGT_SCH":
            selected_source = window.selected_sch
            targets_count = 0
            with revit.TransactionGroup("Match Schedules"):
                try:
                    while True:
                        r = uidoc.Selection.PickObject(ObjectType.Element, ScheduleSelectionFilter(), "Pick Target Schedule {} (Press ESC to finish)".format(targets_count + 1))
                        t_sched = doc.GetElement(r.ElementId)
                        if not t_sched: continue
                        
                        with revit.Transaction("Match Schedule {}".format(targets_count + 1)):
                            src_item = selected_source if selected_source else source_sch[targets_count % len(source_sch)]
                            src_s = src_item.sched
                            
                            if get_cfg_bool(config, 'ChkPosition', True):
                                move_vec = src_s.Point - t_sched.Point
                                if not move_vec.IsZeroLength():
                                    ElementTransformUtils.MoveElement(doc, t_sched.Id, move_vec)
                        targets_count += 1
                except OperationCanceledException:
                    pass
                except Exception as ex:
                    msg = "Lỗi: " + str(ex)
            if not msg.startswith("Lỗi"):
                msg = "Đã đồng bộ {} target schedules.".format(targets_count)

if __name__ == '__main__':
    import codecs
    ui_path = os.path.join(os.path.dirname(__file__), 'ui.xaml')
    
    current_dir = os.path.dirname(__file__)
    while current_dir and not current_dir.lower().endswith('.extension'):
        parent_dir = os.path.dirname(current_dir)
        if parent_dir == current_dir:
            break
        current_dir = parent_dir
        
    with codecs.open(ui_path, 'r', 'utf-8') as f:
        xaml_str = f.read()
        
    xaml_str = xaml_str.replace('%EXTENSION_PATH%', current_dir)
    
    try:
        run_app(xaml_str)
    except Exception as ex:
        import traceback
        print("EXCEPTION OCCURRED:")
        print(traceback.format_exc())
        print(str(ex))
