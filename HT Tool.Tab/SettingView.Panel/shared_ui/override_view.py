# -*- coding: utf-8 -*-
import clr
clr.AddReference("PresentationCore")
clr.AddReference("PresentationFramework")
clr.AddReference("System.Windows.Forms")

import System.Windows.Media as Media
from System.Windows.Forms import ColorDialog
from pyrevit import forms, script
from Autodesk.Revit.DB import Color as RevitColor

class OverrideItemWrapper(object):
    def __init__(self, name, revit_id):
        self.Name = name
        self.Id = revit_id

class OverrideView(forms.WPFWindow):
    def __init__(self, xaml_file, views_list, line_patterns, fill_patterns):
        forms.WPFWindow.__init__(self, xaml_file)
        
        self.config = script.get_config()
        self.is_accepted = False
        self.is_reset = False
        self.selected_views = []
        
        # Initialize View List
        self.views_list = sorted(views_list, key=lambda v: v.Name)
        self.LstViews.ItemsSource = self.views_list
        
        # Search Box
        self.TxtSearch.TextChanged += self.on_search_changed
        self.BtnSelectAll.Click += self.on_select_all
        self.BtnSelectNone.Click += self.on_select_none
        
        # Populate Line Weights (1-16 + No Override)
        weights = [OverrideItemWrapper("<No Override>", -1)]
        for i in range(1, 17):
            weights.append(OverrideItemWrapper(str(i), i))
        self.CboProjLineWeight.ItemsSource = weights
        self.CboProjLineWeight.DisplayMemberPath = "Name"
        self.CboCutLineWeight.ItemsSource = weights
        self.CboCutLineWeight.DisplayMemberPath = "Name"
        
        # Populate Line Patterns
        lp_items = [OverrideItemWrapper("<No Override>", None), OverrideItemWrapper("<Solid>", -1)]
        for lp in line_patterns:
            lp_items.append(OverrideItemWrapper(lp.Name, lp.Id))
        self.CboProjLinePattern.ItemsSource = lp_items
        self.CboProjLinePattern.DisplayMemberPath = "Name"
        self.CboCutLinePattern.ItemsSource = lp_items
        self.CboCutLinePattern.DisplayMemberPath = "Name"
        
        # Populate Fill Patterns
        fp_items = [OverrideItemWrapper("<No Override>", None), OverrideItemWrapper("<Solid fill>", -1)]
        for fp in fill_patterns:
            fp_items.append(OverrideItemWrapper(fp.Name, fp.Id))
        self.CboProjFillPattern.ItemsSource = fp_items
        self.CboProjFillPattern.DisplayMemberPath = "Name"
        self.CboCutFillPattern.ItemsSource = fp_items
        self.CboCutFillPattern.DisplayMemberPath = "Name"
        
        # Load Config Values
        self.ChkHalftone.IsChecked = getattr(self.config, 'halftone', False)
        self.SldTransparency.Value = getattr(self.config, 'transparency', 0)
        self.LblTransparencyVal.Text = str(int(self.SldTransparency.Value))
        
        def select_by_name(cbo, name):
            cbo.SelectedIndex = 0
            if not name: return
            for i, item in enumerate(cbo.ItemsSource):
                if item.Name == name:
                    cbo.SelectedIndex = i
                    return
                    
        select_by_name(self.CboProjLineWeight, getattr(self.config, 'proj_line_weight', None))
        select_by_name(self.CboProjLinePattern, getattr(self.config, 'proj_line_pattern', None))
        select_by_name(self.CboProjFillPattern, getattr(self.config, 'proj_fill_pattern', None))
        
        select_by_name(self.CboCutLineWeight, getattr(self.config, 'cut_line_weight', None))
        select_by_name(self.CboCutLinePattern, getattr(self.config, 'cut_line_pattern', None))
        select_by_name(self.CboCutFillPattern, getattr(self.config, 'cut_fill_pattern', None))
        
        def load_color(btn, config_key):
            color_str = getattr(self.config, config_key, None)
            if color_str:
                parts = color_str.split(',')
                if len(parts) == 3:
                    try:
                        r, g, b = int(parts[0]), int(parts[1]), int(parts[2])
                        wpf_color = Media.Color.FromArgb(255, r, g, b)
                        btn.Background = Media.SolidColorBrush(wpf_color)
                        btn.Content = ""
                        return RevitColor(r, g, b)
                    except:
                        pass
            return None
            
        self.proj_line_color = load_color(self.BtnProjLineColor, 'proj_line_color')
        self.proj_fill_color = load_color(self.BtnProjFillColor, 'proj_fill_color')
        self.cut_line_color = load_color(self.BtnCutLineColor, 'cut_line_color')
        self.cut_fill_color = load_color(self.BtnCutFillColor, 'cut_fill_color')
        
        self.BtnProjLineColor.Click += self.pick_proj_line_color
        self.BtnProjFillColor.Click += self.pick_proj_fill_color
        self.BtnCutLineColor.Click += self.pick_cut_line_color
        self.BtnCutFillColor.Click += self.pick_cut_fill_color
        
        # Slider
        self.SldTransparency.ValueChanged += self.transparency_changed
        
        # Action Buttons
        self.BtnApply.Click += self.on_apply
        self.BtnReset.Click += self.on_reset
        
    def on_search_changed(self, s, a):
        keyword = self.TxtSearch.Text.lower()
        if not keyword:
            self.LstViews.ItemsSource = self.views_list
        else:
            filtered = [v for v in self.views_list if keyword in v.Name.lower()]
            self.LstViews.ItemsSource = filtered

    def on_select_all(self, s, a):
        self.LstViews.SelectAll()
        
    def on_select_none(self, s, a):
        self.LstViews.UnselectAll()

    def pick_color(self, btn):
        dialog = ColorDialog()
        if dialog.ShowDialog() == __import__("System").Windows.Forms.DialogResult.OK:
            c = dialog.Color
            wpf_color = Media.Color.FromArgb(255, c.R, c.G, c.B)
            btn.Background = Media.SolidColorBrush(wpf_color)
            btn.Content = ""
            return RevitColor(c.R, c.G, c.B)
        return None
        
    def pick_proj_line_color(self, s, a):
        c = self.pick_color(self.BtnProjLineColor)
        if c: self.proj_line_color = c
        
    def pick_proj_fill_color(self, s, a):
        c = self.pick_color(self.BtnProjFillColor)
        if c: self.proj_fill_color = c

    def pick_cut_line_color(self, s, a):
        c = self.pick_color(self.BtnCutLineColor)
        if c: self.cut_line_color = c

    def pick_cut_fill_color(self, s, a):
        c = self.pick_color(self.BtnCutFillColor)
        if c: self.cut_fill_color = c
        
    def transparency_changed(self, s, a):
        self.LblTransparencyVal.Text = str(int(self.SldTransparency.Value))
        
    def on_apply(self, s, a):
        self.selected_views = [v for v in self.LstViews.SelectedItems]
        if not self.selected_views:
            forms.alert(u"Vui lòng CHỌN ÍT NHẤT 1 VIEW bên cột trái để áp dụng Override!")
            return
            
        # Save configs
        self.config.halftone = bool(self.ChkHalftone.IsChecked)
        self.config.transparency = int(self.SldTransparency.Value)
        
        if self.CboProjLineWeight.SelectedItem: self.config.proj_line_weight = self.CboProjLineWeight.SelectedItem.Name
        if self.CboProjLinePattern.SelectedItem: self.config.proj_line_pattern = self.CboProjLinePattern.SelectedItem.Name
        if self.CboProjFillPattern.SelectedItem: self.config.proj_fill_pattern = self.CboProjFillPattern.SelectedItem.Name
        
        if self.CboCutLineWeight.SelectedItem: self.config.cut_line_weight = self.CboCutLineWeight.SelectedItem.Name
        if self.CboCutLinePattern.SelectedItem: self.config.cut_line_pattern = self.CboCutLinePattern.SelectedItem.Name
        if self.CboCutFillPattern.SelectedItem: self.config.cut_fill_pattern = self.CboCutFillPattern.SelectedItem.Name
        
        if self.proj_line_color: self.config.proj_line_color = "{},{},{}".format(self.proj_line_color.Red, self.proj_line_color.Green, self.proj_line_color.Blue)
        if self.proj_fill_color: self.config.proj_fill_color = "{},{},{}".format(self.proj_fill_color.Red, self.proj_fill_color.Green, self.proj_fill_color.Blue)
        if self.cut_line_color: self.config.cut_line_color = "{},{},{}".format(self.cut_line_color.Red, self.cut_line_color.Green, self.cut_line_color.Blue)
        if self.cut_fill_color: self.config.cut_fill_color = "{},{},{}".format(self.cut_fill_color.Red, self.cut_fill_color.Green, self.cut_fill_color.Blue)
        
        script.save_config()
        
        self.is_accepted = True
        self.Close()
        
    def on_reset(self, s, a):
        self.selected_views = [v for v in self.LstViews.SelectedItems]
        if not self.selected_views:
            forms.alert(u"Vui lòng CHỌN ÍT NHẤT 1 VIEW bên cột trái để Reset!")
            return
        self.is_reset = True
        self.Close()