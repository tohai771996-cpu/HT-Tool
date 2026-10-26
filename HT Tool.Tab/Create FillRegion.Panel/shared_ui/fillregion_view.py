# -*- coding: utf-8 -*-
import os
import clr
from pyrevit import forms, revit
from Autodesk.Revit.DB import BuiltInCategory, BuiltInParameter

class FRTypeWrapper(object):
    def __init__(self, fr_type):
        self.fr_type = fr_type
        self.Id = fr_type.Id
        try:
            self.Name = fr_type.Name
        except:
            try:
                p = fr_type.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
                self.Name = p.AsString() if p else "Unknown"
            except:
                self.Name = "Unknown"

class FillRegionView(forms.WPFWindow):
    def __init__(self, xaml_file, fill_region_types, pre_selected_elements):
        forms.WPFWindow.__init__(self, xaml_file)
        
        self.selected_elements = pre_selected_elements
        self.is_accepted = False
        
        self.wrapped_types = [FRTypeWrapper(t) for t in fill_region_types]
        self.wrapped_types.sort(key=lambda x: x.Name)
        
        self.CboFilledRegionType.ItemsSource = self.wrapped_types
        if self.wrapped_types:
            self.CboFilledRegionType.SelectedIndex = 0
            
        self.update_stats()
        
        self.BtnExecute.Click += self.on_execute_click
        
    def update_stats(self):
        wall_count = 0
        col_count = 0
        beam_count = 0
        
        for elem in self.selected_elements:
            try:
                cat = getattr(elem, 'Category', None)
                if cat:
                    name = cat.Name
                    if name == "Walls":
                        wall_count += 1
                    elif name in ["Structural Columns", "Columns"]:
                        col_count += 1
                    elif name == "Structural Framing":
                        beam_count += 1
            except:
                pass
                
        total = wall_count + col_count + beam_count
        self.LblTotal.Text = u"Tổng cộng: {} đối tượng hợp lệ".format(total)
        self.LblWalls.Text = u"- Tường (Walls): {}".format(wall_count)
        self.LblColumns.Text = u"- Cột (Columns): {}".format(col_count)
        self.LblBeams.Text = u"- Dầm (Framing): {}".format(beam_count)
            
    def on_execute_click(self, sender, args):
        if not self.selected_elements:
            forms.alert(u"Bạn chưa chọn đối tượng nào hợp lệ!", title=u"Chú ý")
            return
            
        if not self.CboFilledRegionType.SelectedValue:
            forms.alert(u"Vui lòng chọn loại Mẫu Tô (Filled Region Type)!", title=u"Chú ý")
            return
            
        self.is_accepted = True
        self.Close()
        
    @property
    def selected_type_id(self):
        return self.CboFilledRegionType.SelectedValue