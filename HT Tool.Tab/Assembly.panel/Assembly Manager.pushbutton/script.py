# -*- coding: utf-8 -*-
__title__ = "Assembly Manager"
__doc__ = """Bảng điều khiển quản lý toàn bộ các Assembly trong dự án (Chạy nền Modeless).
Theo dõi tiến độ tạo View/Sheet, giai đoạn phát hành (IFC, IFA, PREP), đánh số hiệu hàng loạt và tương tác trực tiếp 2 chiều với Revit Model."""
__author__ = "Hai To"
__persistentengine__ = True

import os
import sys
import codecs
import re
import types

import clr
clr.AddReference('RevitAPI')
clr.AddReference('RevitAPIUI')
clr.AddReference('PresentationCore')
clr.AddReference('PresentationFramework')
clr.AddReference('WindowsBase')

from Autodesk.Revit import DB, UI
from Autodesk.Revit.UI import IExternalEventHandler, ExternalEvent
from System.Collections.Generic import List
import System

from pyrevit import revit, forms

# --- Safeguard pyRevit v7.0 contrast engine on unpatched workstations (Rule 10) ---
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

# --- Persistent Module Cache for Modeless Windows (Chống dọn dẹp bộ nhớ pyRevit) ---
_PERSISTENT_MODULE_NAME = "__ht_assembly_manager_engine__"
if _PERSISTENT_MODULE_NAME not in sys.modules:
    sys.modules[_PERSISTENT_MODULE_NAME] = types.ModuleType(_PERSISTENT_MODULE_NAME)
_CACHE = sys.modules[_PERSISTENT_MODULE_NAME]

if not hasattr(_CACHE, "active_window"):
    _CACHE.active_window = None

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

# --- Modeless ExternalEvent Handler ---
class AssemblyManagerEventHandler(IExternalEventHandler):
    """Cầu nối an toàn thực thi lệnh từ Modeless WPF Window vào Revit API Context."""
    def __init__(self):
        self._action = None
        self._action_name = "AssemblyManagerAction"

    def set_action(self, action, name="AssemblyManagerAction"):
        self._action = action
        self._action_name = name

    def Execute(self, uiapp):
        import Autodesk.Revit.UI as UI
        try:
            if self._action:
                act = self._action
                self._action = None
                act(uiapp)
        except Exception as ex:
            import traceback
            print(traceback.format_exc())
            try:
                UI.TaskDialog.Show("Lỗi Revit API", str(ex))
            except Exception:
                pass

    def GetName(self):
        return self._action_name

# --- Data Model for Assembly Item (Hoàn toàn tự chứa, sử dụng self/cls không phụ thuộc globals) ---
class AssemblyRowModel(object):
    PARAM_NAMES_IFC = ["FOR CONSTRUCTION", "FOR_CONSTRUCTION", "ISSUE FOR CONSTRUCTION"]
    PARAM_NAMES_IFA = ["FOR APPROVAL", "FOR_APPROVAL", "ISSUE FOR APPROVAL"]
    PARAM_NAMES_PREP = ["FOR PREPARATION", "FOR_PREPARATION", "ISSUE FOR PREPARATION", "FOR PREOARATION"]

    @classmethod
    def get_type_name(cls, elem):
        """Lấy tên Type an toàn tuyệt đối trong Revit API / IronPython (Rule 14)."""
        import Autodesk.Revit.DB as DB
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

    @classmethod
    def set_type_name(cls, elem, target_name):
        """Đổi tên Type an toàn, tự động thêm hậu tố _1, _2 nếu trùng tên trong dự án."""
        import Autodesk.Revit.DB as DB
        if not elem or not target_name:
            return ""
        cur = cls.get_type_name(elem)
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

    @classmethod
    def check_titleblock_flag(cls, tb, candidate_names):
        """Kiểm tra cờ Yes/No (1 = True, 0 = False) trên TitleBlock instance của Sheet."""
        import Autodesk.Revit.DB as DB
        if not tb:
            return False
            
        norm_candidates = set(c.strip().lower() for c in candidate_names)

        # 1. Tra cứu trực tiếp theo danh sách tên tham số chính xác
        for c_name in candidate_names:
            try:
                p = tb.LookupParameter(c_name)
                if p and p.StorageType == DB.StorageType.Integer:
                    return (p.AsInteger() == 1)
            except Exception:
                pass
            try:
                params = tb.GetParameters(c_name)
                for p in params:
                    if p and p.StorageType == DB.StorageType.Integer:
                        return (p.AsInteger() == 1)
            except Exception:
                pass

        # 2. Quét qua toàn bộ Parameters trên TitleBlock instance (case-insensitive & strip)
        try:
            for p in tb.Parameters:
                try:
                    p_name = p.Definition.Name.strip().lower()
                    if p_name in norm_candidates:
                        if p.StorageType == DB.StorageType.Integer:
                            return (p.AsInteger() == 1)
                except Exception:
                    pass
        except Exception:
            pass

        return False

    @classmethod
    def set_titleblock_flag(cls, tb, candidate_names, target_val):
        """Gán giá trị Yes/No (0 hoặc 1) cho tham số trên TitleBlock instance của Sheet."""
        import Autodesk.Revit.DB as DB
        if not tb:
            return False
        int_val = 1 if target_val else 0
        norm_candidates = set(c.strip().lower() for c in candidate_names)
        found = False
        
        # 1. Thử GetParameters cho từng tên
        for c_name in candidate_names:
            try:
                params = tb.GetParameters(c_name)
                for p in params:
                    if p and not p.IsReadOnly and p.StorageType == DB.StorageType.Integer:
                        p.Set(int_val)
                        found = True
            except Exception:
                pass

        if found:
            return True

        # 2. Quét toàn bộ parameters trên TitleBlock instance
        try:
            for p in tb.Parameters:
                try:
                    p_name = p.Definition.Name.strip().lower()
                    if p_name in norm_candidates:
                        if not p.IsReadOnly and p.StorageType == DB.StorageType.Integer:
                            p.Set(int_val)
                            found = True
                except Exception:
                    pass
        except Exception:
            pass

        return found

    @classmethod
    def get_sheet_issue_status(cls, titleblocks):
        """Xác định nội dung Title Block trên Sheet đang tick: IFC, IFA, PREPARATION."""
        if not titleblocks:
            return u"—"
            
        has_ifc = False
        has_ifa = False
        has_prep = False
        for tb in titleblocks:
            if cls.check_titleblock_flag(tb, cls.PARAM_NAMES_IFC):
                has_ifc = True
            if cls.check_titleblock_flag(tb, cls.PARAM_NAMES_IFA):
                has_ifa = True
            if cls.check_titleblock_flag(tb, cls.PARAM_NAMES_PREP):
                has_prep = True

        # Ưu tiên hiển thị duy nhất 1 giai đoạn mới nhất theo phân cấp Shop Drawing
        if has_ifc:
            return "IFC"
        elif has_ifa:
            return "IFA"
        elif has_prep:
            return "PREPARATION"
            
        return u"Chưa tick"

    @classmethod
    def get_sheet_current_revision(cls, sheet, titleblocks=None):
        """Lấy ký hiệu Current Revision của Sheet theo Revit API chuẩn và parameters."""
        import Autodesk.Revit.DB as DB
        if not sheet:
            return u"—"

        # 1. Thử lấy qua BuiltInParameter SHEET_CURRENT_REVISION trên ViewSheet
        try:
            p = sheet.get_Parameter(DB.BuiltInParameter.SHEET_CURRENT_REVISION)
            if p:
                val = p.AsString()
                if val and val.strip():
                    return val.strip()
        except Exception:
            pass

        # 2. Thử lấy qua sheet.GetCurrentRevision() & GetRevisionNumberOnSheet
        try:
            if hasattr(sheet, "GetCurrentRevision"):
                rev_id = sheet.GetCurrentRevision()
                if rev_id and rev_id != DB.ElementId.InvalidElementId:
                    rev_num = sheet.GetRevisionNumberOnSheet(rev_id)
                    if rev_num and rev_num.strip():
                        return rev_num.strip()
                    rev_elem = sheet.Document.GetElement(rev_id)
                    if rev_elem:
                        try:
                            r_num = rev_elem.RevisionNumber
                            if r_num and r_num.strip():
                                return r_num.strip()
                        except Exception:
                            pass
                        seq = getattr(rev_elem, "SequenceNumber", 0)
                        if seq > 0:
                            return str(seq)
        except Exception:
            pass

        # 3. LookupParameter trên Sheet ("Current Revision", "Revision", "REV")
        candidates = ["Current Revision", "Revision", "REV", "Rev", "Phiên bản"]
        for c in candidates:
            try:
                p = sheet.LookupParameter(c)
                if p:
                    val = p.AsString()
                    if val and val.strip():
                        return val.strip()
            except Exception:
                pass

        # 4. Quét trên TitleBlock instance nếu có
        if titleblocks:
            for tb in titleblocks:
                for c in candidates:
                    try:
                        p = tb.LookupParameter(c)
                        if p:
                            val = p.AsString()
                            if val and val.strip():
                                return val.strip()
                    except Exception:
                        pass

        return u"—"

    @classmethod
    def collect_project_revisions(cls, doc):
        """Thu thập toàn bộ các đợt Revision của dự án theo thứ tự SequenceNumber (An toàn với Per Sheet)."""
        import Autodesk.Revit.DB as DB
        result = []
        try:
            rev_collector = DB.FilteredElementCollector(doc).OfClass(DB.Revision).ToElements()
            sorted_revs = sorted(rev_collector, key=lambda r: getattr(r, "SequenceNumber", 0))
            for r in sorted_revs:
                seq = getattr(r, "SequenceNumber", 0)
                desc = getattr(r, "Description", "") or ""
                date = getattr(r, "RevisionDate", "") or ""

                # Khi Numbering là 'Per Sheet', gọi r.RevisionNumber sẽ ném InvalidOperationException!
                r_num = ""
                try:
                    r_num = r.RevisionNumber
                except Exception:
                    r_num = ""

                elem_id = r.Id
                id_val = elem_id.IntegerValue if hasattr(elem_id, "IntegerValue") else int(elem_id.ToString())

                result.append({
                    "id": id_val,
                    "elem_id": elem_id,
                    "num": r_num,
                    "desc": desc,
                    "date": date,
                    "seq": seq
                })
        except Exception:
            pass
        return result

    @classmethod
    def collect_assembly_rows(cls, doc):
        """Thu thập toàn bộ Assembly, View, Sheet và TitleBlock trong Document."""
        import Autodesk.Revit.DB as DB
        assemblies = DB.FilteredElementCollector(doc).OfClass(DB.AssemblyInstance).WhereElementIsNotElementType().ToElements()
        if not assemblies:
            return []

        all_views = DB.FilteredElementCollector(doc).OfClass(DB.View).WhereElementIsNotElementType().ToElements()
        asm_views_map = {}
        asm_sheets_map = {}
        
        for v in all_views:
            try:
                aid = getattr(v, "AssociatedAssemblyInstanceId", None)
                if aid is None:
                    aid = getattr(v, "AssemblyInstanceId", DB.ElementId.InvalidElementId)
                    
                if aid and aid != DB.ElementId.InvalidElementId:
                    aid_val = aid.IntegerValue
                    if isinstance(v, DB.ViewSheet):
                        if aid_val not in asm_sheets_map:
                            asm_sheets_map[aid_val] = []
                        asm_sheets_map[aid_val].append(v)
                    else:
                        if aid_val not in asm_views_map:
                            asm_views_map[aid_val] = []
                        asm_views_map[aid_val].append(v)
            except Exception:
                pass

        all_titleblocks = DB.FilteredElementCollector(doc).OfCategory(DB.BuiltInCategory.OST_TitleBlocks).WhereElementIsNotElementType().ToElements()
        sheet_tb_map = {}
        for tb in all_titleblocks:
            try:
                s_id = tb.OwnerViewId
                if s_id and s_id != DB.ElementId.InvalidElementId:
                    s_val = s_id.IntegerValue
                    if s_val not in sheet_tb_map:
                        sheet_tb_map[s_val] = []
                    sheet_tb_map[s_val].append(tb)
            except Exception:
                pass

        rows = []
        for asm in sorted(assemblies, key=lambda x: cls.get_type_name(doc.GetElement(x.GetTypeId())) or (cls.get_type_name(x) if x else '')):
            aid_val = asm.Id.IntegerValue
            views = asm_views_map.get(aid_val, [])
            sheets = sorted(asm_sheets_map.get(aid_val, []), key=lambda s: getattr(s, "SheetNumber", "") or "")
            titleblocks = []
            for sh in sheets:
                titleblocks.extend(sheet_tb_map.get(sh.Id.IntegerValue, []))
            rows.append(cls(asm, views, sheets, titleblocks))

        # Ghi log chẩn đoán tham số TitleBlock ra thư mục temp
        try:
            import tempfile
            log_path = os.path.join(tempfile.gettempdir(), "assembly_manager_debug.log")
            with codecs.open(log_path, 'w', 'utf-8') as f:
                f.write(u"=== ASSEMBLY MANAGER AUDIT LOG ===\n")
                for r in rows:
                    if "203" in r.SheetNumber or "201" in r.SheetNumber or "202" in r.SheetNumber or r.IsMultiSheet:
                        f.write(u"\nSheets ({}): {}, Asm: {}\n".format(r.SheetCount, r.SheetNumber, r.AssemblyName))
                        f.write(u"TitleBlocks count: {}\n".format(len(r.titleblocks)))
                        for tb in r.titleblocks:
                            f.write(u"  TB Id: {}\n".format(tb.Id.IntegerValue))
                            for p_name in ["FOR CONSTRUCTION", "FOR APPROVAL", "FOR PREPARATION"]:
                                p = tb.LookupParameter(p_name)
                                f.write(u"    Lookup '{}': {}\n".format(p_name, p.AsInteger() if p else 'None'))
                        f.write(u"  IssueStatus: {}, StatusText: {}\n".format(r.IssueStatus, r.StatusText))
        except Exception:
            pass

        return rows

    def __init__(self, asm, asm_views, asm_sheets, titleblocks=None):
        import Autodesk.Revit.DB as DB
        self.asm = asm
        self.doc = asm.Document
        self.IsChecked = False
        self.ElementId = asm.Id
        self.titleblocks = list(titleblocks) if titleblocks else []
        
        # Name
        asm_type = self.doc.GetElement(asm.GetTypeId())
        self.AssemblyName = self.get_type_name(asm_type) if asm_type else (self.get_type_name(asm) or 'Assembly')
        
        # Category
        self.CategoryName = asm.Category.Name if asm.Category else "Assembly"
        
        # Member count
        member_ids = asm.GetMemberIds()
        self.MemberCount = len(member_ids)
        
        # Level from members
        self.LevelName = ""
        for mid in member_ids:
            m = self.doc.GetElement(mid)
            if m:
                p_lvl = m.get_Parameter(DB.BuiltInParameter.WALL_BASE_CONSTRAINT) or m.get_Parameter(DB.BuiltInParameter.LEVEL_PARAM)
                if p_lvl:
                    lvl_elem = self.doc.GetElement(p_lvl.AsElementId())
                    if lvl_elem:
                        self.LevelName = lvl_elem.Name
                        break
                        
        # Views & Sheets (Hỗ trợ 1 hoặc nhiều Sheet cho mỗi Assembly)
        self.ViewCount = len(asm_views)
        self.views = list(asm_views) if asm_views else []
        if isinstance(asm_sheets, (list, tuple)):
            self.sheets = sorted([s for s in asm_sheets if s is not None], key=lambda s: getattr(s, "SheetNumber", "") or "")
        elif asm_sheets is not None:
            self.sheets = [asm_sheets]
        else:
            self.sheets = []

        self.sheet = self.sheets[0] if self.sheets else None
        self.SheetCount = len(self.sheets)
        self.HasSheet = (self.SheetCount > 0)
        self.IsMultiSheet = (self.SheetCount >= 2)
        self.refresh_sheet_display()
        self.update_issue_status()

    def refresh_sheet_display(self):
        self.SheetCount = len(self.sheets)
        self.HasSheet = (self.SheetCount > 0)
        self.IsMultiSheet = (self.SheetCount >= 2)
        self.sheet = self.sheets[0] if self.sheets else None

        if self.SheetCount >= 2:
            self.SheetCountDisplay = u"📑 {} Sheets".format(self.SheetCount)
        else:
            self.SheetCountDisplay = str(self.SheetCount)

        if self.sheets:
            self.SheetNumber = u", ".join(s.SheetNumber for s in self.sheets)
            unique_names = []
            for s in self.sheets:
                if s.Name not in unique_names:
                    unique_names.append(s.Name)
            self.SheetName = u" | ".join(unique_names)

            revs = []
            for s in self.sheets:
                s_tbs = [tb for tb in self.titleblocks if getattr(tb, "OwnerViewId", None) == s.Id]
                r_str = self.get_sheet_current_revision(s, s_tbs or self.titleblocks)
                if r_str not in revs:
                    revs.append(r_str)
            self.CurrentRevision = u", ".join(revs) if revs else u"—"
        else:
            self.SheetNumber = u"(Chưa có)"
            self.SheetName = u"—"
            self.CurrentRevision = u"—"

    def update_issue_status(self):
        self.refresh_sheet_display()
        if self.HasSheet:
            self.IssueStatus = self.get_sheet_issue_status(self.titleblocks)
            self.IsIFC = (self.IssueStatus == "IFC")
            self.IsIFA = (self.IssueStatus == "IFA")
            self.IsPREP = (self.IssueStatus == "PREPARATION")
            stage_label = self.IssueStatus if self.IssueStatus in ["IFC", "IFA", "PREPARATION"] else u"Chưa tick"
            if self.SheetCount >= 2:
                self.StatusText = u"📑 Đã có {} Sheets ({})".format(self.SheetCount, stage_label)
            else:
                self.StatusText = u"Đã có Sheet ({})".format(stage_label)
        else:
            self.CurrentRevision = u"—"
            self.IssueStatus = u"—"
            self.IsIFC = False
            self.IsIFA = False
            self.IsPREP = False
            if self.ViewCount > 0:
                self.StatusText = u"Thiếu Sheet"
            else:
                self.StatusText = u"Chưa có View"

# Lưu class vào cache bền vững
_CACHE.AssemblyRowModel = AssemblyRowModel

# --- WPF Modeless Dashboard Window ---
class AssemblyManagerWindow(forms.WPFWindow):
    @staticmethod
    def sanitize_name(raw_name):
        import re
        if not raw_name:
            return "Assembly"
        cleaned = re.sub(r'[\\:\{\}\[\]\|;<>?\´`~*]', '_', raw_name.strip())
        return cleaned if cleaned else "Assembly"

    def __init__(self, xaml_str, all_rows, handler, ext_event, row_cls, project_revisions=None):
        forms.WPFWindow.__init__(self, xaml_str, literal_string=True)
        self.handler = handler
        self.ext_event = ext_event
        self.row_cls = row_cls
        self.all_rows = all_rows
        self.displayed_rows = list(all_rows)
        if project_revisions is None:
            from pyrevit import revit
            self.project_revisions = row_cls.collect_project_revisions(revit.doc) if revit.doc else []
        else:
            self.project_revisions = project_revisions
        
        self.lvAssemblies.ItemsSource = self.displayed_rows

        # Nếu người dùng đã chọn sẵn Assembly trong Revit trước khi mở tool, chỉ tick các Assembly đó
        try:
            from pyrevit import revit
            if revit.uidoc:
                sel_ids = set(eid.IntegerValue for eid in revit.uidoc.Selection.GetElementIds())
                if sel_ids:
                    for r in self.all_rows:
                        if r.ElementId.IntegerValue in sel_ids:
                            r.IsChecked = True
                        elif hasattr(r, "asm") and r.asm:
                            member_ids = set(mid.IntegerValue for mid in r.asm.GetMemberIds())
                            if member_ids.intersection(sel_ids):
                                r.IsChecked = True
        except Exception:
            pass

        self.update_kpi()
        self.populate_revision_combo()
        
        # Events
        self.txtSearch.TextChanged += self.on_filter_changed
        self.cboFilter.SelectionChanged += self.on_filter_changed
        self.btnSelectAll.Click += self.on_select_all
        self.btnDeselectAll.Click += self.on_deselect_all
        self.btnRefresh.Click += self.on_refresh
        self.btnRenumber.Click += self.on_renumber
        self.btnSetIssue.Click += self.on_batch_set_issue
        self.btnAddRevision.Click += self.on_add_new_revision
        self.btnSetRevision.Click += self.on_batch_set_revision
        self.btnSelectInRevit.Click += self.on_select_in_revit
        self.btnOpenSheet.Click += self.on_open_sheet
        self.btnCreatePrintSet.Click += self.on_create_print_set
        self.lvAssemblies.MouseDoubleClick += self.on_listview_double_click
        self.btnClose.Click += self.on_close
        self.Closed += self.on_window_closed

        # CheckBox Routed Events on ListView
        try:
            import System.Windows as Windows
            import System.Windows.Controls.Primitives as Primitives
            cb_handler = Windows.RoutedEventHandler(self.on_checkbox_changed)
            self.lvAssemblies.AddHandler(Primitives.ToggleButton.CheckedEvent, cb_handler)
            self.lvAssemblies.AddHandler(Primitives.ToggleButton.UncheckedEvent, cb_handler)
        except Exception:
            pass

        # Spacebar toggles selection on highlighted items
        try:
            self.lvAssemblies.KeyDown += self.on_listview_keydown
        except Exception:
            pass

    def on_window_closed(self, sender, args):
        try:
            import sys
            cache = sys.modules.get("__ht_assembly_manager_engine__")
            if cache:
                cache.active_window = None
        except Exception:
            pass

    def safe_ui_invoke(self, func):
        """Thực thi hàm an toàn trên luồng WPF Dispatcher, tránh deadlock khi đang ở Main thread."""
        try:
            import System
            disp = self.Dispatcher
            if disp.CheckAccess():
                func()
            else:
                disp.Invoke(System.Action(func))
        except Exception as ex:
            import traceback
            print(traceback.format_exc())

    def run_in_revit(self, action_func, name="AssemblyManagerAction"):
        """Đẩy tác vụ vào hàng đợi ExternalEvent để Revit thực thi trong API Context."""
        if self.handler and self.ext_event:
            self.handler.set_action(action_func, name)
            self.ext_event.Raise()
        else:
            from pyrevit import revit
            action_func(revit.uiapp)

    def on_checkbox_changed(self, sender, args):
        try:
            cb = getattr(args, 'Source', None)
            if cb and hasattr(cb, 'DataContext') and hasattr(cb, 'IsChecked'):
                row = cb.DataContext
                if row and hasattr(row, 'IsChecked'):
                    row.IsChecked = bool(cb.IsChecked)
        except Exception:
            pass
        self.update_checked_count()

    def on_listview_keydown(self, sender, args):
        try:
            import System.Windows.Input as Input
            if args.Key == Input.Key.Space:
                sel_items = list(self.lvAssemblies.SelectedItems)
                if sel_items:
                    first_state = getattr(sel_items[0], "IsChecked", False)
                    new_state = not first_state
                    for item in sel_items:
                        item.IsChecked = new_state
                    self.lvAssemblies.Items.Refresh()
                    self.update_checked_count()
                    args.Handled = True
        except Exception:
            pass

    def update_checked_count(self):
        try:
            total_checked = sum(1 for r in self.all_rows if getattr(r, 'IsChecked', False))
            disp_checked = sum(1 for r in self.displayed_rows if getattr(r, 'IsChecked', False))
            disp_total = len(self.displayed_rows)

            if hasattr(self, 'lblKpiChecked') and self.lblKpiChecked:
                self.lblKpiChecked.Text = str(total_checked)

            if hasattr(self, 'lblSelectedCount') and self.lblSelectedCount:
                self.lblSelectedCount.Text = "{} / {}".format(disp_checked, disp_total)
        except Exception:
            pass

    def update_kpi(self):
        total = len(self.all_rows)
        has_sheet = sum(1 for r in self.all_rows if r.HasSheet)
        multi_sheet = sum(1 for r in self.all_rows if getattr(r, "IsMultiSheet", False))
        no_sheet = total - has_sheet
        count_ifc = sum(1 for r in self.all_rows if r.IsIFC)
        count_ifa = sum(1 for r in self.all_rows if r.IsIFA)
        count_prep = sum(1 for r in self.all_rows if r.IsPREP)
        
        self.lblKpiTotal.Text = str(total)
        self.lblKpiHasSheet.Text = str(has_sheet)
        if hasattr(self, "lblKpiMultiSheet") and self.lblKpiMultiSheet:
            self.lblKpiMultiSheet.Text = str(multi_sheet)
        self.lblKpiNoSheet.Text = str(no_sheet)
        self.lblKpiIFC.Text = str(count_ifc)
        self.lblKpiIFA.Text = str(count_ifa)
        self.lblKpiPrep.Text = str(count_prep)
        self.update_checked_count()

    def on_filter_changed(self, sender, args):
        search_query = self.txtSearch.Text.strip().lower()
        filter_mode = self.cboFilter.SelectedIndex
        
        filtered = []
        for r in self.all_rows:
            matches_search = (
                search_query in r.AssemblyName.lower() or
                search_query in r.SheetNumber.lower() or
                search_query in r.SheetName.lower() or
                search_query in r.LevelName.lower() or
                search_query in r.IssueStatus.lower() or
                search_query in getattr(r, 'CurrentRevision', '').lower() or
                search_query in getattr(r, 'SheetCountDisplay', '').lower() or
                search_query in getattr(r, 'StatusText', '').lower()
            ) if search_query else True
            
            if not matches_search:
                continue
                
            if filter_mode == 1:
                if not r.IsIFC: continue
            elif filter_mode == 2:
                if not r.IsIFA: continue
            elif filter_mode == 3:
                if not r.IsPREP: continue
            elif filter_mode == 4:
                if not r.HasSheet or r.IsIFC or r.IsIFA or r.IsPREP: continue
            elif filter_mode == 5:
                if not r.HasSheet: continue
            elif filter_mode == 6:
                if not getattr(r, "IsMultiSheet", False): continue
            elif filter_mode == 7:
                if r.HasSheet: continue
            elif filter_mode == 8:
                if r.ViewCount > 0: continue
                
            filtered.append(r)
            
        self.displayed_rows = filtered
        self.lvAssemblies.ItemsSource = self.displayed_rows
        self.lvAssemblies.Items.Refresh()
        self.update_checked_count()

    def on_select_all(self, sender, args):
        for r in self.displayed_rows:
            r.IsChecked = True
        self.lvAssemblies.Items.Refresh()
        self.update_checked_count()

    def on_deselect_all(self, sender, args):
        for r in self.displayed_rows:
            r.IsChecked = False
        self.lvAssemblies.Items.Refresh()
        self.update_checked_count()

    def on_refresh(self, sender, args):
        win_self = self
        def do_refresh(uiapp):
            uidoc = uiapp.ActiveUIDocument
            if not uidoc: return
            doc = uidoc.Document
            new_rows = win_self.row_cls.collect_assembly_rows(doc)
            new_revs = win_self.row_cls.collect_project_revisions(doc)
            win_self.safe_ui_invoke(lambda: win_self.post_refresh_done(new_rows, new_revs))

        self.run_in_revit(do_refresh, "Refresh Assemblies")

    def post_refresh_done(self, new_rows, new_revs=None):
        prev_checked_ids = set(r.ElementId.IntegerValue for r in self.all_rows if getattr(r, 'IsChecked', False))
        if prev_checked_ids:
            for r in new_rows:
                if r.ElementId.IntegerValue in prev_checked_ids:
                    r.IsChecked = True
        self.all_rows = new_rows
        if new_revs is not None:
            self.project_revisions = new_revs
            self.populate_revision_combo()
        self.on_filter_changed(None, None)
        self.update_kpi()

    def on_renumber(self, sender, args):
        from pyrevit import forms
        checked = [r for r in self.displayed_rows if r.IsChecked]
        if not checked:
            forms.alert(u"Vui lòng tích chọn ít nhất 1 Assembly để đổi tên.", title=u"Thông báo")
            return
            
        prefix = self.txtRenumberPrefix.Text.strip() if self.txtRenumberPrefix.Text else "PW-"
        try:
            start_num = int(self.txtRenumberStart.Text.strip())
        except Exception:
            start_num = 1

        sync_sheet = bool(self.chkRenumberSheet.IsChecked) if hasattr(self, "chkRenumberSheet") else True
        sync_views = bool(self.chkRenumberViews.IsChecked) if hasattr(self, "chkRenumberViews") else True

        msg_lines = [
            u"Bạn có chắc chắn muốn đổi tên hàng loạt cho {} Assembly được chọn theo tiền tố '{}' (bắt đầu từ {})?".format(
                len(checked), prefix, start_num
            )
        ]
        opts = []
        if sync_sheet:
            opts.append(u"• Đồng bộ đổi Sheet Number theo tên Assembly mới")
        if sync_views:
            opts.append(u"• Đồng bộ đổi tên các View con bên trong Assembly")
        if opts:
            msg_lines.append(u"\nTùy chọn kèm theo:\n" + "\n".join(opts))

        confirm = forms.alert(
            "\n".join(msg_lines),
            title=u"Xác nhận đổi tên hàng loạt",
            yes=True, no=True
        )
        if not confirm:
            return

        plan = []
        for i, r in enumerate(checked):
            new_name = self.sanitize_name("{}{:02d}".format(prefix, start_num + i))
            plan.append({
                "row": r,
                "asm_id": r.asm.Id,
                "sheet_ids": [sh.Id for sh in r.sheets] if (r.sheets and sync_sheet) else [],
                "old_asm_name": r.AssemblyName,
                "new_asm_name": new_name,
                "views": list(r.views) if (sync_views and hasattr(r, "views")) else []
            })

        win_self = self
        def do_renumber(uiapp):
            import Autodesk.Revit.DB as DB
            uidoc = uiapp.ActiveUIDocument
            if not uidoc: return
            doc = uidoc.Document
            
            t = DB.Transaction(doc, "Renumber Assemblies, Sheets and Views")
            try:
                t.Start()
                # Giai đoạn 1: Đổi tên tạm thời (Tránh đụng độ SheetNumber hoặc AssemblyType trong cùng batch)
                for i, item in enumerate(plan):
                    temp_tag = "_HTTMP_{}_".format(i)
                    # Temp AssemblyType
                    asm = doc.GetElement(item["asm_id"])
                    if asm:
                        asm_type = doc.GetElement(asm.GetTypeId())
                        if asm_type:
                            try:
                                cur_tname = item["row"].get_type_name(asm_type)
                                item["row"].set_type_name(asm_type, cur_tname + temp_tag)
                            except Exception:
                                pass
                    # Temp SheetNumber cho tất cả các Sheet của Assembly
                    for s_idx, s_id in enumerate(item["sheet_ids"]):
                        sh = doc.GetElement(s_id)
                        if sh and isinstance(sh, DB.ViewSheet):
                            try:
                                sh.SheetNumber = sh.SheetNumber + "{}{}".format(temp_tag, s_idx)
                            except Exception:
                                pass

                # Giai đoạn 2: Đổi tên chính thức
                updated_asm_count = 0
                updated_sheet_count = 0
                updated_view_count = 0

                for item in plan:
                    r = item["row"]
                    old_name = item["old_asm_name"]
                    new_name = item["new_asm_name"]

                    # 1. Đổi tên AssemblyType & Mark
                    asm = doc.GetElement(item["asm_id"])
                    if asm:
                        asm_type = doc.GetElement(asm.GetTypeId())
                        if asm_type:
                            final_name = r.set_type_name(asm_type, new_name)
                            r.AssemblyName = final_name
                            updated_asm_count += 1
                        try:
                            p_mark = asm.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
                            if p_mark and not p_mark.IsReadOnly:
                                p_mark.Set(new_name)
                        except Exception:
                            pass

                    # 2. Đổi Sheet Number & Sheet Name cho toàn bộ Sheets của Assembly (hỗ trợ .1, .2)
                    fresh_sheets = []
                    total_sh_for_asm = len(item["sheet_ids"])
                    for s_idx, s_id in enumerate(item["sheet_ids"]):
                        sh = doc.GetElement(s_id)
                        if sh and isinstance(sh, DB.ViewSheet):
                            clean_snum = sh.SheetNumber
                            if "_HTTMP_" in clean_snum:
                                clean_snum = clean_snum.split("_HTTMP_")[0]

                            if old_name in clean_snum:
                                target_snum = clean_snum.replace(old_name, new_name)
                            elif total_sh_for_asm >= 2:
                                target_snum = "{}.{}".format(new_name, s_idx + 1)
                            else:
                                target_snum = new_name

                            final_snum = target_snum
                            scnt = 1
                            while True:
                                try:
                                    sh.SheetNumber = final_snum
                                    updated_sheet_count += 1
                                    break
                                except Exception:
                                    final_snum = "{}_{}".format(target_snum, scnt)
                                    scnt += 1
                                    if scnt > 50:
                                        break

                            try:
                                if old_name in sh.Name:
                                    sh.Name = sh.Name.replace(old_name, new_name)
                            except Exception:
                                pass
                            fresh_sheets.append(sh)

                    if fresh_sheets:
                        r.sheets = sorted(fresh_sheets, key=lambda s: getattr(s, "SheetNumber", "") or "")
                        r.refresh_sheet_display()

                    # 3. Đổi tên các View con bên trong Assembly
                    for v_elem in item["views"]:
                        try:
                            v = doc.GetElement(v_elem.Id)
                            if v and not isinstance(v, DB.ViewSheet):
                                v_name = v.Name
                                if old_name in v_name:
                                    target_vname = v_name.replace(old_name, new_name)
                                    final_vname = target_vname
                                    vcnt = 1
                                    while True:
                                        try:
                                            v.Name = final_vname
                                            updated_view_count += 1
                                            break
                                        except Exception:
                                            final_vname = "{}_{}".format(target_vname, vcnt)
                                            vcnt += 1
                                            if vcnt > 50:
                                                break
                        except Exception:
                            pass

                doc.Regenerate()
                t.Commit()
                uidoc.RefreshActiveView()
            except Exception as ex:
                if t.HasStarted() and not t.HasEnded():
                    t.RollBack()
                raise ex

            win_self.safe_ui_invoke(lambda: win_self.post_renumber_done(updated_asm_count, updated_sheet_count, updated_view_count))

        self.run_in_revit(do_renumber, "Renumber Assemblies, Sheets and Views")

    def post_renumber_done(self, asm_count, sheet_count, view_count):
        from pyrevit import forms
        self.lvAssemblies.Items.Refresh()
        msg = u"Đã đổi tên thành công cho {} Assembly!".format(asm_count)
        details = []
        if sheet_count > 0:
            details.append(u"• Đồng bộ {} Sheet Number".format(sheet_count))
        if view_count > 0:
            details.append(u"• Đồng bộ {} Tên View con".format(view_count))
        if details:
            msg += u"\n\nChi tiết:\n" + "\n".join(details)
        forms.alert(msg, title=u"Thành công")

    def on_batch_set_issue(self, sender, args):
        from pyrevit import forms
        checked = [r for r in self.displayed_rows if r.IsChecked and r.HasSheet]
        if not checked:
            forms.alert(u"Vui lòng chọn ít nhất 1 Assembly đã có Sheet để gán giai đoạn Title Block.", title=u"Thông báo")
            return
            
        selected_item = self.cboBatchIssue.SelectedItem
        if not selected_item:
            return
            
        issue_choice = getattr(selected_item, "Content", str(selected_item))
        if "IFC" in issue_choice:
            target_issue = "IFC"
        elif "IFA" in issue_choice:
            target_issue = "IFA"
        elif "PREP" in issue_choice.upper():
            target_issue = "PREPARATION"
        else:
            target_issue = "IFC"
            
        confirm = forms.alert(
            u"Bạn có muốn gán giai đoạn '{}' cho {} bản vẽ Assembly được chọn?\n(Cờ tương ứng trên Title Block sẽ được tick và các cờ khác được bỏ tick)".format(
                target_issue, len(checked)
            ),
            title=u"Xác nhận gán Title Block",
            yes=True, no=True
        )
        if not confirm:
            return

        tb_plan = []
        for r in checked:
            tb_ids = [tb.Id for tb in r.titleblocks]
            tb_plan.append((r, tb_ids))

        win_self = self
        def do_set_issue(uiapp):
            import Autodesk.Revit.DB as DB
            uidoc = uiapp.ActiveUIDocument
            if not uidoc: return
            doc = uidoc.Document
            updated_count = 0
            
            t = DB.Transaction(doc, "Batch Set TitleBlock Issue Status")
            try:
                t.Start()
                for r, tb_ids in tb_plan:
                    fresh_tbs = []
                    for tb_id in tb_ids:
                        tb = doc.GetElement(tb_id)
                        if tb:
                            fresh_tbs.append(tb)
                            r.set_titleblock_flag(tb, r.PARAM_NAMES_IFC, target_issue == "IFC")
                            r.set_titleblock_flag(tb, r.PARAM_NAMES_IFA, target_issue == "IFA")
                            r.set_titleblock_flag(tb, r.PARAM_NAMES_PREP, target_issue == "PREPARATION")
                            updated_count += 1
                    r.titleblocks = fresh_tbs
                    r.update_issue_status()
                doc.Regenerate()
                t.Commit()
                uidoc.RefreshActiveView()
            except Exception as ex:
                if t.HasStarted() and not t.HasEnded():
                    t.RollBack()
                raise ex

            win_self.safe_ui_invoke(lambda: win_self.post_issue_done(target_issue, len(tb_plan), updated_count))

        self.run_in_revit(do_set_issue, "Batch Set TitleBlock Issue Status")

    def post_issue_done(self, target_issue, row_count, updated_count):
        from pyrevit import forms
        self.update_kpi()
        self.lvAssemblies.Items.Refresh()
        forms.alert(
            u"Đã gán thành công giai đoạn '{}' cho {} bản vẽ Assembly (tổng {} Title Block)!".format(
                target_issue, row_count, updated_count
            ),
            title=u"Thành công"
        )

    def populate_revision_combo(self, selected_rev_id=None):
        from System.Windows.Controls import ComboBoxItem
        self.cboBatchRevision.Items.Clear()
        if not self.project_revisions:
            item = ComboBoxItem()
            item.Content = u"(Dự án chưa có Revision)"
            item.Tag = None
            self.cboBatchRevision.Items.Add(item)
            self.cboBatchRevision.SelectedIndex = 0
            return

        sel_idx = 0
        for i, rev in enumerate(self.project_revisions):
            r_num = rev["num"]
            r_desc = rev["desc"]
            r_date = rev["date"]
            seq = rev["seq"]

            # Khớp chuẩn với bảng Sheet Issues/Revisions của Revit
            if r_num and r_num != str(seq):
                label_prefix = u"Rev {} (Seq {})".format(r_num, seq)
            else:
                label_prefix = u"Seq {:02d}".format(seq)

            parts = [label_prefix]
            if r_desc:
                parts.append(r_desc)
            display_text = u" — ".join(parts)
            if r_date:
                display_text += u" ({})".format(r_date)

            item = ComboBoxItem()
            item.Content = display_text
            item.Tag = rev["elem_id"]
            self.cboBatchRevision.Items.Add(item)

            if selected_rev_id and rev["elem_id"] == selected_rev_id:
                sel_idx = i

        if not selected_rev_id:
            sel_idx = len(self.project_revisions) - 1

        self.cboBatchRevision.SelectedIndex = sel_idx

    def on_add_new_revision(self, sender, args):
        from pyrevit import forms
        import datetime

        default_date = datetime.date.today().strftime("%d.%m.%y")
        desc = forms.ask_for_string(
            prompt=u"Nhập mô tả đợt Revision mới (Description):",
            title=u"Tạo Revision mới",
            default=u"FOR CONSTRUCTION"
        )
        if desc is None:
            return

        date_str = forms.ask_for_string(
            prompt=u"Nhập ngày phát hành (Date):",
            title=u"Ngày phát hành Revision",
            default=default_date
        )
        if date_str is None:
            date_str = default_date

        win_self = self
        def do_create_rev(uiapp):
            import Autodesk.Revit.DB as DB
            uidoc = uiapp.ActiveUIDocument
            if not uidoc: return
            doc = uidoc.Document

            t = DB.Transaction(doc, "Create Project Revision")
            try:
                t.Start()
                new_rev = DB.Revision.Create(doc)
                if desc:
                    new_rev.Description = desc
                if date_str:
                    new_rev.RevisionDate = date_str
                doc.Regenerate()
                new_id = new_rev.Id
                t.Commit()
            except Exception as ex:
                if t.HasStarted() and not t.HasEnded():
                    t.RollBack()
                raise ex

            updated_revs = win_self.row_cls.collect_project_revisions(doc)
            win_self.safe_ui_invoke(lambda: win_self.post_create_rev_done(updated_revs, new_id))

        self.run_in_revit(do_create_rev, "Create Project Revision")

    def post_create_rev_done(self, updated_revs, new_id):
        self.project_revisions = updated_revs
        self.populate_revision_combo(selected_rev_id=new_id)
        from pyrevit import forms
        forms.alert(u"Đã tạo thành công Revision mới và chọn sẵn trong danh sách!", title=u"Thành công")

    def on_batch_set_revision(self, sender, args):
        from pyrevit import forms
        sel_item = self.cboBatchRevision.SelectedItem
        if not sel_item or not getattr(sel_item, "Tag", None):
            forms.alert(u"Vui lòng chọn một Revision hợp lệ trong danh sách (hoặc nhấn nút '+ Tạo' để thêm mới).", title=u"Thông báo")
            return

        target_rev_id = sel_item.Tag
        rev_display = getattr(sel_item, "Content", "Revision")

        checked = [r for r in self.displayed_rows if r.IsChecked]
        if not checked:
            forms.alert(u"Vui lòng tích chọn ít nhất 1 Assembly để gán Revision.", title=u"Thông báo")
            return

        checked_with_sheet = [r for r in checked if r.HasSheet and r.sheets]
        if not checked_with_sheet:
            forms.alert(u"Các Assembly được chọn hiện chưa có Sheet bản vẽ nào được tạo.\nVui lòng tạo Sheet trước khi gán Revision.", title=u"Thông báo")
            return

        total_sheets_target = sum(len(r.sheets) for r in checked_with_sheet)
        no_sheet_count = len(checked) - len(checked_with_sheet)
        msg = u"Bạn có muốn gán Revision '{}' cho {} Assembly được chọn (tổng cộng {} Sheet bản vẽ)?".format(
            rev_display, len(checked_with_sheet), total_sheets_target
        )
        if no_sheet_count > 0:
            msg += u"\n(Lưu ý: {} Assembly chưa có Sheet sẽ được tự động bỏ qua)".format(no_sheet_count)

        confirm = forms.alert(msg, title=u"Xác nhận gán Revision", yes=True, no=True)
        if not confirm:
            return

        sheet_plan = [(r, [sh.Id for sh in r.sheets]) for r in checked_with_sheet]

        win_self = self
        def do_set_revision(uiapp):
            import Autodesk.Revit.DB as DB
            from System.Collections.Generic import List
            uidoc = uiapp.ActiveUIDocument
            if not uidoc: return
            doc = uidoc.Document

            target_rev = doc.GetElement(target_rev_id)
            if not target_rev:
                return

            rev_num_str = ""
            try:
                rev_num_str = target_rev.RevisionNumber
            except Exception:
                rev_num_str = ""
            if not rev_num_str:
                rev_num_str = str(getattr(target_rev, "SequenceNumber", 1))

            t = DB.Transaction(doc, "Batch Set Revision on Sheets")
            try:
                t.Start()
                updated_count = 0
                for r, s_ids in sheet_plan:
                    fresh_sheets = []
                    last_sheet_rev_num = rev_num_str
                    for s_id in s_ids:
                        sh = doc.GetElement(s_id)
                        if sh and isinstance(sh, DB.ViewSheet):
                            fresh_sheets.append(sh)
                            # A. Native Revit Additional Revisions on Sheet (Revisions on Sheet)
                            try:
                                curr_rev_ids = list(sh.GetAdditionalRevisionIds())
                                if target_rev.Id not in curr_rev_ids:
                                    curr_rev_ids.append(target_rev.Id)
                                    sh.SetAdditionalRevisionIds(List[DB.ElementId](curr_rev_ids))
                                updated_count += 1
                            except Exception:
                                pass

                            # Lấy số revision thực tế hiển thị trên sheet này sau khi gán
                            sheet_rev_num = ""
                            try:
                                sheet_rev_num = sh.GetRevisionNumberOnSheet(target_rev.Id)
                            except Exception:
                                sheet_rev_num = ""
                            if not sheet_rev_num:
                                sheet_rev_num = rev_num_str
                            last_sheet_rev_num = sheet_rev_num

                            # B. Fallback parameters trên Sheet
                            candidates = ["Current Revision", "Revision", "REV", "Rev", "Phiên bản"]
                            for c in candidates:
                                try:
                                    p = sh.LookupParameter(c)
                                    if p and not p.IsReadOnly and p.StorageType == DB.StorageType.String:
                                        p.Set(sheet_rev_num)
                                except Exception:
                                    pass

                    # C. Fallback parameters trên toàn bộ Titleblocks của các Sheet thuộc Assembly
                    candidates = ["Current Revision", "Revision", "REV", "Rev", "Phiên bản"]
                    fresh_tbs = []
                    for tb_id in [tb.Id for tb in r.titleblocks]:
                        tb = doc.GetElement(tb_id)
                        if tb:
                            fresh_tbs.append(tb)
                            for c in candidates:
                                try:
                                    p = tb.LookupParameter(c)
                                    if p and not p.IsReadOnly and p.StorageType == DB.StorageType.String:
                                        p.Set(last_sheet_rev_num)
                                except Exception:
                                    pass
                    r.titleblocks = fresh_tbs
                    if fresh_sheets:
                        r.sheets = sorted(fresh_sheets, key=lambda s: getattr(s, "SheetNumber", "") or "")
                    r.update_issue_status()

                doc.Regenerate()
                t.Commit()
                uidoc.RefreshActiveView()
            except Exception as ex:
                if t.HasStarted() and not t.HasEnded():
                    t.RollBack()
                raise ex

            win_self.safe_ui_invoke(lambda: win_self.post_set_revision_done(rev_num_str, len(sheet_plan), updated_count))

        self.run_in_revit(do_set_revision, "Batch Set Revision on Sheets")

    def post_set_revision_done(self, rev_num_str, total_target, updated_count):
        from pyrevit import forms
        self.lvAssemblies.Items.Refresh()
        forms.alert(
            u"Đã gán thành công Revision '{}' cho {} Sheet bản vẽ (thuộc {} Assembly)!".format(rev_num_str, updated_count, total_target),
            title=u"Thành công"
        )

    def on_select_in_revit(self, sender, args):
        from pyrevit import forms
        checked = [r for r in self.displayed_rows if r.IsChecked]
        if not checked:
            if self.lvAssemblies.SelectedItem:
                checked = [self.lvAssemblies.SelectedItem]
                
        if not checked:
            forms.alert(u"Vui lòng chọn ít nhất một Assembly trong bảng.", title=u"Thông báo")
            return
            
        asm_ids = [r.asm.Id for r in checked]

        def do_select(uiapp):
            import Autodesk.Revit.DB as DB
            from System.Collections.Generic import List
            uidoc = uiapp.ActiveUIDocument
            if not uidoc: return
            ids = List[DB.ElementId](asm_ids)
            uidoc.Selection.SetElementIds(ids)
            try:
                uidoc.ShowElements(ids)
            except Exception:
                pass

        self.run_in_revit(do_select, "Select Assemblies in Revit")

    def on_listview_double_click(self, sender, args):
        if not self.lvAssemblies.SelectedItem:
            return
        row = self.lvAssemblies.SelectedItem
        row_sheets = getattr(row, "sheets", None) or ([row.sheet] if getattr(row, "sheet", None) else [])
        if not row_sheets:
            from pyrevit import forms
            forms.alert(u"Assembly '{}' hiện chưa có Sheet bản vẽ.".format(row.AssemblyName), title=u"Thông báo")
            return
        # Mở toàn bộ các Sheet của Assembly cùng 1 lúc (ví dụ cả .1 và .2)
        self._open_sheets_in_revit([sh.Id for sh in row_sheets])

    def on_open_sheet(self, sender, args):
        from pyrevit import forms
        # 1. Ưu tiên lấy tất cả các hàng được tích checkbox có Sheet
        checked_with_sheet = [r for r in self.displayed_rows if r.IsChecked and getattr(r, "HasSheet", False)]
        
        target_sheet_ids = []
        if checked_with_sheet:
            for r in checked_with_sheet:
                r_sheets = getattr(r, "sheets", None) or ([r.sheet] if getattr(r, "sheet", None) else [])
                for sh in r_sheets:
                    if sh and sh.Id not in target_sheet_ids:
                        target_sheet_ids.append(sh.Id)

            if len(target_sheet_ids) > 10:
                confirm = forms.alert(
                    u"Bạn đang chọn mở {} Sheet (từ {} Assembly) cùng lúc trong Revit.\nViệc mở quá nhiều tab có thể làm chậm Revit. Bạn có muốn tiếp tục?".format(
                        len(target_sheet_ids), len(checked_with_sheet)
                    ),
                    title=u"Xác nhận mở nhiều Sheet",
                    yes=True, no=True
                )
                if not confirm:
                    return
        else:
            # 2. Nếu không tích chọn checkbox nào -> lấy hàng đang được click chọn trong bảng (mở toàn bộ các Sheet của Assembly đó)
            sel = self.lvAssemblies.SelectedItem
            if sel:
                sel_sheets = getattr(sel, "sheets", None) or ([sel.sheet] if getattr(sel, "sheet", None) else [])
                target_sheet_ids = [sh.Id for sh in sel_sheets if sh]

        if not target_sheet_ids:
            checked_any = [r for r in self.displayed_rows if r.IsChecked]
            if checked_any:
                forms.alert(u"Các Assembly được chọn hiện chưa có Sheet bản vẽ nào được tạo.", title=u"Thông báo")
            else:
                forms.alert(u"Vui lòng tích chọn hoặc nhấp chọn ít nhất 1 Assembly có Sheet để mở bản vẽ.", title=u"Thông báo")
            return

        self._open_sheets_in_revit(target_sheet_ids)

    def _open_sheets_in_revit(self, sheet_ids):
        def do_open(uiapp):
            import Autodesk.Revit.DB as DB
            uidoc = uiapp.ActiveUIDocument
            if not uidoc: return
            doc = uidoc.Document
            # Mở theo thứ tự đảo ngược để Sheet đầu tiên (.1) trong danh sách trở thành Active Tab trên cùng, còn Sheet .2 mở sẵn ngay bên cạnh
            for s_id in reversed(sheet_ids):
                try:
                    sh = doc.GetElement(s_id)
                    if sh and isinstance(sh, DB.ViewSheet):
                        uidoc.ActiveView = sh
                except Exception:
                    pass

        self.run_in_revit(do_open, "Open Sheets")

    def on_create_print_set(self, sender, args):
        from pyrevit import forms
        import datetime

        # 1. Thu thập các Assembly có sheet được tích chọn
        checked_with_sheet = [r for r in self.displayed_rows if r.IsChecked and getattr(r, "HasSheet", False)]
        if not checked_with_sheet:
            sel = self.lvAssemblies.SelectedItem
            if sel and getattr(sel, "HasSheet", False):
                checked_with_sheet = [sel]

        if not checked_with_sheet:
            checked_any = [r for r in self.displayed_rows if r.IsChecked]
            if checked_any:
                forms.alert(u"Các Assembly được chọn hiện chưa có Sheet bản vẽ nào được tạo.", title=u"Thông báo")
            else:
                forms.alert(u"Vui lòng tích chọn ít nhất 1 Assembly đã có Sheet để tạo Set In.", title=u"Thông báo")
            return

        sheet_ids = []
        for r in checked_with_sheet:
            r_sheets = getattr(r, "sheets", None) or ([r.sheet] if getattr(r, "sheet", None) else [])
            for sh in r_sheets:
                if sh and sh.Id not in sheet_ids:
                    sheet_ids.append(sh.Id)

        # 2. Tự động xác định giai đoạn (Issue stage) để gợi ý tên Set In
        stages = set(r.IssueStatus for r in checked_with_sheet if r.IssueStatus and r.IssueStatus != u"—" and r.IssueStatus != u"Chưa tick")
        if len(stages) == 1:
            stage_str = list(stages)[0]
        elif "IFC" in stages:
            stage_str = "IFC"
        elif "IFA" in stages:
            stage_str = "IFA"
        elif "PREPARATION" in stages:
            stage_str = "PREP"
        else:
            stage_str = "SHEETS"

        today_str = datetime.datetime.now().strftime("%Y-%m-%d")
        default_name = "HT_{}_{}".format(stage_str, today_str)

        # 3. Hộp thoại hỏi tên Set In
        set_name = forms.ask_for_string(
            prompt=u"Nhập tên Set In cho {} Sheet bản vẽ (thuộc {} Assembly được chọn)\n(Dùng cho lệnh Print Ctrl+P hoặc Export PDF / DWG):".format(
                len(sheet_ids), len(checked_with_sheet)
            ),
            default=default_name,
            title=u"Tạo Set In (Sheet Set)"
        )
        if not set_name or not set_name.strip():
            return

        set_name = self.sanitize_name(set_name.strip())
        win_self = self

        def do_create_set(uiapp):
            import Autodesk.Revit.DB as DB
            from pyrevit import forms
            uidoc = uiapp.ActiveUIDocument
            if not uidoc: return
            doc = uidoc.Document

            # Kiểm tra xem tên Set In đã tồn tại trong dự án chưa
            all_sets = DB.FilteredElementCollector(doc).OfClass(DB.ViewSheetSet).ToElements()
            existing_set = None
            for s in all_sets:
                try:
                    s_name = DB.Element.Name.__get__(s) if hasattr(DB.Element, "Name") else s.Name
                except Exception:
                    s_name = getattr(s, "Name", "")
                if s_name and s_name.strip().lower() == set_name.lower():
                    existing_set = s
                    break

            # Nếu trùng tên -> Hỏi xác nhận ghi đè
            if existing_set is not None:
                confirm = forms.alert(
                    u"Set In có tên '{}' đã tồn tại trong dự án Revit.\nBạn có muốn GHI ĐÈ (Overwrite) danh sách {} bản vẽ mới này vào Set không?".format(
                        set_name, len(sheet_ids)
                    ),
                    title=u"Xác nhận ghi đè Set In",
                    yes=True, no=True
                )
                if not confirm:
                    return

            t = DB.Transaction(doc, "Create ViewSheetSet: " + set_name)
            try:
                t.Start()
                # Xóa set cũ nếu ghi đè
                if existing_set is not None:
                    try:
                        doc.Delete(existing_set.Id)
                        doc.Regenerate()
                    except Exception:
                        pass

                # Khởi tạo ViewSet chứa các Sheet được chọn
                v_set = DB.ViewSet()
                for sid in sheet_ids:
                    sh = doc.GetElement(sid)
                    if sh and isinstance(sh, DB.ViewSheet):
                        v_set.Insert(sh)

                print_mgr = doc.PrintManager
                v_setting = print_mgr.ViewSheetSetting
                v_setting.CurrentViewSheetSet.Views = v_set
                v_setting.SaveAs(set_name)

                doc.Regenerate()
                t.Commit()
            except Exception as ex:
                if t.HasStarted() and not t.HasEnded():
                    t.RollBack()
                raise ex

            win_self.safe_ui_invoke(lambda: win_self.post_set_created(set_name, len(sheet_ids)))

        self.run_in_revit(do_create_set, "Create ViewSheetSet")

    def post_set_created(self, set_name, count):
        from pyrevit import forms
        forms.alert(
            u"Đã tạo thành công Set In '{}' chứa {} bản vẽ trong dự án Revit!\n\n"
            u"👉 Bạn có thể nhấn Ctrl + P (Print) hoặc Export PDF/DWG, chọn mục 'Selected views/sheets' để in/xuất ngay.".format(
                set_name, count
            ),
            title=u"Thành công"
        )

    def on_close(self, sender, args):
        self.Close()

# Lưu class Window vào cache bền vững
_CACHE.AssemblyManagerWindow = AssemblyManagerWindow

# --- Main Entry Point ---
def main():
    import Autodesk.Revit.UI as UI
    from pyrevit import revit, forms

    # 1. Nếu cửa sổ Modeless đang mở sẵn -> Đóng cửa sổ cũ để nạp lại giao diện và dữ liệu mới nhất
    if _CACHE.active_window is not None:
        try:
            _CACHE.active_window.Close()
        except Exception:
            pass
        _CACHE.active_window = None

    doc = revit.doc
    if not doc:
        forms.alert(u"Không có tài liệu Revit nào đang mở.", title=u"Lỗi")
        return

    rows = AssemblyRowModel.collect_assembly_rows(doc)
    if not rows:
        UI.TaskDialog.Show("Thông báo", "Không tìm thấy Assembly nào trong dự án hiện tại.")
        return

    project_revisions = AssemblyRowModel.collect_project_revisions(doc)

    ext_path = get_extension_path()
    ui_path = os.path.join(os.path.dirname(__file__), "ui.xaml")
    
    with codecs.open(ui_path, 'r', 'utf-8-sig') as f:
        xaml_str = f.read()
    xaml_str = xaml_str.replace('%EXTENSION_PATH%', ext_path).strip()
    if xaml_str.startswith(u'\ufeff'):
        xaml_str = xaml_str[1:]
    
    # 2. Khởi tạo ExternalEvent trong Revit API Context chính
    handler = AssemblyManagerEventHandler()
    ext_event = UI.ExternalEvent.Create(handler)
    _CACHE.handler = handler
    _CACHE.ext_event = ext_event

    # 3. Mở cửa sổ Modeless (Chạy nền không chặn tương tác Revit)
    window = AssemblyManagerWindow(xaml_str, rows, handler, ext_event, AssemblyRowModel, project_revisions)
    _CACHE.active_window = window
    window.Show()

if __name__ == "__main__":
    main()
