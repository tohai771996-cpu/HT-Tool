# -*- coding: utf-8 -*-
import os

def load_excel_or_csv(file_path):
    """
    Đọc dữ liệu từ file Excel (.xlsx, .xls) hoặc CSV (.csv).
    Trả về danh sách tuple: [(SheetNumber, SheetName, SourceSheetName, NewViewName), ...]
    """
    ext = os.path.splitext(file_path)[1].lower()
    items = []
    
    if ext == '.csv':
        import csv
        with open(file_path, 'r') as f:
            reader = csv.reader(f)
            rows = list(reader)
            if not rows:
                return items
            start_idx = 0
            if len(rows[0]) > 0:
                first_cell = str(rows[0][0]).strip().lower()
                if any(k in first_cell for k in ['sheet', 'number', 'mã', 'stt', 'header', 'num']):
                    start_idx = 1
            for row in rows[start_idx:]:
                if not any(row):
                    continue
                num = row[0].strip() if len(row) > 0 else ""
                name = row[1].strip() if len(row) > 1 else ""
                src = row[2].strip() if len(row) > 2 else ""
                new_view = row[3].strip() if len(row) > 3 else ""
                if num or name or src or new_view:
                    items.append((num, name, src, new_view))
        return items
    
    # Đọc file Excel .xlsx / .xls qua COM Interop
    excel = None
    wb = None
    try:
        import clr
        clr.AddReference("Microsoft.Office.Interop.Excel")
        from Microsoft.Office.Interop import Excel
        excel = Excel.ApplicationClass()
    except Exception:
        import System
        try:
            excel_type = System.Type.GetTypeFromProgID("Excel.Application")
            excel = System.Activator.CreateInstance(excel_type)
        except Exception as ex:
            raise Exception("Không thể khởi động Microsoft Excel. Vui lòng kiểm tra xem máy đã cài Excel chưa hoặc lưu file dạng .csv: " + str(ex))

    try:
        excel.Visible = False
        wb = excel.Workbooks.Open(file_path)
        ws = wb.ActiveSheet
        
        start_row = 1
        v1 = ws.Cells(1, 1).Value2
        if v1 is not None:
            v1_str = str(v1).strip().lower()
            if any(k in v1_str for k in ['sheet', 'number', 'mã', 'stt', 'header', 'num']):
                start_row = 2
            
        row = start_row
        empty_count = 0
        while True:
            c1 = ws.Cells(row, 1).Value2
            c2 = ws.Cells(row, 2).Value2
            c3 = ws.Cells(row, 3).Value2
            c4 = ws.Cells(row, 4).Value2
            
            if c1 is None and c2 is None and c3 is None and c4 is None:
                empty_count += 1
                if empty_count >= 3:
                    break
                row += 1
                continue
            
            empty_count = 0
            
            def format_val(val):
                if val is None:
                    return ""
                s = str(val).strip()
                if s.endswith('.0'):
                    s = s[:-2]
                return s

            num = format_val(c1)
            name = format_val(c2)
            src = format_val(c3)
            new_view = format_val(c4)
            
            if num or name or src or new_view:
                items.append((num, name, src, new_view))
            row += 1
            if row > 5000:
                break
    finally:
        if wb:
            try: wb.Close(False)
            except: pass
        if excel:
            try: excel.Quit()
            except: pass
            
    return items
