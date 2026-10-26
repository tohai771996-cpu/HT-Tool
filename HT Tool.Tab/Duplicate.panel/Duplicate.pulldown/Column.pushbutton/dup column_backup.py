# -*- coding: utf-8 -*-

from pyrevit import revit, forms, script
from Autodesk.Revit.UI.Selection import ObjectType
from Autodesk.Revit.DB import *

import clr

# ==========================================================
# EXCEL INTEROP
# ==========================================================

clr.AddReference("Microsoft.Office.Interop.Excel")
from Microsoft.Office.Interop import Excel

uidoc = revit.uidoc
doc = revit.doc

IGNORE_HEADERS = [
    "Type Name",
    "Level",
    "Name"
]

# ==========================================================
# HELPERS
# ==========================================================

def get_type_name(symbol):
    return symbol.get_Parameter(
        BuiltInParameter.SYMBOL_NAME_PARAM
    ).AsString()


def mm_to_internal(value):
    return UnitUtils.ConvertToInternalUnits(
        float(value),
        UnitTypeId.Millimeters
    )


def set_parameter_value(param, value):

    if param is None:
        return

    if param.IsReadOnly:
        return

    if value is None:
        return

    try:
        storage = param.StorageType

        if storage == StorageType.String:
            param.Set(str(value))

        elif storage == StorageType.Integer:
            param.Set(int(float(value)))

        elif storage == StorageType.Double:
            param.Set(
                mm_to_internal(value)
            )
    except:
        pass


# ==========================================================
# PICK SOURCE COLUMN
# ==========================================================

try:
    ref = uidoc.Selection.PickObject(
        ObjectType.Element,
        "Chọn cột mẫu"
    )
except:
    script.exit()

source_instance = doc.GetElement(ref.ElementId)

source_type = doc.GetElement(
    source_instance.GetTypeId()
)

source_type_name = get_type_name(source_type)

# ==========================================================
# GIAO DIỆN CHỌN FILE VÀ SHEET (WPF)
# ==========================================================
import os
import sys

shared_ui_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'shared_ui')
if shared_ui_path not in sys.path:
    sys.path.append(shared_ui_path)

try:
    from dup_view import DupView
    ui = DupView(os.path.join(shared_ui_path, 'dup_ui.xaml'), source_type_name, "Cột (Columns)")
    ui.ShowDialog()
except Exception as e:
    import traceback
    forms.alert("Lỗi khởi tạo UI: " + str(e) + "\n" + traceback.format_exc())
    script.exit()

if not ui.is_accepted:
    script.exit()

excel_path = ui.excel_path
selected_sheet = ui.selected_sheet

# ==========================================================
# OPEN EXCEL
# ==========================================================

excel = Excel.ApplicationClass()
excel.Visible = False

wb = excel.Workbooks.Open(excel_path)
ws = wb.Worksheets[selected_sheet]

# ==========================================================
# READ HEADER
# ==========================================================

headers = []
col = 1

while True:
    value = ws.Cells(1, col).Value2
    if value is None:
        break
    headers.append(str(value).strip())
    col += 1

if "Type Name" not in headers:
    wb.Close(False)
    excel.Quit()
    forms.alert("Không tìm thấy cột 'Type Name'")
    script.exit()

type_name_index = headers.index("Type Name")

# ==========================================================
# PARAMETER VALIDATION
# ==========================================================

available_params = {}
for p in source_type.Parameters:
    try:
        if p.IsReadOnly:
            continue
        available_params[p.Definition.Name] = p
    except:
        pass

valid_headers = []
ignored_headers = []

for h in headers:
    if h in IGNORE_HEADERS:
        continue
    if h in available_params:
        valid_headers.append(h)
    else:
        ignored_headers.append(h)

# ==========================================================
# READ EXCEL DATA
# ==========================================================

rows = []
row = 2

while True:
    type_name = ws.Cells(row, type_name_index + 1).Value2
    if type_name is None:
        break

    row_data = {}
    for c, h in enumerate(headers):
        value = ws.Cells(row, c + 1).Value2
        row_data[h] = value

    rows.append(row_data)
    row += 1

# ==========================================================
# EXISTING TYPES (ĐÃ TỐI ƯU HÓA BỘ LỌC)
# ==========================================================

existing_types = {}
family = source_type.Family

# Thay vì quét toàn bộ dự án, chỉ quét các Type thuộc Family của cột mẫu
symbol_ids = family.GetFamilySymbolIds()

for sym_id in symbol_ids:
    try:
        sym = doc.GetElement(sym_id)
        existing_types[get_type_name(sym)] = sym
    except:
        pass

# ==========================================================
# PREVIEW (ĐÃ ĐỔI TỪ SKIP SANG UPDATE)
# ==========================================================

create_count = 0
update_count = 0

for row_data in rows:
    new_type_name = str(row_data["Type Name"])
    if new_type_name in existing_types:
        update_count += 1
    else:
        create_count += 1

msg = []
msg.append("Source Type : {}".format(source_type_name))
msg.append("")
msg.append("Rows Found : {}".format(len(rows)))
msg.append("Will Create : {}".format(create_count))
msg.append("Will Update : {}".format(update_count)) # Đổi thông báo trực quan hơn
msg.append("")
msg.append("Import Parameters:")
for h in valid_headers:
    msg.append(" - {}".format(h))

if ignored_headers:
    msg.append("")
    msg.append("Ignored Headers:")
    for h in ignored_headers:
        msg.append(" - {}".format(h))

if not forms.alert("\n".join(msg), yes=True, no=True):
    wb.Close(False)
    excel.Quit()
    script.exit()

# ==========================================================
# CREATE OR UPDATE TYPES
# ==========================================================

created = 0
updated = 0
errors = []

# CHỈ TRUYỀN TÊN TRANSACTION VÀO ĐÂY:
with revit.Transaction("Duplicate or Update Types From Excel"):

    for row_data in rows:
        try:
            new_type_name = str(row_data["Type Name"])
            target_type = None

            # KIỂM TRA ĐỂ PHÂN LOẠI TẠO MỚI HOẶC CẬP NHẬT
            if new_type_name in existing_types:
                target_type = existing_types[new_type_name]
                updated += 1
            else:
                new_type_id = source_type.Duplicate(new_type_name)
                if isinstance(new_type_id, ElementId):
                    target_type = doc.GetElement(new_type_id)
                else:
                    target_type = new_type_id
                
                # Thêm ngay Type mới tạo vào danh mục để tránh trùng nếu dòng sau lặp lại
                existing_types[new_type_name] = target_type
                created += 1

            # GÁN GIÁ TRỊ THAM SỐ (ÁP DỤNG CHO CẢ TẠO MỚI & CẬP NHẬT)
            for header in valid_headers:
                value = row_data.get(header)
                param = target_type.LookupParameter(header)
                set_parameter_value(param, value)

        except Exception as ex:
            errors.append("{} : {}".format(new_type_name, str(ex)))

# ==========================================================
# CLOSE EXCEL
# ==========================================================

wb.Close(False)
excel.Quit()

# ==========================================================
# REPORT
# ==========================================================

report = []
report.append("===== RESULT =====")
report.append("")
report.append("Created : {}".format(created))
report.append("Updated : {}".format(updated))
report.append("Errors : {}".format(len(errors)))

if errors:
    report.append("")
    report.append("===== ERRORS =====")
    for err in errors[:20]:
        report.append(err)

forms.alert("\n".join(report), title="DPColumn Result")