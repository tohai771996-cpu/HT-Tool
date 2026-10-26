# -*- coding: utf-8 -*-
__title__ = "Create Views"
__doc__ = """Tùy chọn tạo Views và Sheet cho Assembly, hỗ trợ lưu thiết lập của người dùng."""

from pyrevit import revit, DB, UI, forms, script
import os
import sys

import clr
clr.AddReference("PresentationFramework")
from System.Windows.Controls import CheckBox, ComboBox, TextBlock, StackPanel, Orientation
from System.Windows import Thickness, VerticalAlignment

doc = revit.doc
uidoc = revit.uidoc

selection = revit.get_selection()
assemblies = [el for el in selection if isinstance(el, DB.AssemblyInstance)]

if not assemblies:
    UI.TaskDialog.Show("Lỗi", "Vui lòng chọn ít nhất một Assembly để tạo View.")
    sys.exit()

class ComboItem(object):
    def __init__(self, name, id_val):
        self._name = name
        self._id = id_val
    @property
    def Name(self): return self._name
    @property
    def Id(self): return self._id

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

all_views = DB.FilteredElementCollector(doc).OfClass(DB.View).ToElements()
template_items = [ComboItem("<From type> / Không dùng", DB.ElementId.InvalidElementId)]
sorted_templates = sorted([v for v in all_views if v.IsTemplate], key=lambda x: x.Name)
for v in sorted_templates:
    template_items.append(ComboItem(v.Name, v.Id))

options_dict = {
    "3D Ortho (Khung nhìn 3D)": lambda d, aId: DB.AssemblyViewUtils.Create3DOrthographic(d, aId),
    "Plan (Mặt bằng)": lambda d, aId: DB.AssemblyViewUtils.CreateDetailSection(d, aId, DB.AssemblyDetailViewOrientation.HorizontalDetail),
    "Section A (Mặt cắt A)": lambda d, aId: DB.AssemblyViewUtils.CreateDetailSection(d, aId, DB.AssemblyDetailViewOrientation.DetailSectionA),
    "Section B (Mặt cắt B)": lambda d, aId: DB.AssemblyViewUtils.CreateDetailSection(d, aId, DB.AssemblyDetailViewOrientation.DetailSectionB),
    "Elevation Top (Mặt đứng đỉnh)": lambda d, aId: DB.AssemblyViewUtils.CreateDetailSection(d, aId, DB.AssemblyDetailViewOrientation.ElevationTop),
    "Elevation Bottom (Mặt đứng đáy)": lambda d, aId: DB.AssemblyViewUtils.CreateDetailSection(d, aId, DB.AssemblyDetailViewOrientation.ElevationBottom),
    "Elevation Left (Mặt đứng trái)": lambda d, aId: DB.AssemblyViewUtils.CreateDetailSection(d, aId, DB.AssemblyDetailViewOrientation.ElevationLeft),
    "Elevation Right (Mặt đứng phải)": lambda d, aId: DB.AssemblyViewUtils.CreateDetailSection(d, aId, DB.AssemblyDetailViewOrientation.ElevationRight),
    "Elevation Front (Mặt đứng trước)": lambda d, aId: DB.AssemblyViewUtils.CreateDetailSection(d, aId, DB.AssemblyDetailViewOrientation.ElevationFront),
    "Elevation Back (Mặt đứng sau)": lambda d, aId: DB.AssemblyViewUtils.CreateDetailSection(d, aId, DB.AssemblyDetailViewOrientation.ElevationBack),
    "Part List (Thống kê cấu kiện)": lambda d, aId: DB.AssemblyViewUtils.CreatePartList(d, aId),
    "Material Takeoff (Thống kê vật liệu)": lambda d, aId: DB.AssemblyViewUtils.CreateMaterialTakeoff(d, aId)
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
                if opt_key not in dynamic_schedules:
                    dynamic_schedules[opt_key] = cat_id
    except:
        pass

for opt_key, cat_id in dynamic_schedules.items():
    options_dict[opt_key] = lambda d, aId, cid=cat_id: DB.AssemblyViewUtils.CreateSingleCategorySchedule(d, aId, cid)

view_keys = list(options_dict.keys())

class CreateViewsWindow(forms.WPFWindow):
    def __init__(self, xaml_file_name, view_keys, template_items, titleblock_items, cfg):
        forms.WPFWindow.__init__(self, xaml_file_name)
        self.result = False
        self.selected_views = []
        self.assigned_templates = {}
        self.create_sheet = False
        self.selected_titleblock_id = DB.ElementId.InvalidElementId
        
        # Đọc dữ liệu từ config
        saved_checked_views = getattr(cfg, "checked_views", ["3D Ortho (Khung nhìn 3D)", "Plan (Mặt bằng)", "Elevation Front (Mặt đứng trước)", "Part List (Thống kê cấu kiện)"])
        # Nếu config cũ lưu dưới dạng tuple hoặc dict keys, convert về list
        if not isinstance(saved_checked_views, list):
            saved_checked_views = list(saved_checked_views)
            
        saved_templates = getattr(cfg, "assigned_templates", {})
        saved_create_sheet = getattr(cfg, "create_sheet", True)
        saved_titleblock = getattr(cfg, "titleblock_name", "")

        self.CreateSheetCheckbox.IsChecked = saved_create_sheet
        
        self.TitleblockCombo.ItemsSource = titleblock_items
        selected_tb_index = 0
        for i, tb in enumerate(titleblock_items):
            if tb.Name == saved_titleblock:
                selected_tb_index = i
                break
        if titleblock_items:
            self.TitleblockCombo.SelectedIndex = selected_tb_index
            
        self.view_rows = []
        for key in view_keys:
            sp = StackPanel()
            sp.Orientation = Orientation.Horizontal
            sp.Margin = Thickness(0, 5, 0, 5)
            
            chk = CheckBox()
            chk.IsChecked = (key in saved_checked_views)
            chk.Width = 60
            chk.VerticalAlignment = VerticalAlignment.Center
            sp.Children.Add(chk)
            
            tb = TextBlock()
            tb.Text = key
            tb.Width = 220
            tb.VerticalAlignment = VerticalAlignment.Center
            sp.Children.Add(tb)
            
            cb = ComboBox()
            cb.ItemsSource = template_items
            cb.DisplayMemberPath = "Name"
            cb.SelectedValuePath = "Id"
            
            saved_tmpl_name = saved_templates.get(key, "<From type> / Không dùng")
            selected_tmpl_index = 0
            for i, tmpl in enumerate(template_items):
                if tmpl.Name == saved_tmpl_name:
                    selected_tmpl_index = i
                    break
            cb.SelectedIndex = selected_tmpl_index
            
            cb.Width = 280
            cb.VerticalAlignment = VerticalAlignment.Center
            sp.Children.Add(cb)
            
            self.ViewsPanel.Children.Add(sp)
            self.view_rows.append({"Key": key, "CheckBox": chk, "ComboBox": cb})
            
        self.OkButton.Click += self.on_ok
        self.CancelButton.Click += self.on_cancel
        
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
                
        self.create_sheet = self.CreateSheetCheckbox.IsChecked
        tb_selected = self.TitleblockCombo.SelectedItem
        if tb_selected:
            self.selected_titleblock_id = tb_selected.Id
            self.selected_titleblock_name = tb_selected.Name
        else:
            self.selected_titleblock_id = DB.ElementId.InvalidElementId
            self.selected_titleblock_name = ""
            
        self.Close()
        
    def on_cancel(self, sender, args):
        self.Close()

cfg = script.get_config("CreateAssemblyViews")

xaml_file = os.path.join(os.path.dirname(__file__), "ui.xaml")
ui = CreateViewsWindow(xaml_file, view_keys, template_items, titleblock_items, cfg)
ui.ShowDialog()

if not ui.result:
    sys.exit()

# Lưu lại cấu hình cho lần sau
cfg.checked_views = ui.selected_views
cfg.assigned_templates = ui.assigned_template_names
cfg.create_sheet = ui.create_sheet
cfg.titleblock_name = ui.selected_titleblock_name
script.save_config()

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
                name_param = assembly_type.get_Parameter(DB.BuiltInParameter.ALL_MODEL_TYPE_NAME)
                type_name = name_param.AsString() if name_param else assembly_type.Name
            else:
                type_name = assembly.Name
            
            created_views = []
            created_schedules = []
            
            for opt in ui.selected_views:
                if opt in options_dict:
                    try:
                        v = options_dict[opt](doc, assembly.Id)
                        
                        tmpl_id = ui.assigned_templates.get(opt, DB.ElementId.InvalidElementId)
                        if tmpl_id != DB.ElementId.InvalidElementId:
                            try:
                                if v.IsValidViewTemplate(tmpl_id):
                                    v.ViewTemplateId = tmpl_id
                                else:
                                    skipped_info.append(u"{} - '{}': Template không tương thích".format(type_name, opt))
                            except Exception as ex:
                                error_info.append(u"{} - Gán Template {}: {}".format(type_name, opt, str(ex)))
                        
                        if isinstance(v, DB.ViewSchedule):
                            created_schedules.append(v)
                        else:
                            created_views.append(v)
                            
                    except Exception as ex:
                        error_info.append(u"{} - Tạo view {}: {}".format(type_name, opt, str(ex)))
            
            if ui.create_sheet and ui.selected_titleblock_id != DB.ElementId.InvalidElementId:
                sheet = DB.AssemblyViewUtils.CreateSheet(doc, assembly.Id, ui.selected_titleblock_id)
                
                try:
                    sheet.SheetNumber = type_name
                except:
                    skipped_info.append(u"{} - Trùng Sheet Number".format(type_name))
                
                try:
                    sheet.Name = "PRECAST PANEL SHOP DRAWING"
                except Exception as ex:
                    pass
                
                # Lấy tâm của Title block
                outline = sheet.Outline
                center_u = (outline.Max.U + outline.Min.U) / 2.0
                center_v = (outline.Max.V + outline.Min.V) / 2.0
                
                x_pos = center_u 
                y_pos = center_v 
                
                for v in created_views:
                    if DB.Viewport.CanAddViewToSheet(doc, sheet.Id, v.Id):
                        DB.Viewport.Create(doc, sheet.Id, v.Id, DB.XYZ(x_pos, y_pos, 0))
                        # Tịnh tiến nhẹ mỗi view sang phải một chút để dễ nhìn thấy nếu tạo nhiều view
                        x_pos += 0.5
                
                x_pos = center_u
                y_pos = center_v - 0.5 # Các bảng thống kê (schedules) nằm nhích xuống dưới một chút
                for s in created_schedules:
                    DB.ScheduleSheetInstance.Create(doc, sheet.Id, s.Id, DB.XYZ(x_pos, y_pos, 0))
                    x_pos += 0.5
                    
            created_info.append(type_name)
            count += 1
            
        except Exception as e:
            error_info.append(u"Assembly {}: {}".format(assembly.Name, str(e)))

# Hiển thị thông báo gọn gàng thay cho Output Window (Phương án B)
msg_lines = []
if count > 0:
    msg_lines.append(u"Đã tạo Views thành công cho {} kiểu Assembly:".format(count))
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
    if len(skipped_info) > 5:
        msg_lines.append(u"- ... và {} mục khác.".format(len(skipped_info) - 5))

if error_info:
    msg_lines.append(u"\nLỗi phát sinh ({}):".format(len(error_info)))
    for e in error_info[:5]:
        msg_lines.append(u"- " + e)
    if len(error_info) > 5:
        msg_lines.append(u"- ... và {} lỗi khác.".format(len(error_info) - 5))

forms.alert(u"\n".join(msg_lines), title=u"Tạo Assembly Views", warn_icon=bool(error_info))
