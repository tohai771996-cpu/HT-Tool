# -*- coding: utf-8 -*-
import clr
clr.AddReference("System")
clr.AddReference("PresentationFramework")
from System.Collections.ObjectModel import ObservableCollection


class SheetDataItem(object):
    def __init__(self, num="", name="", src_view="", new_view=""):
        self._SheetNumber = num
        self._SheetName = name
        self._SourceSheetName = src_view
        self._NewViewName = new_view
        
    @property
    def SheetNumber(self): return self._SheetNumber
    @SheetNumber.setter
    def SheetNumber(self, value):
        self._SheetNumber = value

    @property
    def SheetName(self): return self._SheetName
    @SheetName.setter
    def SheetName(self, value):
        self._SheetName = value

    @property
    def SourceSheetName(self): return self._SourceSheetName
    @SourceSheetName.setter
    def SourceSheetName(self, value):
        self._SourceSheetName = value

    @property
    def NewViewName(self): return self._NewViewName
    @NewViewName.setter
    def NewViewName(self, value):
        self._NewViewName = value

class BatchSheetCreatorVM(object):
    def __init__(self, titleblocks, sheets):
        self._Titleblocks = titleblocks
        self._Sheets = sheets
        
        self._SelectedTitleblock = titleblocks[0] if titleblocks else None
        self._SelectedSheet = None
        
        self._SheetData = ObservableCollection[SheetDataItem]()
        # Add initial empty rows for the user
        self.add_rows(5)

    def add_rows(self, count=1):
        for _ in range(count):
            self._SheetData.Add(SheetDataItem())

    def remove_items(self, items):
        if not items:
            return
        for item in list(items):
            if isinstance(item, SheetDataItem) and item in self._SheetData:
                self._SheetData.Remove(item)

    def clear_all(self):
        self._SheetData.Clear()
        self.add_rows(5)

    def load_excel_data(self, item_tuples):
        if not item_tuples:
            return 0
        self._SheetData.Clear()
        for num, name, src_view, new_view in item_tuples:
            self._SheetData.Add(SheetDataItem(num, name, src_view, new_view))
        return len(item_tuples)

    @property
    def Titleblocks(self): return self._Titleblocks

    @property
    def Sheets(self):
        return self._Sheets

    @property
    def SelectedTitleblock(self): return self._SelectedTitleblock
    @SelectedTitleblock.setter
    def SelectedTitleblock(self, value):
        self._SelectedTitleblock = value

    @property
    def SelectedSheet(self): return self._SelectedSheet
    @SelectedSheet.setter
    def SelectedSheet(self, value):
        self._SelectedSheet = value

    @property
    def SheetData(self): return self._SheetData
    @SheetData.setter
    def SheetData(self, value):
        self._SheetData = value
