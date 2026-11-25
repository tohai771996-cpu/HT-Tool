# -*- coding: utf-8 -*-
__title__ = "Rename Panels\n(Excel)"
__doc__ = """Đổi tên Precast Panel cũ sang Tên mới hàng loạt từ file Excel.
Tự động đồng bộ: Assembly Type Name, Sheet Number, Wall Mark và các View con liên quan."""
__author__ = "Hai To"

import os
import sys
import codecs
import uuid
import traceback

import clr
clr.AddReference('RevitAPI')
clr.AddReference('RevitAPIUI')
clr.AddReference('PresentationCore')
clr.AddReference('PresentationFramework')
clr.AddReference('WindowsBase')

from Autodesk.Revit import DB, UI
from System.Collections.Generic import List
from System.Collections.ObjectModel import ObservableCollection
from System.Windows.Data import CollectionViewSource
from System.ComponentModel import INotifyPropertyChanged, PropertyChangedEventArgs
import System

from pyrevit import revit, forms

# Import excel_reader from current pushbutton directory
CUR_DIR = os.path.dirname(os.path.abspath(__file__))
if CUR_DIR not in sys.path:
    sys.path.insert(0, CUR_DIR)

import excel_reader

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


# --- Revit API Safe ElementType Name Helpers (Rule 14) ---
def get_type_name(elem):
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
    if not elem or not target_name:
        return False
    cur = get_type_name(elem)
    if cur == target_name:
        return True
    try:
        try:
            elem.Name = target_name
        except AttributeError:
            DB.Element.Name.__set__(elem, target_name)
        return True
    except Exception:
        return False


# --- Failures Preprocessor to suppress duplicate mark warnings ---
class SuppressWarningsPreprocessor(DB.IFailuresPreprocessor):
    def PreprocessFailures(self, failuresAccessor):
        try:
            for failure in failuresAccessor.GetFailureMessages():
                if failure.GetSeverity() == DB.FailureSeverity.Warning:
                    failuresAccessor.DeleteWarning(failure)
        except Exception:
            pass
        return DB.FailureProcessingResult.Continue


# --- Revit Assembly Scanning ---
def scan_revit_assemblies(doc):
    assemblies = DB.FilteredElementCollector(doc).OfClass(DB.AssemblyInstance).WhereElementIsNotElementType().ToElements()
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

    asm_data_list = []
    for asm in assemblies:
        aid_val = asm.Id.IntegerValue
        asm_type = doc.GetElement(asm.GetTypeId())
        asm_name = get_type_name(asm_type) or (get_type_name(asm) or "")

        sheets = sorted(asm_sheets_map.get(aid_val, []), key=lambda s: getattr(s, "SheetNumber", "") or "")
        sheet = sheets[0] if sheets else None
        views = asm_views_map.get(aid_val, [])

        walls = []
        wall_marks = []
        for mid in asm.GetMemberIds():
            m = doc.GetElement(mid)
            if m and (isinstance(m, DB.Wall) or (m.Category and m.Category.Id.IntegerValue == int(DB.BuiltInCategory.OST_Walls))):
                walls.append(m)
                p = m.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
                if p and p.AsString() and p.AsString().strip():
                    wall_marks.append(p.AsString().strip())

        inst_mark = ""
        p_inst = asm.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
        if p_inst and p_inst.AsString():
            inst_mark = p_inst.AsString().strip()

        asm_data_list.append({
            'asm': asm,
            'asm_type': asm_type,
            'asm_name': asm_name,
            'inst_mark': inst_mark,
            'sheet': sheet,
            'sheets': sheets,
            'views': views,
            'walls': walls,
            'wall_marks': wall_marks
        })

    return asm_data_list


def compute_target_sheet_number(orig_snum, old_name, new_name, sheet_mode_direct, sheet_idx=0, total_sheets=1):
    """Tính SheetNumber mới cho cả trường hợp 1 Sheet hoặc nhiều Sheet (.1, .2)."""
    if not orig_snum:
        if total_sheets >= 2:
            return u"{}.{}".format(new_name, sheet_idx + 1)
        return new_name
    if old_name and old_name in orig_snum:
        return orig_snum.replace(old_name, new_name)
    if sheet_mode_direct:
        if total_sheets >= 2:
            return u"{}.{}".format(new_name, sheet_idx + 1)
        return new_name
    return new_name


# --- Row Model for ListView Data Binding ---
class RenameRowModel(INotifyPropertyChanged):
    def __init__(self, old_name, new_name, matched_data, row_num=0):
        self._is_checked = False
        self.OldName = old_name
        self.NewName = new_name
        self.RowNum = row_num
        self.MatchedData = matched_data

        self._property_changed_handlers = []

        if matched_data:
            self.CurrentAssemblyName = matched_data['asm_name']
            sheets = matched_data.get('sheets') or ([matched_data['sheet']] if matched_data.get('sheet') else [])
            self.OriginalSheetNumbers = [s.SheetNumber for s in sheets if s]
            self.OriginalSheetNumber = u", ".join(self.OriginalSheetNumbers)
            self.OriginalSheetName = sheets[0].Name if sheets else u""
            self.WallMarks = list(matched_data['wall_marks'])
            self.HasSheet = (len(sheets) > 0)
            self.HasWalls = (len(matched_data['walls']) > 0)
        else:
            self.CurrentAssemblyName = u"—"
            self.OriginalSheetNumbers = []
            self.OriginalSheetNumber = u""
            self.OriginalSheetName = u""
            self.WallMarks = []
            self.HasSheet = False
            self.HasWalls = False

        self.update_status_and_preview(sheet_mode_direct=True)
        if self.MatchedData and self.NewName and (self.OldName.strip().lower() != self.NewName.strip().lower()):
            self._is_checked = True

    def add_PropertyChanged(self, handler):
        self._property_changed_handlers.append(handler)

    def remove_PropertyChanged(self, handler):
        if handler in self._property_changed_handlers:
            self._property_changed_handlers.remove(handler)

    def _notify(self, prop_name):
        args = PropertyChangedEventArgs(prop_name)
        for h in self._property_changed_handlers:
            try:
                h(self, args)
            except Exception:
                pass

    @property
    def IsChecked(self):
        return self._is_checked

    @IsChecked.setter
    def IsChecked(self, value):
        if self._is_checked != value:
            self._is_checked = value
            self._notify("IsChecked")

    def update_status_and_preview(self, sheet_mode_direct=True):
        if not self.MatchedData:
            self.StatusText = u"⚠️ Không tìm thấy"
            self.SheetChangePreview = u"—"
            self.WallMarkChangePreview = u"—"
            self.Notes = u"Không có Assembly khớp trong Revit"
            self.IsReady = False
            self._notify("StatusText")
            self._notify("SheetChangePreview")
            self._notify("WallMarkChangePreview")
            self._notify("Notes")
            return

        if not self.NewName:
            self.StatusText = u"❌ Tên mới trống"
            self.SheetChangePreview = u"—"
            self.WallMarkChangePreview = u"—"
            self.Notes = u"Dữ liệu tên mới trong Excel bị rỗng"
            self.IsReady = False
            self._notify("StatusText")
            self._notify("SheetChangePreview")
            self._notify("WallMarkChangePreview")
            self._notify("Notes")
            return

        if self.OldName.strip().lower() == self.NewName.strip().lower():
            self.StatusText = u"⚪ Tên không đổi"
            self.SheetChangePreview = u"—"
            self.WallMarkChangePreview = u"—"
            self.Notes = u"Tên cũ và mới giống nhau"
            self.IsReady = False
            self._notify("StatusText")
            self._notify("SheetChangePreview")
            self._notify("WallMarkChangePreview")
            self._notify("Notes")
            return

        self.StatusText = u"✅ Sẵn sàng"
        self.IsReady = True

        # Sheet preview
        if self.HasSheet:
            orig_list = getattr(self, "OriginalSheetNumbers", []) or ([self.OriginalSheetNumber] if self.OriginalSheetNumber else [])
            total_sh = len(orig_list)
            new_snums = [
                compute_target_sheet_number(snum, self.OldName, self.NewName, sheet_mode_direct, idx, total_sh)
                for idx, snum in enumerate(orig_list)
            ]
            self.SheetChangePreview = u"{} → {}".format(self.OriginalSheetNumber, u", ".join(new_snums))
        else:
            self.SheetChangePreview = u"(Chưa có Sheet)"

        # Wall Mark preview
        if self.WallMarks:
            cur_wm = u", ".join(self.WallMarks)
            self.WallMarkChangePreview = u"{} → {}".format(cur_wm, self.NewName)
        elif self.HasWalls:
            self.WallMarkChangePreview = u"— → {}".format(self.NewName)
        else:
            self.WallMarkChangePreview = u"(Không có Wall)"

        notes_parts = [u"Assembly"]
        if self.HasSheet:
            notes_parts.append(u"Sheet")
        if self.HasWalls:
            notes_parts.append(u"Wall Mark")
        self.Notes = u"Sẽ đổi: " + u", ".join(notes_parts)

        self._notify("StatusText")
        self._notify("SheetChangePreview")
        self._notify("WallMarkChangePreview")
        self._notify("Notes")


# --- WPF Window Class ---
class RenamePanelsWindow(forms.WPFWindow):
    def __init__(self, doc, ui_path):
        with codecs.open(ui_path, 'r', 'utf-8-sig') as f:
            xaml_str = f.read().strip()
        if xaml_str.startswith(u'\ufeff'):
            xaml_str = xaml_str[1:]

        forms.WPFWindow.__init__(self, xaml_str, literal_string=True)

        self.doc = doc
        self.all_rows = ObservableCollection[RenameRowModel]()
        self.revit_assemblies = []
        self.current_file_path = ""

        # UI Controls Mapping
        self.txtFilePath = self.FindName("txtFilePath")
        self.btnBrowse = self.FindName("btnBrowse")
        self.btnReload = self.FindName("btnReload")

        self.chkRenameAssembly = self.FindName("chkRenameAssembly")
        self.chkRenameSheet = self.FindName("chkRenameSheet")
        self.chkRenameWallMark = self.FindName("chkRenameWallMark")
        self.chkRenameSheetName = self.FindName("chkRenameSheetName")
        self.chkRenameViews = self.FindName("chkRenameViews")

        self.rbSheetDirect = self.FindName("rbSheetDirect")
        self.rbSheetReplace = self.FindName("rbSheetReplace")

        self.txtSearch = self.FindName("txtSearch")
        self.lblSelectedCounter = self.FindName("lblSelectedCounter")
        self.btnSelectAll = self.FindName("btnSelectAll")
        self.btnDeselectAll = self.FindName("btnDeselectAll")
        self.btnSelectReadyOnly = self.FindName("btnSelectReadyOnly")

        self.lvPreview = self.FindName("lvPreview")
        self.lblFooterStatus = self.FindName("lblFooterStatus")
        self.btnClose = self.FindName("btnClose")
        self.btnExecute = self.FindName("btnExecute")

        # Events
        self.btnBrowse.Click += self._on_browse
        self.btnReload.Click += self._on_reload
        self.btnClose.Click += self._on_close
        self.btnExecute.Click += self._on_execute

        self.btnSelectAll.Click += self._on_select_all
        self.btnDeselectAll.Click += self._on_deselect_all
        self.btnSelectReadyOnly.Click += self._on_select_ready_only

        self.txtSearch.TextChanged += self._on_search_changed
        self.rbSheetDirect.Checked += self._on_sheet_mode_changed
        self.rbSheetReplace.Checked += self._on_sheet_mode_changed

        self.lvPreview.ItemsSource = self.all_rows

        # Scan Revit Model immediately on open
        self._refresh_revit_assemblies()

    def _refresh_revit_assemblies(self):
        try:
            self.revit_assemblies = scan_revit_assemblies(self.doc)
            self.lblFooterStatus.Text = u"Đã quét Revit: Tìm thấy {} Assembly trong dự án.".format(len(self.revit_assemblies))
        except Exception as ex:
            self.lblFooterStatus.Text = u"Lỗi quét Revit: " + str(ex)

    def _on_browse(self, sender, e):
        fp = forms.pick_file(file_ext='xlsx', files_filter='Excel / CSV Files (*.xlsx;*.xls;*.csv)|*.xlsx;*.xls;*.csv|All files (*.*)|*.*')
        if fp:
            self.load_file(fp)

    def _on_reload(self, sender, e):
        if self.current_file_path:
            self._refresh_revit_assemblies()
            self.load_file(self.current_file_path)
        else:
            forms.alert(u"Vui lòng chọn file Excel / CSV trước.", title="Chưa có file")

    def _on_close(self, sender, e):
        self.Close()

    def load_file(self, file_path):
        self.current_file_path = file_path
        self.txtFilePath.Text = file_path
        self.lblFooterStatus.Text = u"Đang đọc file và đối chiếu với Revit..."

        try:
            mappings = excel_reader.read_mapping_file(file_path)
            if not mappings:
                forms.alert(u"Không tìm thấy dòng dữ liệu nào trong file.", title="File rỗng")
                return

            self._refresh_revit_assemblies()

            # Clear and populate
            self.all_rows.Clear()
            is_direct = bool(self.rbSheetDirect.IsChecked)

            for m in mappings:
                old_n = m['old_name']
                new_n = m['new_name']
                matched = self._find_matching_assembly(old_n)
                row_model = RenameRowModel(old_n, new_n, matched, m.get('row_num', 0))
                row_model.update_status_and_preview(sheet_mode_direct=is_direct)
                # Listen to checkbox toggles
                row_model.add_PropertyChanged(self._on_row_property_changed)
                self.all_rows.Add(row_model)

            self._update_counter_and_button()
            self.lblFooterStatus.Text = u"Đã nạp {} dòng từ Excel. Sẵn sàng đổi tên.".format(len(self.all_rows))

        except Exception as ex:
            print(traceback.format_exc())
            forms.alert(u"Lỗi khi đọc file Excel:\n" + str(ex), title="Lỗi File Excel")
            self.lblFooterStatus.Text = u"Lỗi đọc file: " + str(ex)

    def _find_matching_assembly(self, old_name):
        if not old_name:
            return None
        norm_target = old_name.strip().lower()

        # Priority 1: Exact Assembly Name (AssemblyType)
        for a in self.revit_assemblies:
            if a['asm_name'].strip().lower() == norm_target:
                return a

        # Priority 2: Wall Mark inside Assembly
        for a in self.revit_assemblies:
            for wm in a['wall_marks']:
                if wm.strip().lower() == norm_target:
                    return a

        # Priority 3: Sheet Number (hỗ trợ cả trường hợp nhiều Sheet .1, .2)
        for a in self.revit_assemblies:
            sheets = a.get('sheets') or ([a['sheet']] if a.get('sheet') else [])
            for sh in sheets:
                snum_low = sh.SheetNumber.strip().lower()
                if snum_low == norm_target or snum_low.startswith(norm_target + "."):
                    return a

        # Priority 4: Assembly Instance Mark
        for a in self.revit_assemblies:
            if a['inst_mark'].strip().lower() == norm_target:
                return a

        return None

    def _on_row_property_changed(self, sender, args):
        if args.PropertyName == "IsChecked":
            self._update_counter_and_button()

    def _update_counter_and_button(self):
        total = len(self.all_rows)
        selected = 0
        ready = 0
        for r in self.all_rows:
            if r.IsChecked:
                selected += 1
                if r.IsReady:
                    ready += 1

        self.lblSelectedCounter.Text = u"Đã chọn: {} / {} dòng ({} sẵn sàng)".format(selected, total, ready)
        self.btnExecute.Content = u"⚡ Thực hiện đổi tên ({} Panels)".format(ready)
        self.btnExecute.IsEnabled = (ready > 0)

    def _on_sheet_mode_changed(self, sender, e):
        is_direct = bool(self.rbSheetDirect.IsChecked)
        for r in self.all_rows:
            r.update_status_and_preview(sheet_mode_direct=is_direct)
        self._update_counter_and_button()

    def _on_search_changed(self, sender, e):
        view = CollectionViewSource.GetDefaultView(self.lvPreview.ItemsSource)
        if view:
            view.Filter = System.Predicate[System.Object](self._filter_item)

    def _filter_item(self, item):
        q = self.txtSearch.Text.strip().lower()
        if not q:
            return True
        return (q in item.OldName.lower() or
                q in item.NewName.lower() or
                q in item.StatusText.lower() or
                q in item.CurrentAssemblyName.lower() or
                q in item.Notes.lower() or
                q in item.SheetChangePreview.lower() or
                q in item.WallMarkChangePreview.lower())

    def _on_select_all(self, sender, e):
        view = CollectionViewSource.GetDefaultView(self.lvPreview.ItemsSource)
        for r in view:
            r.IsChecked = True
        self._update_counter_and_button()

    def _on_deselect_all(self, sender, e):
        for r in self.all_rows:
            r.IsChecked = False
        self._update_counter_and_button()

    def _on_select_ready_only(self, sender, e):
        for r in self.all_rows:
            r.IsChecked = r.IsReady
        self._update_counter_and_button()

    def _on_execute(self, sender, e):
        # Collect items to rename
        items_to_rename = [r for r in self.all_rows if r.IsChecked and r.IsReady and r.MatchedData]
        if not items_to_rename:
            forms.alert(u"Không có dòng nào hợp lệ được chọn để đổi tên.", title="Chưa chọn panel")
            return

        msg = (u"Bạn có chắc chắn muốn đổi tên đồng bộ {} Precast Panels không?\n\n"
               u"Các mục sẽ được cập nhật:\n"
               u" - Assembly Name: {}\n"
               u" - Sheet Number: {}\n"
               u" - Wall Mark: {}\n"
               u" - Sheet Name: {}\n"
               u" - Views con: {}").format(
            len(items_to_rename),
            u"BẬT" if self.chkRenameAssembly.IsChecked else u"TẮT",
            u"BẬT" if self.chkRenameSheet.IsChecked else u"TẮT",
            u"BẬT" if self.chkRenameWallMark.IsChecked else u"TẮT",
            u"BẬT" if self.chkRenameSheetName.IsChecked else u"TẮT",
            u"BẬT" if self.chkRenameViews.IsChecked else u"TẮT"
        )

        confirm = forms.alert(msg, title="Xác nhận đổi tên hàng loạt", yes=True, no=True)
        if not confirm:
            return

        # Execute Transaction
        rename_asm = bool(self.chkRenameAssembly.IsChecked)
        rename_sheet = bool(self.chkRenameSheet.IsChecked)
        rename_wall_mark = bool(self.chkRenameWallMark.IsChecked)
        rename_sheet_name = bool(self.chkRenameSheetName.IsChecked)
        rename_views = bool(self.chkRenameViews.IsChecked)
        sheet_mode_direct = bool(self.rbSheetDirect.IsChecked)

        t = DB.Transaction(self.doc, "Rename Precast Panels from Excel")
        t_opts = t.GetFailureHandlingOptions()
        t_opts.SetFailuresPreprocessor(SuppressWarningsPreprocessor())
        t.SetFailureHandlingOptions(t_opts)

        try:
            t.Start()

            tmp_guid = str(uuid.uuid4())[:8]

            # --- PASS 1: Đổi sang tên tạm thời để triệt tiêu xung đột trùng Sheet Number & AssemblyType ---
            for idx, item in enumerate(items_to_rename):
                data = item.MatchedData
                sheets = data.get('sheets') or ([data['sheet']] if data.get('sheet') else [])
                # Temp sheet number cho tất cả các Sheet của Assembly
                if rename_sheet and sheets:
                    for s_idx, sh in enumerate(sheets):
                        try:
                            sh.SheetNumber = "__TMP_S_{}_{}_{}__".format(tmp_guid, idx, s_idx)
                        except Exception:
                            pass

                # Temp assembly type name
                if rename_asm and data['asm_type']:
                    try:
                        set_type_name(data['asm_type'], "__TMP_A_{}_{}__".format(tmp_guid, idx))
                    except Exception:
                        pass

            self.doc.Regenerate()

            # --- PASS 2: Gán tên mục tiêu chính thức ---
            success_count = 0
            errors = []

            for idx, item in enumerate(items_to_rename):
                data = item.MatchedData
                old_n = item.OldName
                new_n = item.NewName
                has_err = False
                sheets = data.get('sheets') or ([data['sheet']] if data.get('sheet') else [])
                orig_snums = getattr(item, "OriginalSheetNumbers", []) or ([item.OriginalSheetNumber] if item.OriginalSheetNumber else [])

                # 1. Assembly Type & Instance Mark
                if rename_asm and data['asm_type']:
                    ok = set_type_name(data['asm_type'], new_n)
                    if not ok:
                        has_err = True
                        errors.append(u"Không thể đổi tên AssemblyType {} -> {}".format(old_n, new_n))
                    # Instance Mark
                    try:
                        p_inst = data['asm'].get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
                        if p_inst and not p_inst.IsReadOnly:
                            p_inst.Set(new_n)
                    except Exception:
                        pass

                # 2. Sheet Number (Hỗ trợ 1 hoặc nhiều Sheet .1, .2)
                applied_snums = []
                if rename_sheet and sheets:
                    total_sh = len(sheets)
                    for s_idx, sh in enumerate(sheets):
                        orig_sn = orig_snums[s_idx] if s_idx < len(orig_snums) else sh.SheetNumber
                        target_sheet_no = compute_target_sheet_number(
                            orig_sn, old_n, new_n, sheet_mode_direct, s_idx, total_sh
                        )
                        try:
                            sh.SheetNumber = target_sheet_no
                            applied_snums.append(target_sheet_no)
                        except Exception as ex:
                            has_err = True
                            errors.append(u"Lỗi đổi SheetNumber {}: {}".format(target_sheet_no, str(ex)))

                # 3. Sheet Name
                if rename_sheet_name and sheets:
                    for sh in sheets:
                        try:
                            s_name = sh.Name
                            if old_n in s_name:
                                sh.Name = s_name.replace(old_n, new_n)
                        except Exception:
                            pass

                # 4. Wall Mark
                if rename_wall_mark and data['walls']:
                    for w in data['walls']:
                        try:
                            p = w.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
                            if p and not p.IsReadOnly:
                                p.Set(new_n)
                            for c_param in [u"Panel Mark", u"PANEL MARK", u"Mark", u"MARK", u"Panel Name", u"PANEL NAME"]:
                                p_cust = w.LookupParameter(c_param)
                                if p_cust and not p_cust.IsReadOnly and p_cust.StorageType == DB.StorageType.String:
                                    p_cust.Set(new_n)
                        except Exception:
                            pass

                # 5. Assembly Views
                if rename_views and data['views']:
                    for v in data['views']:
                        try:
                            v_name = v.Name
                            if old_n in v_name:
                                v.Name = v_name.replace(old_n, new_n)
                        except Exception:
                            pass

                if not has_err:
                    success_count += 1
                    item.StatusText = u"✅ Đã đổi thành công"
                    item.IsChecked = False
                    item.Notes = u"Đã cập nhật theo " + new_n
                    item.CurrentAssemblyName = new_n
                    if applied_snums:
                        item.OriginalSheetNumbers = list(applied_snums)
                        item.OriginalSheetNumber = u", ".join(applied_snums)
                    item.WallMarks = [new_n]
                    item.SheetChangePreview = u"Đã đổi thành " + (u", ".join(applied_snums) if applied_snums else new_n)
                    item.WallMarkChangePreview = u"Đã đổi thành " + new_n

            # Rule 7 GEMINI.md: Luôn gọi doc.Regenerate() TRƯỚC KHI t.Commit()!
            self.doc.Regenerate()
            t.Commit()

            # Refresh canvas if possible
            try:
                uidoc = revit.uidoc
                if uidoc:
                    uidoc.RefreshActiveView()
            except Exception:
                pass

            # Summary Alert
            self._update_counter_and_button()
            summary_msg = u"Đã đổi tên thành công {} / {} Precast Panels!".format(success_count, len(items_to_rename))
            if errors:
                summary_msg += u"\n\nCác lỗi phát sinh:\n" + u"\n".join(errors[:10])

            forms.alert(summary_msg, title="Kết quả đổi tên")
            self.lblFooterStatus.Text = summary_msg

        except Exception as ex:
            if t.HasStarted() and not t.HasEnded():
                try:
                    t.RollBack()
                except Exception:
                    pass
            print(traceback.format_exc())
            forms.alert(u"Lỗi trong quá trình Transaction đổi tên:\n" + str(ex), title="Lỗi Transaction")
            self.lblFooterStatus.Text = u"Đã Rollback do lỗi: " + str(ex)


def main():
    doc = revit.doc
    if not doc:
        forms.alert(u"Không có dự án Revit nào đang mở.", title="Lỗi")
        return

    ui_path = os.path.join(CUR_DIR, "ui.xaml")
    if not os.path.exists(ui_path):
        forms.alert(u"Không tìm thấy file ui.xaml tại:\n" + ui_path, title="Thiếu file UI")
        return

    win = RenamePanelsWindow(doc, ui_path)
    win.ShowDialog()


if __name__ == "__main__":
    main()
