# -*- coding: utf-8 -*-
"""
HT Tool - Export Drawing Issue Register to Excel
Tự động xuất Sổ Đăng Ký Bản Vẽ & Ma Trận Lịch Sử Revision ra file Excel chuẩn mẫu.
Hỗ trợ tương thích toàn diện Revit 2024, 2025, 2026.
Author: Hai To
"""

__title__ = "Drawing\nRegister"
__author__ = "Hai To"

import os
import re
import sys
import clr
import System
from System.Runtime.InteropServices import Marshal

clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")
clr.AddReference("System.Windows.Forms")

from Autodesk.Revit.DB import (
    FilteredElementCollector,
    Revision,
    ViewSheet,
)
from Autodesk.Revit.UI import (
    TaskDialog,
    TaskDialogCommonButtons,
    TaskDialogResult,
)
from System.Windows.Forms import SaveFileDialog, DialogResult
from pyrevit import revit

doc = revit.doc
uidoc = revit.uidoc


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


def get_column_letter(col_idx):
    """Chuyển đổi chỉ số cột 1-based (1, 2, ...) thành chữ cái Excel (A, B, ..., Z, AA, AB...)."""
    result = ""
    while col_idx > 0:
        col_idx, remainder = divmod(col_idx - 1, 26)
        result = chr(65 + remainder) + result
    return result


def natural_sort_key(s):
    """Hàm tách chuỗi phục vụ sắp xếp tự nhiên (1, 2, 10 thay vì 1, 10, 2)."""
    return [int(text) if text.isdigit() else text.lower() for text in re.split(r'(\d+)', s)]


def parse_revision_date(date_str):
    """
    Phân tích chuỗi ngày từ Revit (vd '30.09.26', '7.10.26', '16/09/2026')
    Trả về (is_date, value)
    - Nếu là ngày hợp lệ: is_date=True, value=System.DateTime(year, month, day)
    - Nếu không khớp (như 'xx.10.26'): is_date=False, value=date_str
    """
    if not date_str:
        return (False, "")
    s = date_str.strip()
    m = re.match(r'^(\d{1,2})[\./\-](\d{1,2})[\./\-](\d{2,4})$', s)
    if m:
        try:
            d = int(m.group(1))
            mo = int(m.group(2))
            y = int(m.group(3))
            if y < 100:
                y += 2000
            return (True, System.DateTime(y, mo, d))
        except Exception:
            pass
    return (False, s)


def determine_sheet_group(sheet_number, sheet_name):
    """
    Xác định nhóm bản vẽ dựa trên Sheet Number / Name.
    Trả về (thứ tự ưu tiên, tên nhóm hiển thị).
    """
    s_num = sheet_number.strip().upper()
    s_name = sheet_name.strip().upper()

    # Nhóm 0: Bản vẽ tổng thể / chung (P000, P100, P200, P300, P400...)
    if s_num.startswith("P") or s_num.startswith("0") or "MARKING" in s_name or "GENERAL" in s_name:
        return (0, "")

    # Nhóm 1: Ground Floor
    if s_num.startswith("GF") or "GROUND" in s_name:
        return (1, "GROUND FLOOR")

    # Nhóm 2: Level 1
    if s_num.startswith("L1") or s_num.startswith("1") or "LEVEL 1" in s_name:
        return (2, "LEVEL 1")

    # Nhóm 3: Level 2
    if s_num.startswith("L2") or s_num.startswith("2") or "LEVEL 2" in s_name:
        return (3, "LEVEL 2")

    # Nhóm 4: Level 3
    if s_num.startswith("L3") or s_num.startswith("3") or "LEVEL 3" in s_name:
        return (4, "LEVEL 3")

    # Nhóm 5: Level 4
    if s_num.startswith("L4") or s_num.startswith("4") or "LEVEL 4" in s_name:
        return (5, "LEVEL 4")

    # Nhóm 6: Level 5
    if s_num.startswith("L5") or s_num.startswith("5") or "LEVEL 5" in s_name:
        return (6, "LEVEL 5")

    # Nhóm 7: Level 6
    if s_num.startswith("L6") or s_num.startswith("6") or "LEVEL 6" in s_name:
        return (7, "LEVEL 6")

    # Nhóm 8: Level 7
    if s_num.startswith("L7") or s_num.startswith("7") or "LEVEL 7" in s_name:
        return (8, "LEVEL 7")

    # Nhóm 9: Level 8
    if s_num.startswith("L8") or s_num.startswith("8") or "LEVEL 8" in s_name:
        return (9, "LEVEL 8")

    # Nhóm 10: Roof / Khác
    if "ROOF" in s_name or s_num.startswith("RF"):
        return (10, "ROOF")

    return (11, "OTHER SHEETS")


def run():
    if not doc:
        TaskDialog.Show("HT Tool - Drawing Register", "Không tìm thấy dự án Revit đang mở!")
        return

    # 1. Thu thập danh sách Sheets (Bản vẽ)
    sheet_collector = FilteredElementCollector(doc).OfClass(ViewSheet).ToElements()
    valid_sheets = [s for s in sheet_collector if not s.IsPlaceholder]

    if not valid_sheets:
        TaskDialog.Show("HT Tool - Drawing Register", "Không tìm thấy Sheet (Bản vẽ) nào trong dự án!")
        return

    # 2. Thu thập danh sách Revision của dự án
    rev_collector = FilteredElementCollector(doc).OfClass(Revision).ToElements()
    raw_revisions = []
    for r in rev_collector:
        dt = r.RevisionDate
        if dt and dt.strip():
            # Đếm số lượng sheet có sử dụng revision này
            count = 0
            for s in valid_sheets:
                if s.GetRevisionNumberOnSheet(r.Id):
                    count += 1
            raw_revisions.append({
                "id": r.Id,
                "seq": r.SequenceNumber,
                "date_raw": dt.strip(),
                "desc": r.Description.strip() if r.Description else "",
                "count": count
            })

    if not raw_revisions:
        TaskDialog.Show("HT Tool - Drawing Register", "Dự án hiện tại chưa có thông tin Revision nào để xuất!")
        return

    # Sắp xếp theo SequenceNumber
    raw_revisions.sort(key=lambda x: x["seq"])

    # Lọc bỏ revision trống (count == 0) nếu có revision khác đang được dùng
    has_active_revs = any(r["count"] > 0 for r in raw_revisions)
    if has_active_revs:
        revisions = [r for r in raw_revisions if r["count"] > 0]
    else:
        revisions = raw_revisions

    if not revisions:
        TaskDialog.Show("HT Tool - Drawing Register", "Không có đợt Revision nào được sử dụng trên các bản vẽ!")
        return

    # 3. Thu thập thông tin dự án
    proj_info = doc.ProjectInformation
    proj_name = proj_info.Name if proj_info and proj_info.Name else (doc.Title or "PROJECT")
    proj_number = proj_info.Number if proj_info and proj_info.Number else "PROJECT_NO"

    # 4. Sắp xếp và gom nhóm Sheets
    sheets_with_group = []
    for s in valid_sheets:
        grp_order, grp_title = determine_sheet_group(s.SheetNumber, s.Name)
        sheets_with_group.append({
            "sheet": s,
            "order": grp_order,
            "group_title": grp_title,
            "number": s.SheetNumber,
            "name": s.Name
        })

    # Sắp xếp theo nhóm, sau đó theo SheetNumber theo thứ tự tự nhiên (natural sort)
    sheets_with_group.sort(key=lambda x: (x["order"], natural_sort_key(x["number"])))

    # 5. Hộp thoại chọn nơi lưu file Excel (Native SaveFileDialog)
    clean_pname = re.sub(r'[\\/*?:"<>|]', "_", proj_name).strip()
    clean_pnum = re.sub(r'[\\/*?:"<>|]', "_", proj_number).strip()
    default_filename = "{} - {} - Drawing Register.xlsx".format(clean_pnum, clean_pname)

    sfd = SaveFileDialog()
    sfd.Title = "Lưu Sổ Đăng Ký Bản Vẽ (Drawing Register) - HT Tool"
    sfd.Filter = "Excel Workbook (*.xlsx)|*.xlsx"
    sfd.FileName = default_filename

    if sfd.ShowDialog() != DialogResult.OK:
        return

    save_path = sfd.FileName

    # 6. Khởi tạo Excel qua COM Interop và xây dựng bảng tính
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

        # Thiết lập Font toàn sheet: MS Gothic
        ws.Cells.Font.Name = "MS Gothic"
        ws.Cells.Font.Size = 10

        # Cấu hình độ rộng các cột
        ws.Columns(1).ColumnWidth = 20.0     # Col A: DRAWING NO.
        ws.Columns(2).ColumnWidth = 65.0     # Col B: TITLE
        ws.Columns(3).ColumnWidth = 2.5      # Col C: Divider (DD-MM-YY)
        ws.Columns(4).ColumnWidth = 6.5      # Col D: Current Vision

        num_revs = len(revisions)
        # Thiết lập độ rộng cột Revision từ Col E (5) đến tối thiểu Col 66 (BN) giống mẫu
        max_col = max(4 + num_revs, 66)
        for c in range(5, max_col + 1):
            ws.Columns(c).ColumnWidth = 3.5

        # === DÒNG 1 & 2: THÔNG TIN DỰ ÁN ===
        ws.Rows(1).RowHeight = 20.0
        ws.Rows(2).RowHeight = 20.0
        ws.Rows(3).RowHeight = 20.0
        ws.Rows(4).RowHeight = 89.25 # Dòng ngày xoay dọc 90 độ
        ws.Rows(5).RowHeight = 20.0  # Dòng trống đệm

        # Tiêu đề chính (Col B, Font 20 Bold, Màu #1C3D6C)
        cell_title = ws.Cells(1, 2)
        cell_title.Value2 = "DRAWING ISSUE REGISTER"
        cell_title.Font.Size = 20
        cell_title.Font.Bold = True
        cell_title.Font.Color = 7093532  # #1C3D6C

        # Tên & Số hiệu dự án (Col E)
        cell_pname = ws.Cells(1, 5)
        cell_pname.Value2 = "PROJECT: " + proj_name.upper()
        cell_pname.Font.Bold = True
        cell_pname.Font.Size = 15

        cell_pnum = ws.Cells(2, 5)
        cell_pnum.Value2 = "PROJECT NO.: " + proj_number
        cell_pnum.Font.Bold = True
        cell_pnum.Font.Size = 15

        # === DÒNG 3: HEADER BẢNG ===
        ws.Cells(3, 1).Value2 = "DRAWING NO."
        ws.Cells(3, 1).Font.Size = 12
        ws.Cells(3, 1).Font.Bold = True
        ws.Cells(3, 1).HorizontalAlignment = -4108  # xlCenter
        ws.Cells(3, 1).VerticalAlignment = -4108

        ws.Cells(3, 2).Value2 = "TITLE"
        ws.Cells(3, 2).Font.Size = 12
        ws.Cells(3, 2).Font.Bold = True
        ws.Cells(3, 2).HorizontalAlignment = -4108  # xlCenter
        ws.Cells(3, 2).VerticalAlignment = -4108

        # Merge Header REVISIONS (Từ Col E đến last revision col)
        last_rev_col = 4 + num_revs
        rev_hdr_range = ws.Range(ws.Cells(3, 5), ws.Cells(3, last_rev_col))
        rev_hdr_range.Merge()
        rev_hdr_range.Value2 = "R E V I S I O N S"
        rev_hdr_range.Font.Size = 12
        rev_hdr_range.Font.Bold = True
        rev_hdr_range.HorizontalAlignment = -4108
        rev_hdr_range.VerticalAlignment = -4108

        # === DÒNG 4: SUB-HEADER (NGÀY PHÁT HÀNH XOAY DỌC) ===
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
            cell_date.Orientation = -4171  # Xoay 90 độ thẳng đứng (xlUpward)
            cell_date.HorizontalAlignment = -4108
            cell_date.VerticalAlignment = -4108
            cell_date.Font.Size = 11
            cell_date.Font.Bold = False

        # === DÒNG 6 TRỞ ĐI: ĐIỀN DỮ LIỆU BẢN VẼ & MA TRẬN REVISION ===
        current_row = 6
        last_group = None
        has_printed_first_group = False

        lookup_end_col = get_column_letter(max_col)

        for item in sheets_with_group:
            sheet_el = item["sheet"]
            grp_title = item["group_title"]

            # Chèn dòng phân nhóm nếu đổi nhóm
            if grp_title and grp_title != last_group:
                # Chèn 1 dòng trống đệm nếu trước đó đã có bản vẽ
                if current_row > 6:
                    ws.Rows(current_row).RowHeight = 20.0
                    current_row += 1

                # Dòng tiêu đề phân nhóm (vd: GROUND FLOOR, LEVEL 1...)
                ws.Rows(current_row).RowHeight = 20.0
                grp_cell = ws.Cells(current_row, 1)
                grp_cell.Value2 = grp_title
                grp_cell.Font.Size = 13
                grp_cell.Font.Bold = True
                grp_cell.HorizontalAlignment = -4108  # xlCenter
                grp_cell.VerticalAlignment = -4108

                # Tô màu nền phân nhóm (Màu xám 11382189 / RGB 173,173,173 giống hệt mẫu)
                grp_range = ws.Range(ws.Cells(current_row, 1), ws.Cells(current_row, last_rev_col))
                grp_range.Interior.Color = 11382189

                last_group = grp_title
                current_row += 1

            # Dòng dữ liệu bản vẽ
            ws.Rows(current_row).RowHeight = 20.0

            # Cột A: Sheet Number (Center)
            cell_num = ws.Cells(current_row, 1)
            cell_num.Value2 = item["number"]
            cell_num.Font.Size = 13
            cell_num.HorizontalAlignment = -4108  # xlCenter
            cell_num.VerticalAlignment = -4108

            # Cột B: Sheet Name (Left)
            cell_name = ws.Cells(current_row, 2)
            cell_name.Value2 = item["name"]
            cell_name.Font.Size = 13
            cell_name.HorizontalAlignment = -4131  # xlLeft
            cell_name.VerticalAlignment = -4108

            # Cột D: Công thức Current Vision (=LOOKUP(2,1/((E:BN<>"")*(E:BN<>0)),E:BN))
            formula_str = '=LOOKUP(2,1/((E{r}:{c_end}{r}<>"")*(E{r}:{c_end}{r}<>0)),E{r}:{c_end}{r})'.format(
                r=current_row,
                c_end=lookup_end_col
            )
            cell_curr = ws.Cells(current_row, 4)
            cell_curr.Formula = formula_str
            cell_curr.Font.Size = 13
            cell_curr.HorizontalAlignment = -4108  # xlCenter
            cell_curr.VerticalAlignment = -4108
            cell_curr.Interior.Color = 14017275    # Nền nhạt giống mẫu

            # Cột E..Last: Ma trận Revision theo từng đợt
            for i, rev in enumerate(revisions):
                c_idx = 5 + i
                rev_num = sheet_el.GetRevisionNumberOnSheet(rev["id"])
                if rev_num:
                    cell_rev = ws.Cells(current_row, c_idx)
                    cell_rev.Value2 = rev_num
                    cell_rev.Font.Size = 13
                    cell_rev.HorizontalAlignment = -4108  # xlCenter
                    cell_rev.VerticalAlignment = -4108

            current_row += 1

        # === KẺ VIỀN BẢNG (BORDERS) ===
        data_table_range = ws.Range(ws.Cells(3, 1), ws.Cells(current_row - 1, last_rev_col))
        data_table_range.Borders.LineStyle = 1  # xlContinuous
        data_table_range.Borders.Weight = 2     # xlThin
        data_table_range.Borders.Color = 0      # Black

        # Lưu file
        wb.SaveAs(save_path)

        # Thông báo thành công và hỏi mở file
        td = TaskDialog("HT Tool - Drawing Register")
        td.MainInstruction = "Xuất Sổ Đăng Ký Bản Vẽ Thành Công!"
        td.MainContent = (
            "Đã xuất dữ liệu ra file Excel chuẩn mẫu hoàn tất:\n\n"
            "• Tổng số bản vẽ: {}\n"
            "• Tổng số đợt Revision: {}\n"
            "• Đường dẫn lưu:\n{}\n\n"
            "Bạn có muốn mở file Excel ngay bây giờ không?".format(
                len(valid_sheets),
                num_revs,
                save_path
            )
        )
        td.CommonButtons = TaskDialogCommonButtons.Yes | TaskDialogCommonButtons.No
        if td.Show() == TaskDialogResult.Yes:
            try:
                os.startfile(save_path)
            except Exception as open_err:
                TaskDialog.Show("HT Tool - Thông Báo", "Không thể tự động mở file: " + str(open_err))

    except Exception as ex:
        TaskDialog.Show("HT Tool - Lỗi Xuất Drawing Register", "Có lỗi xảy ra trong quá trình xuất Excel: " + str(ex))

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


if __name__ == "__main__":
    run()
