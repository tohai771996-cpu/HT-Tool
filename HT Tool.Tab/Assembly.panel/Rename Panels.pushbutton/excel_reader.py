# -*- coding: utf-8 -*-
import os
import codecs

def normalize_text(val):
    if val is None:
        return u""
    s = unicode(str(val).strip(), 'utf-8', 'ignore') if not isinstance(val, unicode) else val.strip()
    if s.endswith(u".0") and len(s) > 2 and s[:-2].isdigit():
        s = s[:-2]
    return s

def read_mapping_file(file_path):
    """
    Đọc file Excel (.xlsx, .xls) hoặc CSV (.csv).
    Tự động nhận diện cột Tên cũ (Old Name) và Tên mới (New Name).
    Bỏ qua header hoặc cột STT nếu có.
    Trả về danh sách dict: [{'old_name': u'1P01', 'new_name': u'1P02', 'row': 2}, ...]
    """
    if not os.path.exists(file_path):
        raise Exception(u"File không tồn tại: " + file_path)

    ext = os.path.splitext(file_path)[1].lower()
    raw_rows = []

    if ext == '.csv':
        # Đọc file CSV
        encodings = ['utf-8-sig', 'utf-8', 'cp1252', 'latin1']
        loaded = False
        import csv
        for enc in encodings:
            try:
                with codecs.open(file_path, 'r', enc) as f:
                    reader = csv.reader(f)
                    for r in reader:
                        raw_rows.append([normalize_text(cell) for cell in r])
                loaded = True
                break
            except Exception:
                raw_rows = []
                continue
        if not loaded:
            raise Exception(u"Không thể giải mã file CSV. Vui lòng lưu file ở định dạng UTF-8.")
    else:
        # Đọc file Excel .xlsx / .xls qua COM Interop
        excel = None
        wb = None
        try:
            import System
            excel_type = System.Type.GetTypeFromProgID("Excel.Application")
            if not excel_type:
                raise Exception(u"Không tìm thấy Microsoft Excel trên máy tính.")
            excel = System.Activator.CreateInstance(excel_type)
        except Exception as ex:
            raise Exception(u"Lỗi khởi động Microsoft Excel COM: " + str(ex) + u"\n(Gợi ý: Anh có thể lưu file dưới dạng .csv để mở tức thì).")

        try:
            excel.Visible = False
            excel.DisplayAlerts = False
            wb = excel.Workbooks.Open(file_path, False, True) # Read-Only
            ws = wb.ActiveSheet
            
            row = 1
            empty_streak = 0
            while True:
                row_vals = []
                # Đọc tối đa 6 cột đầu
                has_any = False
                for c in range(1, 7):
                    val = ws.Cells(row, c).Value2
                    norm = normalize_text(val)
                    if norm:
                        has_any = True
                    row_vals.append(norm)

                if not has_any:
                    empty_streak += 1
                    if empty_streak >= 5:
                        break
                    row += 1
                    continue

                empty_streak = 0
                raw_rows.append(row_vals)
                row += 1
                if row > 5000:
                    break
        finally:
            if wb:
                try: wb.Close(False)
                except Exception: pass
            if excel:
                try: excel.Quit()
                except Exception: pass
            try:
                import System.Runtime.InteropServices.Marshal as Marshal
                if wb: Marshal.ReleaseComObject(wb)
                if excel: Marshal.ReleaseComObject(excel)
            except Exception:
                pass

    if not raw_rows:
        raise Exception(u"File không có dữ liệu.")

    # Tự động dò tìm vị trí cột
    # Kiểm tra header ở dòng 1
    old_idx = -1
    new_idx = -1
    start_row = 0

    first_row_lower = [c.lower() for c in raw_rows[0]]
    old_keywords = [u'old', u'cũ', u'cu', u'current', u'hiện tại', u'truoc', u'trước', u'from', u'gốc']
    new_keywords = [u'new', u'mới', u'moi', u'target', u'sau', u'to', u'thay']

    for i, cell in enumerate(first_row_lower):
        if any(k in cell for k in old_keywords) and old_idx == -1:
            old_idx = i
        if any(k in cell for k in new_keywords) and new_idx == -1:
            new_idx = i

    if old_idx != -1 and new_idx != -1:
        # Tìm thấy cả 2 header
        start_row = 1
    else:
        # Không tìm thấy header rõ ràng, kiểm tra xem dòng 1 có phải là header chung chung không
        header_generic = [u'tên', u'name', u'panel', u'assembly', u'sheet', u'stt', u'no.', u'mã']
        if any(any(k in cell for k in header_generic) for cell in first_row_lower):
            start_row = 1

        # Xác định cột dựa trên dữ liệu các dòng đầu
        sample_rows = raw_rows[start_row:start_row + 5]
        non_empty_indices = []
        if sample_rows:
            col_counts = [0] * len(sample_rows[0])
            for r in sample_rows:
                for c_idx in range(len(r)):
                    if r[c_idx]:
                        col_counts[c_idx] += 1
            non_empty_indices = [idx for idx, count in enumerate(col_counts) if count > 0]

        if len(non_empty_indices) >= 2:
            # Kiểm tra nếu cột đầu là STT (chỉ gồm số 1, 2, 3...)
            first_col_all_digits = True
            for r in sample_rows:
                if r[non_empty_indices[0]] and not r[non_empty_indices[0]].isdigit():
                    first_col_all_digits = False
                    break
            
            if first_col_all_digits and len(non_empty_indices) >= 3:
                # Cột đầu là STT, cột 2 là Old, cột 3 là New
                old_idx = non_empty_indices[1]
                new_idx = non_empty_indices[2]
            else:
                old_idx = non_empty_indices[0]
                new_idx = non_empty_indices[1]
        else:
            old_idx = 0
            new_idx = 1

    # Trích xuất dữ liệu mapping
    mappings = []
    seen_pairs = set()
    for row_idx in range(start_row, len(raw_rows)):
        r = raw_rows[row_idx]
        old_val = r[old_idx] if old_idx < len(r) else u""
        new_val = r[new_idx] if new_idx < len(r) else u""

        if not old_val and not new_val:
            continue

        pair_key = (old_val.lower(), new_val.lower())
        if pair_key in seen_pairs:
            continue
        seen_pairs.add(pair_key)

        mappings.append({
            'old_name': old_val,
            'new_name': new_val,
            'row_num': row_idx + 1
        })

    return mappings
