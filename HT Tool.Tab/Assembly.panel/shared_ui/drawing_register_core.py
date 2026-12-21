# -*- coding: utf-8 -*-
"""Shared Drawing Register Engine & Excel COM Exporter for HT Tool.

Shared across:
- Assembly Manager.pushbutton (Tab 3: Drawing Register)
- ExportDrawingRegister.pushbutton (Standalone Excel Panel ribbon button)
"""

import os
import re
import codecs
import datetime

try:
    import clr
    import System
    from System.Runtime.InteropServices import Marshal
except ImportError:
    clr = None
    System = None
    Marshal = None


_PARAM_NAMES_IFC = ("FOR CONSTRUCTION", "FOR_CONSTRUCTION", "ISSUE FOR CONSTRUCTION")
_PARAM_NAMES_IFA = ("FOR APPROVAL", "FOR_APPROVAL", "ISSUE FOR APPROVAL")
_PARAM_NAMES_PREP = ("FOR PREPARATION", "FOR_PREPARATION", "ISSUE FOR PREPARATION", "FOR PREOARATION")


def get_id_val(eid):
    """Cross-version ElementId int helper (Revit 2022-2026)."""
    if eid is None:
        return -1
    if hasattr(eid, "Value"):
        return int(eid.Value)
    if hasattr(eid, "IntegerValue"):
        return int(eid.IntegerValue)
    try:
        return int(eid)
    except Exception:
        return -1


def natural_sort_key(s):
    """Natural sort key so A2 < A10 and GFP002 < GFP010."""
    if not s:
        return []
    return [
        (0, int(text), text) if text.isdigit() else (1, 0, text.lower())
        for text in re.split(r"(\d+)", s)
        if text
    ]


def get_type_name(elem):
    """Safe ElementType name getter in IronPython (Lesson 14)."""
    import Autodesk.Revit.DB as DB
    if not elem:
        return u""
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
        return elem.Name or u""
    except Exception:
        return u""


def is_assembly_sheet(sheet):
    """Return True when ViewSheet is owned by an AssemblyInstance."""
    import Autodesk.Revit.DB as DB
    try:
        aid = sheet.AssociatedAssemblyInstanceId
        if aid is None or aid == DB.ElementId.InvalidElementId:
            return False
        return get_id_val(aid) > 0
    except Exception:
        return False


def get_sheet_location_text(sheet):
    """Read Location / Level parameter on ViewSheet (fallback floor detector)."""
    if not sheet:
        return u""
    for pname in ("LOCATION", "Location", "Sheet Level", "LEVEL", "Level", "Building Level"):
        try:
            p = sheet.LookupParameter(pname)
            if p and p.HasValue:
                val = p.AsString() or p.AsValueString()
                if val and val.strip():
                    return val.strip()
        except Exception:
            pass
    return u""


def parse_revision_date(date_str):
    """Parse Revit RevisionDate (e.g. '30.09.26', '7/10/2026') -> (is_date, System.DateTime/date or raw str)."""
    if not date_str:
        return (False, u"")
    s = date_str.strip()
    m = re.match(r"^(\d{1,2})[\./\-](\d{1,2})[\./\-](\d{2,4})$", s)
    if m:
        try:
            d = int(m.group(1))
            mo = int(m.group(2))
            y = int(m.group(3))
            if y < 100:
                y += 2000
            if System is not None:
                return (True, System.DateTime(y, mo, d))
            return (True, datetime.date(y, mo, d))
        except Exception:
            pass
    return (False, s)


def determine_sheet_group(sheet_number, sheet_name, is_assembly=False, location_text=u""):
    """Classify ViewSheet floor/section group -> (sort_order, group_title)."""
    s_num = (sheet_number or u"").strip().upper()
    s_name = (sheet_name or u"").strip().upper()
    loc = (location_text or u"").strip().upper()

    if (not is_assembly) and (
        s_num.startswith("P")
        or s_num.startswith("0")
        or "MARKING" in s_name
        or "GENERAL" in s_name
    ):
        return (0, u"")

    if "BASEMENT" in s_name or "BASEMENT" in loc or re.match(r"^B\d+(?:[-_\s]|$)", s_num):
        return (1, u"BASEMENT")

    if (
        re.search(r"(?:^|[-_\s])[A-Z]{0,2}GF(?=[A-Z0-9\-_\s]|$)", s_num)
        or "GROUND" in s_name
        or "GROUND" in loc
        or loc == "GF"
    ):
        return (2, u"GROUND FLOOR")

    m_lv_num = re.search(r"(?:^|[-_\s])[A-Z]{0,2}L(\d{1,2})(?=[A-Z\-_\s]|$)", s_num)
    if m_lv_num:
        lv = int(m_lv_num.group(1))
        if lv >= 1:
            return (2 + lv, u"LEVEL {}".format(lv))

    m_lv_name = re.search(r"\bLEVEL\s*(\d{1,2})\b", s_name)
    if m_lv_name:
        lv = int(m_lv_name.group(1))
        if lv >= 1:
            return (2 + lv, u"LEVEL {}".format(lv))

    if len(s_num) >= 1 and s_num[0] in "12345678":
        lv = int(s_num[0])
        return (2 + lv, u"LEVEL {}".format(lv))

    m_lv_loc = re.search(r"\bLEVEL\s*(\d{1,2})\b", loc)
    if m_lv_loc:
        lv = int(m_lv_loc.group(1))
        if lv >= 1:
            return (2 + lv, u"LEVEL {}".format(lv))

    if (
        "ROOF" in s_name
        or "ROOF" in loc
        or re.search(r"(?:^|[-_\s])[A-Z]{0,2}RF(?=[A-Z0-9\-_\s]|$)", s_num)
    ):
        return (100, u"ROOF")

    return (101, u"OTHER SHEETS")


def _row_field(item, key, default=None):
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


def sort_sheet_items(items, sort_assembly_by_name=True):
    """Sort sheets by group order: Normal by Number; Assembly optionally by Sheet Name -> Number."""
    def _key(x):
        order = _row_field(x, "order", 101)
        is_asm = bool(_row_field(x, "is_assembly", False))
        num = _row_field(x, "number", u"") or u""
        name = _row_field(x, "name", u"") or u""
        if sort_assembly_by_name and is_asm:
            return (order, 1, natural_sort_key(name), natural_sort_key(num))
        return (order, 0, natural_sort_key(num), natural_sort_key(name))

    return sorted(items, key=_key)


def _check_tb_flag(tb, candidate_names):
    import Autodesk.Revit.DB as DB
    if not tb:
        return False
    norm = set(c.strip().lower() for c in candidate_names)
    for cname in candidate_names:
        try:
            p = tb.LookupParameter(cname)
            if p and p.StorageType == DB.StorageType.Integer:
                return (p.AsInteger() == 1)
        except Exception:
            pass
        try:
            for p in tb.GetParameters(cname):
                if p and p.StorageType == DB.StorageType.Integer:
                    return (p.AsInteger() == 1)
        except Exception:
            pass
    try:
        for p in tb.Parameters:
            try:
                pname = p.Definition.Name.strip().lower()
                if pname in norm and p.StorageType == DB.StorageType.Integer:
                    return (p.AsInteger() == 1)
            except Exception:
                pass
    except Exception:
        pass
    return False


def _detect_sheet_issue_status(titleblocks):
    if not titleblocks:
        return u"—"
    for tb in titleblocks:
        if _check_tb_flag(tb, _PARAM_NAMES_IFC):
            return u"IFC"
    for tb in titleblocks:
        if _check_tb_flag(tb, _PARAM_NAMES_IFA):
            return u"IFA"
    for tb in titleblocks:
        if _check_tb_flag(tb, _PARAM_NAMES_PREP):
            return u"PREPARATION"
    return u"Chưa tick"


def _get_sheet_current_revision(sheet, titleblocks=None):
    import Autodesk.Revit.DB as DB
    if not sheet:
        return u"—"
    try:
        p = sheet.get_Parameter(DB.BuiltInParameter.SHEET_CURRENT_REVISION)
        if p:
            val = p.AsString()
            if val and val.strip():
                return val.strip()
    except Exception:
        pass
    try:
        if hasattr(sheet, "GetCurrentRevision"):
            rid = sheet.GetCurrentRevision()
            if rid and rid != DB.ElementId.InvalidElementId:
                rnum = sheet.GetRevisionNumberOnSheet(rid)
                if rnum and rnum.strip():
                    return rnum.strip()
                rel = sheet.Document.GetElement(rid)
                if rel:
                    try:
                        rn = rel.RevisionNumber
                        if rn and rn.strip():
                            return rn.strip()
                    except Exception:
                        pass
                    seq = getattr(rel, "SequenceNumber", 0)
                    if seq > 0:
                        return str(seq)
    except Exception:
        pass
    candidates = ("Current Revision", "Revision", "REV", "Rev", "Phiên bản")
    for c in candidates:
        try:
            p = sheet.LookupParameter(c)
            if p and p.AsString() and p.AsString().strip():
                return p.AsString().strip()
        except Exception:
            pass
    if titleblocks:
        for tb in titleblocks:
            for c in candidates:
                try:
                    p = tb.LookupParameter(c)
                    if p and p.AsString() and p.AsString().strip():
                        return p.AsString().strip()
                except Exception:
                    pass
    return u"—"


def _format_rev_combo_label(rev_dict):
    seq = rev_dict.get("seq", 0)
    dt = (rev_dict.get("date_raw") or u"").strip()
    desc = (rev_dict.get("desc") or u"").strip()
    cnt = rev_dict.get("count", 0)
    parts = [u"Seq {:02d}".format(seq)]
    if dt:
        parts.append(dt)
    if desc:
        parts.append(desc[:28] + (u"..." if len(desc) > 28 else u""))
    label = u" — ".join(parts)
    if cnt is not None:
        label += u" ({} Sheets)".format(cnt)
    return label


def format_rev_history_display(revisions, rev_numbers_by_id, newest_first=True):
    """Format a sheet's revisions joined as 'Rev (Date)' ordered newest-to-oldest by seq."""
    if not rev_numbers_by_id:
        return u"—"
    ordered_revs = sorted(
        revisions or [],
        key=lambda r: r.get("seq", 0),
        reverse=bool(newest_first),
    )
    parts = []
    for rev in ordered_revs:
        rid_int = rev.get("id_int", get_id_val(rev.get("id")))
        rnum_c = (rev_numbers_by_id.get(rid_int) or u"").strip()
        if not rnum_c:
            continue
        dt = (rev.get("date_raw") or u"").strip()
        if dt:
            parts.append(u"{} ({})".format(rnum_c, dt))
        else:
            parts.append(u"{} [Seq {}]".format(rnum_c, rev.get("seq", 0)))
    return u", ".join(parts) if parts else u"—"


class DrawingRegisterRow(object):
    """Unified Sheet model used by both Assembly Manager Tab 3 & ExportDrawingRegister."""

    def __init__(
        self,
        sheet,
        sheet_id,
        sheet_id_int,
        number,
        name,
        is_assembly,
        asm_name,
        order,
        group_title,
        issue_status,
        current_rev,
        rev_numbers_by_id,
        rev_history_display,
    ):
        self.IsChecked = False
        self.sheet = sheet
        self.sheet_id = sheet_id
        self.sheet_id_int = int(sheet_id_int)

        # Lowercase fields expected by ExportDrawingRegister / sort_sheet_items
        self.number = number or u""
        self.name = name or u""
        self.is_assembly = bool(is_assembly)
        self.order = int(order)
        self.group_title = group_title or u""

        # WPF Display properties for Assembly Manager Tab 3 ListView
        self.SheetNumber = self.number
        self.SheetName = self.name if self.name else u"(Không tên)"
        self.AssemblyName = asm_name if asm_name else u"—"
        self.TypeLabel = u"Assembly" if self.is_assembly else u"Thường"
        self.GroupDisplay = self.group_title if self.group_title else u"CHUNG / MARKING"
        self.IssueStatus = issue_status or u"—"
        self.CurrentRev = current_rev or u"—"
        self.rev_numbers_by_id = dict(rev_numbers_by_id or {})
        self.rev_ids_present = set(self.rev_numbers_by_id.keys())
        self.RevHistoryDisplay = rev_history_display or u"—"

        self.SearchBlob = u"{} {} {} {} {} {} {}".format(
            self.SheetNumber,
            self.SheetName,
            self.AssemblyName,
            self.GroupDisplay,
            self.IssueStatus,
            self.CurrentRev,
            self.RevHistoryDisplay,
        ).lower()

    def __getitem__(self, key):
        return getattr(self, key)


def collect_drawing_register_data(doc, sort_assembly_by_name=True):
    """Collect all ViewSheets, TitleBlocks, Assembly names & Revisions in one fast O(N) pass."""
    import Autodesk.Revit.DB as DB
    if not doc:
        return {
            "rows": [],
            "revisions": [],
            "groups": [],
            "total_sheets": 0,
            "normal_sheets": 0,
            "assembly_sheets": 0,
            "active_rev_count": 0,
            "proj_name": u"PROJECT",
            "proj_number": u"PROJECT_NO",
        }

    sheets = [
        s for s in DB.FilteredElementCollector(doc).OfClass(DB.ViewSheet).ToElements()
        if not getattr(s, "IsPlaceholder", False) and not getattr(s, "IsTemplate", False)
    ]

    # Map TitleBlocks once per Sheet
    sheet_tb_map = {}
    for tb in DB.FilteredElementCollector(doc).OfCategory(DB.BuiltInCategory.OST_TitleBlocks).WhereElementIsNotElementType().ToElements():
        try:
            oid = getattr(tb, "OwnerViewId", None)
            if oid and oid != DB.ElementId.InvalidElementId:
                sheet_tb_map.setdefault(get_id_val(oid), []).append(tb)
        except Exception:
            pass

    # Map AssemblyInstance names once
    asm_name_map = {}
    for a in DB.FilteredElementCollector(doc).OfClass(DB.AssemblyInstance).WhereElementIsNotElementType().ToElements():
        try:
            aname = getattr(a, "Name", u"") or u""
            if not aname:
                at = doc.GetElement(a.GetTypeId())
                aname = get_type_name(at)
            asm_name_map[get_id_val(a.Id)] = aname
        except Exception:
            pass

    # Collect Revisions ordered by SequenceNumber
    rev_list = []
    for r in DB.FilteredElementCollector(doc).OfClass(DB.Revision).ToElements():
        rid_int = get_id_val(r.Id)
        dt = (getattr(r, "RevisionDate", u"") or u"").strip()
        desc = (getattr(r, "Description", u"") or u"").strip()
        seq = getattr(r, "SequenceNumber", 0)
        rev_list.append({
            "id": r.Id,
            "id_int": rid_int,
            "seq": seq,
            "date_raw": dt,
            "desc": desc,
            "count": 0,
            "combo_label": u"",
        })
    rev_list.sort(key=lambda x: x["seq"])

    rows = []
    norm_cnt = 0
    asm_cnt = 0
    seen_groups = {}  # group_display -> order

    for s in sheets:
        sid_int = get_id_val(s.Id)
        s_num = (getattr(s, "SheetNumber", u"") or u"").strip()
        s_name = (getattr(s, "Name", u"") or u"").strip()

        aid = getattr(s, "AssociatedAssemblyInstanceId", None)
        aid_int = get_id_val(aid) if aid is not None else -1
        is_asm = (aid is not None and aid_int > 0)
        if is_asm:
            asm_cnt += 1
            asm_name = asm_name_map.get(aid_int, u"")
        else:
            norm_cnt += 1
            asm_name = u""

        loc_txt = get_sheet_location_text(s) if is_asm else u""
        grp_order, grp_title = determine_sheet_group(s_num, s_name, is_assembly=is_asm, location_text=loc_txt)
        tbs = sheet_tb_map.get(sid_int, [])
        issue_status = _detect_sheet_issue_status(tbs)
        current_rev = _get_sheet_current_revision(s, tbs)

        rev_numbers_by_id = {}
        for rev in rev_list:
            try:
                rnum = s.GetRevisionNumberOnSheet(rev["id"])
            except Exception:
                rnum = u""
            if rnum and rnum.strip():
                rnum_c = rnum.strip()
                rev_numbers_by_id[rev["id_int"]] = rnum_c
                rev["count"] += 1

        hist_str = format_rev_history_display(rev_list, rev_numbers_by_id, newest_first=True)
        row = DrawingRegisterRow(
            sheet=s,
            sheet_id=s.Id,
            sheet_id_int=sid_int,
            number=s_num,
            name=s_name,
            is_assembly=is_asm,
            asm_name=asm_name,
            order=grp_order,
            group_title=grp_title,
            issue_status=issue_status,
            current_rev=current_rev,
            rev_numbers_by_id=rev_numbers_by_id,
            rev_history_display=hist_str,
        )
        rows.append(row)
        if row.GroupDisplay not in seen_groups or grp_order < seen_groups[row.GroupDisplay]:
            seen_groups[row.GroupDisplay] = grp_order

    for rev in rev_list:
        rev["combo_label"] = _format_rev_combo_label(rev)

    sorted_rows = sort_sheet_items(rows, sort_assembly_by_name=sort_assembly_by_name)
    groups_ordered = sorted(seen_groups.keys(), key=lambda g: (seen_groups[g], g))

    proj_info = getattr(doc, "ProjectInformation", None)
    proj_name = proj_info.Name if proj_info and proj_info.Name else (doc.Title or u"PROJECT")
    proj_number = proj_info.Number if proj_info and proj_info.Number else u"PROJECT_NO"

    return {
        "rows": sorted_rows,
        "revisions": rev_list,
        "groups": groups_ordered,
        "total_sheets": len(sorted_rows),
        "normal_sheets": norm_cnt,
        "assembly_sheets": asm_cnt,
        "active_rev_count": sum(1 for r in rev_list if r["count"] > 0 and r["date_raw"]),
        "proj_name": proj_name,
        "proj_number": proj_number,
    }


def filter_register_rows(
    rows,
    kind_filter="all",
    group_filter=None,
    issue_filter="all",
    rev_id_int=None,
    query=u"",
    sort_assembly_by_name=True,
    only_checked=False,
):
    """Filter DrawingRegisterRow objects and return sorted list."""
    q = (query or u"").strip().lower()
    tokens = [t for t in q.split() if t]

    filtered = []
    for r in rows:
        if only_checked and not getattr(r, "IsChecked", False):
            continue
        if kind_filter == "normal" and r.is_assembly:
            continue
        if kind_filter == "assembly" and not r.is_assembly:
            continue
        if group_filter and r.GroupDisplay != group_filter:
            continue
        if issue_filter == "unmarked":
            if r.IssueStatus not in (u"Chưa tick", u"—", u""):
                continue
        elif issue_filter != "all" and r.IssueStatus != issue_filter:
            continue
        if rev_id_int is not None and rev_id_int not in r.rev_ids_present:
            continue
        if tokens and not all(tok in r.SearchBlob for tok in tokens):
            continue
        filtered.append(r)

    return sort_sheet_items(filtered, sort_assembly_by_name=sort_assembly_by_name)


def resolve_active_revisions(revisions, selected_rows, drop_unused=True):
    """Return ordered Revision dicts that have RevisionDate, optionally filtering unused ones."""
    dated_revs = []
    for r in sorted(revisions, key=lambda x: x.get("seq", 0)):
        dt = (r.get("date_raw") or u"").strip()
        if not dt:
            continue
        rid_int = r.get("id_int", get_id_val(r.get("id")))
        cnt = 0
        for item in selected_rows:
            rev_map = _row_field(item, "rev_numbers_by_id", None)
            if rev_map is not None:
                if rev_map.get(rid_int):
                    cnt += 1
            else:
                sh = _row_field(item, "sheet", None)
                if sh and sh.GetRevisionNumberOnSheet(r["id"]):
                    cnt += 1
        r_copy = dict(r)
        r_copy["id_int"] = rid_int
        r_copy["count"] = cnt
        dated_revs.append(r_copy)

    if drop_unused and any(r["count"] > 0 for r in dated_revs):
        return [r for r in dated_revs if r["count"] > 0]
    return dated_revs


def get_column_letter(col_idx):
    """1-based column index -> Excel letter (A, B, ..., BN)."""
    result = ""
    while col_idx > 0:
        col_idx, remainder = divmod(col_idx - 1, 26)
        result = chr(65 + remainder) + result
    return result


def get_excel_app():
    """Create invisible Excel COM Application instance."""
    if clr is None or System is None:
        raise RuntimeError(u"Excel COM requires IronPython / .NET runtime inside Revit.")
    try:
        clr.AddReference("Microsoft.Office.Interop.Excel")
        from Microsoft.Office.Interop import Excel
        return Excel.ApplicationClass()
    except Exception:
        excel_type = System.Type.GetTypeFromProgID("Excel.Application")
        if excel_type is None:
            raise Exception(
                u"Không tìm thấy Microsoft Excel trên máy tính. Vui lòng cài đặt MS Excel để sử dụng tính năng này."
            )
        return System.Activator.CreateInstance(excel_type)


def export_drawing_register_xlsx(selected_rows, revisions, save_path, proj_name, proj_number):
    """Write HPCE-standard Drawing Issue Register workbook (.xlsx) via Excel COM."""
    excel_app = None
    wb = None
    ws = None

    try:
        excel_app = get_excel_app()
        excel_app.Visible = False
        excel_app.DisplayAlerts = False

        wb = excel_app.Workbooks.Add()
        ws = wb.ActiveSheet
        ws.Name = "MAIN"

        ws.Cells.Font.Name = "MS Gothic"
        ws.Cells.Font.Size = 10

        ws.Columns(1).ColumnWidth = 20.0
        ws.Columns(2).ColumnWidth = 65.0
        ws.Columns(3).ColumnWidth = 2.5
        ws.Columns(4).ColumnWidth = 6.5

        num_revs = len(revisions)
        max_col = max(4 + num_revs, 66)
        for c in range(5, max_col + 1):
            ws.Columns(c).ColumnWidth = 3.5

        ws.Rows(1).RowHeight = 20.0
        ws.Rows(2).RowHeight = 20.0
        ws.Rows(3).RowHeight = 20.0
        ws.Rows(4).RowHeight = 89.25
        ws.Rows(5).RowHeight = 20.0

        cell_title = ws.Cells(1, 2)
        cell_title.Value2 = "DRAWING ISSUE REGISTER"
        cell_title.Font.Size = 20
        cell_title.Font.Bold = True
        cell_title.Font.Color = 7093532  # #1C3D6C

        cell_pname = ws.Cells(1, 5)
        cell_pname.Value2 = "PROJECT: " + (proj_name or "PROJECT").upper()
        cell_pname.Font.Bold = True
        cell_pname.Font.Size = 15

        cell_pnum = ws.Cells(2, 5)
        cell_pnum.Value2 = "PROJECT NO.: " + (proj_number or "")
        cell_pnum.Font.Bold = True
        cell_pnum.Font.Size = 15

        ws.Cells(3, 1).Value2 = "DRAWING NO."
        ws.Cells(3, 1).Font.Size = 12
        ws.Cells(3, 1).Font.Bold = True
        ws.Cells(3, 1).HorizontalAlignment = -4108
        ws.Cells(3, 1).VerticalAlignment = -4108

        ws.Cells(3, 2).Value2 = "TITLE"
        ws.Cells(3, 2).Font.Size = 12
        ws.Cells(3, 2).Font.Bold = True
        ws.Cells(3, 2).HorizontalAlignment = -4108
        ws.Cells(3, 2).VerticalAlignment = -4108

        last_rev_col = max(5, 4 + num_revs)
        rev_hdr_range = ws.Range(ws.Cells(3, 5), ws.Cells(3, last_rev_col))
        if last_rev_col > 5:
            rev_hdr_range.Merge()
        rev_hdr_range.Value2 = "R E V I S I O N S"
        rev_hdr_range.Font.Size = 12
        rev_hdr_range.Font.Bold = True
        rev_hdr_range.HorizontalAlignment = -4108
        rev_hdr_range.VerticalAlignment = -4108

        cell_subc = ws.Cells(4, 3)
        cell_subc.Value2 = "DD-MM-YY"
        cell_subc.Font.Size = 11
        cell_subc.HorizontalAlignment = -4108
        cell_subc.VerticalAlignment = -4108

        cell_subd = ws.Cells(4, 4)
        cell_subd.Value2 = "Current Vision"
        cell_subd.Font.Size = 11
        cell_subd.HorizontalAlignment = -4108
        cell_subd.VerticalAlignment = -4108
        cell_subd.WrapText = True

        for i, rev in enumerate(revisions):
            c_idx = 5 + i
            cell_date = ws.Cells(4, c_idx)
            is_dt, dt_val = parse_revision_date(rev["date_raw"])
            if is_dt:
                cell_date.Value2 = dt_val
                cell_date.NumberFormat = "d/mm/yyyy"
            else:
                cell_date.Value2 = dt_val
            cell_date.Orientation = -4171
            cell_date.HorizontalAlignment = -4108
            cell_date.VerticalAlignment = -4108
            cell_date.Font.Size = 11
            cell_date.Font.Bold = False

        current_row = 6
        last_group = None
        lookup_end_col = get_column_letter(max_col)

        for item in selected_rows:
            grp_title = _row_field(item, "group_title", u"") or u""
            s_num = _row_field(item, "number", u"") or u""
            s_name = _row_field(item, "name", u"") or u""
            rev_map = _row_field(item, "rev_numbers_by_id", None)
            sheet_el = _row_field(item, "sheet", None)

            if grp_title and grp_title != last_group:
                if current_row > 6:
                    ws.Rows(current_row).RowHeight = 20.0
                    current_row += 1

                ws.Rows(current_row).RowHeight = 20.0
                grp_cell = ws.Cells(current_row, 1)
                grp_cell.Value2 = grp_title
                grp_cell.Font.Size = 13
                grp_cell.Font.Bold = True
                grp_cell.HorizontalAlignment = -4108
                grp_cell.VerticalAlignment = -4108

                grp_range = ws.Range(ws.Cells(current_row, 1), ws.Cells(current_row, last_rev_col))
                grp_range.Interior.Color = 11382189

                last_group = grp_title
                current_row += 1

            ws.Rows(current_row).RowHeight = 20.0

            cell_num = ws.Cells(current_row, 1)
            cell_num.Value2 = s_num
            cell_num.Font.Size = 13
            cell_num.HorizontalAlignment = -4108
            cell_num.VerticalAlignment = -4108

            cell_name = ws.Cells(current_row, 2)
            cell_name.Value2 = s_name
            cell_name.Font.Size = 13
            cell_name.HorizontalAlignment = -4131
            cell_name.VerticalAlignment = -4108

            formula_str = '=LOOKUP(2,1/((E{r}:{c_end}{r}<>"")*(E{r}:{c_end}{r}<>0)),E{r}:{c_end}{r})'.format(
                r=current_row,
                c_end=lookup_end_col,
            )
            cell_curr = ws.Cells(current_row, 4)
            cell_curr.Formula = formula_str
            cell_curr.Font.Size = 13
            cell_curr.HorizontalAlignment = -4108
            cell_curr.VerticalAlignment = -4108
            cell_curr.Interior.Color = 14017275

            for i, rev in enumerate(revisions):
                c_idx = 5 + i
                rid_int = rev.get("id_int", get_id_val(rev.get("id")))
                if rev_map is not None:
                    rev_num = rev_map.get(rid_int, u"")
                elif sheet_el is not None:
                    rev_num = sheet_el.GetRevisionNumberOnSheet(rev["id"])
                else:
                    rev_num = u""

                if rev_num:
                    cell_rev = ws.Cells(current_row, c_idx)
                    cell_rev.Value2 = rev_num
                    cell_rev.Font.Size = 13
                    cell_rev.HorizontalAlignment = -4108
                    cell_rev.VerticalAlignment = -4108

            current_row += 1

        data_table_range = ws.Range(ws.Cells(3, 1), ws.Cells(current_row - 1, last_rev_col))
        data_table_range.Borders.LineStyle = 1
        data_table_range.Borders.Weight = 2
        data_table_range.Borders.Color = 0

        wb.SaveAs(save_path)
    finally:
        if wb is not None:
            try:
                wb.Close(False)
            except Exception:
                pass
            if Marshal is not None:
                Marshal.ReleaseComObject(wb)
        if ws is not None and Marshal is not None:
            Marshal.ReleaseComObject(ws)
        if excel_app is not None:
            try:
                excel_app.Quit()
            except Exception:
                pass
            if Marshal is not None:
                Marshal.ReleaseComObject(excel_app)


def export_drawing_register_csv(selected_rows, revisions, save_path):
    """Export selected DrawingRegisterRow matrix as UTF-8 BOM CSV with per-revision columns."""
    def _csv_esc(val):
        s = (val or u"").replace(u'"', u'""')
        return u'"{}"'.format(s)

    base_headers = [
        u"Nhóm / Tầng",
        u"Sheet Number",
        u"Tên Sheet",
        u"Loại",
        u"Assembly",
        u"Giai Đoạn (Issue)",
        u"Current Rev",
    ]
    rev_headers = []
    for rev in revisions:
        dt = (rev.get("date_raw") or u"").strip()
        seq = rev.get("seq", 0)
        if dt:
            rev_headers.append(u"Rev [Seq {:02d}] ({})".format(seq, dt))
        else:
            rev_headers.append(u"Rev [Seq {:02d}]".format(seq))

    with codecs.open(save_path, "w", "utf-8-sig") as f:
        f.write(u",".join(_csv_esc(h) for h in (base_headers + rev_headers)) + u"\r\n")
        for r in selected_rows:
            rev_map = _row_field(r, "rev_numbers_by_id", {}) or {}
            cols = [
                _row_field(r, "GroupDisplay", u""),
                _row_field(r, "SheetNumber", u""),
                _row_field(r, "SheetName", u""),
                _row_field(r, "TypeLabel", u""),
                _row_field(r, "AssemblyName", u""),
                _row_field(r, "IssueStatus", u""),
                _row_field(r, "CurrentRev", u""),
            ]
            for rev in revisions:
                rid_int = rev.get("id_int", get_id_val(rev.get("id")))
                cols.append(rev_map.get(rid_int, u""))
            f.write(u",".join(_csv_esc(c) for c in cols) + u"\r\n")
