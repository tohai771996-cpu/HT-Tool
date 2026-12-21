# -*- coding: utf-8 -*-
"""Data models & Revit ExternalEvent handler for Assembly Manager (Tab 1)."""

import codecs
import os
import tempfile
import traceback

import clr
clr.AddReference('RevitAPI')
clr.AddReference('RevitAPIUI')

from Autodesk.Revit import DB, UI
from Autodesk.Revit.UI import IExternalEventHandler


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

