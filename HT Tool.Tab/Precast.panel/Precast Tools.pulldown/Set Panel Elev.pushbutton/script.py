# -*- coding: utf-8 -*-
"""Set Top and Bottom Elevations of Precast Panels (Walls).

- Dynamically selects Parameter mapping via UI.
- Writes bottom and top Z-coordinates to specified String or Double parameters.
- Remembers user configurations.
"""

__title__  = "Set Panel\nElev"
__author__ = "Hai To"

import os
import sys
import clr
clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")
clr.AddReference("PresentationCore")
clr.AddReference("PresentationFramework")

from Autodesk.Revit import DB
from pyrevit import forms, revit, script

doc = revit.doc
uidoc = revit.uidoc

class ElevConfigWindow(forms.WPFWindow):
    def __init__(self, xaml_path, param_names, config):
        forms.WPFWindow.__init__(self, xaml_path)
        self.confirmed = False
        
        # Populate Comboboxes
        param_names = sorted(list(param_names))
        self.cboTopParam.ItemsSource = param_names
        self.cboBottomParam.ItemsSource = param_names
        
        # Load Config
        self.chkTop.IsChecked = config.get_option("set_elev_top_enabled", True)
        self.chkBottom.IsChecked = config.get_option("set_elev_bottom_enabled", True)
        
        saved_top = config.get_option("set_elev_top_param", "")
        if saved_top in param_names:
            self.cboTopParam.SelectedItem = saved_top
        elif param_names:
            self.cboTopParam.SelectedIndex = 0
            
        saved_bottom = config.get_option("set_elev_bottom_param", "")
        if saved_bottom in param_names:
            self.cboBottomParam.SelectedItem = saved_bottom
        elif param_names:
            self.cboBottomParam.SelectedIndex = 0
            
        # Events
        self.btnCancel.Click += self._on_cancel
        self.btnRun.Click += self._on_run
        
    def _on_cancel(self, sender, e):
        self.Close()
        
    def _on_run(self, sender, e):
        self.top_enabled = bool(self.chkTop.IsChecked)
        self.bottom_enabled = bool(self.chkBottom.IsChecked)
        self.top_param = self.cboTopParam.SelectedItem
        self.bottom_param = self.cboBottomParam.SelectedItem
        self.confirmed = True
        self.Close()


def format_elev_str(val_ft):
    # Quy đổi từ Feet sang Mét (1 foot = 0.3048 m)
    val_m = val_ft * 0.3048
    
    # Làm tròn 3 chữ số thập phân
    val_m_rounded = round(val_m, 3)
    
    if abs(val_m_rounded) < 0.0001:
        return "±0.000"
    else:
        # Tự động điền dấu + hoặc - và luôn lấy 3 số lẻ (vd: +3.400)
        return "{:+.3f}".format(val_m_rounded)


def main():
    # 1. Get walls
    selection = revit.get_selection()
    walls = [el for el in selection if isinstance(el, DB.Wall)]

    if not walls:
        res = forms.alert("Không có Tường (Wall) nào đang được chọn.\n\nBạn có muốn cập nhật cao độ cho TOÀN BỘ tường trong dự án không?", options=["Có, quét toàn bộ", "Không, để tôi tự chọn lại"])
        if res == "Có, quét toàn bộ":
            walls = DB.FilteredElementCollector(doc).OfCategory(DB.BuiltInCategory.OST_Walls).WhereElementIsNotElementType().ToElements()
        else:
            return

    if not walls:
        forms.alert("Không tìm thấy bức tường nào trong dự án!", exitscript=True)

    # 2. Extract available parameters from the first wall to populate UI
    sample_wall = walls[0]
    param_names = set()
    for p in sample_wall.Parameters:
        if not p.IsReadOnly and (p.StorageType == DB.StorageType.Double or p.StorageType == DB.StorageType.String):
            param_names.add(p.Definition.Name)
            
    if not param_names:
        forms.alert("Không tìm thấy Parameter nào có thể ghi dữ liệu (String/Double) trên tường.", exitscript=True)

    # 3. Show UI
    config = script.get_config()
    xaml_path = os.path.join(os.path.dirname(__file__), "ui.xaml")
    win = ElevConfigWindow(xaml_path, param_names, config)
    win.ShowDialog()
    
    if not win.confirmed:
        return
        
    # 4. Save Config
    config.set_option("set_elev_top_enabled", win.top_enabled)
    config.set_option("set_elev_bottom_enabled", win.bottom_enabled)
    config.set_option("set_elev_top_param", win.top_param)
    config.set_option("set_elev_bottom_param", win.bottom_param)
    script.save_config()

    # 5. Process
    if not win.top_enabled and not win.bottom_enabled:
        forms.alert("Bạn chưa chọn cập nhật Đỉnh hay Đáy. Tool đã hủy.", title="Notice")
        return

    updated_count = 0
    missing_param_count = 0

    with revit.Transaction("Update Panel Elevations"):
        for wall in walls:
            # Check bounding box
            bbox = wall.get_BoundingBox(None)
            if not bbox:
                continue
                
            bottom_z = bbox.Min.Z
            top_z = bbox.Max.Z
            
            wall_updated = False
            
            # Update Top
            if win.top_enabled and win.top_param:
                p_top = wall.LookupParameter(win.top_param)
                if p_top and not p_top.IsReadOnly:
                    if p_top.StorageType == DB.StorageType.Double:
                        p_top.Set(top_z)
                        wall_updated = True
                    elif p_top.StorageType == DB.StorageType.String:
                        p_top.Set(format_elev_str(top_z))
                        wall_updated = True
                else:
                    missing_param_count += 1
            
            # Update Bottom
            if win.bottom_enabled and win.bottom_param:
                p_bot = wall.LookupParameter(win.bottom_param)
                if p_bot and not p_bot.IsReadOnly:
                    if p_bot.StorageType == DB.StorageType.Double:
                        p_bot.Set(bottom_z)
                        wall_updated = True
                    elif p_bot.StorageType == DB.StorageType.String:
                        p_bot.Set(format_elev_str(bottom_z))
                        wall_updated = True
                else:
                    missing_param_count += 1
                    
            if wall_updated:
                updated_count += 1

    # 6. Report
    if missing_param_count > 0:
        forms.alert("Đã update thành công {} tường.\n\nCẢNH BÁO: Có {} tường bị thiếu Parameter hoặc Parameter bị khóa (ReadOnly). Vui lòng kiểm tra lại!".format(updated_count, missing_param_count), warn_icon=True)
    else:
        forms.alert("Ngon lành! Đã update cao độ cho {} tường.".format(updated_count))


if __name__ == '__main__':
    main()
