# -*- coding: utf-8 -*-
import os
import sys
import clr
import codecs

clr.AddReference('RevitAPI')
clr.AddReference('RevitAPIUI')

from Autodesk.Revit.DB import (
    FilteredElementCollector, GroupType, BuiltInCategory, BuiltInParameter,
    Transaction, TransactionGroup, ViewType
)
from Autodesk.Revit.Exceptions import OperationCanceledException

from pyrevit import revit, DB, UI, forms, script
from pyrevit.forms import WPFWindow

doc = revit.doc
uidoc = revit.uidoc

# --- Data Models ---
class GroupItem(object):
    def __init__(self, group_type):
        self.group_type = group_type
        
    @property
    def Name(self):
        try:
            name = self.group_type.Name
            if name: return name
        except Exception:
            pass
            
        param = self.group_type.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
        if param and param.AsString():
            return param.AsString()
            
        param = self.group_type.get_Parameter(BuiltInParameter.ALL_MODEL_TYPE_NAME)
        if param and param.AsString():
            return param.AsString()
            
        return "Group " + str(self.group_type.Id.IntegerValue)

# --- Main Window ---
class PlaceDetailGroupWindow(WPFWindow):
    def __init__(self, xaml_source, literal_string=False):
        WPFWindow.__init__(self, xaml_source, literal_string=literal_string)
        self.all_groups = []
        self.load_detail_groups()
        
    def load_detail_groups(self):
        collector = FilteredElementCollector(doc).OfClass(GroupType).ToElements()
        for g in collector:
            if g.Category and g.Category.Id.IntegerValue == int(BuiltInCategory.OST_IOSDetailGroups):
                self.all_groups.append(GroupItem(g))
                
        # Sort by name
        self.all_groups.sort(key=lambda x: x.Name)
        self.GroupList.ItemsSource = self.all_groups

    def log_status(self, msg):
        self.StatusText.Text = msg

    def search_text_changed(self, sender, e):
        query = self.SearchBox.Text.lower()
        if not query:
            self.GroupList.ItemsSource = self.all_groups
        else:
            filtered = [g for g in self.all_groups if query in g.Name.lower()]
            self.GroupList.ItemsSource = filtered

    def group_list_double_click(self, sender, e):
        self.do_place_group()

    def btn_place_click(self, sender, e):
        self.do_place_group()

    def do_place_group(self):
        selected = self.GroupList.SelectedItem
        if not selected:
            forms.alert("Vui lòng chọn một Detail Group từ danh sách!")
            return
            
        group_type = selected.group_type
        
        # Ẩn cửa sổ để tương tác với Revit
        self.Hide()
        
        count = 0
        with revit.TransactionGroup("Place Detail Group"):
            try:
                while True:
                    # Pick point
                    pt = uidoc.Selection.PickPoint("Click để đặt Detail Group '{}'. Nhấn ESC để kết thúc.".format(selected.Name))
                    
                    with revit.Transaction("Place Detail Group"):
                        doc.Create.PlaceGroup(pt, group_type)
                    count += 1
            except OperationCanceledException:
                pass
            except Exception as ex:
                self.log_status("Lỗi: " + str(ex))
                
        if count > 0:
            self.log_status(u"Đã đặt {} instance(s) của '{}'.".format(count, selected.Name))
        
        # Mở lại cửa sổ
        self.ShowDialog()

    def btn_close_click(self, sender, e):
        self.Close()

if __name__ == '__main__':
    # Kiểm tra View trước khi mở tool
    if doc.ActiveView.ViewType == ViewType.ThreeD or doc.ActiveView.ViewType == ViewType.Schedule:
        forms.alert("Detail Group không thể đặt trong 3D View hoặc Schedule. Vui lòng mở view 2D (Mặt bằng, Mặt cắt, Drafting...)")
        sys.exit()

    ui_path = os.path.join(os.path.dirname(__file__), 'ui.xaml')
    
    # 1. Tìm thư mục gốc của extension
    current_dir = os.path.dirname(__file__)
    while current_dir and not current_dir.lower().endswith('.extension'):
        parent_dir = os.path.dirname(current_dir)
        if parent_dir == current_dir:
            break
        current_dir = parent_dir
        
    # 2. Đọc nội dung file ui.xaml
    with codecs.open(ui_path, 'r', 'utf-8') as f:
        xaml_str = f.read()
        
    # 3. Thay thế biến %EXTENSION_PATH% bằng đường dẫn thật
    xaml_str = xaml_str.replace("%EXTENSION_PATH%", current_dir)
    
    try:
        PlaceDetailGroupWindow(xaml_str, literal_string=True).ShowDialog()
    except Exception as ex:
        import traceback
        print("EXCEPTION OCCURRED:")
        print(traceback.format_exc())
        print(str(ex))
