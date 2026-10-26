# -*- coding: utf-8 -*-
__title__ = "Assembly Manager"
__doc__ = """Bảng điều khiển quản lý toàn bộ các Assembly trong dự án.
Theo dõi tiến độ tạo View/Sheet, đánh số hiệu hàng loạt và tương tác trực tiếp với Revit Model."""

from pyrevit import revit, DB, UI, forms, script
from System.Collections.Generic import List
import os
import sys
import codecs
import re

# --- Safeguard pyRevit v7.0 contrast engine on unpatched workstations ---
try:
    if hasattr(forms, "WPFWindow"):
        _orig_contrast = getattr(forms.WPFWindow, "apply_contrast_foregrounds", None)
        if _orig_contrast:
            def _safe_contrast(self):
                try:
                    res = self.Resources
                    if res:
                        fg = res["pyRevitWindowForegroundBrush"]
                        bg = res["pyRevitWindowBackgroundBrush"]
                        if fg is None or not hasattr(fg, "Color") or bg is None or not hasattr(bg, "Color"):
                            return
                        _orig_contrast(self)
                except Exception:
                    pass
            forms.WPFWindow.apply_contrast_foregrounds = _safe_contrast
except Exception:
    pass
doc = revit.doc
uidoc = revit.uidoc

# --- Helper: Find Extension Root ---
def get_extension_path():
    cur = os.path.abspath(__file__)
    while cur:
        if cur.endswith(".extension"):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return ""

def sanitize_name(raw_name):
    if not raw_name:
        return "Assembly"
    cleaned = re.sub(r'[\\:\{\}\[\]\|;<>?\´`~*]', '_', raw_name.strip())
    return cleaned if cleaned else "Assembly"

def get_type_name(elem):
    """Lấy tên Type an toàn tuyệt đối trong Revit API / IronPython.
    Khắc phục triệt để lỗi AttributeError: Name do ElementType.Name ẩn property getter."""
    if not elem:
        return ""
    try:
        val = DB.Element.Name.__get__(elem)
        if val:
            return val
    except Exception:
        pass
    try:
        p = elem.get_Parameter(DB.BuiltInParameter.ALL_MODEL_TYPE_NAME)
        if p and p.AsString():
            return p.AsString()
    except Exception:
        pass
    try:
        p = elem.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
        if p and p.AsString():
            return p.AsString()
    except Exception:
        pass
    try:
        return elem.Name
    except Exception:
        return ""

def set_type_name(elem, target_name):
    """Đổi tên Type an toàn, tự động thêm hậu tố _1, _2 nếu trùng tên trong dự án."""
    if not elem or not target_name:
        return ""
    cur = get_type_name(elem)
    if cur == target_name:
        return cur
    new_name = target_name
    counter = 1
    while True:
        try:
            try:
                elem.Name = new_name
            except AttributeError:
                DB.Element.Name.__set__(elem, new_name)
            return new_name
        except Exception:
            new_name = "{}_{}".format(target_name, counter)
            counter += 1
            if counter > 99:
                return cur

# --- Data Model for Assembly Item ---
class AssemblyRowModel(object):
    def __init__(self, asm, asm_views, asm_sheet):
        self.asm = asm
        self.IsChecked = True
        self.ElementId = asm.Id
        
        # Name
        asm_type = doc.GetElement(asm.GetTypeId())
        self.AssemblyName = get_type_name(asm_type) if asm_type else (asm.Name if hasattr(asm, 'Name') else 'Assembly')
        
        # Category
        self.CategoryName = asm.Category.Name if asm.Category else "Assembly"
        
        # Member count
        member_ids = asm.GetMemberIds()
        self.MemberCount = len(member_ids)
        
        # Level from members
        self.LevelName = ""
        for mid in member_ids:
            m = doc.GetElement(mid)
            if m:
                p_lvl = m.get_Parameter(DB.BuiltInParameter.WALL_BASE_CONSTRAINT) or m.get_Parameter(DB.BuiltInParameter.LEVEL_PARAM)
                if p_lvl:
                    lvl_elem = doc.GetElement(p_lvl.AsElementId())
                    if lvl_elem:
                        self.LevelName = lvl_elem.Name
                        break
                        
        # Views & Sheet
        self.ViewCount = len(asm_views)
        self.sheet = asm_sheet
        if asm_sheet:
            self.SheetNumber = asm_sheet.SheetNumber
            self.SheetName = asm_sheet.Name
            self.StatusText = u"Đã có Sheet"
            self.HasSheet = True
        else:
            self.SheetNumber = u"(Chưa có)"
            self.SheetName = u"—"
            self.HasSheet = False
            if self.ViewCount > 0:
                self.StatusText = u"Thiếu Sheet"
            else:
                self.StatusText = u"Chưa có View"

# --- WPF Dashboard Window ---
class AssemblyManagerWindow(forms.WPFWindow):
    def __init__(self, xaml_str, all_rows):
        forms.WPFWindow.__init__(self, xaml_str, literal_string=True)
        self.all_rows = all_rows
        self.displayed_rows = list(all_rows)
        
        self.lvAssemblies.ItemsSource = self.displayed_rows
        self.update_kpi()
        
        # Events
        self.txtSearch.TextChanged += self.on_filter_changed
        self.cboFilter.SelectionChanged += self.on_filter_changed
        self.btnSelectAll.Click += self.on_select_all
        self.btnDeselectAll.Click += self.on_deselect_all
        self.btnRefresh.Click += self.on_refresh
        self.btnRenumber.Click += self.on_renumber
        self.btnSelectInRevit.Click += self.on_select_in_revit
        self.btnOpenSheet.Click += self.on_open_sheet
        self.btnClose.Click += self.on_close

    def update_kpi(self):
        total = len(self.all_rows)
        has_sheet = sum(1 for r in self.all_rows if r.HasSheet)
        no_sheet = total - has_sheet
        
        self.lblKpiTotal.Text = str(total)
        self.lblKpiHasSheet.Text = str(has_sheet)
        self.lblKpiNoSheet.Text = str(no_sheet)

    def on_filter_changed(self, sender, args):
        search_query = self.txtSearch.Text.strip().lower()
        filter_mode = self.cboFilter.SelectedIndex
        
        filtered = []
        for r in self.all_rows:
            # Check search
            matches_search = (
                search_query in r.AssemblyName.lower() or
                search_query in r.SheetNumber.lower() or
                search_query in r.SheetName.lower() or
                search_query in r.LevelName.lower()
            ) if search_query else True
            
            if not matches_search:
                continue
                
            # Check status filter
            if filter_mode == 1: # Chua co Sheet
                if r.HasSheet: continue
            elif filter_mode == 2: # Da co Sheet
                if not r.HasSheet: continue
            elif filter_mode == 3: # Chua tao View
                if r.ViewCount > 0: continue
                
            filtered.append(r)
            
        self.displayed_rows = filtered
        self.lvAssemblies.ItemsSource = self.displayed_rows
        self.lvAssemblies.Items.Refresh()

    def on_select_all(self, sender, args):
        for r in self.displayed_rows:
            r.IsChecked = True
        self.lvAssemblies.Items.Refresh()

    def on_deselect_all(self, sender, args):
        for r in self.displayed_rows:
            r.IsChecked = False
        self.lvAssemblies.Items.Refresh()

    def on_refresh(self, sender, args):
        self.Close()
        # Relaunch main
        main()

    def on_renumber(self, sender, args):
        checked = [r for r in self.displayed_rows if r.IsChecked]
        if not checked:
            forms.alert(u"Vui lòng tích chọn ít nhất 1 Assembly để đổi tên.", title=u"Thông báo")
            return
            
        prefix = self.txtRenumberPrefix.Text.strip() if self.txtRenumberPrefix.Text else "PW-"
        try:
            start_num = int(self.txtRenumberStart.Text.strip())
        except Exception:
            start_num = 1
            
        confirm = forms.alert(
            u"Bạn có chắc chắn muốn đổi tên hàng loạt cho {} Assembly được chọn theo tiền tố '{}'?".format(len(checked), prefix),
            title=u"Xác nhận đổi tên",
            yes=True, no=True
        )
        if not confirm:
            return
            
        with revit.Transaction("Renumber Assemblies"):
            for i, r in enumerate(checked):
                new_name = sanitize_name("{}{:02d}".format(prefix, start_num + i))
                asm_type = doc.GetElement(r.asm.GetTypeId())
                if asm_type:
                    final_name = set_type_name(asm_type, new_name)
                    r.AssemblyName = final_name
                                
        self.lvAssemblies.Items.Refresh()
        forms.alert(u"Đã đổi tên thành công cho {} Assembly!".format(len(checked)), title=u"Thành công")

    def on_select_in_revit(self, sender, args):
        checked = [r for r in self.displayed_rows if r.IsChecked]
        if not checked:
            # If none checked, take selected item in list
            if self.lvAssemblies.SelectedItem:
                checked = [self.lvAssemblies.SelectedItem]
                
        if not checked:
            forms.alert(u"Vui lòng chọn ít nhất một Assembly trong bảng.", title=u"Thông báo")
            return
            
        ids = List[DB.ElementId]([r.asm.Id for r in checked])
        uidoc.Selection.SetElementIds(ids)
        forms.alert(u"Đã chọn {} Assembly trên Revit Model.".format(len(checked)), title=u"Chọn thành công")

    def on_open_sheet(self, sender, args):
        selected_item = self.lvAssemblies.SelectedItem
        if not selected_item or not selected_item.sheet:
            forms.alert(u"Vui lòng nhấp chọn 1 hàng có Sheet để mở bản vẽ.", title=u"Thông báo")
            return
            
        try:
            uidoc.ActiveView = selected_item.sheet
            self.Close()
        except Exception as ex:
            forms.alert(u"Không thể mở Sheet: " + str(ex), title=u"Lỗi")

    def on_close(self, sender, args):
        self.Close()

# --- Main Flow ---
def main():
    assemblies = DB.FilteredElementCollector(doc).OfClass(DB.AssemblyInstance).WhereElementIsNotElementType().ToElements()
    if not assemblies:
        UI.TaskDialog.Show("Thông báo", "Không tìm thấy Assembly nào trong dự án hiện tại.")
        return

    # Map views and sheets to assemblies
    all_views = DB.FilteredElementCollector(doc).OfClass(DB.View).WhereElementIsNotElementType().ToElements()
    asm_views_map = {}
    asm_sheet_map = {}
    
    for v in all_views:
        try:
            aid = getattr(v, "AssociatedAssemblyInstanceId", None)
            if aid is None:
                aid = getattr(v, "AssemblyInstanceId", DB.ElementId.InvalidElementId)
                
            if aid and aid != DB.ElementId.InvalidElementId:
                aid_val = aid.IntegerValue
                if isinstance(v, DB.ViewSheet):
                    asm_sheet_map[aid_val] = v
                else:
                    if aid_val not in asm_views_map:
                        asm_views_map[aid_val] = []
                    asm_views_map[aid_val].append(v)
        except Exception:
            pass

    # Build row models
    rows = []
    for asm in sorted(assemblies, key=lambda x: get_type_name(doc.GetElement(x.GetTypeId())) or (x.Name if hasattr(x, 'Name') else '')):
        aid_val = asm.Id.IntegerValue
        views = asm_views_map.get(aid_val, [])
        sheet = asm_sheet_map.get(aid_val, None)
        rows.append(AssemblyRowModel(asm, views, sheet))

    ext_path = get_extension_path()
    ui_path = os.path.join(os.path.dirname(__file__), "ui.xaml")
    
    with codecs.open(ui_path, 'r', 'utf-8-sig') as f:
        xaml_str = f.read()
    xaml_str = xaml_str.replace('%EXTENSION_PATH%', ext_path).strip()
    if xaml_str.startswith(u'\ufeff'):
        xaml_str = xaml_str[1:]
    
    window = AssemblyManagerWindow(xaml_str, rows)
    window.ShowDialog()

if __name__ == "__main__":
    main()
