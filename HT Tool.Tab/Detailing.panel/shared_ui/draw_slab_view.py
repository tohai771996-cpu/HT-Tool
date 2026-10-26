# -*- coding: utf-8 -*-
import clr
clr.AddReference("PresentationCore")
clr.AddReference("PresentationFramework")

from pyrevit import forms, script

class LineStyleWrapper(object):
    def __init__(self, name, graphic_style):
        self.Name = name
        self.GraphicsStyle = graphic_style

class DrawSlabView(forms.WPFWindow):
    def __init__(self, xaml_file, selected_count, line_styles):
        forms.WPFWindow.__init__(self, xaml_file)
        
        self.config = script.get_config()
        self.is_accepted = False
        self.selected_graphics_style = None
        
        self.LblStats.Text = u"Đang chọn: {} sàn (Floor)".format(selected_count)
        
        # Sort styles by name
        sorted_styles = sorted(line_styles, key=lambda x: x.Name)
        self.CboLineStyle.ItemsSource = sorted_styles
        
        # Load last selection
        saved_style_name = getattr(self.config, 'last_line_style', None)
        idx_to_select = 0
        if saved_style_name:
            for i, item in enumerate(sorted_styles):
                if item.Name == saved_style_name:
                    idx_to_select = i
                    break
        
        if sorted_styles:
            self.CboLineStyle.SelectedIndex = idx_to_select
            
        self.BtnExecute.Click += self.on_execute
        
    def on_execute(self, s, a):
        selected_item = self.CboLineStyle.SelectedItem
        if selected_item:
            self.selected_graphics_style = selected_item.GraphicsStyle
            self.config.last_line_style = selected_item.Name
            script.save_config()
            
        self.is_accepted = True
        self.Close()