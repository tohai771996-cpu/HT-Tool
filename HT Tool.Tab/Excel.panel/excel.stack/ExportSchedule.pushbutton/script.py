# -*- coding: utf-8 -*-
"""
HT Tool - Export Schedule to Excel (Two-Way Roundtrip Sync + Live Formulas)
Hỗ trợ tương thích toàn diện Revit 2024, 2025, 2026.
Tự động trích xuất công thức từ Family Editor (In-Memory Family Cache),
dịch sang công thức Excel sống động (Live Formulas) với hàm IF lồng nhau,
Lượng giác (DEGREES/RADIANS), Pitago, và khử đơn vị Revit.
Tuyệt đối không gây lỗi bảng trắng (Output Window) - Bắt lỗi an toàn qua TaskDialog.
"""
import os
import re
import sys
import traceback
import clr
import System
from System.Runtime.InteropServices import Marshal

# Tham chiếu Revit API
clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")
from Autodesk.Revit.DB import *
from Autodesk.Revit.UI import TaskDialog, TaskDialogCommonButtons, TaskDialogResult

# Tham chiếu Windows Forms cho hộp thoại chọn file native
clr.AddReference("System.Windows.Forms")
from System.Windows.Forms import SaveFileDialog, DialogResult


def get_id_val(eid_or_elem):
    """Lấy giá trị ID tương thích an toàn cả Revit 2024, 2025 và 2026 (Int64 Value vs Int32 IntegerValue)."""
    if eid_or_elem is None:
        return 0
    if hasattr(eid_or_elem, 'Id'):
        eid = eid_or_elem.Id
    else:
        eid = eid_or_elem
    if hasattr(eid, 'Value'):
        return eid.Value
    elif hasattr(eid, 'IntegerValue'):
        return eid.IntegerValue
    try:
        return int(eid)
    except Exception:
        return 0


def make_element_id(val):
    """Tạo đối tượng ElementId tương thích cả Revit 2024 (Int32/Int64) và 2025-2026 (Int64)."""
    try:
        return ElementId(System.Int64(val))
    except Exception:
        try:
            return ElementId(System.Int32(val))
        except Exception:
            return None


def is_boolean_parameter(param):
    """Kiểm tra an toàn kiểu tham số Yes/No (Boolean) trên Revit 2024-2026."""
    if not param:
        return False
    try:
        defn = param.Definition
        if hasattr(defn, 'GetDataType'):
            dt = defn.GetDataType()
            if dt and hasattr(dt, 'TypeId'):
                tid = str(dt.TypeId).lower()
                return ('boolean' in tid) or ('yesno' in tid)
        if hasattr(defn, 'ParameterType'):
            return 'yesno' in str(defn.ParameterType).lower()
    except Exception:
        pass
    return False


def get_param_from_element(doc, el, param_id, param_name, fallback_names=None):
    """
    Tìm Parameter trên đối tượng (Instance, Type, Assembly Members, Subcomponents)
    với thuật toán quét đa tầng toàn diện.
    """
    if not el or not el.IsValidObject:
        return None

    param_id_val = get_id_val(param_id)
    names_to_try = []
    if param_name:
        names_to_try.append(param_name)
    if fallback_names:
        for fn in fallback_names:
            if fn and fn not in names_to_try:
                names_to_try.append(fn)

    p_guid = None
    p_defn = None
    if param_id_val and param_id_val > 0:
        try:
            p_elem = doc.GetElement(make_element_id(param_id_val))
            if p_elem:
                if hasattr(p_elem, 'GuidValue'):
                    p_guid = p_elem.GuidValue
                if hasattr(p_elem, 'GetDefinition'):
                    p_defn = p_elem.GetDefinition()
        except Exception:
            pass

    def search_in_container(elem):
        if not elem or not elem.IsValidObject:
            return None

        # 1. Tìm qua Guid
        if p_guid is not None:
            try:
                p = elem.get_Parameter(p_guid)
                if p:
                    return p
            except Exception:
                pass

        # 2. Tìm qua Definition
        if p_defn is not None:
            try:
                p = elem.get_Parameter(p_defn)
                if p:
                    return p
            except Exception:
                pass

        # 3. Quét trực tiếp trên elem.Parameters theo param_id_val
        if param_id_val != 0 and param_id_val != get_id_val(ElementId.InvalidElementId):
            try:
                for p in elem.Parameters:
                    if get_id_val(p.Id) == param_id_val:
                        return p
            except Exception:
                pass

            if param_id_val < 0:
                try:
                    bip = System.Enum.ToObject(BuiltInParameter, System.Int32(param_id_val))
                    p = elem.get_Parameter(bip)
                    if p:
                        return p
                except Exception:
                    pass

        # 4. Tra cứu theo Tên
        for cand_name in names_to_try:
            clean_name = cand_name.strip()
            try:
                p = elem.LookupParameter(clean_name)
                if p:
                    return p
            except Exception:
                pass

            clean_name_lower = clean_name.lower()
            try:
                for p in elem.Parameters:
                    if p.Definition and p.Definition.Name.strip().lower() == clean_name_lower:
                        return p
            except Exception:
                pass

            norm_name = re.sub(r'[^a-zA-Z0-9]', '', clean_name_lower)
            if norm_name:
                try:
                    for p in elem.Parameters:
                        if p.Definition:
                            p_norm = re.sub(r'[^a-zA-Z0-9]', '', p.Definition.Name.strip().lower())
                            if p_norm == norm_name:
                                return p
                except Exception:
                    pass

        return None

    # Tìm trên Instance
    p = search_in_container(el)
    if p:
        return p

    # Tìm trên ElementType
    try:
        tid = el.GetTypeId()
        if tid and tid != ElementId.InvalidElementId:
            el_type = doc.GetElement(tid)
            if el_type:
                p = search_in_container(el_type)
                if p:
                    return p
    except Exception:
        pass

    # Tìm trên Assembly Members
    if hasattr(el, 'GetMemberIds'):
        try:
            for mid in el.GetMemberIds():
                m_elem = doc.GetElement(mid)
                if m_elem:
                    p = search_in_container(m_elem)
                    if p:
                        return p
                    mtid = m_elem.GetTypeId()
                    if mtid and mtid != ElementId.InvalidElementId:
                        mt_elem = doc.GetElement(mtid)
                        if mt_elem:
                            p = search_in_container(mt_elem)
                            if p:
                                return p
        except Exception:
            pass

    # Tìm trên Subcomponents
    if hasattr(el, 'GetSubComponentIds'):
        try:
            for scid in el.GetSubComponentIds():
                sc_elem = doc.GetElement(scid)
                if sc_elem:
                    p = search_in_container(sc_elem)
                    if p:
                        return p
                    sctid = sc_elem.GetTypeId()
                    if sctid and sctid != ElementId.InvalidElementId:
                        sct_elem = doc.GetElement(sctid)
                        if sct_elem:
                            p = search_in_container(sct_elem)
                            if p:
                                return p
        except Exception:
            pass

    # Tìm trên Assembly cha
    if hasattr(el, 'AssemblyInstanceId'):
        try:
            assemb_id = el.AssemblyInstanceId
            if assemb_id and assemb_id != ElementId.InvalidElementId:
                assemb_elem = doc.GetElement(assemb_id)
                if assemb_elem:
                    p = search_in_container(assemb_elem)
                    if p:
                        return p
        except Exception:
            pass

    return None


def format_param_value(doc, param):
    """Định dạng giá trị Parameter thành chuỗi hiển thị tương tự Revit Schedule."""
    if not param or not param.HasValue:
        return ""
    try:
        st = param.StorageType
        if st == StorageType.String:
            return param.AsString() or ""

        elif st == StorageType.Integer:
            if is_boolean_parameter(param):
                return "Yes" if param.AsInteger() == 1 else "No"
            return str(param.AsInteger())

        elif st == StorageType.Double:
            val_str = param.AsValueString()
            if val_str:
                return val_str
            return "{0:g}".format(param.AsDouble())

        elif st == StorageType.ElementId:
            val_str = param.AsValueString()
            if val_str:
                return val_str
            eid = param.AsElementId()
            if eid and get_id_val(eid) != get_id_val(ElementId.InvalidElementId):
                sub_el = doc.GetElement(eid)
                if sub_el:
                    return sub_el.Name
                return str(get_id_val(eid))
            return ""
    except Exception:
        return ""
    return ""


def get_excel_app():
    """Khởi tạo Microsoft Excel Application qua COM Interop."""
    try:
        clr.AddReference("Microsoft.Office.Interop.Excel")
        from Microsoft.Office.Interop import Excel
        return Excel.ApplicationClass()
    except Exception:
        excel_type = System.Type.GetTypeFromProgID("Excel.Application")
        if excel_type is None:
            raise Exception("Không tìm thấy Microsoft Excel trên máy tính. Vui lòng cài đặt MS Excel để sử dụng tính năng này.")
        return System.Activator.CreateInstance(excel_type)


# ==============================================================================
# BỘ DỊCH CÔNG THỨC REVIT -> EXCEL FORMULA TRANSLATOR ENGINE
# ==============================================================================

def get_column_letter(col_idx):
    """Chuyển đổi số thứ tự cột 1-based thành ký tự chữ cái Excel (1 -> A, 2 -> B, 27 -> AA)."""
    result = ""
    while col_idx > 0:
        col_idx, remainder = divmod(col_idx - 1, 26)
        result = chr(65 + remainder) + result
    return result


def wrap_func_with_degrees(s, func_name):
    """Bọc hàm lượng giác ngược (atan, asin, acos) bằng DEGREES(FUNC(...)) để ra số đo độ chuẩn."""
    idx = 0
    while True:
        pos = s.lower().find(func_name.lower() + '(', idx)
        if pos == -1:
            break
        if pos > 0 and s[pos - 1].isalpha():
            idx = pos + len(func_name)
            continue
        start_paren = pos + len(func_name)
        count = 1
        i = start_paren + 1
        found_close = -1
        while i < len(s):
            if s[i] == '(':
                count += 1
            elif s[i] == ')':
                count -= 1
                if count == 0:
                    found_close = i
                    break
            i += 1
        if found_close != -1:
            inner = s[start_paren + 1 : found_close]
            replacement = 'DEGREES(' + func_name.upper() + '(' + inner + '))'
            s = s[:pos] + replacement + s[found_close + 1:]
            idx = pos + len(replacement)
        else:
            idx = pos + len(func_name) + 1
    return s


def wrap_func_with_radians(s, func_name):
    """Bọc đối số hàm lượng giác xuôi (sin, cos, tan) bằng RADIANS(...) để Excel tính theo góc độ."""
    idx = 0
    while True:
        pos = s.lower().find(func_name.lower() + '(', idx)
        if pos == -1:
            break
        if pos > 0 and s[pos - 1].isalpha():
            idx = pos + len(func_name)
            continue
        start_paren = pos + len(func_name)
        count = 1
        i = start_paren + 1
        found_close = -1
        while i < len(s):
            if s[i] == '(':
                count += 1
            elif s[i] == ')':
                count -= 1
                if count == 0:
                    found_close = i
                    break
            i += 1
        if found_close != -1:
            inner = s[start_paren + 1 : found_close]
            replacement = func_name.upper() + '(RADIANS(' + inner + '))'
            s = s[:pos] + replacement + s[found_close + 1:]
            idx = pos + len(replacement)
        else:
            idx = pos + len(func_name) + 1
    return s


def fix_round_funcs(s):
    """Chuyển đổi các hàm làm tròn Revit 1 đối số round(x) thành cú pháp Excel 2 đối số ROUND(x, 0)."""
    for fn in ['roundup', 'rounddown', 'round']:
        idx = 0
        while True:
            pos = s.lower().find(fn + '(', idx)
            if pos == -1:
                break
            if pos > 0 and s[pos - 1].isalpha():
                idx = pos + len(fn)
                continue
            start_paren = pos + len(fn)
            count = 1
            i = start_paren + 1
            found_close = -1
            comma_count = 0
            while i < len(s):
                if s[i] == '(':
                    count += 1
                elif s[i] == ')':
                    count -= 1
                    if count == 0:
                        found_close = i
                        break
                elif s[i] == ',' and count == 1:
                    comma_count += 1
                i += 1
            if found_close != -1:
                inner = s[start_paren + 1 : found_close]
                if comma_count == 0:
                    replacement = fn.upper() + '(' + inner + ', 0)'
                else:
                    replacement = fn.upper() + '(' + inner + ')'
                s = s[:pos] + replacement + s[found_close + 1:]
                idx = pos + len(replacement)
            else:
                idx = pos + len(fn) + 1
    return s


def translate_revit_formula(formula, param_to_cell, fallback_values=None):
    """
    Chuyển đổi chuỗi công thức Revit Family sang công thức Excel tương thích:
    - Bảo toàn các chuỗi ký tự trong ngoặc kép (vd: "Micro Mini", "Standard")
    - Loại bỏ đơn vị Revit (mm, cm, m, ft, in, deg, °) đứng sau số
    - Bọc hàm lượng giác DEGREES / RADIANS
    - Chuyển hàm IF lồng nhau, AND, OR, NOT, SQRT, ABS, PI
    - Ánh xạ tên Parameter sang tọa độ ô Excel (K3, G3, v.v.)
    - Điền giá trị hằng số cho tham số không có trong Schedule (Phương án A)
    """
    if not formula:
        return ""

    # 1. Bảo vệ chuỗi ký tự trong ngoặc kép
    strings = []
    def save_str(m):
        strings.append(m.group(0))
        return "__STR_" + str(len(strings) - 1) + "__"

    s = re.sub(r'\"[^\"]*\"', save_str, str(formula).strip())

    # 2. Xóa các ký hiệu đơn vị sau số hạng (vd: 850 mm -> 850, 0 mm -> 0, 90° -> 90)
    s = re.sub(r'(?<=\d)\s*(?:mm|cm|m|ft|in|deg|°)\b|(?<=\d)\s*°', '', s, flags=re.IGNORECASE)

    # 3. Xử lý các hàm lượng giác góc độ
    for fn in ['atan', 'asin', 'acos']:
        s = wrap_func_with_degrees(s, fn)
    for fn in ['sin', 'cos', 'tan']:
        s = wrap_func_with_radians(s, fn)

    # 4. Xử lý hàm làm tròn
    s = fix_round_funcs(s)

    # 5. Chuẩn hóa tên các hàm logic và toán học cơ bản
    s = re.sub(r'\bif\s*\(', 'IF(', s, flags=re.IGNORECASE)
    s = re.sub(r'\band\s*\(', 'AND(', s, flags=re.IGNORECASE)
    s = re.sub(r'\bor\s*\(', 'OR(', s, flags=re.IGNORECASE)
    s = re.sub(r'\bnot\s*\(', 'NOT(', s, flags=re.IGNORECASE)
    s = re.sub(r'\bsqrt\s*\(', 'SQRT(', s, flags=re.IGNORECASE)
    s = re.sub(r'\babs\s*\(', 'ABS(', s, flags=re.IGNORECASE)
    s = re.sub(r'\bpi\s*\(\s*\)', 'PI()', s, flags=re.IGNORECASE)

    # 6. Thay thế tên Parameter bằng tọa độ ô Excel (Ưu tiên tên dài trước để không bị đè)
    sorted_params = sorted(param_to_cell.keys(), key=lambda x: len(x), reverse=True)
    for p_name in sorted_params:
        cell_ref = param_to_cell[p_name]
        pattern = r'\b' + re.escape(p_name) + r'\b'
        s = re.sub(pattern, cell_ref, s, flags=re.IGNORECASE)

    # 7. Thay thế các tham số không có trong Schedule bằng giá trị thực tế (Phương án A)
    if fallback_values:
        sorted_fallbacks = sorted(fallback_values.keys(), key=lambda x: len(x), reverse=True)
        for fb_name in sorted_fallbacks:
            val = str(fallback_values[fb_name])
            pattern = r'\b' + re.escape(fb_name) + r'\b'
            s = re.sub(pattern, val, s, flags=re.IGNORECASE)

    # 8. Phục hồi chuỗi ký tự trong ngoặc kép
    for i, orig_str in enumerate(strings):
        s = s.replace("__STR_" + str(i) + "__", orig_str)

    res = s.strip()
    if not res.startswith("="):
        res = "=" + res
    return res


def collect_family_formulas(doc, elements):
    """
    Quét tìm các Family duy nhất liên quan đến các cấu kiện trong Schedule
    (qua Instance trực tiếp, Assembly Members hoặc Subcomponents).
    Mở ngầm mỗi Family đúng 1 lần duy nhất để đọc toàn bộ FamilyParameter.Formula,
    lưu vào bộ nhớ đệm (In-Memory Cache) và đóng Family ngay lập tức mà không lưu.
    """
    unique_families = {}
    elem_to_fam_ids = {}
    fam_formulas = {}
    global_formulas = {}

    for el in elements:
        if not el or not el.IsValidObject:
            continue
        el_id = get_id_val(el.Id)
        fids = []

        # 1. FamilyInstance trực tiếp
        if isinstance(el, FamilyInstance) and el.Symbol and el.Symbol.Family:
            f = el.Symbol.Family
            fid = get_id_val(f.Id)
            fids.append(fid)
            unique_families[fid] = f

        # 2. Thành viên của Assembly
        if hasattr(el, 'GetMemberIds'):
            try:
                for mid in el.GetMemberIds():
                    m = doc.GetElement(mid)
                    if m and isinstance(m, FamilyInstance) and m.Symbol and m.Symbol.Family:
                        f = m.Symbol.Family
                        fid = get_id_val(f.Id)
                        if fid not in fids:
                            fids.append(fid)
                        unique_families[fid] = f
            except Exception:
                pass

        # 3. Sub-components (Nested Families)
        if hasattr(el, 'GetSubComponentIds'):
            try:
                for scid in el.GetSubComponentIds():
                    sc = doc.GetElement(scid)
                    if sc and isinstance(sc, FamilyInstance) and sc.Symbol and sc.Symbol.Family:
                        f = sc.Symbol.Family
                        fid = get_id_val(f.Id)
                        if fid not in fids:
                            fids.append(fid)
                        unique_families[fid] = f
            except Exception:
                pass

        elem_to_fam_ids[el_id] = fids

    # Mở ngầm từng Family đúng 1 lần duy nhất để trích xuất Formula
    for fid, fam in unique_families.items():
        if not fam or not fam.IsValidObject or not fam.IsEditable:
            continue
        fam_doc = None
        try:
            fam_doc = doc.EditFamily(fam)
            if fam_doc:
                mgr = fam_doc.FamilyManager
                param_map = {}
                for fp in mgr.Parameters:
                    try:
                        fmla = fp.Formula
                        if fmla and str(fmla).strip():
                            p_name = fp.Definition.Name.strip()
                            param_map[p_name.lower()] = str(fmla).strip()
                            if p_name.lower() not in global_formulas:
                                global_formulas[p_name.lower()] = str(fmla).strip()
                    except Exception:
                        pass
                fam_formulas[fid] = param_map
        except Exception:
            pass
        finally:
            if fam_doc:
                try:
                    fam_doc.Close(False)  # Đóng ngay lập tức, không lưu
                except Exception:
                    pass

    return fam_formulas, elem_to_fam_ids, global_formulas


def main():
    # 1. KIỂM TRA TÀI LIỆU VÀ SCHEDULE HIỆN TẠI
    try:
        uidoc = __revit__.ActiveUIDocument
        doc = uidoc.Document if uidoc else None
    except Exception:
        doc = None

    if not doc:
        TaskDialog.Show("HT Tool - Cảnh Báo", "Không tìm thấy dự án Revit đang mở!")
        return

    active_view = doc.ActiveView
    if not active_view or not isinstance(active_view, ViewSchedule) or active_view.IsTemplate:
        view_title = active_view.Name if active_view else "None"
        TaskDialog.Show(
            "HT Tool - Cảnh Báo",
            "Vui lòng mở một bảng Thống kê (ViewSchedule) đang hoạt động trong Revit trước khi xuất dữ liệu!\n\n(View hiện tại của bạn: '{}')".format(view_title)
        )
        return

    sched_def = active_view.Definition
    field_order = sched_def.GetFieldOrder()

    # 2. LẤY CÁC TRƯỜNG DỮ LIỆU ĐANG HIỂN THỊ
    schedule_fields = []
    for f_id in field_order:
        try:
            f = sched_def.GetField(f_id)
            if not f.IsHidden:
                schedule_fields.append(f)
        except Exception:
            pass

    if not schedule_fields:
        TaskDialog.Show("HT Tool - Thông Báo", "Bảng Schedule này không có cột hiển thị nào để xuất!")
        return

    # 3. LẤY CÁC ĐỐI TƯỢNG (ELEMENTS) TRONG SCHEDULE
    elements = []
    try:
        col = FilteredElementCollector(doc, active_view.Id)
        elements = [el for el in col.ToElements() if el and el.IsValidObject]
    except Exception:
        elements = []

    if not elements:
        try:
            cat_id = sched_def.CategoryId
            if cat_id and get_id_val(cat_id) != get_id_val(ElementId.InvalidElementId):
                col = FilteredElementCollector(doc).OfCategoryId(cat_id).WhereElementIsNotElementType()
                elements = [el for el in col.ToElements() if el and el.IsValidObject]
        except Exception:
            elements = []

    if not elements:
        TaskDialog.Show("HT Tool - Thông Báo", "Bảng Schedule hiện tại không chứa phần tử (Element) nào!")
        return

    # Sắp xếp elements theo Sort/Group fields của Schedule nếu có
    sort_group_fields = sched_def.GetSortGroupFields()
    if sort_group_fields and len(sort_group_fields) > 0:
        try:
            def sort_key_func(el):
                keys = []
                for sgf in sort_group_fields:
                    try:
                        sf = sched_def.GetField(sgf.FieldId)
                        p = get_param_from_element(doc, el, sf.ParameterId, sf.ColumnHeading or sf.GetName())
                        keys.append(format_param_value(doc, p))
                    except Exception:
                        keys.append("")
                return tuple(keys)
            elements.sort(key=sort_key_func)
        except Exception:
            pass

    # 4. THU THẬP CÔNG THỨC FAMILY BẰNG CƠ CHẾ IN-MEMORY CACHE
    fam_formulas, elem_to_fam_ids, global_formulas = collect_family_formulas(doc, elements)

    # 5. PHÂN LOẠI CỘT: READ-ONLY vs EDITABLE
    columns_info = []
    for f in schedule_fields:
        try:
            raw_name = f.ColumnHeading if f.ColumnHeading else f.GetName()
        except Exception:
            raw_name = "Column"

        real_name = ""
        sc_name = ""
        try:
            real_name = f.GetName() or ""
            sc = f.GetSchedulableField()
            if sc:
                sc_name = sc.GetName(doc) or ""
        except Exception:
            pass

        fallbacks = [x for x in [real_name, sc_name] if x and x != raw_name]

        param_id = f.ParameterId
        p_id_val = get_id_val(param_id)

        is_readonly = False
        try:
            if f.FieldType in [ScheduleFieldType.Formula, ScheduleFieldType.CombinedParameter]:
                is_readonly = True
        except Exception:
            pass

        # Kiểm tra nếu tham số này có công thức trong Family
        col_name_lower = raw_name.strip().lower()
        has_formula = (col_name_lower in global_formulas) or any(fb.strip().lower() in global_formulas for fb in fallbacks)
        if has_formula:
            is_readonly = True

        if p_id_val == get_id_val(ElementId.InvalidElementId):
            is_readonly = True
        else:
            sample_params = []
            for sample_el in elements[:15]:
                p = get_param_from_element(doc, sample_el, param_id, raw_name, fallbacks)
                if p:
                    sample_params.append(p)
            if sample_params and all(p.IsReadOnly for p in sample_params):
                is_readonly = True

        display_header = raw_name + " [Read-Only]" if is_readonly else raw_name
        metadata_tag = "READ_ONLY" if is_readonly else (str(p_id_val) if p_id_val != get_id_val(ElementId.InvalidElementId) else raw_name)

        columns_info.append({
            'raw_name': raw_name,
            'param_id': param_id,
            'is_readonly': is_readonly,
            'display_header': display_header,
            'metadata_tag': metadata_tag,
            'fallbacks': fallbacks
        })

    # 6. CHỌN ĐƯỜNG DẪN LƯU FILE EXCEL (NATIVE SAVE FILE DIALOG)
    clean_sched_name = re.sub(r'[\\/*?:"<>|]', "_", active_view.Name)
    clean_doc_title = re.sub(r'[\\/*?:"<>|]', "_", doc.Title)
    default_name = "{}_{}.xlsx".format(clean_doc_title, clean_sched_name)

    sfd = SaveFileDialog()
    sfd.Title = "Lưu bảng Schedule ra file Excel (HT Tool)"
    sfd.Filter = "Excel Workbook (*.xlsx)|*.xlsx"
    sfd.FileName = default_name

    if sfd.ShowDialog() != DialogResult.OK:
        return

    save_path = sfd.FileName

    # 7. TẠO MẢNG DỮ LIỆU .NET (SIÊU TỐC)
    total_rows = len(elements) + 2  # Row 1: Header, Row 2: Metadata, Row 3+: Dữ liệu
    total_cols = len(columns_info) + 1  # Cột 1: Element ID, Cột 2..N: Các trường Schedule

    arr = System.Array.CreateInstance(System.Object, total_rows, total_cols)

    # Dòng 1: Header hiển thị
    arr[0, 0] = "Element ID [DO NOT EDIT]"
    for c_idx, c_info in enumerate(columns_info):
        arr[0, c_idx + 1] = c_info['display_header']

    # Dòng 2: Metadata ẩn phục vụ đối soát khi Import
    arr[1, 0] = "ELEMENT_ID"
    for c_idx, c_info in enumerate(columns_info):
        arr[1, c_idx + 1] = c_info['metadata_tag']

    # Dòng 3 trở đi: Dữ liệu cấu kiện (kèm công thức sống nếu có)
    for r_idx, el in enumerate(elements):
        arr[r_idx + 2, 0] = get_id_val(el.Id)
        excel_row = r_idx + 3

        # Xây dựng bản đồ tham số -> tọa độ ô Excel cho dòng hiện tại
        param_to_cell = {}
        for other_c_idx, other_c_info in enumerate(columns_info):
            col_letter = get_column_letter(other_c_idx + 2)
            cell_addr = "{}{}".format(col_letter, excel_row)
            param_to_cell[other_c_info['raw_name'].strip().lower()] = cell_addr
            for fb in other_c_info.get('fallbacks', []):
                param_to_cell[fb.strip().lower()] = cell_addr

        el_fam_ids = elem_to_fam_ids.get(get_id_val(el.Id), [])

        for c_idx, c_info in enumerate(columns_info):
            col_name_lower = c_info['raw_name'].strip().lower()

            # Dò tìm công thức của cột này
            target_formula = None
            for fid in el_fam_ids:
                if fid in fam_formulas and col_name_lower in fam_formulas[fid]:
                    target_formula = fam_formulas[fid][col_name_lower]
                    break
            if not target_formula and col_name_lower in global_formulas:
                target_formula = global_formulas[col_name_lower]

            if not target_formula:
                for fb in c_info.get('fallbacks', []):
                    fb_lower = fb.strip().lower()
                    for fid in el_fam_ids:
                        if fid in fam_formulas and fb_lower in fam_formulas[fid]:
                            target_formula = fam_formulas[fid][fb_lower]
                            break
                    if target_formula:
                        break
                    if fb_lower in global_formulas:
                        target_formula = global_formulas[fb_lower]
                        break

            # Nếu tìm thấy công thức -> Dịch sang công thức Excel
            excel_cell_val = None
            if target_formula:
                try:
                    # Thu thập các tham số fallback không có trong Schedule (Phương án A)
                    fallback_values = {}
                    tokens = re.findall(r'[a-zA-Z_][a-zA-Z0-9_\s]*[a-zA-Z0-9_]|[a-zA-Z_]', target_formula)
                    for tok in tokens:
                        tok_clean = tok.strip()
                        tok_lower = tok_clean.lower()
                        if tok_lower in ['if', 'and', 'or', 'not', 'sqrt', 'abs', 'round', 'roundup', 'rounddown', 'sin', 'cos', 'tan', 'asin', 'acos', 'atan', 'pi']:
                            continue
                        if tok_lower in param_to_cell:
                            continue
                        p_fb = get_param_from_element(doc, el, None, tok_clean)
                        if p_fb and p_fb.HasValue:
                            val_str = format_param_value(doc, p_fb)
                            pure_num = re.sub(r'[^\d.,\-+]', '', val_str).replace(',', '.')
                            if pure_num:
                                fallback_values[tok_clean] = pure_num

                    excel_cell_val = translate_revit_formula(target_formula, param_to_cell, fallback_values)
                except Exception:
                    excel_cell_val = None

            # Nếu không có công thức hoặc dịch lỗi -> Lấy giá trị tĩnh bình thường
            if not excel_cell_val:
                p = get_param_from_element(doc, el, c_info['param_id'], c_info['raw_name'], c_info.get('fallbacks'))
                excel_cell_val = format_param_value(doc, p)

            arr[r_idx + 2, c_idx + 1] = excel_cell_val

    # 8. XUẤT RA EXCEL QUA INTEROP & FORMAT BẢNG CHUYÊN NGHIỆP
    excel_app = None
    wb = None
    ws = None
    try:
        excel_app = get_excel_app()
        excel_app.Visible = False
        excel_app.DisplayAlerts = False

        wb = excel_app.Workbooks.Add()
        ws = wb.ActiveSheet
        sheet_title = (active_view.Name[:30]).replace(":", "_").replace("/", "_").replace("\\", "_")
        try:
            ws.Name = sheet_title
        except Exception:
            pass

        # Gán toàn bộ mảng dữ liệu qua thuộc tính Formula (hỗ trợ cả công thức sống và giá trị)
        data_range = ws.Range(ws.Cells(1, 1), ws.Cells(total_rows, total_cols))
        data_range.Formula = arr

        # Ẩn dòng Metadata (Row 2) để người dùng không bị rối
        try:
            ws.Rows(2).Hidden = True
        except Exception:
            pass

        # Định dạng Header dòng 1
        try:
            hdr_range = ws.Range(ws.Cells(1, 1), ws.Cells(1, total_cols))
            hdr_range.Font.Bold = True
            hdr_range.RowHeight = 28
            hdr_range.VerticalAlignment = -4108

            # Cột A (Element ID): Xám đậm
            col_a_hdr = ws.Cells(1, 1)
            col_a_hdr.Interior.Color = 14540253
            col_a_hdr.HorizontalAlignment = -4108

            # Tô màu các cột dữ liệu
            for c_idx, c_info in enumerate(columns_info):
                cell = ws.Cells(1, c_idx + 2)
                cell.HorizontalAlignment = -4108
                if c_info['is_readonly']:
                    cell.Interior.Color = 15329769
                    cell.Font.Italic = True
                    cell.Font.Color = 8421504
                else:
                    cell.Interior.Color = 14811090
                    cell.Font.Color = 0

            # Cột ID căn giữa, màu chữ xám
            col_a_data = ws.Range(ws.Cells(3, 1), ws.Cells(total_rows, 1))
            col_a_data.HorizontalAlignment = -4108
            col_a_data.Font.Color = 7895160

            # Kẻ viền bảng
            data_range.Borders.LineStyle = 1
            data_range.Borders.Weight = 2
            data_range.Borders.Color = 13816530

            # Cố định dòng Header
            ws.Application.ActiveWindow.SplitRow = 2
            ws.Application.ActiveWindow.FreezePanes = True

            # AutoFit các cột
            ws.Columns.AutoFit()
        except Exception:
            pass

        # Lưu file
        wb.SaveAs(save_path)

    finally:
        if wb:
            try:
                wb.Close(False)
            except Exception:
                pass
            Marshal.ReleaseComObject(wb)
        if ws:
            Marshal.ReleaseComObject(ws)
        if excel_app:
            try:
                excel_app.Quit()
            except Exception:
                pass
            Marshal.ReleaseComObject(excel_app)
        System.GC.Collect()
        System.GC.WaitForPendingFinalizers()

    # 9. THÔNG BÁO HOÀN THÀNH QUA NATIVE TASKDIALOG
    td = TaskDialog("HT Tool - Xuất Thành Công")
    td.MainInstruction = "ĐÃ XUẤT THÀNH CÔNG BẢNG SCHEDULE RA EXCEL!"
    td.MainContent = (
        "• Bảng thống kê: {}\n"
        "• Tổng số cấu kiện: {}\n"
        "• Số lượng cột: {}\n"
        "• Công thức sống (Live Formulas): Đã tự động dịch từ Family sang Excel!\n\n"
        "File lưu tại:\n{}\n\n"
        "Bạn có muốn mở file Excel ngay bây giờ không?"
    ).format(active_view.Name, len(elements), len(columns_info), save_path)
    td.CommonButtons = TaskDialogCommonButtons.Yes | TaskDialogCommonButtons.No

    if td.Show() == TaskDialogResult.Yes:
        try:
            os.startfile(save_path)
        except Exception as ex:
            TaskDialog.Show("HT Tool - Thông Báo", "Không thể mở file Excel tự động: " + str(ex))


if __name__ == '__main__':
    try:
        main()
    except Exception as ex:
        TaskDialog.Show("HT Tool - Export Schedule Error", str(traceback.format_exc()))
