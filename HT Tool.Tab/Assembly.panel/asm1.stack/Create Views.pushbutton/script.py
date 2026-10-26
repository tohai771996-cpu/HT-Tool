# -*- coding: utf-8 -*-
__title__ = "Create Views"
__doc__ = """Tùy chọn tạo Views và Sheet cho Precast Wall Panels.
Tự động quy hoạch vị trí Viewport theo lưới chuẩn Precast hoặc đồng bộ chính xác từ Sheet mẫu."""

from pyrevit import revit, DB, UI, forms, script
import os
import sys
import codecs
import clr
clr.AddReference("PresentationCore")
clr.AddReference("PresentationFramework")
from System.Windows import Visibility
from System.Collections.Generic import List
from System.Windows.Controls import CheckBox, ComboBox, TextBlock, StackPanel, Orientation
from System.Windows import Thickness, VerticalAlignment

# --- Safeguard pyRevit v7.0 contrast engine on unpatched workstations ---
try:
    if hasattr(forms, "WPFWindow"):
        _orig_contrast = getattr(forms.WPFWindow, "apply_contrast_foregrounds", None)
        if _orig_contrast:
            def _safe_contrast(self):
                try:
                    res = self.Resources
                    if res:
                        fg = res["pyRevitWindowForegroundBrush"]
                        bg = res["pyRevitWindowBackgroundBrush"]
                        if fg is None or not hasattr(fg, "Color") or bg is None or not hasattr(bg, "Color"):
                            return
                        _orig_contrast(self)
                except Exception:
                    pass
            forms.WPFWindow.apply_contrast_foregrounds = _safe_contrast
except Exception:
    pass
doc = revit.doc
uidoc = revit.uidoc

# --- Helper: Find Extension Root ---
def get_extension_path():
    cur = os.path.abspath(__file__)
    while cur:
        if cur.endswith(".extension"):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return ""

def get_type_name(elem):
    """Lấy tên Type an toàn tuyệt đối trong Revit API / IronPython.
    Khắc phục triệt để lỗi AttributeError: Name do ElementType.Name ẩn property getter."""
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

selection = revit.get_selection()
assemblies = [el for el in selection if isinstance(el, DB.AssemblyInstance)]

if not assemblies:
    UI.TaskDialog.Show("Lỗi", "Vui lòng chọn ít nhất một Assembly để tạo View và Sheet.")
    sys.exit()

class ComboItem(object):
    def __init__(self, name, id_val):
        self._name = name
        self._id = id_val
    @property
    def Name(self): return self._name
    @property
    def Id(self): return self._id

class SheetComboItem(object):
    def __init__(self, sheet):
        self.sheet = sheet
        self.DisplayName = "{} - {}".format(sheet.SheetNumber, sheet.Name)
        self.Id = sheet.Id

# --- Titleblocks ---
tbs = DB.FilteredElementCollector(doc).OfCategory(DB.BuiltInCategory.OST_TitleBlocks).WhereElementIsElementType().ToElements()
titleblock_items = []
for tb in tbs:
    tb_name = ""
    param = tb.get_Parameter(DB.BuiltInParameter.ALL_MODEL_TYPE_NAME)
    if param and param.AsString():
        tb_name = param.AsString()
    else:
        try: tb_name = tb.Name
        except: tb_name = "Unnamed"
    full_name = "{} - {}".format(tb.FamilyName, tb_name)
    titleblock_items.append(ComboItem(full_name, tb.Id))

if not titleblock_items:
    UI.TaskDialog.Show("Lỗi", "Không tìm thấy Khung tên (TitleBlock) nào trong dự án.")
    sys.exit()

# --- View Templates ---
all_views = DB.FilteredElementCollector(doc).OfClass(DB.View).ToElements()
template_items = [ComboItem("<From type> / Không dùng", DB.ElementId.InvalidElementId)]
sorted_templates = sorted([v for v in all_views if v.IsTemplate], key=lambda x: x.Name)
for v in sorted_templates:
    template_items.append(ComboItem(v.Name, v.Id))

# --- Reference Sheets for Layout Matching ---
all_sheets = DB.FilteredElementCollector(doc).OfClass(DB.ViewSheet).WhereElementIsNotElementType().ToElements()
sheet_items = []
for s in sorted(all_sheets, key=lambda x: x.SheetNumber):
    # Only offer sheets that have at least 1 viewport
    try:
        vps = s.GetAllViewports()
        if vps and len(vps) > 0:
            sheet_items.append(SheetComboItem(s))
    except Exception:
        pass

# --- Options Dictionary ---
options_dict = {
    "Elevation Front (Mặt đứng trước)": lambda d, aId: DB.AssemblyViewUtils.CreateDetailSection(d, aId, DB.AssemblyDetailViewOrientation.ElevationFront),
    "Plan (Mặt bằng đỉnh)": lambda d, aId: DB.AssemblyViewUtils.CreateDetailSection(d, aId, DB.AssemblyDetailViewOrientation.HorizontalDetail),
    "Section A (Mặt cắt đứng A)": lambda d, aId: DB.AssemblyViewUtils.CreateDetailSection(d, aId, DB.AssemblyDetailViewOrientation.DetailSectionA),
    "Section B (Mặt cắt đứng B)": lambda d, aId: DB.AssemblyViewUtils.CreateDetailSection(d, aId, DB.AssemblyDetailViewOrientation.DetailSectionB),
    "3D Ortho (Khung nhìn 3D)": lambda d, aId: DB.AssemblyViewUtils.Create3DOrthographic(d, aId),
    "Part List (Thống kê cấu kiện)": lambda d, aId: DB.AssemblyViewUtils.CreatePartList(d, aId),
    "Material Takeoff (Thống kê vật liệu)": lambda d, aId: DB.AssemblyViewUtils.CreateMaterialTakeoff(d, aId),
    "Elevation Top (Mặt đứng đỉnh phụ)": lambda d, aId: DB.AssemblyViewUtils.CreateDetailSection(d, aId, DB.AssemblyDetailViewOrientation.ElevationTop),
    "Elevation Bottom (Mặt đứng đáy)": lambda d, aId: DB.AssemblyViewUtils.CreateDetailSection(d, aId, DB.AssemblyDetailViewOrientation.ElevationBottom),
    "Elevation Left (Mặt đứng trái)": lambda d, aId: DB.AssemblyViewUtils.CreateDetailSection(d, aId, DB.AssemblyDetailViewOrientation.ElevationLeft),
    "Elevation Right (Mặt đứng phải)": lambda d, aId: DB.AssemblyViewUtils.CreateDetailSection(d, aId, DB.AssemblyDetailViewOrientation.ElevationRight),
    "Elevation Back (Mặt đứng sau)": lambda d, aId: DB.AssemblyViewUtils.CreateDetailSection(d, aId, DB.AssemblyDetailViewOrientation.ElevationBack)
}

dynamic_schedules = {}
for assembly in assemblies:
    try:
        member_ids = assembly.GetMemberIds()
        for m_id in member_ids:
            m = doc.GetElement(m_id)
            if m and m.Category and m.Category.CategoryType == DB.CategoryType.Model:
                cat_name = m.Category.Name
                cat_id = m.Category.Id
                opt_key = "{} Schedule".format(cat_name)
                if opt_key not in dynamic_schedules and opt_key not in options_dict:
                    dynamic_schedules[opt_key] = cat_id
    except:
        pass

for opt_key, cat_id in dynamic_schedules.items():
    options_dict[opt_key] = lambda d, aId, cid=cat_id: DB.AssemblyViewUtils.CreateSingleCategorySchedule(d, aId, cid)

view_keys = list(options_dict.keys())

# --- WPF Window Class ---
class CreateViewsWindow(forms.WPFWindow):
    def __init__(self, xaml_str, view_keys, template_items, titleblock_items, sheet_items, cfg):
        forms.WPFWindow.__init__(self, xaml_str, literal_string=True)
        self.result = False
        self.selected_views = []
        self.assigned_templates = {}
        self.create_sheet = False
        self.selected_titleblock_id = DB.ElementId.InvalidElementId
        self.sheet_items = sheet_items
        
        self.lblAsmCount.Text = "{} Assembly".format(len(assemblies))
        
        # Load user configuration
        saved_checked_views = getattr(cfg, "checked_views", [
            "Elevation Front (Mặt đứng trước)",
            "Plan (Mặt bằng đỉnh)",
            "Section A (Mặt cắt đứng A)",
            "3D Ortho (Khung nhìn 3D)",
            "Part List (Thống kê cấu kiện)"
        ])
        if not isinstance(saved_checked_views, list):
            saved_checked_views = list(saved_checked_views)
            
        saved_templates = getattr(cfg, "assigned_templates", {})
        saved_create_sheet = getattr(cfg, "create_sheet", True)
        saved_titleblock = getattr(cfg, "titleblock_name", "")
        saved_sheet_name = getattr(cfg, "sheet_name", "PRECAST PANEL SHOP DRAWING")
        saved_scale_idx = getattr(cfg, "scale_idx", 0)
        saved_layout_mode = getattr(cfg, "layout_mode", 0)

        self.CreateSheetCheckbox.IsChecked = saved_create_sheet
        self.txtSheetName.Text = saved_sheet_name
        
        if 0 <= saved_scale_idx < self.cboViewScale.Items.Count:
            self.cboViewScale.SelectedIndex = saved_scale_idx
            
        if 0 <= saved_layout_mode < self.cboLayoutMode.Items.Count:
            self.cboLayoutMode.SelectedIndex = saved_layout_mode

        # Titleblock Combo
        self.TitleblockCombo.ItemsSource = titleblock_items
        selected_tb_index = 0
        for i, tb in enumerate(titleblock_items):
            if tb.Name == saved_titleblock:
                selected_tb_index = i
                break
        if titleblock_items:
            self.TitleblockCombo.SelectedIndex = selected_tb_index

        # Template Sheet Combo
        self.cboTemplateSheet.ItemsSource = self.sheet_items
        if self.sheet_items:
            self.cboTemplateSheet.SelectedIndex = 0
            
        self.cboLayoutMode.SelectionChanged += self.on_layout_mode_changed
        self.on_layout_mode_changed(None, None)

        # Build view rows
        self.view_rows = []
        for key in view_keys:
            sp = StackPanel()
            sp.Orientation = Orientation.Horizontal
            sp.Margin = Thickness(0, 4, 0, 4)
            
            chk = CheckBox()
            chk.IsChecked = (key in saved_checked_views)
            chk.Width = 50
            chk.VerticalAlignment = VerticalAlignment.Center
            sp.Children.Add(chk)
            
            tb = TextBlock()
            tb.Text = key
            tb.Width = 230
            tb.FontSize = 11
            tb.VerticalAlignment = VerticalAlignment.Center
            sp.Children.Add(tb)
            
            cb = ComboBox()
            cb.ItemsSource = template_items
            cb.DisplayMemberPath = "Name"
            cb.SelectedValuePath = "Id"
            cb.Height = 24
            cb.FontSize = 11
            
            saved_tmpl_name = saved_templates.get(key, "<From type> / Không dùng")
            selected_tmpl_index = 0
            for i, tmpl in enumerate(template_items):
                if tmpl.Name == saved_tmpl_name:
                    selected_tmpl_index = i
                    break
            cb.SelectedIndex = selected_tmpl_index
            
            cb.Width = 420
            cb.VerticalAlignment = VerticalAlignment.Center
            sp.Children.Add(cb)
            
            self.ViewsPanel.Children.Add(sp)
            self.view_rows.append({"Key": key, "CheckBox": chk, "ComboBox": cb})
            
        self.OkButton.Click += self.on_ok
        self.CancelButton.Click += self.on_cancel
        
    def on_layout_mode_changed(self, sender, args):
        if self.cboLayoutMode.SelectedIndex == 1:
            self.pnlMatchSheet.Visibility = Visibility.Visible
        else:
            self.pnlMatchSheet.Visibility = Visibility.Collapsed

    def on_ok(self, sender, args):
        self.result = True
        self.assigned_template_names = {}
        for row in self.view_rows:
            key = row["Key"]
            if row["CheckBox"].IsChecked:
                self.selected_views.append(key)
                selected_item = row["ComboBox"].SelectedItem
                self.assigned_templates[key] = selected_item.Id if selected_item else DB.ElementId.InvalidElementId
            
            selected_item = row["ComboBox"].SelectedItem
            self.assigned_template_names[key] = selected_item.Name if selected_item else ""
                
        self.create_sheet = bool(self.CreateSheetCheckbox.IsChecked)
        tb_selected = self.TitleblockCombo.SelectedItem
        if tb_selected:
            self.selected_titleblock_id = tb_selected.Id
            self.selected_titleblock_name = tb_selected.Name
        else:
            self.selected_titleblock_id = DB.ElementId.InvalidElementId
            self.selected_titleblock_name = ""
            
        self.sheet_custom_name = self.txtSheetName.Text.strip() if self.txtSheetName.Text else "PRECAST PANEL SHOP DRAWING"
        self.scale_idx = self.cboViewScale.SelectedIndex
        self.layout_mode = self.cboLayoutMode.SelectedIndex
        
        self.ref_sheet = None
        if self.layout_mode == 1 and self.cboTemplateSheet.SelectedItem:
            self.ref_sheet = self.cboTemplateSheet.SelectedItem.sheet
            
        self.Close()
        
    def on_cancel(self, sender, args):
        self.Close()

# --- Layout Grid Positioning Engine ---
def get_smart_view_position(view_key, outline, schedule_index=0):
    u_min = outline.Min.U
    v_min = outline.Min.V
    w = outline.Max.U - u_min
    h = outline.Max.V - v_min
    
    # 1. Mặt đứng chính (Elevation Front) -> Trung tâm lệch trái
    if "Front" in view_key:
        return DB.XYZ(u_min + 0.38 * w, v_min + 0.45 * h, 0)
        
    # 2. Mặt bằng đỉnh (Plan / HorizontalDetail) -> Nằm thẳng hàng phía trên Mặt đứng
    elif "Plan" in view_key or "Horizontal" in view_key:
        return DB.XYZ(u_min + 0.38 * w, v_min + 0.82 * h, 0)
        
    # 3. Mặt cắt ngang / đứng A & B -> Nằm bên phải Mặt đứng
    elif "Section A" in view_key or "DetailSectionA" in view_key:
        return DB.XYZ(u_min + 0.68 * w, v_min + 0.45 * h, 0)
        
    elif "Section B" in view_key or "DetailSectionB" in view_key:
        return DB.XYZ(u_min + 0.68 * w, v_min + 0.18 * h, 0)
        
    # 4. Khung nhìn 3D Ortho -> Góc trên bên phải
    elif "3D" in view_key or "Ortho" in view_key:
        return DB.XYZ(u_min + 0.82 * w, v_min + 0.78 * h, 0)
        
    # 5. Các mặt đứng phụ
    elif "Bottom" in view_key:
        return DB.XYZ(u_min + 0.38 * w, v_min + 0.16 * h, 0)
        
    elif "Left" in view_key:
        return DB.XYZ(u_min + 0.12 * w, v_min + 0.45 * h, 0)
        
    elif "Right" in view_key:
        return DB.XYZ(u_min + 0.82 * w, v_min + 0.45 * h, 0)
        
    elif "Top" in view_key:
        return DB.XYZ(u_min + 0.38 * w, v_min + 0.85 * h, 0)
        
    elif "Back" in view_key:
        return DB.XYZ(u_min + 0.12 * w, v_min + 0.75 * h, 0)
        
    # 6. Thống kê (Schedules) -> Góc dưới bên phải
    else:
        # Schedule stacking
        base_y = v_min + 0.32 * h - (schedule_index * 0.15 * h)
        return DB.XYZ(u_min + 0.78 * w, max(base_y, v_min + 0.08 * h), 0)

# --- Classify View for Reference Sheet Matching ---
def classify_view(v):
    if isinstance(v, DB.View3D):
        return "3D"
    if isinstance(v, DB.ViewSchedule):
        return "SCHEDULE"
    name = v.Name.lower()
    if "front" in name:
        return "FRONT"
    if "plan" in name or "top" in name:
        return "PLAN"
    if "section a" in name:
        return "SEC_A"
    if "section b" in name:
        return "SEC_B"
    if "section" in name:
        return "SEC"
    if "bottom" in name:
        return "BOTTOM"
    if "left" in name:
        return "LEFT"
    if "right" in name:
        return "RIGHT"
    return "OTHER"

def classify_opt_key(opt_key):
    k = opt_key.lower()
    if "3d" in k or "ortho" in k: return "3D"
    if "front" in k: return "FRONT"
    if "plan" in k: return "PLAN"
    if "section a" in k: return "SEC_A"
    if "section b" in k: return "SEC_B"
    if "bottom" in k: return "BOTTOM"
    if "left" in k: return "LEFT"
    if "right" in k: return "RIGHT"
    if "schedule" in k or "part list" in k or "takeoff" in k: return "SCHEDULE"
    return "OTHER"

# --- Main Flow ---
cfg = script.get_config("CreateAssemblyViewsPro")
ext_path = get_extension_path()
ui_path = os.path.join(os.path.dirname(__file__), "ui.xaml")

with codecs.open(ui_path, 'r', 'utf-8-sig') as f:
    xaml_str = f.read()
xaml_str = xaml_str.replace('%EXTENSION_PATH%', ext_path).strip()
if xaml_str.startswith(u'\ufeff'):
    xaml_str = xaml_str[1:]

ui = CreateViewsWindow(xaml_str, view_keys, template_items, titleblock_items, sheet_items, cfg)
ui.ShowDialog()

if not ui.result:
    sys.exit()

# Save configurations
cfg.checked_views = ui.selected_views
cfg.assigned_templates = ui.assigned_template_names
cfg.create_sheet = ui.create_sheet
cfg.titleblock_name = ui.selected_titleblock_name
cfg.sheet_name = ui.sheet_custom_name
cfg.scale_idx = ui.scale_idx
cfg.layout_mode = ui.layout_mode
script.save_config()

# Parse scale choice
scale_values = [20, 25, 50, 0]
chosen_scale = scale_values[ui.scale_idx] if ui.scale_idx < len(scale_values) else 0

# Analyze reference sheet if Match mode is on
ref_viewport_map = {}
ref_schedule_positions = []
if ui.layout_mode == 1 and ui.ref_sheet:
    try:
        ref_vp_ids = ui.ref_sheet.GetAllViewports()
        for vpid in ref_vp_ids:
            vp = doc.GetElement(vpid)
            if vp:
                v = doc.GetElement(vp.ViewId)
                if v:
                    v_type_tag = classify_view(v)
                    ref_viewport_map[v_type_tag] = {
                        "center": vp.GetBoxCenter(),
                        "type_id": vp.GetTypeId()
                    }
        # Reference schedules
        collector = DB.FilteredElementCollector(doc, ui.ref_sheet.Id).OfClass(DB.ScheduleSheetInstance).ToElements()
        for ssi in collector:
            ref_schedule_positions.append(ssi.Point)
    except Exception as ex:
        print("Lỗi phân tích sheet mẫu: " + str(ex))

processed_types = []
created_info = []
skipped_info = []
error_info = []

with revit.Transaction("Create Assembly Views"):
    count = 0
    for assembly in assemblies:
        try:
            type_id = assembly.GetTypeId()
            if type_id in processed_types:
                continue
            processed_types.append(type_id)
            
            if not assembly.AllowsAssemblyViewCreation():
                skipped_info.append(u"Assembly {} không hỗ trợ tạo view.".format(assembly.Name))
                continue
                
            assembly_type = doc.GetElement(type_id)
            type_name = ""
            if assembly_type:
                type_name = get_type_name(assembly_type)
            else:
                type_name = assembly.Name if hasattr(assembly, "Name") else "Assembly" 
            
            created_views = []
            created_schedules = []
            
            for opt in ui.selected_views:
                if opt in options_dict:
                    try:
                        v = options_dict[opt](doc, assembly.Id)
                        
                        # Apply View Template
                        tmpl_id = ui.assigned_templates.get(opt, DB.ElementId.InvalidElementId)
                        if tmpl_id != DB.ElementId.InvalidElementId:
                            try:
                                if v.IsValidViewTemplate(tmpl_id):
                                    v.ViewTemplateId = tmpl_id
                                else:
                                    skipped_info.append(u"{} - '{}': Template không tương thích".format(type_name, opt))
                            except Exception as ex:
                                error_info.append(u"{} - Gán Template {}: {}".format(type_name, opt, str(ex)))
                        
                        # Apply Scale if unlocked
                        if chosen_scale > 0 and not isinstance(v, DB.ViewSchedule):
                            try:
                                p_scale = v.get_Parameter(DB.BuiltInParameter.VIEW_SCALE)
                                if p_scale and not p_scale.IsReadOnly:
                                    v.Scale = chosen_scale
                            except Exception:
                                pass
                                
                        if isinstance(v, DB.ViewSchedule):
                            created_schedules.append((opt, v))
                        else:
                            created_views.append((opt, v))
                            
                    except Exception as ex:
                        error_info.append(u"{} - Tạo view {}: {}".format(type_name, opt, str(ex)))
            
            # --- Sheet Placement ---
            if ui.create_sheet and ui.selected_titleblock_id != DB.ElementId.InvalidElementId:
                sheet = DB.AssemblyViewUtils.CreateSheet(doc, assembly.Id, ui.selected_titleblock_id)
                
                try:
                    sheet.SheetNumber = type_name
                except Exception:
                    # Nếu trùng Sheet Number, thêm suffix
                    for suf in range(1, 50):
                        try:
                            sheet.SheetNumber = "{}_{}".format(type_name, suf)
                            break
                        except: pass
                
                try:
                    sheet.Name = ui.sheet_custom_name
                except Exception:
                    pass
                
                outline = sheet.Outline
                
                # Place Views
                for opt_key, v in created_views:
                    if DB.Viewport.CanAddViewToSheet(doc, sheet.Id, v.Id):
                        pos = None
                        target_type_id = None
                        
                        # Match reference layout
                        tag = classify_opt_key(opt_key)
                        if tag in ref_viewport_map:
                            pos = ref_viewport_map[tag]["center"]
                            target_type_id = ref_viewport_map[tag]["type_id"]
                        else:
                            pos = get_smart_view_position(opt_key, outline)
                            
                        vp = DB.Viewport.Create(doc, sheet.Id, v.Id, pos)
                        if target_type_id:
                            try:
                                vp.ChangeTypeId(target_type_id)
                            except: pass
                
                # Place Schedules
                sch_idx = 0
                for opt_key, s in created_schedules:
                    sch_pos = None
                    if sch_idx < len(ref_schedule_positions):
                        sch_pos = ref_schedule_positions[sch_idx]
                    else:
                        sch_pos = get_smart_view_position(opt_key, outline, sch_idx)
                        
                    DB.ScheduleSheetInstance.Create(doc, sheet.Id, s.Id, sch_pos)
                    sch_idx += 1
                    
            created_info.append(type_name)
            count += 1
            
        except Exception as e:
            error_info.append(u"Assembly {}: {}".format(assembly.Name, str(e)))

    # Ép Revit render lại khung nhìn tức thì (Tránh delay Canvas)
    doc.Regenerate()

try:
    uidoc.RefreshActiveView()
except: pass

# --- Result Dialog ---
msg_lines = []
if count > 0:
    msg_lines.append(u"Đã tạo Views & Sheet thành công cho {} kiểu Assembly:".format(count))
    for item in created_info[:10]:
        msg_lines.append(u"• " + item)
    if len(created_info) > 10:
        msg_lines.append(u"... và {} kiểu khác.".format(len(created_info) - 10))
else:
    msg_lines.append(u"Không có Assembly nào được tạo View mới.")

if skipped_info:
    msg_lines.append(u"\nLưu ý ({}):".format(len(skipped_info)))
    for s in skipped_info[:5]:
        msg_lines.append(u"- " + s)

if error_info:
    msg_lines.append(u"\nLỗi phát sinh ({}):".format(len(error_info)))
    for e in error_info[:5]:
        msg_lines.append(u"- " + e)

forms.alert(u"\n".join(msg_lines), title=u"Tạo Assembly Views & Sheet", warn_icon=bool(error_info))
