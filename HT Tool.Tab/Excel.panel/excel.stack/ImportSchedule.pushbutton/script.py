# -*- coding: utf-8 -*-
"""
HT Tool - Import Schedule from Excel (Two-Way Roundtrip Sync)
Hỗ trợ tương thích toàn diện Revit 2024, 2025, 2026.
Tự động đối soát dữ liệu, đọc chuẩn xác mảng COM SafeArray (0-based / 1-based).
Thuật toán tìm kiếm Parameter đa tầng (Guid, Definition, Assembly Members, Subcomponents, Alias).
Tuyệt đối không gây lỗi bảng trắng (Output Window) - Bắt lỗi an toàn qua TaskDialog.
"""
import os
import sys
import math
import re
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
from System.Windows.Forms import OpenFileDialog, DialogResult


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


def parse_int_safe(val):
    """Chuyển đổi an toàn chuỗi số từ Excel (kể cả dạng '2556446.0') thành số nguyên int."""
    if val is None:
        return None
    try:
        s = str(val).strip()
        if not s:
            return None
        if s.endswith('.0'):
            s = s[:-2]
        return int(float(s))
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


def get_cell(data, r, c):
    """
    Lấy an toàn giá trị một ô từ mảng 2 chiều COM trong IronPython.
    Xử lý chuẩn xác cả .NET GetValue (1-based với GetLowerBound) và indexer thông thường.
    r: Hàng thứ r (bắt đầu từ 1)
    c: Cột thứ c (bắt đầu từ 1)
    """
    if data is None:
        return ""
    try:
        if hasattr(data, 'GetValue'):
            lb0 = data.GetLowerBound(0)
            lb1 = data.GetLowerBound(1)
            val = data.GetValue(lb0 + r - 1, lb1 + c - 1)
        else:
            val = data[r - 1, c - 1]
        return "" if val is None else val
    except Exception:
        try:
            val = data[r, c]
            return "" if val is None else val
        except Exception:
            return ""


def get_param_from_element(doc, el, param_id_val, param_name, fallback_names=None):
    """
    Tìm Parameter trên đối tượng (Instance, Type, Assembly Members, Subcomponents)
    với thuật toán quét đa tầng toàn diện:
    1. Quét qua GuidValue của SharedParameterElement (nếu param_id_val > 0)
    2. Quét qua Definition của ParameterElement
    3. Quét trực tiếp el.Parameters theo param_id_val
    4. Quét qua BuiltInParameter nếu param_id_val < 0
    5. Tra cứu theo Tên chính xác, Case-Insensitive và Chuẩn hóa ký tự
    6. Lặp lại trên ElementType
    7. Quét trên tất cả các thành viên của Assembly (Assembly Members) nếu el là Assembly
    8. Quét trên các Sub-components / Nested Families
    9. Quét trên Assembly cha nếu el thuộc về Assembly
    """
    if not el or not el.IsValidObject:
        return None

    names_to_try = []
    if param_name:
        names_to_try.append(param_name)
    if fallback_names:
        for fn in fallback_names:
            if fn and fn not in names_to_try:
                names_to_try.append(fn)

    # Thu thập trước Guid và Definition nếu param_id_val là Shared / Project Parameter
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

        # 1. Tìm qua Guid nếu là Shared Parameter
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
        if param_id_val is not None:
            try:
                for p in elem.Parameters:
                    if get_id_val(p.Id) == param_id_val:
                        return p
            except Exception:
                pass

            # BuiltInParameter (ID âm)
            if param_id_val < 0:
                try:
                    bip = System.Enum.ToObject(BuiltInParameter, System.Int32(param_id_val))
                    p = elem.get_Parameter(bip)
                    if p:
                        return p
                except Exception:
                    pass

        # 4. Tra cứu theo danh sách Tên
        for cand_name in names_to_try:
            clean_name = cand_name.strip()
            # a. LookupParameter chuẩn (exact)
            try:
                p = elem.LookupParameter(clean_name)
                if p:
                    return p
            except Exception:
                pass

            # b. Quét case-insensitive trên elem.Parameters
            clean_name_lower = clean_name.lower()
            try:
                for p in elem.Parameters:
                    if p.Definition and p.Definition.Name.strip().lower() == clean_name_lower:
                        return p
            except Exception:
                pass

            # c. Quét chuẩn hóa bỏ qua ký tự khoảng trắng, gạch dưới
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

    # Bước 1: Tìm trên Instance
    p = search_in_container(el)
    if p:
        return p

    # Bước 2: Tìm trên ElementType (Type Parameter)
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

    # Bước 3: Tìm trên các thành viên Assembly (Assembly Members) nếu el là Assembly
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

    # Bước 4: Tìm trên các Sub-Components (Nested Families)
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

    # Bước 5: Nếu đối tượng thuộc về một Assembly cha, tìm trên Assembly cha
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
    """Lấy chuỗi hiển thị hiện tại của Parameter."""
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


def is_value_equal(param, curr_str, new_raw):
    """So sánh thông minh giá trị cũ và mới để tránh ghi đè không cần thiết."""
    new_str = "" if new_raw is None else str(new_raw).strip()
    curr_str = "" if curr_str is None else str(curr_str).strip()

    # Chuẩn hóa nếu Excel ghi dạng "123.0" cho số nguyên
    if new_str.endswith('.0') and curr_str.isdigit():
        if new_str[:-2] == curr_str:
            return True

    if curr_str == new_str:
        return True

    # So sánh Yes/No Boolean
    st = param.StorageType
    if st == StorageType.Integer and is_boolean_parameter(param):
        b_curr = curr_str.lower() in ['yes', 'true', '1', 'có', 'đúng']
        b_new = new_str.lower() in ['yes', 'true', '1', 'có', 'đúng']
        return b_curr == b_new

    # So sánh Double (số thực, kích thước, góc độ)
    if st == StorageType.Double:
        try:
            c1 = re.sub(r'[^\d.,\-+]', '', curr_str).replace(',', '.')
            c2 = re.sub(r'[^\d.,\-+]', '', new_str).replace(',', '.')
            if c1 and c2:
                d1 = float(c1)
                d2 = float(c2)
                if abs(d1 - d2) < 0.001:
                    return True
        except Exception:
            pass

    return False


def set_parameter_value(param, new_val_raw):
    """Gán giá trị mới vào Parameter với cơ chế ép kiểu tự động theo StorageType."""
    if not param or param.IsReadOnly:
        return False, "Tham số chỉ đọc (Read-Only)"

    new_val_str = "" if new_val_raw is None else str(new_val_raw).strip()
    st = param.StorageType

    if st == StorageType.String:
        try:
            param.Set(new_val_str)
            return True, ""
        except Exception as ex:
            return False, str(ex)

    elif st == StorageType.Integer:
        if is_boolean_parameter(param):
            target_int = 1 if new_val_str.lower() in ['yes', 'true', '1', 'có', 'đúng', 'y'] else 0
            try:
                param.Set(target_int)
                return True, ""
            except Exception as ex:
                return False, str(ex)
        else:
            try:
                clean_num = parse_int_safe(new_val_str)
                if clean_num is not None:
                    param.Set(clean_num)
                    return True, ""
            except Exception:
                pass
            try:
                ok = param.SetValueString(new_val_str)
                if ok:
                    return True, ""
            except Exception:
                pass
            return False, "Không thể gán giá trị Integer: " + new_val_str

    elif st == StorageType.Double:
        clean_str = new_val_str.strip()
        clean_no_dot0 = clean_str[:-2] if clean_str.endswith('.0') else clean_str

        # Thử 1: SetValueString theo chuỗi gốc và các biến thể phân cách
        for candidate in [clean_str, clean_no_dot0, clean_str.replace('.', ','), clean_str.replace(',', '.')]:
            try:
                if param.SetValueString(candidate):
                    return True, ""
            except Exception:
                pass

        # Thử 2: Loại bỏ ký tự đơn vị (° hoặc mm) rồi gọi SetValueString
        pure_num_str = re.sub(r'[^\d.,\-+]', '', clean_str)
        if pure_num_str:
            for candidate in [pure_num_str, pure_num_str.replace('.', ','), pure_num_str.replace(',', '.')]:
                try:
                    if param.SetValueString(candidate):
                        return True, ""
                except Exception:
                    pass

        # Thử 3: Nếu là Góc độ (Angle) -> Quy đổi Degrees sang Radians
        try:
            d_val = float(pure_num_str.replace(',', '.'))
            if '°' in new_val_str:
                param.Set(d_val * math.pi / 180.0)
                return True, ""
        except Exception:
            pass

        # Thử 4: Gán trực tiếp qua Set(double)
        try:
            d_val = float(pure_num_str.replace(',', '.'))
            param.Set(d_val)
            return True, ""
        except Exception as ex:
            return False, str(ex)

    elif st == StorageType.ElementId:
        try:
            id_int = parse_int_safe(new_val_str)
            if id_int is not None:
                param.Set(make_element_id(id_int))
                return True, ""
        except Exception:
            pass
        return False, "Không thể chuyển chuỗi thành ElementId"

    return False, "Kiểu tham số không hỗ trợ"


def main():
    # 1. KIỂM TRA TÀI LIỆU REVIT
    try:
        uidoc = __revit__.ActiveUIDocument
        doc = uidoc.Document if uidoc else None
    except Exception:
        doc = None

    if not doc:
        TaskDialog.Show("HT Tool - Cảnh Báo", "Không tìm thấy dự án Revit đang mở!")
        return

    # Thu thập ánh xạ từ Active ViewSchedule nếu đang mở Schedule
    active_sched_map = {}
    if doc.ActiveView and isinstance(doc.ActiveView, ViewSchedule):
        try:
            sdef = doc.ActiveView.Definition
            for fid in sdef.GetFieldOrder():
                sf = sdef.GetField(fid)
                heading = sf.ColumnHeading or ""
                real_name = sf.GetName() or ""
                sc_name = ""
                try:
                    sc = sf.GetSchedulableField()
                    if sc:
                        sc_name = sc.GetName(doc) or ""
                except Exception:
                    pass
                p_id = get_id_val(sf.ParameterId)
                fallbacks = [x for x in [real_name, sc_name] if x and x != heading]
                if heading:
                    active_sched_map[heading] = {'param_id': p_id, 'fallbacks': fallbacks}
                if real_name and real_name not in active_sched_map:
                    active_sched_map[real_name] = {'param_id': p_id, 'fallbacks': fallbacks}
        except Exception:
            pass

    # Ghi nhật ký chẩn đoán sâu ra file Desktop để gỡ rối chính xác
    try:
        debug_log_path = os.path.join(os.path.expanduser("~"), "Desktop", "schedule_debug.txt")
        with open(debug_log_path, "w") as f_dbg:
            f_dbg.write("=== ACTIVE VIEW ===\n")
            av = doc.ActiveView
            f_dbg.write("View Name: {}\n".format(av.Name if av else "None"))
            f_dbg.write("View Type: {}\n".format(type(av).__name__ if av else "None"))
            if av and isinstance(av, ViewSchedule):
                sdef = av.Definition
                cat_el = doc.GetElement(sdef.CategoryId) if sdef.CategoryId and sdef.CategoryId != ElementId.InvalidElementId else None
                f_dbg.write("Category: {}\n".format(cat_el.Name if cat_el else "None"))
                f_dbg.write("--- SCHEDULE FIELDS ---\n")
                for fid in sdef.GetFieldOrder():
                    sf = sdef.GetField(fid)
                    sc = sf.GetSchedulableField() if hasattr(sf, 'GetSchedulableField') else None
                    sc_n = sc.GetName(doc) if sc else "N/A"
                    f_dbg.write("FieldId {}: Heading='{}', GetName='{}', Schedulable='{}', ParamId={}\n".format(
                        get_id_val(sf.FieldId), sf.ColumnHeading, sf.GetName(), sc_n, get_id_val(sf.ParameterId)
                    ))

            f_dbg.write("\n=== ALL ELEMENTS IN ACTIVE SCHEDULE ===\n")
            if av and isinstance(av, ViewSchedule):
                try:
                    sched_elems = list(FilteredElementCollector(doc, av.Id).ToElements())
                    f_dbg.write("Total Elements in Schedule: {}\n".format(len(sched_elems)))
                    for sel in sched_elems[:10]:
                        c_n = sel.Category.Name if sel.Category else "None"
                        f_dbg.write("  SchedElem ID: {}, Cat: '{}', Name: '{}', Class: '{}'\n".format(
                            get_id_val(sel.Id), c_n, sel.Name, sel.GetType().FullName
                        ))
                except Exception as ex_sc:
                    f_dbg.write("Error collector: " + str(ex_sc) + "\n")

            f_dbg.write("\n=== SAMPLE ELEMENTS IN SCHEDULE ===\n")
            for eid_int in [2603205, 2603099, 2603167]:
                try:
                    eid = make_element_id(eid_int)
                    el = doc.GetElement(eid)
                    if not el:
                        f_dbg.write("Element {}: NOT FOUND IN DOC\n".format(eid_int))
                        continue
                    cat_name = el.Category.Name if el.Category else "NoCategory"
                    el_name = el.Name if hasattr(el, 'Name') else "NoName"
                    type_name = "NoType"
                    try:
                        tid = el.GetTypeId()
                        if tid and tid != ElementId.InvalidElementId:
                            t_elem = doc.GetElement(tid)
                            if t_elem:
                                type_name = t_elem.Name
                    except Exception:
                        pass

                    f_dbg.write("Element {}: Cat='{}', Name='{}', Type='{}', Class='{}'\n".format(
                        eid_int, cat_name, el_name, type_name, el.GetType().FullName
                    ))

                    param_list = []
                    try:
                        for p in el.Parameters:
                            p_def_name = p.Definition.Name if p.Definition else "NoDef"
                            param_list.append("[{}] '{}' ({}) = '{}'".format(
                                get_id_val(p.Id), p.Definition.Name if p.Definition else "NoDef", p.StorageType, format_param_value(doc, p)
                            ))
                    except Exception as ex_p:
                        param_list.append("Error reading params: " + str(ex_p))
                    f_dbg.write("  INSTANCE PARAMETERS ({} items):\n".format(len(param_list)))
                    for p_str in param_list:
                        f_dbg.write("    {}\n".format(p_str))

                    try:
                        tid = el.GetTypeId()
                        if tid and tid != ElementId.InvalidElementId:
                            t_elem = doc.GetElement(tid)
                            if t_elem:
                                t_param_list = []
                                for p in t_elem.Parameters:
                                    tp_def_name = p.Definition.Name if p.Definition else "NoDef"
                                    t_param_list.append("[TYPE {}] '{}' ({}) = '{}'".format(
                                        get_id_val(p.Id), tp_def_name, p.StorageType, format_param_value(doc, p)
                                    ))
                                f_dbg.write("  TYPE PARAMETERS ({} items):\n".format(len(t_param_list)))
                                for tp_str in t_param_list:
                                    f_dbg.write("    {}\n".format(tp_str))
                    except Exception:
                        pass

                    if hasattr(el, 'GetMemberIds'):
                        try:
                            f_dbg.write("  Assembly MemberIds: {}\n".format([get_id_val(m) for m in el.GetMemberIds()]))
                        except Exception: pass
                    if hasattr(el, 'GetSubComponentIds'):
                        try:
                            f_dbg.write("  SubComponentIds: {}\n".format([get_id_val(m) for m in el.GetSubComponentIds()]))
                        except Exception: pass
                except Exception as ex_elem:
                    f_dbg.write("Error inspecting element {}: {}\n".format(eid_int, str(ex_elem)))

            f_dbg.write("\n=== PARAMETER ELEMENTS IN DOC ===\n")
            for pid in [2556446, 2556448, 2556450, 2556447, 2568012, 2579558, 2591102, 2556451, 2556449]:
                try:
                    pe = doc.GetElement(make_element_id(pid))
                    if pe:
                        f_dbg.write("ParamId {}: Class='{}', Name='{}'\n".format(pid, pe.GetType().FullName, pe.Name if hasattr(pe, 'Name') else "NoName"))
                    else:
                        f_dbg.write("ParamId {}: NOT AN ELEMENT IN DOC\n".format(pid))
                except Exception as ex_pe:
                    f_dbg.write("ParamId {}: Error {}\n".format(pid, str(ex_pe)))
    except Exception as ex_all:
        try:
            with open(os.path.join(os.path.expanduser("~"), "Desktop", "schedule_debug_err.txt"), "w") as fe:
                fe.write(str(ex_all))
        except: pass

    # 2. CHỌN FILE EXCEL (NATIVE OPEN FILE DIALOG)
    ofd = OpenFileDialog()
    ofd.Title = "Chọn file Excel để Import vào Revit (HT Tool)"
    ofd.Filter = "Excel Files (*.xlsx;*.xls)|*.xlsx;*.xls"

    if ofd.ShowDialog() != DialogResult.OK:
        return

    file_path = ofd.FileName

    # 3. ĐỌC DỮ LIỆU TỪ EXCEL QUA INTEROP COM
    excel_app = None
    wb = None
    ws = None
    raw_data = None
    num_rows = 0
    num_cols = 0

    try:
        excel_app = get_excel_app()
        excel_app.Visible = False
        excel_app.DisplayAlerts = False
        wb = excel_app.Workbooks.Open(file_path, False, True)  # Chế độ Read-Only
        ws = wb.ActiveSheet

        used_range = ws.UsedRange
        num_rows = used_range.Rows.Count
        num_cols = used_range.Columns.Count

        if num_rows > 0 and num_cols > 0:
            raw_data = used_range.Value2

    except Exception as ex:
        TaskDialog.Show("HT Tool - Lỗi Đọc Excel", "Không thể đọc dữ liệu từ file Excel:\n" + str(ex))
        return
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

    if num_rows < 2 or raw_data is None:
        TaskDialog.Show("HT Tool - Cảnh Báo", "File Excel không có đủ dữ liệu để Import!")
        return

    # 4. PHÂN TÍCH TIÊU ĐỀ & METADATA
    has_metadata_row = False
    data_start_row = 2

    cell_2_1 = str(get_cell(raw_data, 2, 1)).strip().upper()
    if cell_2_1 == "ELEMENT_ID" or any(str(get_cell(raw_data, 2, c)).strip().upper() == "READ_ONLY" for c in range(1, num_cols + 1)):
        has_metadata_row = True
        data_start_row = 3

    # Tìm cột Element ID
    elem_id_col = None
    for c in range(1, num_cols + 1):
        h_text = str(get_cell(raw_data, 1, c)).strip().lower()
        m_text = str(get_cell(raw_data, 2, c)).strip().upper() if has_metadata_row else ""
        if m_text == "ELEMENT_ID" or "element id" in h_text or "elementid" in h_text or "element_id" in h_text:
            elem_id_col = c
            break

    if elem_id_col is None:
        TaskDialog.Show(
            "HT Tool - Lỗi Định Dạng",
            "Không tìm thấy cột 'Element ID' trong file Excel!\nFile này không thể liên kết ngược vào mô hình Revit."
        )
        return

    # Xác định các cột tham số cần cập nhật (Bỏ qua Read-Only và Element ID)
    target_columns = []
    for c in range(1, num_cols + 1):
        if c == elem_id_col:
            continue
        h_text = str(get_cell(raw_data, 1, c)).strip()
        m_text = str(get_cell(raw_data, 2, c)).strip().upper() if has_metadata_row else ""

        if m_text.upper() == "READ_ONLY" or "[read-only]" in h_text.lower():
            continue

        param_id_val = None
        if has_metadata_row and m_text:
            param_id_val = parse_int_safe(m_text)

        clean_col_name = h_text.replace(" [Read-Only]", "").strip()

        # Bổ sung các tên dự phòng từ Schedule đang mở nếu có
        fallbacks = []
        if clean_col_name in active_sched_map:
            sched_info = active_sched_map[clean_col_name]
            if not param_id_val and sched_info['param_id']:
                param_id_val = sched_info['param_id']
            fallbacks = sched_info['fallbacks']

        target_columns.append({
            'col_idx': c,
            'header': clean_col_name,
            'param_id_val': param_id_val,
            'fallbacks': fallbacks
        })

    if not target_columns:
        TaskDialog.Show(
            "HT Tool - Thông Báo",
            "Không tìm thấy cột thông số nào được phép chỉnh sửa trong file Excel\n(Tất cả cột đều là Read-Only hoặc Element ID)."
        )
        return

    # 5. ĐỐI SOÁT DỮ LIỆU & PHÁT HIỆN THAY ĐỔI (DRY RUN)
    changes = []
    elements_found = 0
    elements_missing = 0
    unmatched_columns = set()

    for r in range(data_start_row, num_rows + 1):
        raw_id = get_cell(raw_data, r, elem_id_col)
        el_id_int = parse_int_safe(raw_id)
        if el_id_int is None or el_id_int <= 0:
            continue

        el = doc.GetElement(make_element_id(el_id_int))
        if not el or not el.IsValidObject:
            elements_missing += 1
            continue

        elements_found += 1

        for col_info in target_columns:
            c = col_info['col_idx']
            new_val = get_cell(raw_data, r, c)
            if new_val is None:
                new_val = ""

            param = get_param_from_element(doc, el, col_info['param_id_val'], col_info['header'], col_info.get('fallbacks'))
            if not param:
                unmatched_columns.add(col_info['header'])
                continue

            if param.IsReadOnly:
                continue

            curr_val_str = format_param_value(doc, param)

            if not is_value_equal(param, curr_val_str, new_val):
                changes.append({
                    'element': el,
                    'element_id': el_id_int,
                    'param': param,
                    'param_name': col_info['header'],
                    'old_val': curr_val_str,
                    'new_val': str(new_val).strip()
                })

    # 6. XÁC NHẬN TỪ NGƯỜI DÙNG QUA TASKDIALOG
    total_data_rows = num_rows - data_start_row + 1
    if len(changes) == 0:
        msg = (
            "KẾT QUẢ ĐỐI SOÁT DỮ LIỆU:\n\n"
            "• Cấu kiện tìm thấy trong Revit: {} / {}\n"
            "• Số cột thông số kiểm tra: {}\n"
        ).format(elements_found, total_data_rows, len(target_columns))

        if unmatched_columns:
            msg += "\n⚠️ Không tìm thấy tham số tương ứng trên cấu kiện:\n"
            for uc in list(unmatched_columns)[:4]:
                msg += " - {}\n".format(uc)

        msg += "\nTất cả giá trị trong Excel đều đang TRÙNG KHỚP với thông số trên mô hình Revit!\nKhông có thông số nào cần cập nhật."
        TaskDialog.Show("HT Tool - Hoàn Toàn Đồng Bộ", msg)
        return

    # Xây dựng danh sách Preview thay đổi trực quan
    td_confirm = TaskDialog("HT Tool - Xác Nhận Import Dữ Liệu")
    td_confirm.MainInstruction = "PHÁT HIỆN {} THAY ĐỔI CẦN CẬP NHẬT VÀO REVIT!".format(len(changes))

    preview_lines = []
    for item in changes[:6]:
        preview_lines.append(u"• [ID {}] {}: '{}' ➡️ '{}'".format(
            item['element_id'], item['param_name'], item['old_val'], item['new_val']
        ))
    if len(changes) > 6:
        preview_lines.append(u"• ... và {} thay đổi khác.".format(len(changes) - 6))

    td_confirm.MainContent = (
        "• Cấu kiện tìm thấy trong Revit: {} / {}\n"
        "• Tổng số thông số sẽ thay đổi: {}\n\n"
        "Chi tiết thay đổi dự kiến:\n{}\n\n"
        "Bạn có muốn áp dụng các thay đổi này vào mô hình Revit không?"
    ).format(elements_found, total_data_rows, len(changes), "\n".join(preview_lines))
    td_confirm.CommonButtons = TaskDialogCommonButtons.Yes | TaskDialogCommonButtons.No

    if td_confirm.Show() != TaskDialogResult.Yes:
        return

    # 7. THỰC THI TRANSACTION
    t = Transaction(doc, "HT Tool - Import Schedule from Excel")
    success_count = 0
    fail_count = 0
    failed_details = []

    t.Start()
    try:
        for item in changes:
            ok, err = set_parameter_value(item['param'], item['new_val'])
            if ok:
                success_count += 1
            else:
                fail_count += 1
                failed_details.append((item['element_id'], item['param_name'], err))
        t.Commit()
    except Exception as ex:
        t.RollBack()
        TaskDialog.Show("HT Tool - Lỗi Transaction", "Lỗi khi cập nhật vào Revit: " + str(ex))
        return

    # 8. BÁO CÁO KẾT QUẢ QUA TASKDIALOG (KHÔNG DÙNG PYREVIT OUTPUT)
    report_msg = (
        "CẬP NHẬT THÀNH CÔNG VÀO REVIT!\n\n"
        "• Cập nhật thành công: {} thông số\n"
        "• Cập nhật thất bại: {} thông số\n"
    ).format(success_count, fail_count)

    if fail_count > 0:
        report_msg += "\nChi tiết lỗi đầu tiên:\n"
        for f_id, f_param, f_err in failed_details[:5]:
            report_msg += " - ID {}: {} ({})\n".format(f_id, f_param, f_err)

    TaskDialog.Show("HT Tool - Kết Quả Import", report_msg)


if __name__ == '__main__':
    try:
        main()
    except Exception as ex:
        TaskDialog.Show("HT Tool - Import Schedule Error", str(traceback.format_exc()))
