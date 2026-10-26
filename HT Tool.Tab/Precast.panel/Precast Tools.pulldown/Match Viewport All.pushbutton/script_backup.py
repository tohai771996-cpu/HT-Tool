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

doc = revit.doc
uidoc = revit.uidoc
logger = script.get_logger()

# --- Helpers ---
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
    def __init__(self, xaml_source, literal_string=False):
        WPFWindow.__init__(self, xaml_source, literal_string=literal_string)
        self.source_viewports = []
        self.source_schedules = []
        
        # Load user configuration
        self.config = script.get_config()
        self.ChkTemplate.IsChecked = self.config.get_option('ChkTemplate', True)
        self.ChkLayout.IsChecked = self.config.get_option('ChkLayout', True)
        self.ChkCrop.IsChecked = self.config.get_option('ChkCrop', True)
        self.ChkPosition.IsChecked = self.config.get_option('ChkPosition', True)
        self.ChkTitle.IsChecked = self.config.get_option('ChkTitle', False)
        
        if getattr(self, 'ChkGrid', None):
            self.ChkGrid.IsChecked = self.config.get_option('ChkGrid', False)
        if getattr(self, 'ChkViewName', None):
            self.ChkViewName.IsChecked = self.config.get_option('ChkViewName', False)
        if getattr(self, 'ChkTitleOnSheet', None):
            self.ChkTitleOnSheet.IsChecked = self.config.get_option('ChkTitleOnSheet', False)
        if getattr(self, 'ChkDetailNumber', None):
            self.ChkDetailNumber.IsChecked = self.config.get_option('ChkDetailNumber', False)
        if getattr(self, 'ChkViewportTitle', None):
            self.ChkViewportTitle.IsChecked = self.config.get_option('ChkViewportTitle', False)
            
        # Hook up closing event to save settings automatically
        self.Closing += self.Window_Closing

    def Window_Closing(self, sender, e):
        self.config.ChkTemplate = bool(self.ChkTemplate.IsChecked)
        self.config.ChkLayout = bool(self.ChkLayout.IsChecked)
        self.config.ChkCrop = bool(self.ChkCrop.IsChecked)
        self.config.ChkPosition = bool(self.ChkPosition.IsChecked)
        self.config.ChkTitle = bool(self.ChkTitle.IsChecked)
        if getattr(self, 'ChkGrid', None):
            self.config.ChkGrid = bool(self.ChkGrid.IsChecked)
        if getattr(self, 'ChkViewName', None):
            self.config.ChkViewName = bool(self.ChkViewName.IsChecked)
        if getattr(self, 'ChkTitleOnSheet', None):
            self.config.ChkTitleOnSheet = bool(self.ChkTitleOnSheet.IsChecked)
        if getattr(self, 'ChkDetailNumber', None):
            self.config.ChkDetailNumber = bool(self.ChkDetailNumber.IsChecked)
        if getattr(self, 'ChkViewportTitle', None):
            self.config.ChkViewportTitle = bool(self.ChkViewportTitle.IsChecked)
        script.save_config()

    def log_status(self, msg):
        self.StatusText.Text = msg

    # --- Viewport Logic ---
    def btn_pick_viewport_sources_click(self, sender, e):
        self.Hide()
        count = 0
        try:
            start_idx = len(self.source_viewports) + 1
            while True:
                r = uidoc.Selection.PickObject(ObjectType.Element, ViewportSelectionFilter(), "Pick Source Viewport {} (Press ESC to finish)".format(start_idx))
                vp = doc.GetElement(r.ElementId)
                if vp:
                    item = ViewportItem(start_idx, vp)
                    self.source_viewports.append(item)
                    start_idx += 1
                    count += 1
        except OperationCanceledException:
            pass
            
        self.ViewportList.ItemsSource = self.source_viewports
        self.ViewportList.Items.Refresh()
        self.log_status(u"ÄÃ£ thÃªm {} source viewports.".format(count))
        self.ShowDialog()

    def btn_pick_viewport_targets_click(self, sender, e):
        if not self.source_viewports:
            forms.alert("ChÆ°a chá»n Viewport máº«u (Source)!")
            return
            
        selected_source = self.ViewportList.SelectedItem
        
        self.Hide()
        targets_count = 0
        with revit.TransactionGroup("Match Viewports"):
            try:
                while True:
                    r = uidoc.Selection.PickObject(ObjectType.Element, ViewportSelectionFilter(), "Pick Target Viewport {} (Press ESC to finish)".format(targets_count + 1))
                    tvp = doc.GetElement(r.ElementId)
                    if not tvp: continue
                    
                    with revit.Transaction("Match Viewport {}".format(targets_count + 1)):
                        # Determine source
                        if selected_source:
                            src_item = selected_source
                        else:
                            src_item = self.source_viewports[targets_count % len(self.source_viewports)]
                        
                        src_vp = src_item.vp
                        src_view = src_item.view
                        t_view = doc.GetElement(tvp.ViewId)
                        
                        if t_view and src_view:
                            # 1. Match View properties first so the Viewport size/shape is updated
                            if self.ChkTemplate.IsChecked:
                                try:
                                    t_view.ViewTemplateId = src_view.ViewTemplateId
                                except Exception as ex:
                                    pass
                                    
                            if self.ChkCrop.IsChecked:
                                try:
                                    if hasattr(t_view, 'CropBoxActive'):
                                        t_view.CropBoxActive = src_view.CropBoxActive
                                        t_view.CropBoxVisible = src_view.CropBoxVisible
                                        if src_view.CropBoxActive:
                                            t_view.CropBox = src_view.CropBox
                                except Exception:
                                    pass
                                    
                            # Update document so Viewport bounding box recalculates
                            doc.Regenerate()
                            
                        # 2. Match Viewport position and rotation
                        if self.ChkPosition.IsChecked:
                            tvp.SetBoxCenter(src_vp.GetBoxCenter())
                        if self.ChkLayout.IsChecked:
                            try:
                                tvp.Rotation = src_vp.Rotation
                            except:
                                pass
                        if getattr(self, 'ChkViewportTitle', None) and self.ChkViewportTitle.IsChecked:
                            tvp.ChangeTypeId(src_vp.GetTypeId())
                            
                        # Update document again before setting LabelOffset to ensure center is updated
                        doc.Regenerate()
                        
                        # 3. Match Label Offset and Line Length
                        if self.ChkTitle.IsChecked:
                            tvp.LabelOffset = src_vp.LabelOffset
                            tvp.LabelLineLength = src_vp.LabelLineLength
                            
                        # 4. Match Other View Parameters
                        if t_view and src_view:
                            if getattr(self, 'ChkTitleOnSheet', None) and self.ChkTitleOnSheet.IsChecked:
                                src_title_param = src_view.get_Parameter(BuiltInParameter.VIEW_DESCRIPTION)
                                t_title_param = t_view.get_Parameter(BuiltInParameter.VIEW_DESCRIPTION)
                                if src_title_param and t_title_param and not t_title_param.IsReadOnly:
                                    t_title_param.Set(src_title_param.AsString() or "")
                                    
                            if getattr(self, 'ChkViewName', None) and self.ChkViewName.IsChecked:
                                try:
                                    new_name = src_view.Name
                                    
                                    # Get Assembly IDs safely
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
                                            
                                    # Always try to rename, if it's the same as source (and no replacement happened), append suffix
                                    if new_name == src_view.Name and new_name != t_view.Name:
                                        # To avoid conflict if the string wasn't replaced
                                        t_sheet = doc.GetElement(tvp.SheetId)
                                        if t_sheet:
                                            new_name = src_view.Name + " - " + t_sheet.SheetNumber
                                            
                                    if new_name != t_view.Name:
                                        t_view.Name = new_name
                                except Exception as ex:
                                    pass
                            
                            # Matching Detail Number on Viewport
                            if getattr(self, 'ChkDetailNumber', None) and self.ChkDetailNumber.IsChecked:
                                src_dn = src_vp.get_Parameter(BuiltInParameter.VIEWPORT_DETAIL_NUMBER)
                                t_dn = tvp.get_Parameter(BuiltInParameter.VIEWPORT_DETAIL_NUMBER)
                                if src_dn and t_dn and not t_dn.IsReadOnly:
                                    try:
                                        t_dn.Set(src_dn.AsString())
                                    except Exception:
                                        pass
                                        
                    targets_count += 1
            except OperationCanceledException:
                pass
            except Exception as ex:
                self.log_status("Lá»—i: " + str(ex))
            
        self.log_status(u"ÄÃ£ Ä‘á»“ng bá»™ {} target viewports.".format(targets_count))
        self.ShowDialog()

    def btn_clear_viewport_list_click(self, sender, e):
        self.source_viewports = []
        self.ViewportList.ItemsSource = self.source_viewports
        self.ViewportList.Items.Refresh()
        self.log_status(u"ÄÃ£ xÃ³a danh sÃ¡ch viewport nguá»“n.")

    def viewport_list_selection_changed(self, sender, e):
        pass

    def viewport_list_double_click(self, sender, e):
        pass

    # --- Schedule Logic ---
    def btn_pick_schedule_sources_click(self, sender, e):
        self.Hide()
        count = 0
        try:
            start_idx = len(self.source_schedules) + 1
            while True:
                r = uidoc.Selection.PickObject(ObjectType.Element, ScheduleSelectionFilter(), "Pick Source Schedule {} (Press ESC to finish)".format(start_idx))
                sched = doc.GetElement(r.ElementId)
                if sched:
                    item = ScheduleItem(start_idx, sched)
                    self.source_schedules.append(item)
                    start_idx += 1
                    count += 1
        except OperationCanceledException:
            pass
            
        self.ScheduleList.ItemsSource = self.source_schedules
        self.ScheduleList.Items.Refresh()
        self.log_status(u"ÄÃ£ thÃªm {} source schedules.".format(count))
        self.ShowDialog()

    def btn_pick_schedule_targets_click(self, sender, e):
        if not self.source_schedules:
            forms.alert("ChÆ°a chá»n Schedule máº«u (Source)!")
            return
            
        selected_source = self.ScheduleList.SelectedItem
        
        self.Hide()
        targets_count = 0
        with revit.TransactionGroup("Match Schedules"):
            try:
                while True:
                    r = uidoc.Selection.PickObject(ObjectType.Element, ScheduleSelectionFilter(), "Pick Target Schedule {} (Press ESC to finish)".format(targets_count + 1))
                    t_sched = doc.GetElement(r.ElementId)
                    if not t_sched: continue
                    
                    with revit.Transaction("Match Schedule {}".format(targets_count + 1)):
                        if selected_source:
                            src_item = selected_source
                        else:
                            src_item = self.source_schedules[targets_count % len(self.source_schedules)]
                            
                        src_s = src_item.sched
                        
                        if getattr(self, 'ChkPosition', None) and self.ChkPosition.IsChecked:
                            move_vec = src_s.Point - t_sched.Point
                            if not move_vec.IsZeroLength():
                                ElementTransformUtils.MoveElement(doc, t_sched.Id, move_vec)
                            
                    targets_count += 1
            except OperationCanceledException:
                pass
            except Exception as ex:
                self.log_status("Lá»—i: " + str(ex))
            
        self.log_status(u"ÄÃ£ Ä‘á»“ng bá»™ {} target schedules.".format(targets_count))
        self.ShowDialog()

    def btn_clear_schedule_list_click(self, sender, e):
        self.source_schedules = []
        self.ScheduleList.ItemsSource = self.source_schedules
        self.ScheduleList.Items.Refresh()
        self.log_status(u"ÄÃ£ xÃ³a danh sÃ¡ch schedule nguá»“n.")

    def schedule_list_selection_changed(self, sender, e):
        pass

    def schedule_list_double_click(self, sender, e):
        pass

    # --- Common ---
    def btn_row_edit_click(self, sender, e):
        forms.alert("Chá»©c nÄƒng Edit chÆ°a Ä‘Æ°á»£c gÃ¡n.")

    def btn_row_go_to_click(self, sender, e):
        btn = sender
        item = btn.DataContext
        if item and item.view:
            uidoc.ActiveView = item.view

    def btn_open_log_click(self, sender, e):
        pass

    def btn_close_click(self, sender, e):
        self.Close()

if __name__ == '__main__':
    import codecs
    ui_path = os.path.join(os.path.dirname(__file__), 'ui.xaml')
    
    # 1. Tá»± Ä‘á»™ng tÃ¬m thÆ° má»¥c gá»‘c cá»§a extension (HT Tool.extension)
    current_dir = os.path.dirname(__file__)
    while current_dir and not current_dir.lower().endswith('.extension'):
        parent_dir = os.path.dirname(current_dir)
        if parent_dir == current_dir:
            break
        current_dir = parent_dir
        
    # 2. Äá»c ná»™i dung file ui.xaml
    with codecs.open(ui_path, 'r', 'utf-8') as f:
        xaml_str = f.read()
        
    # 3. Thay tháº¿ Ä‘Æ°á»ng dáº«n hardcode báº±ng thÆ° má»¥c cÃ i Ä‘áº·t thá»±c táº¿ cá»§a mÃ¡y
    hardcoded_path = '%EXTENSION_PATH%'
    xaml_str = xaml_str.replace(hardcoded_path, current_dir)
    
    try:
        # 4. Náº¡p giao diá»‡n báº±ng chuá»—i Ä‘á»™ng (literal_string=True)
        MatchViewportWindow(xaml_str, literal_string=True).ShowDialog()
    except Exception as ex:
        import traceback
        print("EXCEPTION OCCURRED:")
        print(traceback.format_exc())
        print(str(ex))


