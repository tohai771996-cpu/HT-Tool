# -*- coding: utf-8 -*-
import os
from pyrevit import forms
import clr
clr.AddReference('System.Windows.Forms')

class SheetWrapper(object):
    def __init__(self, sheet):
        self.Sheet = sheet
        self.DisplayName = sheet.SheetNumber + " - " + sheet.Name
        self.IsSelected = False

class MatchViewportView(forms.WPFWindow):
    def __init__(self, xaml_file, all_sheets):
        forms.WPFWindow.__init__(self, xaml_file)
        self.all_sheets = [SheetWrapper(s) for s in all_sheets]
        
        # Sort by sheet number
        self.all_sheets.sort(key=lambda x: x.Sheet.SheetNumber)
        
        self.filtered_sheets = list(self.all_sheets)
        
        # Bind ListBox
        self.LstSheets.ItemsSource = self.filtered_sheets
        
        # Events
        self.TxtSearch.TextChanged += self.on_search
        self.BtnCheckAll.Click += self.on_check_all
        self.BtnUncheckAll.Click += self.on_uncheck_all
        self.BtnExecute.Click += self.on_execute
        
        self.is_accepted = False
        
    def on_search(self, sender, args):
        query = self.TxtSearch.Text.lower()
        self.filtered_sheets = [s for s in self.all_sheets if query in s.DisplayName.lower()]
        self.LstSheets.ItemsSource = self.filtered_sheets
        
    def on_check_all(self, sender, args):
        for s in self.filtered_sheets:
            s.IsSelected = True
        self.LstSheets.Items.Refresh()
        
    def on_uncheck_all(self, sender, args):
        for s in self.filtered_sheets:
            s.IsSelected = False
        self.LstSheets.Items.Refresh()
        
    def on_execute(self, sender, args):
        self.is_accepted = True
        self.Close()
        
    @property
    def selected_sheets(self):
        return [s.Sheet for s in self.all_sheets if s.IsSelected]
        
    @property
    def sync_options(self):
        return {
            'pos': self.ChkPos.IsChecked,
            'type': self.ChkType.IsChecked,
            'title': self.ChkTitle.IsChecked,
            'view_prop': self.ChkViewProp.IsChecked,
            'unpin': self.ChkUnpin.IsChecked,
            'auto_place': self.ChkAutoPlace.IsChecked
        }