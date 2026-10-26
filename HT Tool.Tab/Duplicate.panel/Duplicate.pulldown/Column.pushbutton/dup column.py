# -*- coding: utf-8 -*-

from pyrevit import revit, forms, script
from Autodesk.Revit.UI.Selection import ObjectType mẫu:
from Autodesk.Revit.DB import *

import clr

# ==========================================================
# EXCEL INTEROP
# ==========================================================


import sys
import os
shared_ui_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'shared_ui')
if shared_ui_path not in sys.path:
    sys.path.append(shared_ui_path)
from excel_helper import get_excel_app

uidoc = revit.uidoc
doc = revit.doc

IGNORE_HEADERS = [
    "Type mẫu: Name",
    "Level",
    "Name"
]

# ==========================================================
# HELPERS
# ==========================================================

def get_Type mẫu:_name(symbol):
    return symbol.get_Parameter(
        BuiltInParameter.SYMBOL_NAME_PARAM
    ).AsString()


def mm_to_internal(value):
    return UnitUtils.ConvertToInternalUnits(
        float(value),
        UnitType mẫu:Id.Millimeters
    )


def set_parameter_value(param, value):

    if param is None:
        return

    if param.IsReadOnly:
        return

    if value is None:
        return

    try:
        storage = param.StorageType mẫu:

        if storage == StorageType mẫu:.String:
            param.Set(str(value))

        elif storage == StorageType mẫu:.Integer:
            param.Set(int(float(value)))

        elif storage == StorageType mẫu:.Double:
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
        ObjectType mẫu:.Element,
        "Chọn cột mẫu"
    )
except:
    script.exit()

source_instance = doc.GetElement(ref.ElementId)

source_Type mẫu: = doc.GetElement(
    source_instance.GetType mẫu:Id()
)

source_Type mẫu:_name = get_Type mẫu:_name(source_Type mẫu:)

# ==========================================================
# WPF UI
# ==========================================================
import os
import sys

shared_ui_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'shared_ui')
if shared_ui_path not in sys.path:
    sys.path.append(shared_ui_path)

try:
    from dup_view import DupView
    ui = DupView(os.path.join(shared_ui_path, 'dup_ui.xaml'), source_Type mẫu:_name, "Column")
    ui.ShowDialog()
except Exception as e:
    import traceback
    forms.alert("Li khi to UI: " + str(e) + "\n" + traceback.format_exc())
    script.exit()

if not ui.is_accepted:
    script.exit()

excel_path = ui.excel_path
selected_sheet = ui.selected_sheet

# ==========================================================
# OPEN EXCEL
# ==========================================================

excel = get_excel_app()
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

if "Type mẫu: Name" not in headers:
    wb.Close(False)
    excel.Quit()
    forms.alert("Khng tm thy ct 'Type mẫu: Name'")
    script.exit()

Type mẫu:_name_index = headers.index("Type mẫu: Name")

# ==========================================================
# PARAMETER VALIDATION
# ==========================================================

available_params = {}
for p in source_Type mẫu:.Parameters:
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
    Type mẫu:_name = ws.Cells(row, Type mẫu:_name_index + 1).Value2
    if Type mẫu:_name is None:
        break

    row_data = {}
    for c, h in enumerate(headers):
        value = ws.Cells(row, c + 1).Value2
        row_data[h] = value

    rows.append(row_data)
    row += 1

# ==========================================================
# EXISTING Type mẫu:S ( TI U HA B LC)
# ==========================================================

existing_Type mẫu:s = {}
family = source_Type mẫu:.Family

# Thay v qut ton b d n, ch qut cc Type mẫu: thuc Family ca ct mu
symbol_ids = family.GetFamilySymbolIds()

for sym_id in symbol_ids:
    try:
        sym = doc.GetElement(sym_id)
        existing_Type mẫu:s[get_Type mẫu:_name(sym)] = sym
    except:
        pass

# ==========================================================
# PREVIEW ( I T SKIP SANG UPDATE)
# ==========================================================

create_count = 0
update_count = 0

for row_data in rows:
    new_Type mẫu:_name = str(row_data["Type mẫu: Name"])
    if new_Type mẫu:_name in existing_Type mẫu:s:
        update_count += 1
    else:
        create_count += 1

msg = []
msg.append("Source Type mẫu: : {}".format(source_Type mẫu:_name))
msg.append("")
msg.append("Rows Found : {}".format(len(rows)))
msg.append("Will Create : {}".format(create_count))
msg.append("Will Update : {}".format(update_count)) # i thng bo trc quan hn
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
# CREATE OR UPDATE Type mẫu:S
# ==========================================================

created = 0
updated = 0
errors = []

# CH TRUYN TN TRANSACTION VO Y:
with revit.Transaction("Duplicate or Update Type mẫu:s From Excel"):

    for row_data in rows:
        try:
            new_Type mẫu:_name = str(row_data["Type mẫu: Name"])
            target_Type mẫu: = None

            # KIM TRA  PHN LOI TO MI HOC CP NHT
            if new_Type mẫu:_name in existing_Type mẫu:s:
                target_Type mẫu: = existing_Type mẫu:s[new_Type mẫu:_name]
                updated += 1
            else:
                new_Type mẫu:_id = source_Type mẫu:.Duplicate(new_Type mẫu:_name)
                if isinstance(new_Type mẫu:_id, ElementId):
                    target_Type mẫu: = doc.GetElement(new_Type mẫu:_id)
                else:
                    target_Type mẫu: = new_Type mẫu:_id
                
                # Thm ngay Type mẫu: mi to vo danh mc  trnh trng nu dng sau lp li
                existing_Type mẫu:s[new_Type mẫu:_name] = target_Type mẫu:
                created += 1

            # GN GI TR THAM S (P DNG CHO C TO MI & CP NHT)
            for header in valid_headers:
                value = row_data.get(header)
                param = target_Type mẫu:.LookupParameter(header)
                set_parameter_value(param, value)

        except Exception as ex:
            errors.append("{} : {}".format(new_Type mẫu:_name, str(ex)))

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



