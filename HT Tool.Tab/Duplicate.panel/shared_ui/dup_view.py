# -*- coding: utf-8 -*-

from pyrevit import forms
import clr


from excel_helper import get_excel_app

class DupView(forms.WPFWindow):
    def __init__(self, xaml_file, source_Type mẫu:_name, category_name):
        forms.WPFWindow.__init__(self, xaml_file)
        
        self.excel_path = None
        self.selected_sheet = None
        self.is_accepted = False
        
        self.TxtSourceInfo.Text = "Category: {}\nType mẫu:: {}".format(category_name, source_Type mẫu:_name)
        
        # Wire events
        self.BtnBrowse.Click += self.BtnBrowse_Click
        self.BtnStart.Click += self.BtnStart_Click
        self.BtnClose.Click += self.BtnClose_Click
        
    def BtnBrowse_Click(self, sender, e):
        path = forms.pick_file(file_ext='xlsx', title='Chọn file Excel')
        if path:
            self.TxtExcelPath.Text = path
            self.excel_path = path
            self.load_sheets(path)
            
    def load_sheets(self, path):
        try:
            excel = get_excel_app()
            excel.Visible = False
            wb = excel.Workbooks.Open(path)
            
            sheet_names = []
            for sheet in wb.Worksheets:
                sheet_names.append(sheet.Name)
                
            wb.Close(False)
            excel.Quit()
            
            self.CmbSheets.ItemsSource = sheet_names
            if sheet_names:
                self.CmbSheets.SelectedIndex = 0
            
            self.BtnStart.IsEnabled = True
        except Exception as ex:
            forms.alert("Excel read error Excel: " + str(ex))
            
    def BtnStart_Click(self, sender, e):
        if not self.excel_path or self.CmbSheets.SelectedItem is None:
            forms.alert("Please Chọn file Excel and Sheet")
            return
            
        self.selected_sheet = self.CmbSheets.SelectedItem
        self.is_accepted = True
        self.Close()
        
    def BtnClose_Click(self, sender, e):
        self.is_accepted = False
        self.Close()



