import os
import re

panel_dir = r"C:\Users\HAI\AppData\Roaming\pyRevit-Master\extensions\HT Tool.extension\HT Tool.Tab\DIM.Panel"
folders = ["Beam.pushbutton", "Column.pushbutton", "Foundation.pushbutton", "Wall.pushbutton"]

ui_import = """
import sys
import os
dim_panel_dir = os.path.dirname(os.path.abspath(__file__))
while dim_panel_dir and not dim_panel_dir.lower().endswith('.panel'):
    parent = os.path.dirname(dim_panel_dir)
    if parent == dim_panel_dir:
        break
    dim_panel_dir = parent
shared_dir = os.path.join(dim_panel_dir, 'shared_ui')
if shared_dir not in sys.path:
    sys.path.append(shared_dir)
from dim_view import DimView
"""

ui_logic = """
# ==========================================
# GIAO DIỆN WPF UI
# ==========================================
try:
    dim_types = list(DB.FilteredElementCollector(doc).OfClass(DB.DimensionType).ToElements())
    linear_dim_types = [dt for dt in dim_types if dt.StyleType == DB.DimensionStyleType.Linear]
    linear_dim_types.sort(key=lambda x: x.Name)

    xaml_file = os.path.join(shared_dir, 'dim_ui.xaml')
    ui = DimView(xaml_file, linear_dim_types)
    ui.show_dialog()

    if not ui.is_start:
        script.exit()

    GLOBAL_DIM_TYPE = ui.selected_dim_type
    OFFSET_FT = ui.offset_mm / 304.8
except Exception as e:
    forms.alert("Lỗi khởi tạo UI: " + str(e), exitscript=True)

"""

for folder in folders:
    script_path = os.path.join(panel_dir, folder, "script.py")
    if not os.path.exists(script_path): continue
    
    with open(script_path, "r", encoding="utf-8") as f:
        content = f.read()
        
    if "from dim_view import DimView" in content:
        continue # already updated
        
    # 1. Thêm import
    content = content.replace("from pyrevit import forms, revit, script", "from pyrevit import forms, revit, script" + ui_import)
    
    # 2. Xóa các đoạn confirm và nhập offset cũ
    # Tìm đoạn forms.ask_for_string và forms.alert liên quan đến Offset / Confirm
    content = re.sub(r'confirmed = forms\.alert\([\s\S]*?script\.exit\(\)', '', content)
    content = re.sub(r'raw_offset = forms\.ask_for_string\([\s\S]*?OFFSET_FT = .*? / 304\.8\n', '', content)
    content = re.sub(r'OFFSET_FT = 1000\.0 / 304\.8\n', '', content)
    
    # 3. Chèn giao diện UI ngay trước STEP 2 (Selection)
    content = re.sub(r'(#.*STEP 2)', ui_logic + r'\1', content)
    
    # 4. Sửa hàm NewDimension để dùng GLOBAL_DIM_TYPE
    # Thay thế doc.Create.NewDimension(active_view, line, ra)
    # hoặc doc.Create.NewDimension(active_view, dim_line_inner, ra_inner) v.v..
    def repl_dim(match):
        args = match.group(1) # e.g. "active_view, line, ra"
        return f"""(doc.Create.NewDimension({args}, GLOBAL_DIM_TYPE) if GLOBAL_DIM_TYPE else doc.Create.NewDimension({args}))"""
        
    content = re.sub(r'doc\.Create\.NewDimension\((.*?)\)', repl_dim, content)

    with open(script_path, "w", encoding="utf-8") as f:
        f.write(content)
        
print("Thành công")
