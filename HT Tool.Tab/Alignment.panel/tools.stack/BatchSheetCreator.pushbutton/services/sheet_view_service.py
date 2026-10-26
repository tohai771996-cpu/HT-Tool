# -*- coding: utf-8 -*-
from Autodesk.Revit.DB import (
    Transaction, View, ViewFamilyType, Viewport, ViewDuplicateOption,
    FilteredElementCollector, BuiltInCategory, FamilySymbol, ElementId, XYZ, ViewSheet,
    ElementTransformUtils, Transform, CopyPasteOptions, ViewType, ScheduleSheetInstance, FamilyInstance
)
from System.Collections.Generic import List
from Autodesk.Revit.UI import TaskDialog

def get_id_value(item):
    """
    Lấy giá trị nguyên của ElementId hoặc BuiltInCategory tương thích tất cả phiên bản Revit (2017 - 2026+).
    """
    if item is None:
        return None
    if hasattr(item, "Id"):
        item = item.Id
    if hasattr(item, "Value"):
        return item.Value
    if hasattr(item, "IntegerValue"):
        return item.IntegerValue
    try:
        return int(item)
    except Exception:
        return None

def can_place_view_on_sheet(doc, sheet_id, view_id):
    """
    Kiểm tra an toàn xem View có thể đặt lên Sheet hay không (Tương thích Revit 2017-2026+).
    """
    if hasattr(Viewport, "CanBePlacedOnSheet"):
        try:
            return Viewport.CanBePlacedOnSheet(doc, sheet_id, view_id)
        except Exception:
            pass
    if hasattr(Viewport, "CanAddViewToSheet"):
        try:
            return Viewport.CanAddViewToSheet(doc, sheet_id, view_id)
        except Exception:
            pass

    view = doc.GetElement(view_id)
    if not view or view.IsTemplate:
        return False
    return True

class SheetViewService(object):
    def __init__(self, doc):
        self.doc = doc

    def get_titleblocks(self):
        titleblocks = FilteredElementCollector(self.doc) \
            .OfCategory(BuiltInCategory.OST_TitleBlocks) \
            .OfClass(FamilySymbol) \
            .ToElements()
        return titleblocks

    def get_sheets(self):
        sheets = FilteredElementCollector(self.doc) \
            .OfCategory(BuiltInCategory.OST_Sheets) \
            .WhereElementIsNotElementType() \
            .ToElements()
        return sorted(sheets, key=lambda x: x.SheetNumber)

    def get_views_dict(self):
        views = FilteredElementCollector(self.doc) \
            .OfCategory(BuiltInCategory.OST_Views) \
            .WhereElementIsNotElementType() \
            .ToElements()
        # Create a dictionary for fast lookup by name
        return {v.Name: v for v in views if not v.IsTemplate}

    def execute_batch(self, titleblock_id, sheet_data_list):
        views_dict = self.get_views_dict()
        sheet_dict = {}
        sheet_numbers = set()
        for s in self.get_sheets():
            sheet_dict[s.SheetNumber] = s
            sheet_dict[s.Name] = s
            sheet_numbers.add(s.SheetNumber)
        
        with Transaction(self.doc, "Batch Create Sheets and Place Views") as t:
            t.Start()
            count = 0
            
            for item in sheet_data_list:
                if not item.SheetNumber or not item.NewViewName or not item.SourceSheetName:
                    continue
                    
                # 1. Find the existing View to place
                new_view = views_dict.get(item.NewViewName)
                if not new_view:
                    continue # Skip if view doesn't exist
                
                # 2. Find the source sheet
                source_sheet = sheet_dict.get(item.SourceSheetName)
                if not source_sheet:
                    continue # Skip if source sheet doesn't exist
                    
                # 3. Create Sheet (Ensure unique number)
                safe_sheet_number = item.SheetNumber
                while safe_sheet_number in sheet_numbers:
                    safe_sheet_number = safe_sheet_number + "-A"
                
                new_sheet = ViewSheet.Create(self.doc, titleblock_id)
                new_sheet.SheetNumber = safe_sheet_number
                sheet_numbers.add(safe_sheet_number)
                
                if item.SheetName:
                    new_sheet.Name = item.SheetName
                
                self.doc.Regenerate()
                
                # 4. Collect elements from Source Sheet to copy
                ids_to_copy = []
                main_vp_center = XYZ(1.5, 1.0, 0)
                
                collector = FilteredElementCollector(self.doc, source_sheet.Id).WhereElementIsNotElementType()
                for elem in collector:
                    # Skip Titleblocks
                    if isinstance(elem, FamilyInstance) and elem.Category and get_id_value(elem.Category) == get_id_value(BuiltInCategory.OST_TitleBlocks):
                        continue
                        
                    if isinstance(elem, Viewport):
                        v = self.doc.GetElement(elem.ViewId)
                        if v and v.ViewType == ViewType.Legend:
                            ids_to_copy.append(elem.Id)
                        elif v:
                            # This is a main viewport, save its location but don't copy
                            main_vp_center = elem.GetBoxCenter()
                    elif isinstance(elem, ScheduleSheetInstance):
                        ids_to_copy.append(elem.Id)
                    else:
                        # Other annotations like TextNotes, DetailLines, GenericAnnotations
                        if elem.Category and get_id_value(elem.Category) in [
                            get_id_value(BuiltInCategory.OST_TextNotes), 
                            get_id_value(BuiltInCategory.OST_Lines),
                            get_id_value(BuiltInCategory.OST_GenericAnnotation)
                        ]:
                            ids_to_copy.append(elem.Id)
                
                # 5. Place the New View
                if can_place_view_on_sheet(self.doc, new_sheet.Id, new_view.Id):
                    try:
                        vp = Viewport.Create(self.doc, new_sheet.Id, new_view.Id, main_vp_center)
                    except Exception:
                        pass
                
                # 6. Copy Legends, Schedules, Texts
                if ids_to_copy:
                    id_list = List[ElementId](ids_to_copy)
                    try:
                        ElementTransformUtils.CopyElements(source_sheet, id_list, new_sheet, Transform.Identity, CopyPasteOptions())
                    except Exception:
                        pass # Ignore if some specific element can't be copied
                
                count += 1
                
            t.Commit()
            
        return count
