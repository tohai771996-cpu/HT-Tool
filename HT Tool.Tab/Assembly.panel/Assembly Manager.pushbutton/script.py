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

import os
import sys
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

_ASM_SHARED_UI_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "shared_ui")
if _ASM_SHARED_UI_DIR not in sys.path:
    sys.path.insert(0, _ASM_SHARED_UI_DIR)
import drawing_register_core as DRC
try:
    reload(DRC)
except Exception:
    try:
        import imp
        DRC = imp.reload(DRC)
    except Exception:
        pass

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


# ==============================================================================
# REVISION CLOUD AUDIT ENGINE (SHEET AUDIT ROW & INDIVIDUAL CLOUD DETAIL ROW)
# ==============================================================================
class SheetCloudAuditRow(object):
    """Mô hình dữ liệu 1 dòng = 1 Bản vẽ (ViewSheet) hoặc nhóm Cloud mồ côi trong Tab Kiểm Soát Revision Clouds."""
    def __init__(self, sheet, asm_name, cloud_items, manual_only_rev_infos, all_rev_infos, is_orphan_bucket=False, orphan_view_name=u""):
        self.IsChecked = False
        self.IsSheetMode = True
        self.IsOrphanBucket = is_orphan_bucket
        self.sheet = sheet
        self.sheet_id = sheet.Id if sheet else None
        self.cloud_items = list(cloud_items)
        self.manual_only_rev_infos = list(manual_only_rev_infos)
        self.all_rev_infos = list(all_rev_infos)

        if is_orphan_bucket:
            self.SheetNumber = u"⚠️ (Chưa lên Sheet)"
            self.SheetName = u"View: {}".format(orphan_view_name or u"Chưa đặt lên Sheet")
        else:
            self.SheetNumber = getattr(sheet, "SheetNumber", u"") or u""
            self.SheetName = getattr(sheet, "Name", u"") or u""

        self.AssemblyName = asm_name if asm_name else u"—"
        self.IsAssemblyRelated = bool(asm_name and asm_name != u"—")

        self.CloudCount = len(self.cloud_items)
        self.HasClouds = (self.CloudCount > 0)
        if self.CloudCount > 0:
            self.CloudCountDisplay = u"☁️ {} Cloud{}".format(self.CloudCount, "s" if self.CloudCount > 1 else "")
        else:
            self.CloudCountDisplay = u"0"

        # Tập hợp các Revision từ Cloud trên Sheet này (mới nhất -> cũ nhất theo SequenceNumber)
        rev_counts = {}
        rev_order = []
        rev_labels_map = {}
        rev_seq_map = {}
        for c in self.cloud_items:
            rid = c["rev_id_int"]
            if rid not in rev_counts:
                rev_counts[rid] = 0
                rev_order.append(rid)
                rev_labels_map[rid] = c["rev_short_label"]
                r_info = c.get("rev_info") or {}
                rev_seq_map[rid] = r_info.get("seq", 0)
            rev_counts[rid] += 1

        rev_order_desc = sorted(rev_order, key=lambda rid: rev_seq_map.get(rid, 0), reverse=True)
        self.cloud_rev_ids = set(rev_order)
        self.IsMultiRevCloud = (len(self.cloud_rev_ids) >= 2)

        if rev_order_desc:
            parts = []
            for rid in rev_order_desc:
                cnt = rev_counts[rid]
                lbl = rev_labels_map[rid]
                parts.append(u"{} ({})".format(lbl, cnt))
            self.CloudRevisionsDisplay = u", ".join(parts)
        else:
            self.CloudRevisionsDisplay = u"—"

        # Tập hợp các Revision tick tay (AdditionalRevisionIds) nhưng không có Cloud nào (mới nhất -> cũ nhất)
        self.manual_rev_ids = set(r["id"] for r in self.manual_only_rev_infos)
        self.HasManualNoCloud = (len(self.manual_rev_ids) > 0)
        if self.manual_only_rev_infos:
            sorted_manual_revs = sorted(
                self.manual_only_rev_infos,
                key=lambda r: r.get("seq", 0),
                reverse=True,
            )
            m_parts = [r["short_label"] for r in sorted_manual_revs]
            self.ManualRevisionsDisplay = u"⚠️ " + u", ".join(m_parts)
        else:
            self.ManualRevisionsDisplay = u"—"

        # Vị trí View chứa Cloud
        view_counts = {}
        view_order = []
        for c in self.cloud_items:
            v_lbl = c["owner_view_label"]
            if v_lbl not in view_counts:
                view_counts[v_lbl] = 0
                view_order.append(v_lbl)
            view_counts[v_lbl] += 1
        if view_order:
            v_parts = [u"{} ({})".format(vl, view_counts[vl]) if view_counts[vl] > 1 else vl for vl in view_order]
            self.OwnerViewsDisplay = u", ".join(v_parts)
        else:
            self.OwnerViewsDisplay = u"—"

        # Mark & Comments
        notes_list = []
        for c in self.cloud_items:
            mc = c["mark_comment_str"]
            if mc and mc not in notes_list:
                notes_list.append(mc)
        self.CommentsAndMarkDisplay = u" | ".join(notes_list) if notes_list else u"—"

        # Kiểm tra ẩn / mồ côi
        self.HiddenCloudCount = sum(1 for c in self.cloud_items if c["is_hidden"])
        self.HasOrphanOrHidden = (self.IsOrphanBucket or self.HiddenCloudCount > 0)
        self.HasNoCloudAndNoRev = (not self.HasClouds and not self.HasManualNoCloud and not self.IsOrphanBucket)

        # Trạng thái kiểm soát tổng hợp
        if self.IsOrphanBucket:
            self.AuditStatusText = u"🚨 Cloud ở View chưa lên Sheet ({})".format(self.CloudCount)
        elif self.HiddenCloudCount > 0:
            self.AuditStatusText = u"🚨 Có {} Cloud đang bị Ẩn (Hidden)!".format(self.HiddenCloudCount)
        elif self.HasClouds and self.HasManualNoCloud:
            self.AuditStatusText = u"⚠️ Có Cloud + Có Rev tick tay lẻ"
        elif self.HasManualNoCloud and not self.HasClouds:
            self.AuditStatusText = u"⚠️ Tick Rev nhưng KHÔNG có Cloud!"
        elif self.IsMultiRevCloud:
            self.AuditStatusText = u"🔀 Đang có {} đợt Rev Cloud".format(len(self.cloud_rev_ids))
        elif self.HasClouds:
            self.AuditStatusText = u"✅ Hợp lệ ({} Cloud)".format(self.CloudCount)
        else:
            self.AuditStatusText = u"⚪ Không có Cloud"

    def MatchesRevId(self, rev_id_int):
        if rev_id_int is None:
            return True
        return (rev_id_int in self.cloud_rev_ids) or (rev_id_int in self.manual_rev_ids)

    def GetTargetCloudIds(self, filter_rev_id_int=None):
        ids = []
        for c in self.cloud_items:
            if filter_rev_id_int is not None and c["rev_id_int"] != filter_rev_id_int:
                continue
            ids.append(c["cloud_id"])
        return ids

    def GetTargetSheetIds(self):
        return [self.sheet_id] if self.sheet_id else []

    def GetZoomTarget(self, filter_rev_id_int=None):
        """Trả về (owner_view_id, sheet_id, list_of_cloud_ids) để mở View và Zoom tới Cloud."""
        candidates = [c for c in self.cloud_items if (filter_rev_id_int is None or c["rev_id_int"] == filter_rev_id_int)]
        if not candidates:
            candidates = self.cloud_items
        if candidates:
            first_c = candidates[0]
            target_v_id = first_c["owner_view_id"]
            same_view_cids = [c["cloud_id"] for c in candidates if c["owner_view_id"] == target_v_id]
            return (target_v_id, self.sheet_id, same_view_cids)
        return (self.sheet_id, self.sheet_id, [])


class RevisionCloudDetailRow(object):
    """Mô hình dữ liệu 1 dòng = 1 đám mây RevisionCloud cụ thể trong Tab Kiểm Soát Revision Clouds."""
    def __init__(self, cloud_info):
        self.IsChecked = False
        self.IsSheetMode = False
        self.info = cloud_info
        self.cloud_id = cloud_info["cloud_id"]
        self.cloud_id_int = cloud_info["cloud_id_int"]
        self.rev_id_int = cloud_info["rev_id_int"]
        self.owner_view_id = cloud_info["owner_view_id"]
        self.sheet_ids = list(cloud_info["sheet_ids"])

        self.SheetNumber = cloud_info["sheet_numbers_str"]
        self.SheetName = cloud_info["sheet_names_str"]
        self.AssemblyName = cloud_info["asm_name"] or u"—"
        self.IsAssemblyRelated = bool(cloud_info["asm_name"] and cloud_info["asm_name"] != u"—")

        self.CloudCount = 1
        self.HasClouds = True
        self.CloudCountDisplay = u"#{}".format(self.cloud_id_int)
        self.CloudRevisionsDisplay = cloud_info["rev_full_label"]
        self.ManualRevisionsDisplay = u"Ngày: {}".format(cloud_info["rev_date"]) if cloud_info["rev_date"] else u"—"
        self.OwnerViewsDisplay = cloud_info["owner_view_label"]
        self.CommentsAndMarkDisplay = cloud_info["mark_comment_str"] or u"—"

        self.HasManualNoCloud = False
        self.IsMultiRevCloud = cloud_info.get("is_on_multi_rev_sheet", False)
        self.HasOrphanOrHidden = (cloud_info["is_orphan"] or cloud_info["is_hidden"])
        self.HasNoCloudAndNoRev = False

        if cloud_info["is_orphan"] and cloud_info["is_hidden"]:
            self.AuditStatusText = u"🚨 Cloud Mồ côi & Đang bị Ẩn!"
        elif cloud_info["is_orphan"]:
            self.AuditStatusText = u"🚨 Cloud ở View chưa đặt lên Sheet!"
        elif cloud_info["is_hidden"]:
            self.AuditStatusText = u"🚨 Cloud đang bị Ẩn (Hidden in View)!"
        else:
            self.AuditStatusText = u"✅ Đã đặt trên Sheet"

    def MatchesRevId(self, rev_id_int):
        if rev_id_int is None:
            return True
        return (self.rev_id_int == rev_id_int)

    def GetTargetCloudIds(self, filter_rev_id_int=None):
        if filter_rev_id_int is not None and self.rev_id_int != filter_rev_id_int:
            return []
        return [self.cloud_id]

    def GetTargetSheetIds(self):
        return list(self.sheet_ids)

    def GetZoomTarget(self, filter_rev_id_int=None):
        first_sheet_id = self.sheet_ids[0] if self.sheet_ids else None
        return (self.owner_view_id, first_sheet_id, [self.cloud_id])


class RevisionCloudAuditEngine(object):
    """Bộ máy quét toàn bộ ViewSheet, View, Assembly và RevisionCloud trong dự án."""
    @classmethod
    def format_rev_short_label(cls, rev_info, sheet=None):
        if not rev_info:
            return u"Rev ?"
        seq = rev_info.get("seq", 0)
        r_num = ""
        if sheet is not None:
            try:
                r_num = sheet.GetRevisionNumberOnSheet(rev_info["elem_id"]) or ""
            except Exception:
                r_num = ""
        if not r_num:
            r_num = rev_info.get("num", "") or ""
        if r_num and r_num != str(seq):
            return u"Rev {} [Seq {:02d}]".format(r_num, seq)
        return u"Seq {:02d}".format(seq)

    @classmethod
    def format_rev_full_label(cls, rev_info, sheet=None):
        short_lbl = cls.format_rev_short_label(rev_info, sheet)
        if not rev_info:
            return short_lbl
        desc = rev_info.get("desc", "") or ""
        if desc:
            return u"{} — {}".format(short_lbl, desc)
        return short_lbl

    @classmethod
    def collect_audit_data(cls, doc, project_revisions=None):
        import Autodesk.Revit.DB as DB
        if project_revisions is None:
            project_revisions = AssemblyRowModel.collect_project_revisions(doc)

        rev_map = {}
        for r in project_revisions:
            rev_map[r["id"]] = r

        # Kiểm tra trạng thái Visibility của từng Revision (nếu Revision bị tắt Cloud visibility)
        rev_vis_hidden_map = {}
        for r in project_revisions:
            try:
                rev_el = doc.GetElement(r["elem_id"])
                if rev_el and hasattr(rev_el, "Visibility"):
                    vis_str = str(rev_el.Visibility)
                    if "Cloud" not in vis_str:
                        rev_vis_hidden_map[r["id"]] = True
            except Exception:
                pass

        # 1. Thu thập toàn bộ Assembly Name theo AssemblyInstanceId
        asm_name_by_id = {}
        assemblies = DB.FilteredElementCollector(doc).OfClass(DB.AssemblyInstance).WhereElementIsNotElementType().ToElements()
        for asm in assemblies:
            try:
                asm_type = doc.GetElement(asm.GetTypeId())
                aname = AssemblyRowModel.get_type_name(asm_type) if asm_type else (AssemblyRowModel.get_type_name(asm) or "Assembly")
                asm_name_by_id[asm.Id.IntegerValue] = aname
            except Exception:
                pass

        # 2. Thu thập toàn bộ View & ViewSheet, xây dựng bảng ánh xạ View -> Sheets và Sheet -> AssemblyName
        all_views = DB.FilteredElementCollector(doc).OfClass(DB.View).WhereElementIsNotElementType().ToElements()
        view_by_id = {}
        all_sheets = []
        for v in all_views:
            try:
                if v.IsTemplate:
                    continue
                view_by_id[v.Id.IntegerValue] = v
                if isinstance(v, DB.ViewSheet):
                    all_sheets.append(v)
            except Exception:
                pass

        all_sheets.sort(key=lambda s: getattr(s, "SheetNumber", "") or "")

        view_to_sheets_map = {}
        sheet_asm_name_map = {}

        for sh in all_sheets:
            sh_id_val = sh.Id.IntegerValue
            asm_names_for_sheet = []

            # A. Kiểm tra AssociatedAssemblyInstanceId trực tiếp trên ViewSheet
            try:
                aid = getattr(sh, "AssociatedAssemblyInstanceId", None)
                if aid is None:
                    aid = getattr(sh, "AssemblyInstanceId", DB.ElementId.InvalidElementId)
                if aid and aid != DB.ElementId.InvalidElementId and aid.IntegerValue in asm_name_by_id:
                    asm_names_for_sheet.append(asm_name_by_id[aid.IntegerValue])
            except Exception:
                pass

            # B. Quét các View đặt trên Sheet
            try:
                placed_vids = list(sh.GetAllPlacedViews())
            except Exception:
                placed_vids = []

            for pvid in placed_vids:
                pval = pvid.IntegerValue
                if pval not in view_to_sheets_map:
                    view_to_sheets_map[pval] = []
                view_to_sheets_map[pval].append(sh)

                pv_el = view_by_id.get(pval)
                if pv_el:
                    try:
                        vaid = getattr(pv_el, "AssociatedAssemblyInstanceId", None)
                        if vaid and vaid != DB.ElementId.InvalidElementId and vaid.IntegerValue in asm_name_by_id:
                            an = asm_name_by_id[vaid.IntegerValue]
                            if an not in asm_names_for_sheet:
                                asm_names_for_sheet.append(an)
                    except Exception:
                        pass

            if len(asm_names_for_sheet) == 1:
                sheet_asm_name_map[sh_id_val] = asm_names_for_sheet[0]
            elif len(asm_names_for_sheet) > 1:
                sheet_asm_name_map[sh_id_val] = u", ".join(asm_names_for_sheet[:2]) + (u"..." if len(asm_names_for_sheet) > 2 else u"")
            else:
                sheet_asm_name_map[sh_id_val] = u"—"

        # 3. Quét toàn bộ DB.RevisionCloud trong dự án
        clouds_col = DB.FilteredElementCollector(doc).OfClass(DB.RevisionCloud).WhereElementIsNotElementType().ToElements()
        clouds_by_sheet_id = {}
        orphan_clouds_by_view_id = {}
        all_cloud_infos = []

        for cloud in clouds_col:
            try:
                cid = cloud.Id
                cid_int = cid.IntegerValue
                rev_id = cloud.RevisionId
                rev_id_int = rev_id.IntegerValue if (rev_id and rev_id != DB.ElementId.InvalidElementId) else -1
                rev_info = rev_map.get(rev_id_int)

                owner_vid = cloud.OwnerViewId
                owner_vid_int = owner_vid.IntegerValue if (owner_vid and owner_vid != DB.ElementId.InvalidElementId) else -1
                owner_view = view_by_id.get(owner_vid_int) or (doc.GetElement(owner_vid) if owner_vid_int != -1 else None)

                # Xác định các Sheet chứa Cloud này
                sheet_dict = {}
                if owner_view and isinstance(owner_view, DB.ViewSheet):
                    sheet_dict[owner_view.Id.IntegerValue] = owner_view
                else:
                    for sh in view_to_sheets_map.get(owner_vid_int, []):
                        sheet_dict[sh.Id.IntegerValue] = sh
                    try:
                        if hasattr(cloud, "GetSheetIds"):
                            for sid in cloud.GetSheetIds():
                                sval = sid.IntegerValue
                                if sval not in sheet_dict:
                                    sh_el = view_by_id.get(sval) or doc.GetElement(sid)
                                    if sh_el and isinstance(sh_el, DB.ViewSheet):
                                        sheet_dict[sval] = sh_el
                    except Exception:
                        pass

                host_sheets = sorted(sheet_dict.values(), key=lambda s: getattr(s, "SheetNumber", "") or "")
                first_sheet = host_sheets[0] if host_sheets else None
                is_orphan = (len(host_sheets) == 0)

                # Kiểm tra Cloud có bị ẩn không
                is_hidden = False
                try:
                    if owner_view and cloud.IsHidden(owner_view):
                        is_hidden = True
                except Exception:
                    pass
                if rev_vis_hidden_map.get(rev_id_int, False):
                    is_hidden = True

                # Lấy Mark & Comments
                mark_str = ""
                comm_str = ""
                try:
                    p_m = cloud.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
                    if p_m and p_m.AsString():
                        mark_str = p_m.AsString().strip()
                except Exception:
                    pass
                try:
                    p_c = cloud.get_Parameter(DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
                    if p_c and p_c.AsString():
                        comm_str = p_c.AsString().strip()
                except Exception:
                    pass

                mc_parts = []
                if mark_str:
                    mc_parts.append(u"Mark: {}".format(mark_str))
                if comm_str:
                    mc_parts.append(comm_str)
                mark_comment_str = u" — ".join(mc_parts)

                # Tên View chứa Cloud
                if owner_view:
                    if isinstance(owner_view, DB.ViewSheet):
                        owner_view_label = u"Trực tiếp trên Sheet ({})".format(owner_view.SheetNumber)
                    else:
                        owner_view_label = owner_view.Name
                else:
                    owner_view_label = u"(View không xác định)"

                # Tên Assembly liên quan
                asm_name = u"—"
                if owner_view:
                    try:
                        vaid = getattr(owner_view, "AssociatedAssemblyInstanceId", None)
                        if vaid and vaid != DB.ElementId.InvalidElementId and vaid.IntegerValue in asm_name_by_id:
                            asm_name = asm_name_by_id[vaid.IntegerValue]
                    except Exception:
                        pass
                if (not asm_name or asm_name == u"—") and first_sheet:
                    asm_name = sheet_asm_name_map.get(first_sheet.Id.IntegerValue, u"—")

                if host_sheets:
                    sheet_numbers_str = u", ".join(s.SheetNumber for s in host_sheets)
                    unique_snames = []
                    for s in host_sheets:
                        if s.Name not in unique_snames:
                            unique_snames.append(s.Name)
                    sheet_names_str = u" | ".join(unique_snames)
                else:
                    sheet_numbers_str = u"⚠️ (Chưa lên Sheet)"
                    sheet_names_str = u"View: {}".format(owner_view_label)

                rev_short_label = cls.format_rev_short_label(rev_info, first_sheet)
                rev_full_label = cls.format_rev_full_label(rev_info, first_sheet)
                rev_date = rev_info.get("date", "") if rev_info else ""

                c_info = {
                    "cloud_id": cid,
                    "cloud_id_int": cid_int,
                    "rev_id": rev_id,
                    "rev_id_int": rev_id_int,
                    "rev_info": rev_info,
                    "rev_short_label": rev_short_label,
                    "rev_full_label": rev_full_label,
                    "rev_date": rev_date,
                    "owner_view_id": owner_vid,
                    "owner_view_id_int": owner_vid_int,
                    "owner_view_label": owner_view_label,
                    "sheet_ids": [s.Id for s in host_sheets],
                    "sheet_numbers_str": sheet_numbers_str,
                    "sheet_names_str": sheet_names_str,
                    "asm_name": asm_name,
                    "mark_str": mark_str,
                    "comm_str": comm_str,
                    "mark_comment_str": mark_comment_str,
                    "is_orphan": is_orphan,
                    "is_hidden": is_hidden,
                    "is_on_multi_rev_sheet": False
                }
                all_cloud_infos.append(c_info)

                if host_sheets:
                    for sh in host_sheets:
                        sval = sh.Id.IntegerValue
                        if sval not in clouds_by_sheet_id:
                            clouds_by_sheet_id[sval] = []
                        # Bản sao nhãn Revision theo đúng số thứ tự Revision trên Sheet đó
                        sh_c_info = dict(c_info)
                        sh_c_info["rev_short_label"] = cls.format_rev_short_label(rev_info, sh)
                        sh_c_info["rev_full_label"] = cls.format_rev_full_label(rev_info, sh)
                        clouds_by_sheet_id[sval].append(sh_c_info)
                else:
                    if owner_vid_int not in orphan_clouds_by_view_id:
                        orphan_clouds_by_view_id[owner_vid_int] = []
                    orphan_clouds_by_view_id[owner_vid_int].append(c_info)
            except Exception:
                pass

        # 4. Xây dựng danh sách SheetCloudAuditRow cho toàn bộ Sheet trong dự án
        sheet_audit_rows = []
        multi_rev_sheet_id_ints = set()

        for sh in all_sheets:
            sval = sh.Id.IntegerValue
            sh_clouds = clouds_by_sheet_id.get(sval, [])
            cloud_rev_id_ints = set(c["rev_id_int"] for c in sh_clouds)
            if len(cloud_rev_id_ints) >= 2:
                multi_rev_sheet_id_ints.add(sval)

            # Kiểm tra Revisions on Sheet được tick tay (GetAdditionalRevisionIds) mà không có Cloud
            manual_only_rev_infos = []
            all_rev_infos = []
            try:
                add_rev_ids = [rid.IntegerValue for rid in sh.GetAdditionalRevisionIds()]
            except Exception:
                add_rev_ids = []
            try:
                all_sh_rev_ids = [rid.IntegerValue for rid in sh.GetAllRevisionIds()]
            except Exception:
                all_sh_rev_ids = list(add_rev_ids)

            for rid_int in add_rev_ids:
                if rid_int not in cloud_rev_id_ints:
                    r_base = rev_map.get(rid_int)
                    if r_base:
                        r_copy = dict(r_base)
                        r_copy["short_label"] = cls.format_rev_short_label(r_base, sh)
                        manual_only_rev_infos.append(r_copy)

            for rid_int in all_sh_rev_ids:
                r_base = rev_map.get(rid_int)
                if r_base:
                    r_copy = dict(r_base)
                    r_copy["short_label"] = cls.format_rev_short_label(r_base, sh)
                    all_rev_infos.append(r_copy)

            asm_name = sheet_asm_name_map.get(sval, u"—")
            row = SheetCloudAuditRow(
                sheet=sh,
                asm_name=asm_name,
                cloud_items=sh_clouds,
                manual_only_rev_infos=manual_only_rev_infos,
                all_rev_infos=all_rev_infos,
                is_orphan_bucket=False
            )
            sheet_audit_rows.append(row)

        # Thêm các dòng ảo cho Cloud mồ côi (chưa đặt lên Sheet nào) ở đầu danh sách Sheet Audit để dễ phát hiện
        orphan_bucket_rows = []
        for ovid_int, o_clouds in sorted(orphan_clouds_by_view_id.items(), key=lambda x: x[1][0]["owner_view_label"] if x[1] else ""):
            ov_label = o_clouds[0]["owner_view_label"] if o_clouds else u"Unplaced View"
            asm_n = o_clouds[0]["asm_name"] if o_clouds else u"—"
            o_row = SheetCloudAuditRow(
                sheet=None,
                asm_name=asm_n,
                cloud_items=o_clouds,
                manual_only_rev_infos=[],
                all_rev_infos=[],
                is_orphan_bucket=True,
                orphan_view_name=ov_label
            )
            orphan_bucket_rows.append(o_row)

        sheet_audit_rows = orphan_bucket_rows + sheet_audit_rows

        # 5. Xây dựng danh sách RevisionCloudDetailRow (1 dòng = 1 Cloud)
        for c_info in all_cloud_infos:
            for sid in c_info["sheet_ids"]:
                if sid.IntegerValue in multi_rev_sheet_id_ints:
                    c_info["is_on_multi_rev_sheet"] = True
                    break

        all_cloud_infos.sort(key=lambda c: (0 if c["is_orphan"] else 1, c["sheet_numbers_str"], c["rev_short_label"], c["cloud_id_int"]))
        cloud_detail_rows = [RevisionCloudDetailRow(c_info) for c_info in all_cloud_infos]

        return {
            "sheet_rows": sheet_audit_rows,
            "cloud_rows": cloud_detail_rows,
            "total_sheets": len(all_sheets),
            "sheets_with_cloud": sum(1 for r in sheet_audit_rows if not r.IsOrphanBucket and r.HasClouds),
            "total_clouds": len(cloud_detail_rows),
            "sheets_manual_no_cloud": sum(1 for r in sheet_audit_rows if not r.IsOrphanBucket and r.HasManualNoCloud),
            "orphan_or_hidden_clouds": sum(1 for r in cloud_detail_rows if r.HasOrphanOrHidden)
        }


_CACHE.SheetCloudAuditRow = SheetCloudAuditRow
_CACHE.RevisionCloudDetailRow = RevisionCloudDetailRow
_CACHE.RevisionCloudAuditEngine = RevisionCloudAuditEngine

# --- WPF Modeless Dashboard Window ---
class AssemblyManagerWindow(forms.WPFWindow):
    @staticmethod
    def sanitize_name(raw_name):
        import re
        if not raw_name:
            return "Assembly"
        cleaned = re.sub(r'[\\:\{\}\[\]\|;<>?\´`~*]', '_', raw_name.strip())
        return cleaned if cleaned else "Assembly"

    def __init__(self, xaml_str, all_rows, handler, ext_event, row_cls, project_revisions=None, cloud_audit_data=None, register_data=None):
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

        if cloud_audit_data is None:
            from pyrevit import revit
            self.cloud_audit_data = RevisionCloudAuditEngine.collect_audit_data(revit.doc, self.project_revisions) if revit.doc else {
                "sheet_rows": [], "cloud_rows": [], "total_sheets": 0,
                "sheets_with_cloud": 0, "total_clouds": 0, "sheets_manual_no_cloud": 0, "orphan_or_hidden_clouds": 0
            }
        else:
            self.cloud_audit_data = cloud_audit_data

        self.cloud_sheet_rows = list(self.cloud_audit_data.get("sheet_rows", []))
        self.cloud_detail_rows = list(self.cloud_audit_data.get("cloud_rows", []))
        self.displayed_cloud_rows = []

        if register_data is None:
            from pyrevit import revit
            self.register_data = DRC.collect_drawing_register_data(revit.doc, sort_assembly_by_name=True) if revit.doc else {
                "rows": [], "revisions": [], "groups": [], "total_sheets": 0,
                "normal_sheets": 0, "assembly_sheets": 0, "active_rev_count": 0,
                "proj_name": u"PROJECT", "proj_number": u""
            }
        else:
            self.register_data = register_data

        self.reg_all_rows = list(self.register_data.get("rows", []))
        self.reg_revisions = list(self.register_data.get("revisions", []))
        self.reg_groups = list(self.register_data.get("groups", []))
        self.reg_proj_name = self.register_data.get("proj_name", u"PROJECT")
        self.reg_proj_number = self.register_data.get("proj_number", u"")
        self.reg_displayed_rows = list(self.reg_all_rows)
        self._suppress_reg_filter = False
        
        self.lvAssemblies.ItemsSource = self.displayed_rows

        # Nếu người dùng đã chọn sẵn Assembly hoặc RevisionCloud trong Revit trước khi mở tool
        preselected_cloud = False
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
                    for cr in self.cloud_detail_rows:
                        if cr.cloud_id_int in sel_ids:
                            cr.IsChecked = True
                            preselected_cloud = True
        except Exception:
            pass

        self.update_kpi()
        self.populate_revision_combo()
        
        # Events Tab 1 (Assemblies)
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

        # CheckBox Routed Events on ListView (Tab 1)
        try:
            import System.Windows as Windows
            import System.Windows.Controls.Primitives as Primitives
            cb_handler = Windows.RoutedEventHandler(self.on_checkbox_changed)
            self.lvAssemblies.AddHandler(Primitives.ToggleButton.CheckedEvent, cb_handler)
            self.lvAssemblies.AddHandler(Primitives.ToggleButton.UncheckedEvent, cb_handler)
        except Exception:
            pass

        # Spacebar toggles selection on highlighted items (Tab 1)
        try:
            self.lvAssemblies.KeyDown += self.on_listview_keydown
        except Exception:
            pass

        # Khởi tạo & Gắn Events Tab 2 (Revision Clouds)
        self.init_cloud_tab(preselected_cloud=preselected_cloud)

        # Khởi tạo & Gắn Events Tab 3 (Sổ Bản Vẽ - Drawing Register)
        self.init_register_tab()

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

    def _collect_register_data(self, doc):
        sort_by_name = True
        try:
            chk = getattr(self, "chkRegSortAsmByName", None)
            if chk is not None:
                sort_by_name = bool(chk.IsChecked)
        except Exception:
            pass
        return DRC.collect_drawing_register_data(doc, sort_assembly_by_name=sort_by_name)

    def on_refresh(self, sender, args):
        win_self = self
        def do_refresh(uiapp):
            uidoc = uiapp.ActiveUIDocument
            if not uidoc: return
            doc = uidoc.Document
            new_rows = win_self.row_cls.collect_assembly_rows(doc)
            new_revs = win_self.row_cls.collect_project_revisions(doc)
            new_cloud_data = RevisionCloudAuditEngine.collect_audit_data(doc, new_revs)
            new_reg_data = win_self._collect_register_data(doc)
            win_self.safe_ui_invoke(lambda: win_self.post_refresh_done(new_rows, new_revs, new_cloud_data, new_reg_data))

        self.run_in_revit(do_refresh, "Refresh Assemblies, Revision Clouds and Drawing Register")

    def post_refresh_done(self, new_rows, new_revs=None, new_cloud_data=None, new_reg_data=None):
        prev_checked_ids = set(r.ElementId.IntegerValue for r in self.all_rows if getattr(r, 'IsChecked', False))
        if prev_checked_ids:
            for r in new_rows:
                if r.ElementId.IntegerValue in prev_checked_ids:
                    r.IsChecked = True
        self.all_rows = new_rows
        if new_revs is not None:
            self.project_revisions = new_revs
            self.populate_revision_combo()
        if new_cloud_data is not None:
            self.apply_new_cloud_audit_data(new_cloud_data)
        if new_reg_data is not None:
            self.apply_new_register_data(new_reg_data)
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

            new_reg_data = win_self._collect_register_data(doc)
            win_self.safe_ui_invoke(lambda: (
                win_self.apply_new_register_data(new_reg_data),
                win_self.post_renumber_done(updated_asm_count, updated_sheet_count, updated_view_count)
            ))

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

            new_reg_data = win_self._collect_register_data(doc)
            win_self.safe_ui_invoke(lambda: (
                win_self.apply_new_register_data(new_reg_data),
                win_self.post_issue_done(target_issue, len(tb_plan), updated_count)
            ))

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
            new_reg_data = win_self._collect_register_data(doc)
            win_self.safe_ui_invoke(lambda: (
                win_self.apply_new_register_data(new_reg_data, selected_target_rev_id=new_id),
                win_self.post_create_rev_done(updated_revs, new_id)
            ))

        self.run_in_revit(do_create_rev, "Create Project Revision")

    def post_create_rev_done(self, updated_revs, new_id):
        self.project_revisions = updated_revs
        self.populate_revision_combo(selected_rev_id=new_id)
        self.populate_cloud_revision_combos()
        from pyrevit import forms
        forms.alert(u"Đã tạo thành công Revision mới và chọn sẵn trong danh sách!", title=u"Thành công")

    @staticmethod
    def _set_fallback_revision_params(elem, value):
        import Autodesk.Revit.DB as DB
        candidates = ("Current Revision", "Revision", "REV", "Rev", "Phiên bản")
        for c in candidates:
            try:
                p = elem.LookupParameter(c)
                if p and not p.IsReadOnly and p.StorageType == DB.StorageType.String:
                    p.Set(value)
            except Exception:
                pass

    @classmethod
    def _apply_revision_to_sheet(cls, target_rev, sh, tb_elements=None, rev_num_fallback=""):
        """Assign target_rev to ViewSheet AdditionalRevisionIds & fallback Sheet/TitleBlock params."""
        import Autodesk.Revit.DB as DB
        from System.Collections.Generic import List
        applied = False
        try:
            curr_rev_ids = list(sh.GetAdditionalRevisionIds())
            target_int = DRC.get_id_val(target_rev.Id)
            if not any(DRC.get_id_val(rid) == target_int for rid in curr_rev_ids):
                curr_rev_ids.append(target_rev.Id)
                sh.SetAdditionalRevisionIds(List[DB.ElementId](curr_rev_ids))
            applied = True
        except Exception:
            pass

        sheet_rev_num = ""
        try:
            sheet_rev_num = sh.GetRevisionNumberOnSheet(target_rev.Id)
        except Exception:
            sheet_rev_num = ""
        if not sheet_rev_num:
            sheet_rev_num = rev_num_fallback

        cls._set_fallback_revision_params(sh, sheet_rev_num)
        for tb in (tb_elements or []):
            cls._set_fallback_revision_params(tb, sheet_rev_num)
        return applied, sheet_rev_num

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
                    fresh_tbs = [tb for tb in (doc.GetElement(t_el.Id) for t_el in r.titleblocks) if tb]
                    tbs_by_sheet = {}
                    for tb in fresh_tbs:
                        oid = getattr(tb, "OwnerViewId", None)
                        if oid is not None:
                            tbs_by_sheet.setdefault(DRC.get_id_val(oid), []).append(tb)

                    for s_id in s_ids:
                        sh = doc.GetElement(s_id)
                        if sh and isinstance(sh, DB.ViewSheet):
                            fresh_sheets.append(sh)
                            applied, _ = win_self._apply_revision_to_sheet(
                                target_rev, sh, tbs_by_sheet.get(DRC.get_id_val(s_id), []), rev_num_str
                            )
                            if applied:
                                updated_count += 1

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

            new_reg_data = win_self._collect_register_data(doc)
            win_self.safe_ui_invoke(lambda: (
                win_self.apply_new_register_data(new_reg_data),
                win_self.post_set_revision_done(rev_num_str, len(sheet_plan), updated_count)
            ))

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
        prompt_text = u"Nhập tên Set In cho {} Sheet bản vẽ (thuộc {} Assembly được chọn)\n(Dùng cho lệnh Print Ctrl+P hoặc Export PDF / DWG):".format(
            len(sheet_ids), len(checked_with_sheet)
        )
        self._create_print_set_from_sheet_ids(sheet_ids, default_name, prompt_text)

    def _create_print_set_from_sheet_ids(self, sheet_ids, default_name, prompt_text):
        from pyrevit import forms
        if not sheet_ids:
            forms.alert(u"Không có Sheet hợp lệ nào để tạo Set In.", title=u"Thông báo")
            return

        # Hộp thoại hỏi tên Set In
        set_name = forms.ask_for_string(
            prompt=prompt_text,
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

    # ==========================================================================
    # TAB 2: REVISION CLOUD CONTROL & SHEET AUDIT METHODS
    # ==========================================================================
    def init_cloud_tab(self, preselected_cloud=False):
        try:
            self.populate_cloud_revision_combos()
            if preselected_cloud and hasattr(self, "rbCloudModeDetail"):
                self.rbCloudModeDetail.IsChecked = True
                if hasattr(self, "mainTabControl"):
                    self.mainTabControl.SelectedIndex = 1
            elif not self.all_rows and hasattr(self, "mainTabControl"):
                self.mainTabControl.SelectedIndex = 1

            # Nếu dự án chưa có Cloud nào thì mặc định bộ lọc trạng thái hiển thị Tất cả Sheet để bảng không bị trống
            if self.cloud_audit_data.get("total_clouds", 0) == 0 and hasattr(self, "cboCloudStatusFilter"):
                self.cboCloudStatusFilter.SelectedIndex = 1

            self.update_cloud_kpi()
            self.on_cloud_filter_changed(None, None)

            # Wire Tab 2 Events
            self.rbCloudModeSheet.Checked += self.on_cloud_mode_changed
            self.rbCloudModeDetail.Checked += self.on_cloud_mode_changed
            self.txtCloudSearch.TextChanged += self.on_cloud_filter_changed
            self.cboCloudRevFilter.SelectionChanged += self.on_cloud_filter_changed
            self.cboCloudStatusFilter.SelectionChanged += self.on_cloud_filter_changed

            self.btnCloudSelectAll.Click += self.on_cloud_select_all
            self.btnCloudDeselectAll.Click += self.on_cloud_deselect_all
            self.btnCloudRefresh.Click += self.on_refresh

            self.btnCloudReassignRev.Click += self.on_cloud_reassign_rev
            self.btnCloudRemoveManualRev.Click += self.on_cloud_remove_manual_rev
            self.btnCloudDelete.Click += self.on_cloud_delete

            self.btnCloudExportCsv.Click += self.on_cloud_export_csv
            self.btnCloudCreatePrintSet.Click += self.on_cloud_create_print_set
            self.btnCloudZoomCloud.Click += self.on_cloud_zoom
            self.btnCloudOpenSheet.Click += self.on_cloud_open_sheet
            self.btnCloudClose.Click += self.on_close
            self.lvRevisionClouds.MouseDoubleClick += self.on_cloud_double_click

            import System.Windows as Windows
            import System.Windows.Controls.Primitives as Primitives
            cb_cloud_handler = Windows.RoutedEventHandler(self.on_cloud_checkbox_changed)
            self.lvRevisionClouds.AddHandler(Primitives.ToggleButton.CheckedEvent, cb_cloud_handler)
            self.lvRevisionClouds.AddHandler(Primitives.ToggleButton.UncheckedEvent, cb_cloud_handler)
            self.lvRevisionClouds.KeyDown += self.on_cloud_keydown
        except Exception:
            import traceback
            print(traceback.format_exc())

    def apply_new_cloud_audit_data(self, new_cloud_data):
        prev_sheet_checked = set(
            r.sheet_id.IntegerValue for r in getattr(self, "cloud_sheet_rows", [])
            if getattr(r, "IsChecked", False) and getattr(r, "sheet_id", None)
        )
        prev_cloud_checked = set(
            r.cloud_id_int for r in getattr(self, "cloud_detail_rows", [])
            if getattr(r, "IsChecked", False)
        )

        self.cloud_audit_data = new_cloud_data
        self.cloud_sheet_rows = list(new_cloud_data.get("sheet_rows", []))
        self.cloud_detail_rows = list(new_cloud_data.get("cloud_rows", []))

        for r in self.cloud_sheet_rows:
            if r.sheet_id and r.sheet_id.IntegerValue in prev_sheet_checked:
                r.IsChecked = True
        for r in self.cloud_detail_rows:
            if r.cloud_id_int in prev_cloud_checked:
                r.IsChecked = True

        self.populate_cloud_revision_combos()
        self.update_cloud_kpi()
        self.on_cloud_filter_changed(None, None)

    def populate_cloud_revision_combos(self):
        from System.Windows.Controls import ComboBoxItem
        if not hasattr(self, "cboCloudRevFilter") or not hasattr(self, "cboCloudTargetRevision"):
            return

        # Giữ lại lựa chọn Revision đang lọc hiện tại nếu có
        prev_filter_rev_id = None
        if self.cboCloudRevFilter.SelectedItem and getattr(self.cboCloudRevFilter.SelectedItem, "Tag", None) is not None:
            prev_filter_rev_id = self.cboCloudRevFilter.SelectedItem.Tag

        self.cboCloudRevFilter.Items.Clear()
        all_item = ComboBoxItem()
        all_item.Content = u"Tất cả các đợt Revision"
        all_item.Tag = None
        self.cboCloudRevFilter.Items.Add(all_item)

        self.cboCloudTargetRevision.Items.Clear()
        if not self.project_revisions:
            empty_item = ComboBoxItem()
            empty_item.Content = u"(Dự án chưa có Revision)"
            empty_item.Tag = None
            self.cboCloudTargetRevision.Items.Add(empty_item)
            self.cboCloudTargetRevision.SelectedIndex = 0
            self.cboCloudRevFilter.SelectedIndex = 0
            return

        filter_sel_idx = 0
        for i, rev in enumerate(self.project_revisions):
            r_num = rev["num"]
            r_desc = rev["desc"]
            r_date = rev["date"]
            seq = rev["seq"]

            if r_num and r_num != str(seq):
                label_prefix = u"Rev {} (Seq {:02d})".format(r_num, seq)
            else:
                label_prefix = u"Seq {:02d}".format(seq)

            parts = [label_prefix]
            if r_desc:
                parts.append(r_desc)
            display_text = u" — ".join(parts)
            if r_date:
                display_text += u" ({})".format(r_date)

            f_item = ComboBoxItem()
            f_item.Content = display_text
            f_item.Tag = rev["id"]
            self.cboCloudRevFilter.Items.Add(f_item)
            if prev_filter_rev_id is not None and rev["id"] == prev_filter_rev_id:
                filter_sel_idx = i + 1

            t_item = ComboBoxItem()
            t_item.Content = display_text
            t_item.Tag = rev["elem_id"]
            self.cboCloudTargetRevision.Items.Add(t_item)

        self.cboCloudRevFilter.SelectedIndex = filter_sel_idx
        self.cboCloudTargetRevision.SelectedIndex = len(self.project_revisions) - 1

    def get_active_cloud_source_rows(self):
        is_detail = bool(getattr(self, "rbCloudModeDetail", None) and self.rbCloudModeDetail.IsChecked)
        return self.cloud_detail_rows if is_detail else self.cloud_sheet_rows

    def get_selected_filter_rev_id_int(self):
        if hasattr(self, "cboCloudRevFilter") and self.cboCloudRevFilter.SelectedItem:
            return getattr(self.cboCloudRevFilter.SelectedItem, "Tag", None)
        return None

    def update_cloud_kpi(self):
        try:
            data = self.cloud_audit_data or {}
            if hasattr(self, "lblCloudKpiTotalSheets") and self.lblCloudKpiTotalSheets:
                self.lblCloudKpiTotalSheets.Text = str(data.get("total_sheets", 0))
            if hasattr(self, "lblCloudKpiSheetsWithCloud") and self.lblCloudKpiSheetsWithCloud:
                self.lblCloudKpiSheetsWithCloud.Text = str(data.get("sheets_with_cloud", 0))
            if hasattr(self, "lblCloudKpiTotalClouds") and self.lblCloudKpiTotalClouds:
                self.lblCloudKpiTotalClouds.Text = str(data.get("total_clouds", 0))
            if hasattr(self, "lblCloudKpiManualNoCloud") and self.lblCloudKpiManualNoCloud:
                self.lblCloudKpiManualNoCloud.Text = str(data.get("sheets_manual_no_cloud", 0))
            if hasattr(self, "lblCloudKpiOrphanHidden") and self.lblCloudKpiOrphanHidden:
                self.lblCloudKpiOrphanHidden.Text = str(data.get("orphan_or_hidden_clouds", 0))
            self.update_cloud_checked_count()
        except Exception:
            pass

    def update_cloud_checked_count(self):
        try:
            src_rows = self.get_active_cloud_source_rows()
            total_checked = sum(1 for r in src_rows if getattr(r, "IsChecked", False))
            disp_checked = sum(1 for r in self.displayed_cloud_rows if getattr(r, "IsChecked", False))
            disp_total = len(self.displayed_cloud_rows)

            if hasattr(self, "lblCloudKpiChecked") and self.lblCloudKpiChecked:
                self.lblCloudKpiChecked.Text = str(total_checked)
            if hasattr(self, "lblCloudSelectedCount") and self.lblCloudSelectedCount:
                self.lblCloudSelectedCount.Text = "{} / {}".format(disp_checked, disp_total)
        except Exception:
            pass

    def on_cloud_mode_changed(self, sender, args):
        if not hasattr(self, "lvRevisionClouds"):
            return
        self.on_cloud_filter_changed(None, None)

    def on_cloud_filter_changed(self, sender, args):
        if not hasattr(self, "lvRevisionClouds"):
            return
        search_q = self.txtCloudSearch.Text.strip().lower() if hasattr(self, "txtCloudSearch") and self.txtCloudSearch.Text else ""
        rev_id_filter = self.get_selected_filter_rev_id_int()
        status_mode = self.cboCloudStatusFilter.SelectedIndex if hasattr(self, "cboCloudStatusFilter") else 0

        src_rows = self.get_active_cloud_source_rows()
        filtered = []

        for r in src_rows:
            # 1. Lọc theo từ khóa tìm kiếm
            if search_q:
                matches_q = (
                    search_q in r.SheetNumber.lower() or
                    search_q in r.SheetName.lower() or
                    search_q in r.AssemblyName.lower() or
                    search_q in r.CloudCountDisplay.lower() or
                    search_q in r.CloudRevisionsDisplay.lower() or
                    search_q in r.ManualRevisionsDisplay.lower() or
                    search_q in r.OwnerViewsDisplay.lower() or
                    search_q in r.CommentsAndMarkDisplay.lower() or
                    search_q in r.AuditStatusText.lower()
                )
                if not matches_q:
                    continue

            # 2. Lọc theo đợt Revision cụ thể
            if rev_id_filter is not None:
                if not r.MatchesRevId(rev_id_filter):
                    continue

            # 3. Lọc theo trạng thái kiểm soát
            # 0: Có đám mây Revision Cloud
            # 1: Tất cả (Bao gồm Sheet không Cloud)
            # 2: Tick Rev trên Sheet nhưng KHÔNG có Cloud
            # 3: Có từ 2 đợt Revision Cloud trở lên
            # 4: Cloud mồ côi (Chưa lên Sheet) / Đang bị Ẩn
            # 5: Chỉ các Sheet / Cloud thuộc Assembly
            # 6: Sheet chưa có Cloud & chưa có Revision
            if status_mode == 0:
                if not r.HasClouds:
                    continue
            elif status_mode == 2:
                if not r.HasManualNoCloud:
                    continue
            elif status_mode == 3:
                if not r.IsMultiRevCloud:
                    continue
            elif status_mode == 4:
                if not r.HasOrphanOrHidden:
                    continue
            elif status_mode == 5:
                if not r.IsAssemblyRelated:
                    continue
            elif status_mode == 6:
                if not r.HasNoCloudAndNoRev:
                    continue

            filtered.append(r)

        self.displayed_cloud_rows = filtered
        self.lvRevisionClouds.ItemsSource = self.displayed_cloud_rows
        self.lvRevisionClouds.Items.Refresh()
        self.update_cloud_checked_count()

    def on_cloud_select_all(self, sender, args):
        for r in self.displayed_cloud_rows:
            r.IsChecked = True
        self.lvRevisionClouds.Items.Refresh()
        self.update_cloud_checked_count()

    def on_cloud_deselect_all(self, sender, args):
        for r in self.displayed_cloud_rows:
            r.IsChecked = False
        self.lvRevisionClouds.Items.Refresh()
        self.update_cloud_checked_count()

    def on_cloud_checkbox_changed(self, sender, args):
        try:
            cb = getattr(args, "Source", None)
            if cb and hasattr(cb, "DataContext") and hasattr(cb, "IsChecked"):
                row = cb.DataContext
                if row and hasattr(row, "IsChecked"):
                    row.IsChecked = bool(cb.IsChecked)
        except Exception:
            pass
        self.update_cloud_checked_count()

    def on_cloud_keydown(self, sender, args):
        try:
            import System.Windows.Input as Input
            if args.Key == Input.Key.Space:
                sel_items = list(self.lvRevisionClouds.SelectedItems)
                if sel_items:
                    first_state = getattr(sel_items[0], "IsChecked", False)
                    new_state = not first_state
                    for item in sel_items:
                        item.IsChecked = new_state
                    self.lvRevisionClouds.Items.Refresh()
                    self.update_cloud_checked_count()
                    args.Handled = True
        except Exception:
            pass

    def _get_active_cloud_selection_rows(self):
        checked = [r for r in self.displayed_cloud_rows if getattr(r, "IsChecked", False)]
        if not checked and self.lvRevisionClouds.SelectedItem:
            checked = [self.lvRevisionClouds.SelectedItem]
        return checked

    def on_cloud_double_click(self, sender, args):
        if not self.lvRevisionClouds.SelectedItem:
            return
        self._zoom_to_cloud_rows([self.lvRevisionClouds.SelectedItem])

    def on_cloud_zoom(self, sender, args):
        from pyrevit import forms
        rows = self._get_active_cloud_selection_rows()
        if not rows:
            forms.alert(u"Vui lòng tích chọn hoặc nhấp chọn 1 dòng trong bảng để Mở View & Zoom tới Cloud.", title=u"Thông báo")
            return
        self._zoom_to_cloud_rows(rows)

    def _zoom_to_cloud_rows(self, rows):
        from pyrevit import forms
        rev_filter = self.get_selected_filter_rev_id_int()
        first_row = rows[0]
        owner_vid, sheet_id, _ = first_row.GetZoomTarget(rev_filter)

        # Gom tất cả Cloud IDs cùng thuộc owner_vid từ các dòng đang chọn để highlight một lượt
        all_cids = []
        for r in rows:
            for cid in r.GetTargetCloudIds(rev_filter):
                if cid not in all_cids:
                    all_cids.append(cid)

        if not owner_vid and not sheet_id:
            forms.alert(u"Dòng được chọn không có View hoặc Sheet hợp lệ để mở.", title=u"Thông báo")
            return

        def do_zoom(uiapp):
            import Autodesk.Revit.DB as DB
            from System.Collections.Generic import List
            uidoc = uiapp.ActiveUIDocument
            if not uidoc:
                return
            doc = uidoc.Document

            # Nếu có cả Sheet và View con, mở Sheet trước rồi mở View chứa Cloud để kỹ sư thấy ngay tab Sheet kế bên
            if sheet_id and owner_vid and sheet_id != owner_vid:
                try:
                    sh_el = doc.GetElement(sheet_id)
                    if sh_el and isinstance(sh_el, DB.ViewSheet):
                        uidoc.ActiveView = sh_el
                except Exception:
                    pass

            target_view = doc.GetElement(owner_vid) if owner_vid else (doc.GetElement(sheet_id) if sheet_id else None)
            if target_view and isinstance(target_view, DB.View):
                try:
                    uidoc.ActiveView = target_view
                except Exception:
                    pass

            if all_cids:
                valid_cids = [cid for cid in all_cids if doc.GetElement(cid) is not None]
                if valid_cids:
                    id_list = List[DB.ElementId](valid_cids)
                    try:
                        uidoc.Selection.SetElementIds(id_list)
                    except Exception:
                        pass
                    try:
                        # Chỉ gọi ShowElements cho các Cloud nằm trên cùng target_view để tránh Revit tự nhảy sang view khác
                        same_view_cids = [
                            cid for cid in valid_cids
                            if target_view and getattr(doc.GetElement(cid), "OwnerViewId", None) == target_view.Id
                        ]
                        show_list = List[DB.ElementId](same_view_cids or valid_cids[:1])
                        uidoc.ShowElements(show_list)
                    except Exception:
                        pass

        self.run_in_revit(do_zoom, "Open View and Zoom to Revision Cloud")

    def on_cloud_open_sheet(self, sender, args):
        from pyrevit import forms
        rows = self._get_active_cloud_selection_rows()
        if not rows:
            forms.alert(u"Vui lòng tích chọn hoặc nhấp chọn ít nhất 1 dòng để mở Sheet.", title=u"Thông báo")
            return

        sheet_ids = []
        for r in rows:
            for sid in r.GetTargetSheetIds():
                if sid and sid not in sheet_ids:
                    sheet_ids.append(sid)

        if not sheet_ids:
            forms.alert(u"Các dòng đang chọn là Cloud nằm ở View chưa đặt lên Sheet nào.\nBạn hãy bấm '🔍 Mở View & Zoom Cloud' để mở trực tiếp View chứa Cloud đó.", title=u"Chưa có Sheet")
            return

        if len(sheet_ids) > 10:
            confirm = forms.alert(
                u"Bạn đang chọn mở {} Sheet cùng lúc trong Revit.\nBạn có muốn tiếp tục?".format(len(sheet_ids)),
                title=u"Xác nhận mở nhiều Sheet",
                yes=True, no=True
            )
            if not confirm:
                return

        self._open_sheets_in_revit(sheet_ids)

    def on_cloud_reassign_rev(self, sender, args):
        from pyrevit import forms
        sel_item = self.cboCloudTargetRevision.SelectedItem if hasattr(self, "cboCloudTargetRevision") else None
        if not sel_item or not getattr(sel_item, "Tag", None):
            forms.alert(u"Vui lòng chọn một đợt Revision đích hợp lệ trong danh sách.", title=u"Thông báo")
            return

        target_rev_id = sel_item.Tag
        target_rev_label = getattr(sel_item, "Content", "Revision")

        rows = [r for r in self.displayed_cloud_rows if getattr(r, "IsChecked", False)]
        if not rows:
            forms.alert(u"Vui lòng tích chọn (checkbox) ít nhất 1 dòng có đám mây Cloud để đổi đợt Revision.", title=u"Thông báo")
            return

        rev_filter = self.get_selected_filter_rev_id_int()
        cloud_ids = []
        for r in rows:
            for cid in r.GetTargetCloudIds(rev_filter):
                if cid not in cloud_ids:
                    cloud_ids.append(cid)

        if not cloud_ids:
            forms.alert(u"Các dòng được chọn không có đám mây Revision Cloud nào để đổi Revision.", title=u"Không có Cloud")
            return

        confirm = forms.alert(
            u"Bạn có chắc chắn muốn chuyển {} đám mây Revision Cloud đang chọn sang đợt:\n'{}' không?".format(
                len(cloud_ids), target_rev_label
            ),
            title=u"Xác nhận đổi Revision cho Cloud",
            yes=True, no=True
        )
        if not confirm:
            return

        win_self = self
        def do_reassign_cloud_rev(uiapp):
            import Autodesk.Revit.DB as DB
            uidoc = uiapp.ActiveUIDocument
            if not uidoc:
                return
            doc = uidoc.Document

            t = DB.Transaction(doc, "Batch Reassign Revision Clouds")
            updated_cnt = 0
            try:
                t.Start()
                for cid in cloud_ids:
                    cl = doc.GetElement(cid)
                    if cl and isinstance(cl, DB.RevisionCloud):
                        try:
                            cl.RevisionId = target_rev_id
                            updated_cnt += 1
                        except Exception:
                            pass
                doc.Regenerate()
                t.Commit()
                uidoc.RefreshActiveView()
            except Exception as ex:
                if t.HasStarted() and not t.HasEnded():
                    t.RollBack()
                raise ex

            new_rows = win_self.row_cls.collect_assembly_rows(doc)
            new_revs = win_self.row_cls.collect_project_revisions(doc)
            new_cloud_data = RevisionCloudAuditEngine.collect_audit_data(doc, new_revs)
            new_reg_data = win_self._collect_register_data(doc)
            win_self.safe_ui_invoke(lambda: (
                win_self.apply_new_register_data(new_reg_data),
                win_self.post_cloud_mutation_done(
                    new_rows, new_revs, new_cloud_data,
                    u"Đã chuyển thành công {} đám mây Revision Cloud sang '{}'!".format(updated_cnt, target_rev_label)
                )
            ))

        self.run_in_revit(do_reassign_cloud_rev, "Batch Reassign Revision Clouds")

    def on_cloud_remove_manual_rev(self, sender, args):
        from pyrevit import forms
        checked = [r for r in self.displayed_cloud_rows if getattr(r, "IsChecked", False)]
        if not checked:
            forms.alert(
                u"Vui lòng tích chọn các Sheet cần gỡ bỏ Revision tick tay thừa (những đợt Revision không có đám mây Cloud trên Sheet).",
                title=u"Thông báo"
            )
            return

        # Thu thập các Sheet có manual_rev_ids từ các dòng được chọn
        target_sheet_ids = []
        for r in checked:
            if getattr(r, "IsSheetMode", False) and getattr(r, "HasManualNoCloud", False) and r.sheet_id:
                if r.sheet_id not in target_sheet_ids:
                    target_sheet_ids.append(r.sheet_id)

        if not target_sheet_ids:
            forms.alert(
                u"Các dòng đang chọn không có đợt Revision tick tay thừa nào (hoặc bạn đang ở chế độ Từng Cloud — hãy chuyển sang chế độ '📑 Theo Sheet' để gỡ Rev tick tay).",
                title=u"Không có Rev tick tay thừa"
            )
            return

        confirm = forms.alert(
            u"Bạn có muốn tự động gỡ bỏ các đợt Revision được tick thủ công (nhưng KHÔNG có đám mây Cloud nào) trên {} Sheet đang chọn không?\n\n"
            u"(Các Revision có đám mây Cloud thật trên Sheet vẫn được giữ nguyên 100%)".format(len(target_sheet_ids)),
            title=u"Xác nhận gỡ Revision tick tay không có Cloud",
            yes=True, no=True
        )
        if not confirm:
            return

        win_self = self
        def do_clean_manual_revs(uiapp):
            import Autodesk.Revit.DB as DB
            from System.Collections.Generic import List
            uidoc = uiapp.ActiveUIDocument
            if not uidoc:
                return
            doc = uidoc.Document

            # Map các Revision thực sự có Cloud trên từng Sheet
            all_clouds = DB.FilteredElementCollector(doc).OfClass(DB.RevisionCloud).WhereElementIsNotElementType().ToElements()
            cloud_revs_by_sheet = {}
            for cl in all_clouds:
                try:
                    rid = cl.RevisionId
                    if not rid or rid == DB.ElementId.InvalidElementId:
                        continue
                    for sid in cl.GetSheetIds():
                        sval = sid.IntegerValue
                        if sval not in cloud_revs_by_sheet:
                            cloud_revs_by_sheet[sval] = set()
                        cloud_revs_by_sheet[sval].add(rid.IntegerValue)
                except Exception:
                    pass

            t = DB.Transaction(doc, "Clean Up Manual Revisions Without Clouds")
            cleaned_sheets = 0
            try:
                t.Start()
                for sid in target_sheet_ids:
                    sh = doc.GetElement(sid)
                    if sh and isinstance(sh, DB.ViewSheet):
                        cloud_rids = cloud_revs_by_sheet.get(sid.IntegerValue, set())
                        curr_add = list(sh.GetAdditionalRevisionIds())
                        kept_add = [r_id for r_id in curr_add if r_id.IntegerValue in cloud_rids]
                        if len(kept_add) != len(curr_add):
                            sh.SetAdditionalRevisionIds(List[DB.ElementId](kept_add))
                            cleaned_sheets += 1
                doc.Regenerate()
                t.Commit()
                uidoc.RefreshActiveView()
            except Exception as ex:
                if t.HasStarted() and not t.HasEnded():
                    t.RollBack()
                raise ex

            new_rows = win_self.row_cls.collect_assembly_rows(doc)
            new_revs = win_self.row_cls.collect_project_revisions(doc)
            new_cloud_data = RevisionCloudAuditEngine.collect_audit_data(doc, new_revs)
            new_reg_data = win_self._collect_register_data(doc)
            win_self.safe_ui_invoke(lambda: (
                win_self.apply_new_register_data(new_reg_data),
                win_self.post_cloud_mutation_done(
                    new_rows, new_revs, new_cloud_data,
                    u"Đã dọn sạch các đợt Revision tick tay không có Cloud trên {} Sheet!".format(cleaned_sheets)
                )
            ))

        self.run_in_revit(do_clean_manual_revs, "Clean Up Manual Revisions Without Clouds")

    def on_cloud_delete(self, sender, args):
        from pyrevit import forms
        rows = [r for r in self.displayed_cloud_rows if getattr(r, "IsChecked", False)]
        if not rows:
            forms.alert(u"Vui lòng tích chọn (checkbox) ít nhất 1 dòng có đám mây Cloud để xóa.", title=u"Thông báo")
            return

        rev_filter = self.get_selected_filter_rev_id_int()
        cloud_ids = []
        for r in rows:
            for cid in r.GetTargetCloudIds(rev_filter):
                if cid not in cloud_ids:
                    cloud_ids.append(cid)

        if not cloud_ids:
            forms.alert(u"Các dòng đang chọn không có đám mây Revision Cloud nào để xóa.", title=u"Không có Cloud")
            return

        confirm = forms.alert(
            u"⚠️ CẢNH BÁO: Bạn có chắc chắn muốn XÓA {} đám mây Revision Cloud đang chọn khỏi dự án Revit không?".format(len(cloud_ids)),
            title=u"Xác nhận xóa Revision Cloud",
            yes=True, no=True
        )
        if not confirm:
            return

        win_self = self
        def do_delete_clouds(uiapp):
            import Autodesk.Revit.DB as DB
            uidoc = uiapp.ActiveUIDocument
            if not uidoc:
                return
            doc = uidoc.Document

            t = DB.Transaction(doc, "Batch Delete Revision Clouds")
            deleted_cnt = 0
            try:
                t.Start()
                for cid in cloud_ids:
                    try:
                        if doc.GetElement(cid) is not None:
                            doc.Delete(cid)
                            deleted_cnt += 1
                    except Exception:
                        pass
                doc.Regenerate()
                t.Commit()
                uidoc.RefreshActiveView()
            except Exception as ex:
                if t.HasStarted() and not t.HasEnded():
                    t.RollBack()
                raise ex

            new_rows = win_self.row_cls.collect_assembly_rows(doc)
            new_revs = win_self.row_cls.collect_project_revisions(doc)
            new_cloud_data = RevisionCloudAuditEngine.collect_audit_data(doc, new_revs)
            new_reg_data = win_self._collect_register_data(doc)
            win_self.safe_ui_invoke(lambda: (
                win_self.apply_new_register_data(new_reg_data),
                win_self.post_cloud_mutation_done(
                    new_rows, new_revs, new_cloud_data,
                    u"Đã xóa thành công {} đám mây Revision Cloud!".format(deleted_cnt)
                )
            ))

        self.run_in_revit(do_delete_clouds, "Batch Delete Revision Clouds")

    def post_cloud_mutation_done(self, new_rows, new_revs, new_cloud_data, alert_msg):
        from pyrevit import forms
        self.post_refresh_done(new_rows, new_revs, new_cloud_data)
        if alert_msg:
            forms.alert(alert_msg, title=u"Thành công")

    def on_cloud_create_print_set(self, sender, args):
        from pyrevit import forms
        import datetime

        rows = self._get_active_cloud_selection_rows()
        sheet_ids = []
        for r in rows:
            for sid in r.GetTargetSheetIds():
                if sid and sid not in sheet_ids:
                    sheet_ids.append(sid)

        if not sheet_ids:
            forms.alert(u"Vui lòng tích chọn ít nhất 1 dòng có Sheet hợp lệ để tạo Set In.", title=u"Thông báo")
            return

        rev_filter = self.get_selected_filter_rev_id_int()
        rev_tag = "CLOUD_SHEETS"
        if rev_filter is not None:
            for rev in self.project_revisions:
                if rev["id"] == rev_filter:
                    rev_tag = "REV_SEQ{:02d}".format(rev["seq"])
                    break

        today_str = datetime.datetime.now().strftime("%Y-%m-%d")
        default_name = "HT_{}_{}".format(rev_tag, today_str)

        set_name = forms.ask_for_string(
            prompt=u"Nhập tên Set In cho {} Sheet bản vẽ có Revision Cloud được chọn\n(Dùng cho lệnh Print Ctrl+P hoặc Export PDF / DWG):".format(
                len(sheet_ids)
            ),
            default=default_name,
            title=u"Tạo Set In Theo Revision Cloud"
        )
        if not set_name or not set_name.strip():
            return

        set_name = self.sanitize_name(set_name.strip())
        win_self = self

        def do_create_cloud_set(uiapp):
            import Autodesk.Revit.DB as DB
            from pyrevit import forms
            uidoc = uiapp.ActiveUIDocument
            if not uidoc:
                return
            doc = uidoc.Document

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

            t = DB.Transaction(doc, "Create Cloud ViewSheetSet: " + set_name)
            try:
                t.Start()
                if existing_set is not None:
                    try:
                        doc.Delete(existing_set.Id)
                        doc.Regenerate()
                    except Exception:
                        pass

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

        self.run_in_revit(do_create_cloud_set, "Create Cloud ViewSheetSet")

    def on_cloud_export_csv(self, sender, args):
        from pyrevit import forms
        import datetime

        rows_to_export = [r for r in self.displayed_cloud_rows if getattr(r, "IsChecked", False)]
        if not rows_to_export:
            rows_to_export = list(self.displayed_cloud_rows)

        if not rows_to_export:
            forms.alert(u"Không có dữ liệu nào trong bảng để xuất báo cáo.", title=u"Bảng trống")
            return

        is_detail = bool(getattr(self, "rbCloudModeDetail", None) and self.rbCloudModeDetail.IsChecked)
        mode_tag = "CloudDetail" if is_detail else "SheetAudit"
        default_fname = "RevisionCloud_{}_{}.csv".format(mode_tag, datetime.datetime.now().strftime("%Y%m%d_%H%M"))

        save_path = forms.save_file(
            file_ext="csv",
            files_filter="CSV Excel UTF-8 (*.csv)|*.csv",
            default_name=default_fname
        )
        if not save_path:
            return

        def csv_esc(val):
            s = (val or u"").replace(u'"', u'""')
            return u'"{}"'.format(s)

        try:
            with codecs.open(save_path, "w", "utf-8-sig") as f:
                headers = [
                    u"Sheet Number",
                    u"Tên Sheet",
                    u"Assembly",
                    u"Số Cloud / Cloud ID",
                    u"Revision (Từ Cloud)",
                    u"Rev Tick Tay / Ngày",
                    u"Vị Trí Cloud (Owner View)",
                    u"Mark / Comments",
                    u"Trạng Thái Kiểm Soát"
                ]
                f.write(u",".join(csv_esc(h) for h in headers) + u"\r\n")
                for r in rows_to_export:
                    cols = [
                        r.SheetNumber,
                        r.SheetName,
                        r.AssemblyName,
                        r.CloudCountDisplay,
                        r.CloudRevisionsDisplay,
                        r.ManualRevisionsDisplay,
                        r.OwnerViewsDisplay,
                        r.CommentsAndMarkDisplay,
                        r.AuditStatusText
                    ]
                    f.write(u",".join(csv_esc(c) for c in cols) + u"\r\n")

            forms.alert(
                u"Đã xuất thành công báo cáo {} dòng kiểm soát Revision Cloud ra file:\n{}".format(
                    len(rows_to_export), save_path
                ),
                title=u"Xuất Báo Cáo Thành Công"
            )
        except Exception as ex:
            forms.alert(u"Lỗi khi ghi file CSV:\n{}".format(ex), title=u"Lỗi Xuất File")

    # ==========================================================================
    # TAB 3: SỔ BẢN VẼ (DRAWING REGISTER) CONTROLLERS & EVENTS
    # ==========================================================================

    def init_register_tab(self):
        if not hasattr(self, "lvDrawingRegister") or self.lvDrawingRegister is None:
            return

        self.txtRegSearch.TextChanged += self.on_reg_filter_changed
        self.cboRegKindFilter.SelectionChanged += self.on_reg_filter_changed
        self.cboRegGroupFilter.SelectionChanged += self.on_reg_filter_changed
        self.cboRegIssueFilter.SelectionChanged += self.on_reg_filter_changed
        self.cboRegRevFilter.SelectionChanged += self.on_reg_filter_changed
        self.chkRegSortAsmByName.Checked += self.on_reg_filter_changed
        self.chkRegSortAsmByName.Unchecked += self.on_reg_filter_changed
        if hasattr(self, "chkRegOnlyChecked") and self.chkRegOnlyChecked is not None:
            self.chkRegOnlyChecked.Checked += self.on_reg_filter_changed
            self.chkRegOnlyChecked.Unchecked += self.on_reg_filter_changed

        self.btnRegSelectAll.Click += self.on_reg_select_all
        self.btnRegDeselectAll.Click += self.on_reg_deselect_all
        self.btnRegRefresh.Click += self.on_refresh

        if hasattr(self, "btnRegAddRevision") and self.btnRegAddRevision is not None:
            self.btnRegAddRevision.Click += self.on_add_new_revision
        if hasattr(self, "btnRegSetRevision") and self.btnRegSetRevision is not None:
            self.btnRegSetRevision.Click += self.on_reg_set_revision
        if hasattr(self, "btnRegRemoveRevision") and self.btnRegRemoveRevision is not None:
            self.btnRegRemoveRevision.Click += self.on_reg_remove_revision

        self.btnRegExportExcel.Click += self.on_reg_export_excel
        self.btnRegExportCsv.Click += self.on_reg_export_csv
        self.btnRegCreatePrintSet.Click += self.on_reg_create_print_set
        self.btnRegOpenSheet.Click += self.on_reg_open_sheet
        self.btnRegClose.Click += self.on_close

        self.lvDrawingRegister.PreviewKeyDown += self.on_reg_keydown
        self.lvDrawingRegister.MouseDoubleClick += self.on_reg_double_click

        self._reg_refresh_pending = False
        try:
            import System.Windows as SW
            import System.Windows.Controls as Controls
            import System.Windows.Controls.Primitives as Primitives
            # Use ButtonBase.ClickEvent (user clicks only) instead of CheckedEvent/UncheckedEvent,
            # which also fire during WPF binding & ListView container regeneration and can loop.
            self.lvDrawingRegister.AddHandler(
                Primitives.ButtonBase.ClickEvent,
                SW.RoutedEventHandler(self.on_reg_checkbox_changed)
            )
        except Exception:
            pass

        self.populate_register_combos()
        self.on_reg_filter_changed(None, None)
        self.update_register_kpi()

    def apply_new_register_data(self, reg_data, selected_target_rev_id=None):
        if not reg_data:
            return
        prev_checked = set(
            r.sheet_id_int for r in self.reg_all_rows if getattr(r, "IsChecked", False)
        )
        self.register_data = reg_data
        self.reg_all_rows = list(reg_data.get("rows", []))
        self.reg_revisions = list(reg_data.get("revisions", []))
        self.reg_groups = list(reg_data.get("groups", []))
        self.reg_proj_name = reg_data.get("proj_name", u"PROJECT")
        self.reg_proj_number = reg_data.get("proj_number", u"")

        if prev_checked:
            for r in self.reg_all_rows:
                if r.sheet_id_int in prev_checked:
                    r.IsChecked = True

        self.populate_register_combos(selected_target_rev_id=selected_target_rev_id)
        self.on_reg_filter_changed(None, None)
        self.update_register_kpi()

    def populate_register_combos(self, selected_target_rev_id=None):
        import System.Windows.Controls as Controls
        self._suppress_reg_filter = True
        try:
            prev_grp = None
            if hasattr(self, "cboRegGroupFilter") and self.cboRegGroupFilter.SelectedItem is not None:
                prev_grp = getattr(self.cboRegGroupFilter.SelectedItem, "Tag", None)

            self.cboRegGroupFilter.Items.Clear()
            all_grp_item = Controls.ComboBoxItem()
            all_grp_item.Content = u"Tất cả Nhóm / Tầng"
            all_grp_item.Tag = None
            self.cboRegGroupFilter.Items.Add(all_grp_item)
            sel_grp_idx = 0
            for idx, grp in enumerate(self.reg_groups):
                it = Controls.ComboBoxItem()
                it.Content = grp
                it.Tag = grp
                self.cboRegGroupFilter.Items.Add(it)
                if prev_grp and grp == prev_grp:
                    sel_grp_idx = idx + 1
            self.cboRegGroupFilter.SelectedIndex = sel_grp_idx

            prev_rev_id = None
            if hasattr(self, "cboRegRevFilter") and self.cboRegRevFilter.SelectedItem is not None:
                prev_rev_id = getattr(self.cboRegRevFilter.SelectedItem, "Tag", None)

            revs_desc = sorted(self.reg_revisions, key=lambda x: x.get("seq", 0), reverse=True)

            self.cboRegRevFilter.Items.Clear()
            all_rev_item = Controls.ComboBoxItem()
            all_rev_item.Content = u"Tất cả đợt Revision"
            all_rev_item.Tag = None
            self.cboRegRevFilter.Items.Add(all_rev_item)
            sel_rev_idx = 0
            add_idx = 1
            for rev in revs_desc:
                it = Controls.ComboBoxItem()
                it.Content = rev.get("combo_label") or u"Seq {:02d}".format(rev.get("seq", 0))
                it.Tag = rev.get("id_int")
                self.cboRegRevFilter.Items.Add(it)
                if prev_rev_id is not None and rev.get("id_int") == prev_rev_id:
                    sel_rev_idx = add_idx
                add_idx += 1
            self.cboRegRevFilter.SelectedIndex = sel_rev_idx

            # Target Revision ComboBox (for batch Assign / Remove on checked sheets)
            if hasattr(self, "cboRegTargetRevision") and self.cboRegTargetRevision is not None:
                keep_rev_int = None
                if selected_target_rev_id is not None:
                    keep_rev_int = DRC.get_id_val(selected_target_rev_id)
                elif self.cboRegTargetRevision.SelectedItem is not None:
                    prev_tag = getattr(self.cboRegTargetRevision.SelectedItem, "Tag", None)
                    if prev_tag is not None:
                        keep_rev_int = DRC.get_id_val(prev_tag)

                self.cboRegTargetRevision.Items.Clear()
                if not revs_desc:
                    empty_it = Controls.ComboBoxItem()
                    empty_it.Content = u"(Dự án chưa có Revision)"
                    empty_it.Tag = None
                    self.cboRegTargetRevision.Items.Add(empty_it)
                    self.cboRegTargetRevision.SelectedIndex = 0
                else:
                    target_sel_idx = 0
                    for idx, rev in enumerate(revs_desc):
                        parts = [u"Seq {:02d}".format(rev.get("seq", 0))]
                        desc = (rev.get("desc") or u"").strip()
                        if desc:
                            parts.append(desc)
                        lbl = u" — ".join(parts)
                        dt = (rev.get("date_raw") or u"").strip()
                        if dt:
                            lbl += u" ({})".format(dt)
                        it = Controls.ComboBoxItem()
                        it.Content = lbl
                        it.Tag = rev.get("id")
                        self.cboRegTargetRevision.Items.Add(it)
                        if keep_rev_int is not None and rev.get("id_int") == keep_rev_int:
                            target_sel_idx = idx
                    self.cboRegTargetRevision.SelectedIndex = target_sel_idx
        finally:
            self._suppress_reg_filter = False

    def update_register_kpi(self):
        try:
            self.lblRegKpiTotal.Text = str(self.register_data.get("total_sheets", len(self.reg_all_rows)))
            self.lblRegKpiNormal.Text = str(self.register_data.get("normal_sheets", 0))
            self.lblRegKpiAsm.Text = str(self.register_data.get("assembly_sheets", 0))
            self.lblRegKpiRevCount.Text = str(self.register_data.get("active_rev_count", 0))
        except Exception:
            pass
        self.update_register_checked_count()

    def update_register_checked_count(self):
        try:
            total_checked = sum(1 for r in self.reg_all_rows if getattr(r, "IsChecked", False))
            disp_checked = sum(1 for r in self.reg_displayed_rows if getattr(r, "IsChecked", False))
            disp_total = len(self.reg_displayed_rows)
            if hasattr(self, "lblRegKpiChecked") and self.lblRegKpiChecked:
                self.lblRegKpiChecked.Text = str(total_checked)
            if hasattr(self, "lblRegSelectedCount") and self.lblRegSelectedCount:
                self.lblRegSelectedCount.Text = u"{} / {}".format(disp_checked, disp_total)
        except Exception:
            pass

    def on_reg_filter_changed(self, sender, args):
        if getattr(self, "_suppress_reg_filter", False):
            return

        q = self.txtRegSearch.Text if hasattr(self, "txtRegSearch") else u""
        kind_idx = self.cboRegKindFilter.SelectedIndex if hasattr(self, "cboRegKindFilter") else 0
        kind_map = {0: "all", 1: "normal", 2: "assembly"}
        kind_filter = kind_map.get(kind_idx, "all")

        grp_filter = None
        if hasattr(self, "cboRegGroupFilter") and self.cboRegGroupFilter.SelectedItem is not None:
            grp_filter = getattr(self.cboRegGroupFilter.SelectedItem, "Tag", None)

        issue_idx = self.cboRegIssueFilter.SelectedIndex if hasattr(self, "cboRegIssueFilter") else 0
        issue_map = {0: "all", 1: u"IFC", 2: u"IFA", 3: u"PREPARATION", 4: "unmarked"}
        issue_filter = issue_map.get(issue_idx, "all")

        rev_id_filter = None
        if hasattr(self, "cboRegRevFilter") and self.cboRegRevFilter.SelectedItem is not None:
            rev_id_filter = getattr(self.cboRegRevFilter.SelectedItem, "Tag", None)

        sort_by_name = True
        try:
            sort_by_name = bool(self.chkRegSortAsmByName.IsChecked)
        except Exception:
            pass

        only_checked = False
        try:
            if hasattr(self, "chkRegOnlyChecked") and self.chkRegOnlyChecked is not None:
                only_checked = bool(self.chkRegOnlyChecked.IsChecked)
        except Exception:
            pass

        self.reg_displayed_rows = DRC.filter_register_rows(
            self.reg_all_rows,
            kind_filter=kind_filter,
            group_filter=grp_filter,
            issue_filter=issue_filter,
            rev_id_int=rev_id_filter,
            query=q,
            sort_assembly_by_name=sort_by_name,
            only_checked=only_checked,
        )
        self.lvDrawingRegister.ItemsSource = self.reg_displayed_rows
        self.update_register_checked_count()

    def _flush_reg_filter_refresh(self):
        self._reg_refresh_pending = False
        self.on_reg_filter_changed(None, None)

    def on_reg_select_all(self, sender, args):
        for r in self.reg_displayed_rows:
            r.IsChecked = True
        self.lvDrawingRegister.Items.Refresh()
        self.update_register_checked_count()

    def on_reg_deselect_all(self, sender, args):
        for r in self.reg_displayed_rows:
            r.IsChecked = False
        if hasattr(self, "chkRegOnlyChecked") and self.chkRegOnlyChecked is not None and bool(self.chkRegOnlyChecked.IsChecked):
            self.on_reg_filter_changed(None, None)
        else:
            self.lvDrawingRegister.Items.Refresh()
            self.update_register_checked_count()

    def on_reg_checkbox_changed(self, sender, args):
        import System.Windows.Controls as Controls
        cb = getattr(args, "OriginalSource", None) or getattr(args, "Source", None)
        if not isinstance(cb, Controls.CheckBox):
            return
        new_state = bool(cb.IsChecked)
        try:
            row = getattr(cb, "DataContext", None)
            if row and hasattr(row, "IsChecked"):
                row.IsChecked = new_state
        except Exception:
            pass
        if (
            not new_state
            and hasattr(self, "chkRegOnlyChecked")
            and self.chkRegOnlyChecked is not None
            and bool(self.chkRegOnlyChecked.IsChecked)
        ):
            if not getattr(self, "_reg_refresh_pending", False):
                self._reg_refresh_pending = True
                try:
                    from System import Action
                    self.Dispatcher.BeginInvoke(Action(self._flush_reg_filter_refresh))
                except Exception:
                    self._flush_reg_filter_refresh()
        else:
            self.update_register_checked_count()

    def on_reg_keydown(self, sender, args):
        try:
            import System.Windows.Input as Input
            if args.Key == Input.Key.Space:
                sel_items = list(self.lvDrawingRegister.SelectedItems)
                if sel_items:
                    first_state = getattr(sel_items[0], "IsChecked", False)
                    new_state = not first_state
                    for item in sel_items:
                        item.IsChecked = new_state
                    if hasattr(self, "chkRegOnlyChecked") and self.chkRegOnlyChecked is not None and bool(self.chkRegOnlyChecked.IsChecked):
                        self.on_reg_filter_changed(None, None)
                    else:
                        self.lvDrawingRegister.Items.Refresh()
                        self.update_register_checked_count()
                    args.Handled = True
        except Exception:
            pass

    def _get_reg_target_rows(self, fallback_to_selected=False, action_label=u"thực hiện"):
        from pyrevit import forms
        rows = [r for r in self.reg_displayed_rows if getattr(r, "IsChecked", False)]
        if not rows and fallback_to_selected:
            sel = list(self.lvDrawingRegister.SelectedItems) if hasattr(self, "lvDrawingRegister") else []
            if sel:
                rows = sel
        if not rows:
            hidden_cnt = sum(
                1 for r in self.reg_all_rows
                if getattr(r, "IsChecked", False) and r not in self.reg_displayed_rows
            )
            if hidden_cnt > 0:
                forms.alert(
                    u"Đang có {} Sheet đã tích chọn nhưng đang bị ẩn bởi bộ lọc hiện tại.\n"
                    u"Hãy xóa bớt bộ lọc hoặc tích chọn trong danh sách đang hiển thị để {}.".format(hidden_cnt, action_label),
                    title=u"Chưa có Sheet hiển thị được chọn"
                )
            else:
                forms.alert(
                    u"Vui lòng tích chọn ít nhất 1 Sheet trong Sổ Bản Vẽ để {}.".format(action_label),
                    title=u"Thông báo"
                )
            return []
        return rows

    def on_reg_set_revision(self, sender, args):
        from pyrevit import forms
        sel_item = self.cboRegTargetRevision.SelectedItem if hasattr(self, "cboRegTargetRevision") else None
        if not sel_item or getattr(sel_item, "Tag", None) is None:
            forms.alert(u"Vui lòng chọn một đợt Revision hợp lệ (hoặc nhấn '+ Tạo' để thêm mới).", title=u"Thông báo")
            return

        target_rev_id = sel_item.Tag
        rev_display = getattr(sel_item, "Content", u"Revision")
        rows = self._get_reg_target_rows(fallback_to_selected=False, action_label=u"gán Revision")
        if not rows:
            return

        sheet_ids = []
        norm_cnt = 0
        asm_cnt = 0
        for r in rows:
            if getattr(r, "sheet_id", None) and r.sheet_id not in sheet_ids:
                sheet_ids.append(r.sheet_id)
                if r.is_assembly:
                    asm_cnt += 1
                else:
                    norm_cnt += 1

        confirm = forms.alert(
            u"Bạn có muốn gán Revision:\n'{}'\ncho {} Sheet đang chọn ({} Thường, {} Assembly) không?".format(
                rev_display, len(sheet_ids), norm_cnt, asm_cnt
            ),
            title=u"Xác nhận gán Revision (Drawing Register)",
            yes=True, no=True
        )
        if not confirm:
            return

        win_self = self
        def do_reg_set_revision(uiapp):
            import Autodesk.Revit.DB as DB
            uidoc = uiapp.ActiveUIDocument
            if not uidoc:
                return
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

            # Collect TitleBlocks once for all target sheets (O(N))
            target_id_ints = set(DRC.get_id_val(sid) for sid in sheet_ids)
            tbs_by_sheet = {}
            for tb in DB.FilteredElementCollector(doc).OfCategory(DB.BuiltInCategory.OST_TitleBlocks).WhereElementIsNotElementType().ToElements():
                try:
                    oid = getattr(tb, "OwnerViewId", None)
                    oid_int = DRC.get_id_val(oid)
                    if oid_int in target_id_ints:
                        tbs_by_sheet.setdefault(oid_int, []).append(tb)
                except Exception:
                    pass

            t = DB.Transaction(doc, "Drawing Register: Batch Set Revision")
            updated_cnt = 0
            try:
                t.Start()
                for sid in sheet_ids:
                    sh = doc.GetElement(sid)
                    if sh and isinstance(sh, DB.ViewSheet):
                        applied, _ = win_self._apply_revision_to_sheet(
                            target_rev, sh, tbs_by_sheet.get(DRC.get_id_val(sid), []), rev_num_str
                        )
                        if applied:
                            updated_cnt += 1
                doc.Regenerate()
                t.Commit()
                uidoc.RefreshActiveView()
            except Exception as ex:
                if t.HasStarted() and not t.HasEnded():
                    t.RollBack()
                raise ex

            new_rows = win_self.row_cls.collect_assembly_rows(doc)
            new_revs = win_self.row_cls.collect_project_revisions(doc)
            new_cloud_data = RevisionCloudAuditEngine.collect_audit_data(doc, new_revs)
            new_reg_data = win_self._collect_register_data(doc)
            msg = u"Đã gán thành công Revision '{}' cho {} Sheet bản vẽ!\n(Cả 3 tab đã được đồng bộ tự động.)".format(
                rev_display, updated_cnt
            )
            win_self.safe_ui_invoke(lambda: (
                win_self.apply_new_register_data(new_reg_data),
                win_self.post_refresh_done(new_rows, new_revs, new_cloud_data, None),
                win_self._show_reg_alert(msg, u"Gán Revision Thành Công")
            ))

        self.run_in_revit(do_reg_set_revision, "Drawing Register: Batch Set Revision")

    def on_reg_remove_revision(self, sender, args):
        from pyrevit import forms
        sel_item = self.cboRegTargetRevision.SelectedItem if hasattr(self, "cboRegTargetRevision") else None
        if not sel_item or getattr(sel_item, "Tag", None) is None:
            forms.alert(u"Vui lòng chọn đợt Revision cần gỡ khỏi các Sheet đang tích.", title=u"Thông báo")
            return

        target_rev_id = sel_item.Tag
        target_rev_int = DRC.get_id_val(target_rev_id)
        rev_display = getattr(sel_item, "Content", u"Revision")
        rows = self._get_reg_target_rows(fallback_to_selected=False, action_label=u"gỡ Revision")
        if not rows:
            return

        sheet_ids = []
        for r in rows:
            if getattr(r, "sheet_id", None) and r.sheet_id not in sheet_ids:
                sheet_ids.append(r.sheet_id)

        confirm = forms.alert(
            u"Bạn có chắc chắn muốn gỡ tick tay đợt Revision:\n'{}'\nkhỏi {} Sheet đang chọn không?\n\n"
            u"(Nếu Sheet nào có đám mây Revision Cloud của đợt này thì sẽ giữ nguyên Cloud và báo lại cho bạn.)".format(
                rev_display, len(sheet_ids)
            ),
            title=u"Xác nhận gỡ Revision (Drawing Register)",
            yes=True, no=True
        )
        if not confirm:
            return

        win_self = self
        def do_reg_remove_revision(uiapp):
            import Autodesk.Revit.DB as DB
            from System.Collections.Generic import List
            uidoc = uiapp.ActiveUIDocument
            if not uidoc:
                return
            doc = uidoc.Document

            # Map revisions actually owned by RevisionClouds on each sheet
            cloud_revs_by_sheet = {}
            for cl in DB.FilteredElementCollector(doc).OfClass(DB.RevisionCloud).WhereElementIsNotElementType().ToElements():
                try:
                    rid = cl.RevisionId
                    rid_int = DRC.get_id_val(rid)
                    if rid_int <= 0:
                        continue
                    for sid in cl.GetSheetIds():
                        cloud_revs_by_sheet.setdefault(DRC.get_id_val(sid), set()).add(rid_int)
                except Exception:
                    pass

            target_id_ints = set(DRC.get_id_val(sid) for sid in sheet_ids)
            tbs_by_sheet = {}
            for tb in DB.FilteredElementCollector(doc).OfCategory(DB.BuiltInCategory.OST_TitleBlocks).WhereElementIsNotElementType().ToElements():
                try:
                    oid_int = DRC.get_id_val(getattr(tb, "OwnerViewId", None))
                    if oid_int in target_id_ints:
                        tbs_by_sheet.setdefault(oid_int, []).append(tb)
                except Exception:
                    pass

            t = DB.Transaction(doc, "Drawing Register: Batch Remove Revision")
            removed_cnt = 0
            cloud_kept_cnt = 0
            untouched_cnt = 0
            modified_sheets = []
            try:
                t.Start()
                for sid in sheet_ids:
                    sh = doc.GetElement(sid)
                    if not (sh and isinstance(sh, DB.ViewSheet)):
                        continue
                    sid_int = DRC.get_id_val(sid)
                    has_cloud = target_rev_int in cloud_revs_by_sheet.get(sid_int, set())
                    curr_add = list(sh.GetAdditionalRevisionIds())
                    has_manual = any(DRC.get_id_val(rid) == target_rev_int for rid in curr_add)

                    if has_cloud:
                        cloud_kept_cnt += 1
                    elif has_manual:
                        kept_add = [rid for rid in curr_add if DRC.get_id_val(rid) != target_rev_int]
                        sh.SetAdditionalRevisionIds(List[DB.ElementId](kept_add))
                        modified_sheets.append((sh, sid_int))
                        removed_cnt += 1
                    else:
                        untouched_cnt += 1

                if modified_sheets:
                    doc.Regenerate()
                    for sh, sid_int in modified_sheets:
                        tbs = tbs_by_sheet.get(sid_int, [])
                        new_curr = DRC._get_sheet_current_revision(sh, tbs)
                        val_str = u"" if new_curr == u"—" else new_curr
                        win_self._set_fallback_revision_params(sh, val_str)
                        for tb in tbs:
                            win_self._set_fallback_revision_params(tb, val_str)

                t.Commit()
                uidoc.RefreshActiveView()
            except Exception as ex:
                if t.HasStarted() and not t.HasEnded():
                    t.RollBack()
                raise ex

            new_rows = win_self.row_cls.collect_assembly_rows(doc)
            new_revs = win_self.row_cls.collect_project_revisions(doc)
            new_cloud_data = RevisionCloudAuditEngine.collect_audit_data(doc, new_revs)
            new_reg_data = win_self._collect_register_data(doc)
            lines = [u"Kết quả gỡ Revision '{}':".format(rev_display)]
            lines.append(u"• Đã gỡ tick tay: {} Sheet".format(removed_cnt))
            if cloud_kept_cnt > 0:
                lines.append(u"• Giữ nguyên (có đám mây Cloud): {} Sheet".format(cloud_kept_cnt))
            if untouched_cnt > 0:
                lines.append(u"• Không có đợt Rev này: {} Sheet".format(untouched_cnt))
            lines.append(u"\n(Cả 3 tab đã được đồng bộ tự động.)")
            msg = u"\n".join(lines)
            win_self.safe_ui_invoke(lambda: (
                win_self.apply_new_register_data(new_reg_data),
                win_self.post_refresh_done(new_rows, new_revs, new_cloud_data, None),
                win_self._show_reg_alert(msg, u"Hoàn tất gỡ Revision")
            ))

        self.run_in_revit(do_reg_remove_revision, "Drawing Register: Batch Remove Revision")

    def _show_reg_alert(self, msg, title):
        from pyrevit import forms
        forms.alert(msg, title=title)

    def on_reg_double_click(self, sender, args):
        sel = self.lvDrawingRegister.SelectedItem if hasattr(self, "lvDrawingRegister") else None
        if sel and getattr(sel, "sheet_id", None):
            self._open_sheets_in_revit([sel.sheet_id])

    def on_reg_open_sheet(self, sender, args):
        from pyrevit import forms
        rows = self._get_reg_target_rows(fallback_to_selected=True, action_label=u"mở bản vẽ")
        if not rows:
            return
        sheet_ids = []
        for r in rows:
            if getattr(r, "sheet_id", None) and r.sheet_id not in sheet_ids:
                sheet_ids.append(r.sheet_id)
        if not sheet_ids:
            return
        if len(sheet_ids) > 10:
            confirm = forms.alert(
                u"Bạn đang chọn mở {} Sheet cùng lúc trong Revit.\nBạn có muốn tiếp tục?".format(len(sheet_ids)),
                title=u"Xác nhận mở nhiều Sheet",
                yes=True, no=True
            )
            if not confirm:
                return
        self._open_sheets_in_revit(sheet_ids)

    def on_reg_create_print_set(self, sender, args):
        import datetime
        rows = self._get_reg_target_rows(fallback_to_selected=True, action_label=u"tạo Set In")
        if not rows:
            return
        sheet_ids = []
        for r in rows:
            if getattr(r, "sheet_id", None) and r.sheet_id not in sheet_ids:
                sheet_ids.append(r.sheet_id)

        stages = set(r.IssueStatus for r in rows if r.IssueStatus and r.IssueStatus not in (u"—", u"Chưa tick"))
        if len(stages) == 1:
            stage_str = list(stages)[0]
        elif u"IFC" in stages:
            stage_str = u"IFC"
        elif u"IFA" in stages:
            stage_str = u"IFA"
        elif u"PREPARATION" in stages:
            stage_str = u"PREP"
        else:
            stage_str = u"REGISTER"

        today_str = datetime.datetime.now().strftime("%Y-%m-%d")
        default_name = u"HT_DR_{}_{}".format(stage_str, today_str)
        prompt_text = u"Nhập tên Set In cho {} Sheet bản vẽ được chọn từ Sổ Bản Vẽ\n(Dùng cho lệnh Print Ctrl+P hoặc Export PDF / DWG):".format(
            len(sheet_ids)
        )
        self._create_print_set_from_sheet_ids(sheet_ids, default_name, prompt_text)

    def on_reg_export_csv(self, sender, args):
        from pyrevit import forms
        import datetime

        rows = self._get_reg_target_rows(fallback_to_selected=False, action_label=u"xuất CSV")
        if not rows:
            return

        drop_unused = True
        try:
            drop_unused = bool(self.chkRegDropEmptyRevs.IsChecked)
        except Exception:
            pass

        sort_by_name = True
        try:
            sort_by_name = bool(self.chkRegSortAsmByName.IsChecked)
        except Exception:
            pass

        ordered_rows = DRC.sort_sheet_items(rows, sort_assembly_by_name=sort_by_name)
        export_revs = DRC.resolve_active_revisions(self.reg_revisions, ordered_rows, drop_unused=drop_unused)
        if not export_revs:
            export_revs = sorted(self.reg_revisions, key=lambda x: x.get("seq", 0))

        base_tag = self.sanitize_name(self.reg_proj_number or self.reg_proj_name or u"Project")
        default_fname = u"{}_Drawing_Register_{}.csv".format(base_tag, datetime.datetime.now().strftime("%Y%m%d_%H%M"))
        save_path = forms.save_file(
            file_ext="csv",
            files_filter="CSV Excel UTF-8 (*.csv)|*.csv",
            default_name=default_fname
        )
        if not save_path:
            return

        try:
            DRC.export_drawing_register_csv(ordered_rows, export_revs, save_path)
            forms.alert(
                u"Đã xuất thành công {} Sheet ({} cột Revision) ra file CSV:\n{}".format(
                    len(ordered_rows), len(export_revs), save_path
                ),
                title=u"Xuất CSV Thành Công"
            )
        except Exception as ex:
            forms.alert(u"Lỗi khi xuất file CSV Drawing Register:\n{}".format(ex), title=u"Lỗi")

    def on_reg_export_excel(self, sender, args):
        from pyrevit import forms
        import datetime

        rows = self._get_reg_target_rows(fallback_to_selected=False, action_label=u"xuất Excel Drawing Register")
        if not rows:
            return

        drop_unused = True
        try:
            drop_unused = bool(self.chkRegDropEmptyRevs.IsChecked)
        except Exception:
            pass

        sort_by_name = True
        try:
            sort_by_name = bool(self.chkRegSortAsmByName.IsChecked)
        except Exception:
            pass

        open_after = True
        try:
            open_after = bool(self.chkRegOpenAfterExport.IsChecked)
        except Exception:
            pass

        ordered_rows = DRC.sort_sheet_items(rows, sort_assembly_by_name=sort_by_name)
        export_revs = DRC.resolve_active_revisions(self.reg_revisions, ordered_rows, drop_unused=drop_unused)
        if not export_revs:
            forms.alert(
                u"Dự án chưa có đợt Revision nào có Ngày phát hành (RevisionDate).\n"
                u"Vui lòng nhập ngày Revision trong Revit (hoặc Tab 1 → Tạo Đợt Rev) trước khi xuất Excel chuẩn HPCE.",
                title=u"Thiếu Ngày Revision"
            )
            return

        base_tag = self.sanitize_name(self.reg_proj_number or self.reg_proj_name or u"Project")
        default_fname = u"{}_Drawing_Issue_Register_{}.xlsx".format(
            base_tag, datetime.datetime.now().strftime("%Y%m%d")
        )
        save_path = forms.save_file(
            file_ext="xlsx",
            files_filter="Excel Workbook (*.xlsx)|*.xlsx",
            default_name=default_fname
        )
        if not save_path:
            return

        try:
            import System.Windows.Input as Input
            self.Cursor = Input.Cursors.Wait
        except Exception:
            pass

        try:
            DRC.export_drawing_register_xlsx(
                ordered_rows,
                export_revs,
                save_path,
                self.reg_proj_name,
                self.reg_proj_number
            )
        except Exception as ex:
            try:
                self.Cursor = None
            except Exception:
                pass
            forms.alert(u"Lỗi khi xuất Excel Drawing Register:\n{}".format(ex), title=u"Lỗi Xuất Excel")
            return

        try:
            self.Cursor = None
        except Exception:
            pass

        if open_after:
            try:
                import System.Diagnostics as Diag
                Diag.Process.Start(save_path)
            except Exception:
                pass

        forms.alert(
            u"Đã xuất thành công Drawing Issue Register!\n\n"
            u"• Số bản vẽ đã xuất: {} Sheet\n"
            u"• Số cột Revision: {} đợt\n"
            u"• Đường dẫn: {}".format(len(ordered_rows), len(export_revs), save_path),
            title=u"Xuất Drawing Register Thành Công"
        )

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
    project_revisions = AssemblyRowModel.collect_project_revisions(doc)
    cloud_audit_data = RevisionCloudAuditEngine.collect_audit_data(doc, project_revisions)
    register_data = DRC.collect_drawing_register_data(doc, sort_assembly_by_name=True)

    if (
        not rows
        and not cloud_audit_data.get("sheet_rows")
        and not cloud_audit_data.get("cloud_rows")
        and not register_data.get("rows")
    ):
        UI.TaskDialog.Show("Thông báo", "Không tìm thấy Assembly hay Sheet/Revision Cloud nào trong dự án hiện tại.")
        return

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
    window = AssemblyManagerWindow(xaml_str, rows, handler, ext_event, AssemblyRowModel, project_revisions, cloud_audit_data, register_data=register_data)
    _CACHE.active_window = window
    window.Show()

if __name__ == "__main__":
    main()
