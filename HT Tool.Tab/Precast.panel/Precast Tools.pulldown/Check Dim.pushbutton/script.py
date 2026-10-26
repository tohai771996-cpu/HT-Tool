# -*- coding: utf-8 -*-
"""Công cụ kiểm tra và xóa màu Dimension thông qua giao diện UI."""

__title__ = "Check Dim"
__author__ = "Hai To"

import os
import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
from pyrevit import revit, DB, forms, script

doc = revit.doc
active_view = doc.ActiveView
output = script.get_output()

class FamilyItemViewModel(object):
    def __init__(self, family_name, cat_type, color_hex, db_color):
        self.FamilyName = family_name
        self.CategoryType = cat_type
        self.ColorHex = color_hex
        self.DbColor = db_color
        self.DisplayName = "{} ({})".format(family_name, cat_type)
        self.IsChecked = True

class CheckDimWindow(forms.WPFWindow):
    def __init__(self, xaml_path, family_items):
        forms.WPFWindow.__init__(self, xaml_path)
        self.action = None
        self.family_items = family_items
        self.lstFamilies.ItemsSource = self.family_items
        
        self.btnCheck.Click += self.on_check
        self.btnClear.Click += self.on_clear
        
    def on_check(self, sender, e):
        self.action = "check"
        self.Close()
        
    def on_clear(self, sender, e):
        self.action = "clear"
        self.Close()

def run_check_dim(dims, family_items):
    # Lọc ra danh sách các FamilyName đã được tick chọn
    checked_families = {item.FamilyName: item for item in family_items if item.IsChecked}
    
    if not checked_families:
        forms.alert("Bạn chưa chọn Family nào để tô màu!", title="Thông báo")
        return

    count_colored = 0
    with revit.Transaction("Colorize Dimensions by Target"):
        for dim in dims:
            if not dim.References:
                continue
            
            matched_item = None
            
            for ref in dim.References:
                elem = doc.GetElement(ref.ElementId)
                if isinstance(elem, DB.FamilyInstance):
                    sym = elem.Symbol
                    fname = sym.FamilyName if sym else ""
                    if fname in checked_families:
                        matched_item = checked_families[fname]
                        break # Ưu tiên match đầu tiên tìm thấy
            
            override = active_view.GetElementOverrides(dim.Id)
            
            if matched_item:
                override.SetProjectionLineColor(matched_item.DbColor)
                active_view.SetElementOverrides(dim.Id, override)
                count_colored += 1
            else:
                override.SetProjectionLineColor(DB.Color.InvalidColorValue)
                active_view.SetElementOverrides(dim.Id, override)

    print("🎨 ĐÃ TÔ MÀU {} ĐƯỜNG DIMENSION DỰA TRÊN CÁC FAMILY SAU:".format(count_colored))
    for fname, item in checked_families.items():
        print(" - {} -> Màu: {}".format(item.DisplayName, item.ColorHex))
    print("\n💡 Hướng dẫn QC: Các Dim không bắt vào các Family được chọn sẽ bị trả về màu đen.")


def run_clear_dim(dims):
    count = 0
    with revit.Transaction("Clear Dimension Colors"):
        for dim in dims:
            override = active_view.GetElementOverrides(dim.Id)
            override.SetProjectionLineColor(DB.Color.InvalidColorValue)
            active_view.SetElementOverrides(dim.Id, override)
            count += 1
            
    forms.alert("Đã dọn dẹp và trả về màu gốc cho {} đường Dimension!".format(count), title="Thành công")


def main():
    # 1. Quét tất cả Dim trong View
    dims = DB.FilteredElementCollector(doc, active_view.Id)\
             .OfClass(DB.Dimension)\
             .WhereElementIsNotElementType()\
             .ToElements()

    if not dims:
        forms.alert("Không tìm thấy đường Dimension nào trong View hiện tại.", title="Thông báo")
        return

    # 2. Thu thập các FamilyName có mặt trong các chân gióng Dim
    found_fnames = set()
    for dim in dims:
        if dim.References:
            for ref in dim.References:
                elem = doc.GetElement(ref.ElementId)
                if isinstance(elem, DB.FamilyInstance):
                    sym = elem.Symbol
                    if sym:
                        found_fnames.add(sym.FamilyName)

    # 3. Lọc ra các Family thuộc 5 nhóm mục tiêu
    family_items = []
    for fname in sorted(found_fnames):
        fname_lower = fname.lower()
        if "lifter" in fname_lower:
            family_items.append(FamilyItemViewModel(fname, "Lifter", "#0000FF", DB.Color(0, 0, 255)))
        elif "grout tube" in fname_lower:
            family_items.append(FamilyItemViewModel(fname, "Grout Tube", "#008000", DB.Color(0, 128, 0)))
        elif "ferrule" in fname_lower and "bracing" in fname_lower:
            family_items.append(FamilyItemViewModel(fname, "Ferrule Bracing", "#FF0000", DB.Color(255, 0, 0)))
        elif "ferrule" in fname_lower:
            family_items.append(FamilyItemViewModel(fname, "Ferrule thường", "#FF8040", DB.Color(255, 128, 64)))
        elif "void tube" in fname_lower:
            family_items.append(FamilyItemViewModel(fname, "Void Tube", "#800080", DB.Color(128, 0, 128)))

    # Mở UI
    xaml_path = os.path.join(os.path.dirname(__file__), "ui.xaml")
    win = CheckDimWindow(xaml_path, family_items)
    win.ShowDialog()
    
    if win.action == "check":
        run_check_dim(dims, family_items)
    elif win.action == "clear":
        run_clear_dim(dims)

if __name__ == '__main__':
    main()
