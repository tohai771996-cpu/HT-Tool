# -*- coding: utf-8 -*-
import os
import clr
clr.AddReference('PresentationFramework')
from System.Windows import Window, Application
from System.Windows.Markup import XamlReader
from System.IO import FileStream, FileMode, FileAccess
from Microsoft.Win32 import OpenFileDialog


from batch_sheet_creator_vm import BatchSheetCreatorVM, SheetDataItem
from sheet_view_service import SheetViewService
from excel_service import load_excel_or_csv
from Autodesk.Revit.UI import TaskDialog

class SheetWrapper(object):
    def __init__(self, sheet):
        self.sheet = sheet
        self.SheetNumberAndName = "{} - {}".format(sheet.SheetNumber, sheet.Name)

class TitleblockWrapper(object):
    def __init__(self, tb):
        self.tb = tb
        try:
            fam_name = tb.Family.Name if tb.Family else tb.FamilyName
        except:
            fam_name = "Unknown Family"
            
        try:
            from Autodesk.Revit.DB import BuiltInParameter
            param = tb.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
            if param and param.AsString():
                type_name = param.AsString()
            else:
                from Autodesk.Revit.DB import Element
                type_name = Element.Name.GetValue(tb)
        except:
            try:
                type_name = tb.Name
            except:
                type_name = "Unknown Type"
            
        self.DisplayName = "{} - {}".format(fam_name, type_name)

from Autodesk.Revit.UI import IExternalEventHandler, ExternalEvent

class RunBatchHandler(IExternalEventHandler):
    def __init__(self, view_instance):
        self.view = view_instance
        
    def Execute(self, uiapp):
        try:
            if not self.view.vm.SelectedTitleblock:
                TaskDialog.Show("Error", "Please select a Titleblock.")
                return
            
            tb_id = self.view.vm.SelectedTitleblock.tb.Id
            count = self.view.service.execute_batch(tb_id, self.view.vm.SheetData)
            TaskDialog.Show("Success", "Successfully created {} sheets/views.".format(count))
        except Exception as ex:
            import traceback
            TaskDialog.Show("Batch Sheet Creator Error", traceback.format_exc())
            
    def GetName(self):
        return "RunBatchSheetCreatorHandler"


class BatchSheetCreatorView(object):
    def __init__(self, doc):
        self.doc = doc
        self.service = SheetViewService(doc)
        
        # Setup External Event for Modeless Execution
        self.run_handler = RunBatchHandler(self)
        self.run_event = ExternalEvent.Create(self.run_handler)
        
        # Load XAML
        xaml_file = os.path.join(os.path.dirname(__file__), 'batch_sheet_creator.xaml')
        stream = FileStream(xaml_file, FileMode.Open, FileAccess.Read)
        self.window = XamlReader.Load(stream)
        stream.Close()
        
        # Setup ViewModel
        titleblocks = [TitleblockWrapper(tb) for tb in self.service.get_titleblocks()]
        sheets = [SheetWrapper(s) for s in self.service.get_sheets()]
        self.vm = BatchSheetCreatorVM(titleblocks, sheets)
        self.window.DataContext = self.vm
        
        # Bind controls and events
        self.BtnRun = self.window.FindName("BtnRun")
        self.BtnCancel = self.window.FindName("BtnCancel")
        self.BtnImportExcel = self.window.FindName("BtnImportExcel")
        self.BtnAddRow = self.window.FindName("BtnAddRow")
        self.BtnAdd5Rows = self.window.FindName("BtnAdd5Rows")
        self.BtnDeleteRow = self.window.FindName("BtnDeleteRow")
        self.BtnClear = self.window.FindName("BtnClear")
        self.DgSheetData = self.window.FindName("DgSheetData")
        
        if self.BtnRun:
            self.BtnRun.Click += self.on_run
        if self.BtnCancel:
            self.BtnCancel.Click += self.on_cancel
        if self.BtnImportExcel:
            self.BtnImportExcel.Click += self.on_import_excel
        if self.BtnAddRow:
            self.BtnAddRow.Click += self.on_add_row
        if self.BtnAdd5Rows:
            self.BtnAdd5Rows.Click += self.on_add_5_rows
        if self.BtnDeleteRow:
            self.BtnDeleteRow.Click += self.on_delete_row
        if self.BtnClear:
            self.BtnClear.Click += self.on_clear
        
        # Show modeless
        self.window.Show()

    def on_cancel(self, sender, args):
        self.window.Close()

    def on_run(self, sender, args):
        self.run_event.Raise()

    def on_import_excel(self, sender, args):
        try:
            dialog = OpenFileDialog()
            dialog.Filter = "Excel / CSV Files (*.xlsx;*.xls;*.csv)|*.xlsx;*.xls;*.csv|All Files (*.*)|*.*"
            dialog.Title = "Chọn file Excel hoặc CSV để Import"
            if dialog.ShowDialog() == True:
                file_path = dialog.FileName
                items = load_excel_or_csv(file_path)
                if not items:
                    TaskDialog.Show("Thông báo", "Không tìm thấy dữ liệu dòng nào trong file.")
                    return
                count = self.vm.load_excel_data(items)
                TaskDialog.Show("Thành công", "Đã nạp thành công {} dòng từ Excel!".format(count))
        except Exception as ex:
            import traceback
            TaskDialog.Show("Lỗi Import Excel", str(ex) + "\n" + traceback.format_exc())

    def on_add_row(self, sender, args):
        self.vm.add_rows(1)

    def on_add_5_rows(self, sender, args):
        self.vm.add_rows(5)

    def on_delete_row(self, sender, args):
        if self.DgSheetData and self.DgSheetData.SelectedItems:
            self.vm.remove_items(self.DgSheetData.SelectedItems)

    def on_clear(self, sender, args):
        self.vm.clear_all()
