# -*- coding: utf-8 -*-
import re
from pyrevit import forms
import System.Windows.Visibility as Visibility

def parse_parameter_value(val_str):
    if not val_str: return "", "", "", True
    
    # Tìm kiếm các chữ số liên tiếp
    match = re.search(r'(\d+)', val_str)
    if match:
        core = match.group(1)
        prefix = val_str[:match.start()]
        suffix = val_str[match.end():]
        return prefix, core, suffix, True
        
    return val_str, "", "", True

class SttBsView(forms.WPFWindow):
    def __init__(self, xaml_file, parameters, sample_el):
        forms.WPFWindow.__init__(self, xaml_file)
        self.sample_el = sample_el
        
        self.CmbParameters.ItemsSource = parameters
        self.CmbParameters.SelectionChanged += self.on_param_changed
        
        if parameters:
            if "Mark" in parameters:
                self.CmbParameters.SelectedItem = "Mark"
            else:
                self.CmbParameters.SelectedIndex = 0
            
        self.BtnStart.Click += self.on_start
        self.BtnClose.Click += self.on_close
        
        self.RadShiftRange.Checked += self.on_mode_changed
        self.RadInsert.Checked += self.on_mode_changed
        self.RadRenumber.Checked += self.on_mode_changed
        
        self.is_start = False
        
    def on_param_changed(self, sender, args):
        param_name = self.CmbParameters.SelectedItem
        if not param_name: return
        
        param = self.sample_el.LookupParameter(param_name)
        if param and param.HasValue:
            val = param.AsString()
            if val:
                prefix, core, suffix, is_num = parse_parameter_value(val)
                self.TxtPrefix.Text = prefix
                self.TxtSuffix.Text = suffix
                self.TxtOldStart.Text = core if core else "1"
                self.TxtNewStart.Text = core if core else "1"
        
    def on_mode_changed(self, sender, args):
        if self.RadShiftRange.IsChecked:
            self.LblOldStart.Visibility = Visibility.Visible
            self.TxtOldStart.Visibility = Visibility.Visible
            self.LblStep.Visibility = Visibility.Collapsed
            self.TxtStep.Visibility = Visibility.Collapsed
            self.LblNewStart.Text = "Số thay thế:"
        else:
            self.LblOldStart.Visibility = Visibility.Collapsed
            self.TxtOldStart.Visibility = Visibility.Collapsed
            self.LblStep.Visibility = Visibility.Visible
            self.TxtStep.Visibility = Visibility.Visible
            
            if self.RadInsert.IsChecked:
                self.LblNewStart.Text = "Số bắt đầu chèn:"
            else:
                self.LblNewStart.Text = "Số bắt đầu:"
                
    def on_start(self, sender, args):
        self.is_start = True
        self.Close()
        
    def on_close(self, sender, args):
        self.Close()
