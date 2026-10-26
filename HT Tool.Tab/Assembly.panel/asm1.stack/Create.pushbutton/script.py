# -*- coding: utf-8 -*-
__title__ = "Create Assembly"
__doc__ = """Tạo Assembly thông minh cho Precast Wall Panels.
Hỗ trợ tạo đơn lẻ hoặc quét hàng loạt (Batch Mode).
- Chế độ Thủ công (Manual): Tự chọn các component đưa vào Assembly (giống tool cũ).
- Chế độ Tự động (Auto): Tự động quét và gom bản mã, phụ kiện, cốt thép lân cận theo dung sai.
- Giữ Shift + Click để Tạo nhanh thủ công 100% không mở hộp thoại."""

from pyrevit import revit, DB, UI, forms, script, EXEC_PARAMS
from System.Collections.Generic import List
import os
import sys
import re
import codecs
import clr
clr.AddReference('PresentationFramework')
from System.Windows import Visibility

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

def sanitize_name(name):
    if not name:
        return "Assembly"
    return re.sub(r'[\\:\{\}\[\]\|;<>?\´`~]', '_', name.strip())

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

def set_type_name(elem, target_name):
    """Đổi tên Type an toàn, tự động thêm hậu tố _1, _2 nếu trùng tên trong dự án."""
    if not elem or not target_name:
        return ""
    cur = get_type_name(elem)
    if cur == target_name:
        return cur
    new_name = target_name
    counter = 1
    while True:
        try:
            try:
                elem.Name = new_name
            except AttributeError:
                DB.Element.Name.__set__(elem, new_name)
            return new_name
        except Exception:
            new_name = "{}_{}".format(target_name, counter)
            counter += 1
            if counter > 99:
                return cur

def is_void_family(elem):
    """Kiểm tra xem đối tượng có phải là Family VOID (khoét lỗ, cắt rãnh) hay không.
    Bỏ qua void tube (ống luồn / ống gen grout đúc sẵn được giữ lại làm cấu kiện thật)."""
    try:
        if elem.Category is None:
            return False
            
        names = []
        type_elem = doc.GetElement(elem.GetTypeId())
        if type_elem:
            names.append(getattr(type_elem, "FamilyName", "") or "")
            t_name = get_type_name(type_elem)
            if t_name:
                names.append(t_name)
            
        try:
            if elem.Name:
                names.append(elem.Name)
        except Exception:
            pass
            
        p_fam = elem.get_Parameter(DB.BuiltInParameter.ALL_MODEL_FAMILY_NAME)
        if p_fam and p_fam.AsString():
            names.append(p_fam.AsString())
            
        p_type = elem.get_Parameter(DB.BuiltInParameter.ALL_MODEL_TYPE_NAME)
        if p_type and p_type.AsString():
            names.append(p_type.AsString())
            
        combined_text = " ".join(names).lower()
        if "void" in combined_text:
            # Nếu chứa 'tube' -> Là ống luồn / ống gen grout đúc sẵn -> Bỏ qua không loại trừ
            if "tube" in combined_text:
                return False
            return True
            
        return False
    except Exception:
        return False

# --- Model for ListView binding ---
class WallItemModel(object):
    def __init__(self, wall, default_name):
        self.wall = wall
        self.ElementId = wall.Id.IntegerValue
        self.IsChecked = True
        self.AssemblyName = default_name
        
        # Mark
        p_mark = wall.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
        self.Mark = p_mark.AsString().strip() if (p_mark and p_mark.AsString()) else "Chưa có Mark"
        
        # Type Mark & Wall Type Name
        self.TypeMark = ""
        wall_type = doc.GetElement(wall.GetTypeId())
        if wall_type:
            p_typemark = wall_type.get_Parameter(DB.BuiltInParameter.ALL_MODEL_TYPE_MARK)
            if p_typemark and p_typemark.AsString():
                self.TypeMark = p_typemark.AsString().strip()
            self.WallType = get_type_name(wall_type) or "Wall"
        else:
            self.WallType = "Wall"
            
        # Level
        p_lvl = wall.get_Parameter(DB.BuiltInParameter.WALL_BASE_CONSTRAINT)
        if p_lvl:
            lvl_elem = doc.GetElement(p_lvl.AsElementId())
            self.LevelName = lvl_elem.Name if lvl_elem else ""
        else:
            self.LevelName = ""

# --- WPF Window ---
class CreateAssemblyBatchWindow(forms.WPFWindow):
    def __init__(self, xaml_str, wall_items, other_elements, cfg):
        forms.WPFWindow.__init__(self, xaml_str, literal_string=True)
        self.wall_items = wall_items
        self.other_elements = other_elements
        self.cfg = cfg
        self.result = False
        self.pick_requested = False
        
        self.lblCountBadge.Text = u"{} Tường đã chọn".format(len(wall_items))
        self.lvWalls.ItemsSource = self.wall_items
        
        # Load user configuration
        saved_tolerance = getattr(cfg, "tolerance_mm", 50)
        self.txtTolerance.Text = str(saved_tolerance)
        
        self.chkAutoEmbeds.IsChecked = getattr(cfg, "auto_embeds", True)
        self.chkAutoRebar.IsChecked = getattr(cfg, "auto_rebar", True)
        
        saved_mode = getattr(cfg, "embed_mode", "manual")
        if saved_mode == "manual":
            self.rbModeManual.IsChecked = True
            self.rbModeAuto.IsChecked = False
            self.pnlManualMode.Visibility = Visibility.Visible
            self.pnlAutoMode.Visibility = Visibility.Collapsed
        else:
            self.rbModeManual.IsChecked = False
            self.rbModeAuto.IsChecked = True
            self.pnlManualMode.Visibility = Visibility.Collapsed
            self.pnlAutoMode.Visibility = Visibility.Visible
            
        self.lblManualCount.Text = u"Đã chọn: {} phụ kiện kèm theo.".format(len(self.other_elements))
        
        saved_naming_rule = getattr(cfg, "naming_rule_idx", 0)
        if 0 <= saved_naming_rule < self.cboNamingRule.Items.Count:
            self.cboNamingRule.SelectedIndex = saved_naming_rule
        else:
            self.cboNamingRule.SelectedIndex = 0
            
        self.txtCustomPrefix.Text = getattr(cfg, "custom_prefix", "PC-W-")
        self.txtStartNumber.Text = str(getattr(cfg, "start_number", 1))
        
        # Events
        self.btnSelectAll.Click += self.on_select_all
        self.btnDeselectAll.Click += self.on_deselect_all
        self.cboNamingRule.SelectionChanged += self.on_rule_changed
        self.txtCustomPrefix.TextChanged += self.on_prefix_changed
        self.txtStartNumber.TextChanged += self.on_prefix_changed
        
        self.rbModeManual.Checked += self.on_mode_changed
        self.rbModeAuto.Checked += self.on_mode_changed
        self.btnPickMore.Click += self.on_pick_more
        
        self.btnCreate.Click += self.on_create_click
        self.btnCancel.Click += self.on_cancel_click
        
        self.update_names()

    def on_mode_changed(self, sender, args):
        is_manual = bool(self.rbModeManual.IsChecked)
        if is_manual:
            self.pnlManualMode.Visibility = Visibility.Visible
            self.pnlAutoMode.Visibility = Visibility.Collapsed
        else:
            self.pnlManualMode.Visibility = Visibility.Collapsed
            self.pnlAutoMode.Visibility = Visibility.Visible

    def on_pick_more(self, sender, args):
        self.pick_requested = True
        self.Close()

    def on_select_all(self, sender, args):
        for item in self.wall_items:
            item.IsChecked = True
        self.lvWalls.Items.Refresh()

    def on_deselect_all(self, sender, args):
        for item in self.wall_items:
            item.IsChecked = False
        self.lvWalls.Items.Refresh()

    def on_rule_changed(self, sender, args):
        idx = self.cboNamingRule.SelectedIndex
        if idx == 3:
            self.pnlCustomPrefix.Visibility = Visibility.Visible
        else:
            self.pnlCustomPrefix.Visibility = Visibility.Collapsed
        self.update_names()

    def on_prefix_changed(self, sender, args):
        if self.cboNamingRule.SelectedIndex == 3:
            self.update_names()

    def update_names(self):
        rule_idx = self.cboNamingRule.SelectedIndex
        prefix = self.txtCustomPrefix.Text.strip() if self.txtCustomPrefix.Text else "PC-W-"
        try:
            start_num = int(self.txtStartNumber.Text.strip())
        except Exception:
            start_num = 1

        for i, item in enumerate(self.wall_items):
            if rule_idx == 0:
                # 1. Theo Mark tường
                name = item.Mark if item.Mark and item.Mark != "Chưa có Mark" else "Wall_{}".format(item.ElementId)
            elif rule_idx == 1:
                # 2. Theo Type Mark
                name = item.TypeMark if item.TypeMark else (item.Mark if item.Mark != "Chưa có Mark" else "Wall_{}".format(item.ElementId))
            elif rule_idx == 2:
                # 3. Theo Level + Mark
                lvl = item.LevelName if item.LevelName else "L"
                m = item.Mark if item.Mark and item.Mark != "Chưa có Mark" else item.ElementId
                name = "{}_{}".format(lvl, m)
            elif rule_idx == 3:
                # 4. Custom Prefix + Number
                name = "{}{:02d}".format(prefix, start_num + i)
            else:
                name = item.Mark

            item.AssemblyName = sanitize_name(name)

        self.lvWalls.Items.Refresh()

    def on_create_click(self, sender, args):
        selected_count = sum(1 for w in self.wall_items if w.IsChecked)
        if selected_count == 0:
            forms.alert(u"Vui lòng tích chọn ít nhất 1 tấm tường để tạo Assembly.", title="Thông báo")
            return
            
        try:
            tol = float(self.txtTolerance.Text.strip())
        except Exception:
            tol = 50.0
        self.tolerance_mm = tol
        
        self.is_manual_mode = bool(self.rbModeManual.IsChecked)
        self.selected_rule = self.cboNamingRule.SelectedIndex
        self.auto_embeds = bool(self.chkAutoEmbeds.IsChecked)
        self.auto_rebar = bool(self.chkAutoRebar.IsChecked)
        
        # Save configs
        self.cfg.embed_mode = "manual" if self.is_manual_mode else "auto"
        self.cfg.tolerance_mm = self.tolerance_mm
        self.cfg.auto_embeds = self.auto_embeds
        self.cfg.auto_rebar = self.auto_rebar
        self.cfg.naming_rule_idx = self.selected_rule
        self.cfg.custom_prefix = self.txtCustomPrefix.Text
        try:
            self.cfg.start_number = int(self.txtStartNumber.Text)
        except Exception:
            pass
        script.save_config()
        
        self.result = True
        self.Close()

    def on_cancel_click(self, sender, args):
        self.Close()

# --- Auto-Detect Embeds and Rebar ---
def is_element_in_wall_zone(elem, host_wall, tol_ft):
    try:
        cand_box = elem.get_BoundingBox(None)
        wall_box = host_wall.get_BoundingBox(None)
        if not cand_box or not wall_box:
            return False

        # 1. Coarse AABB check
        if (cand_box.Max.X < wall_box.Min.X - tol_ft) or (cand_box.Min.X > wall_box.Max.X + tol_ft):
            return False
        if (cand_box.Max.Y < wall_box.Min.Y - tol_ft) or (cand_box.Min.Y > wall_box.Max.Y + tol_ft):
            return False
        tol_z = max(tol_ft, 0.0)
        if (cand_box.Max.Z < wall_box.Min.Z - tol_z) or (cand_box.Min.Z > wall_box.Max.Z + tol_z):
            return False

        # 2. Precise analytical vector projection for Walls
        if isinstance(host_wall, DB.Wall) and hasattr(host_wall, "Location") and hasattr(host_wall.Location, "Curve"):
            curve = host_wall.Location.Curve
            if isinstance(curve, DB.Line):
                p1 = curve.GetEndPoint(0)
                p2 = curve.GetEndPoint(1)
                dx = p2.X - p1.X
                dy = p2.Y - p1.Y
                length = (dx * dx + dy * dy) ** 0.5
                if length > 1e-6:
                    ux = dx / length
                    uy = dy / length
                    nx = -uy
                    ny = ux
                    half_width = (host_wall.Width / 2.0) if hasattr(host_wall, "Width") else 0.5

                    cand_cx = (cand_box.Min.X + cand_box.Max.X) / 2.0
                    cand_cy = (cand_box.Min.Y + cand_box.Max.Y) / 2.0
                    vx = cand_cx - p1.X
                    vy = cand_cy - p1.Y

                    d_along = vx * ux + vy * uy
                    d_perp = abs(vx * nx + vy * ny)

                    cand_hx = (cand_box.Max.X - cand_box.Min.X) / 2.0
                    cand_hy = (cand_box.Max.Y - cand_box.Min.Y) / 2.0
                    extent_along = abs(cand_hx * ux) + abs(cand_hy * uy)
                    extent_perp = abs(cand_hx * nx) + abs(cand_hy * ny)

                    # Check along wall
                    min_along = d_along - extent_along
                    max_along = d_along + extent_along
                    if max_along < -tol_ft or min_along > length + tol_ft:
                        return False

                    # Check perpendicular to wall
                    min_perp = d_perp - extent_perp
                    if min_perp > half_width + tol_ft:
                        return False

        return True
    except Exception:
        return False

def find_neighboring_embeds(host_element, tolerance_mm, include_embeds, include_rebar, claimed_ids):
    embed_ids = []
    bbox = host_element.get_BoundingBox(None)
    if not bbox:
        return embed_ids
        
    tol_ft = tolerance_mm / 304.8
    search_expand = max(abs(tol_ft), 0.1)
    min_pt = DB.XYZ(bbox.Min.X - search_expand, bbox.Min.Y - search_expand, bbox.Min.Z - max(tol_ft, 0.1))
    max_pt = DB.XYZ(bbox.Max.X + search_expand, bbox.Max.Y + search_expand, bbox.Max.Z + max(tol_ft, 0.1))
    outline = DB.Outline(min_pt, max_pt)
    bb_filter = DB.BoundingBoxIntersectsFilter(outline)
    
    cat_names = []
    if include_embeds:
        cat_names.extend([
            "OST_StructConnections",
            "OST_StructConnectionPlates",
            "OST_StructConnectionBolts",
            "OST_StructConnectionAnchors",
            "OST_GenericModel",
            "OST_SpecialityEquipment",
            "OST_Parts",
            "OST_StructuralFraming"
        ])
    if include_rebar:
        cat_names.extend([
            "OST_Rebar",
            "OST_FabricReinforcement"
        ])
    categories = []
    for cname in cat_names:
        bic = getattr(DB.BuiltInCategory, cname, None)
        if bic is not None:
            categories.append(bic)
    if not categories:
        return embed_ids
        
    cat_id_list = List[DB.ElementId]()
    for bic in categories:
        cat_id_list.Add(DB.ElementId(bic))
    cat_filter = DB.ElementMulticategoryFilter(cat_id_list)
    combined_filter = DB.LogicalAndFilter(cat_filter, bb_filter)
    
    candidates = DB.FilteredElementCollector(doc).WherePasses(combined_filter).WhereElementIsNotElementType().ToElements()
    
    for cand in candidates:
        if cand.Id == host_element.Id:
            continue
        if cand.Id.IntegerValue in claimed_ids:
            continue
        if cand.AssemblyInstanceId != DB.ElementId.InvalidElementId:
            continue
        if cand.Category is None or cand.Category.CategoryType != DB.CategoryType.Model:
            continue
            
        if is_void_family(cand):
            continue

        if not is_element_in_wall_zone(cand, host_element, tol_ft):
            continue

        embed_ids.append(cand.Id)
        claimed_ids.add(cand.Id.IntegerValue)
        
    return embed_ids

def quick_create_manual(selection):
    """Chế độ tạo nhanh thủ công giống tool cũ: Tạo Assembly từ đúng các đối tượng được chọn."""
    if not selection:
        try:
            sel_refs = uidoc.Selection.PickObjects(
                UI.Selection.ObjectType.Element,
                "Quét chọn Tấm tường và các Component cần tạo Assembly..."
            )
            selection = [doc.GetElement(r.ElementId) for r in sel_refs]
        except Exception:
            return

    valid_elements = []
    valid_ids = List[DB.ElementId]()
    for el in selection:
        if el.AssemblyInstanceId != DB.ElementId.InvalidElementId:
            continue
        if el.Category is None or el.Category.CategoryType != DB.CategoryType.Model:
            continue
        if is_void_family(el):
            continue
        valid_elements.append(el)
        valid_ids.Add(el.Id)

    if valid_ids.Count == 0:
        forms.alert(u"Không có đối tượng nào hợp lệ để tạo Assembly.", title="Lỗi")
        return

    priority_category_ids = [
        DB.ElementId(DB.BuiltInCategory.OST_Walls).IntegerValue,
        DB.ElementId(DB.BuiltInCategory.OST_StructuralColumns).IntegerValue,
        DB.ElementId(DB.BuiltInCategory.OST_Columns).IntegerValue
    ]
    main_elem = None
    naming_cat_id = DB.ElementId.InvalidElementId

    for el in valid_elements:
        if el.Category and el.Category.Id.IntegerValue in priority_category_ids:
            if DB.AssemblyInstance.IsValidNamingCategory(doc, el.Category.Id, valid_ids):
                naming_cat_id = el.Category.Id
                main_elem = el
                break

    if main_elem is None:
        for el in valid_elements:
            if DB.AssemblyInstance.IsValidNamingCategory(doc, el.Category.Id, valid_ids):
                naming_cat_id = el.Category.Id
                main_elem = el
                break

    if naming_cat_id == DB.ElementId.InvalidElementId:
        forms.alert(u"Các đối tượng được chọn không thể tạo thành Assembly. (Thiếu danh mục định danh).", title="Lỗi")
        return

    mark_val = ""
    if main_elem:
        p_mark = main_elem.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
        if p_mark and p_mark.AsString():
            mark_val = sanitize_name(p_mark.AsString().strip())
    if not mark_val:
        mark_val = "Assembly_{}".format(main_elem.Id.IntegerValue if main_elem else "1")

    existing_types_map = {}
    try:
        col = DB.FilteredElementCollector(doc).OfClass(DB.AssemblyType).ToElements()
        for t in col:
            existing_types_map[t.Id.IntegerValue] = get_type_name(t)
    except Exception:
        pass

    tg = DB.TransactionGroup(doc, "Quick Create Assembly")
    tg.Start()
    try:
        t1 = DB.Transaction(doc, "Create Instance")
        t1.Start()
        assembly = DB.AssemblyInstance.Create(doc, valid_ids, naming_cat_id)
        t1.Commit()

        type_id = assembly.GetTypeId()
        is_matched = (type_id.IntegerValue in existing_types_map)

        if is_matched:
            existing_name = existing_types_map[type_id.IntegerValue]
            t_mark = DB.Transaction(doc, "Set Instance Mark")
            t_mark.Start()
            p_inst_mark = assembly.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
            if p_inst_mark and not p_inst_mark.IsReadOnly:
                p_inst_mark.Set(mark_val)
            t_mark.Commit()

            uidoc.Selection.SetElementIds(List[DB.ElementId]([assembly.Id]))
            tg.Assimilate()

            msg = u"Tạo thành công Assembly (gồm {} cấu kiện)!\n\n".format(valid_ids.Count)
            msg += u"⚠️ THÔNG BÁO TRÙNG ASSEMBLY:\n"
            msg += u"Cấu kiện này có hình học và chi tiết GIỐNG HỆT với Assembly đã có sẵn là '{}'.\n".format(existing_name)
            msg += u"Revit đã tự động gộp cấu kiện này vào chung Assembly Type '{}' (Số lượng: 2 tấm trở lên).\n\n".format(existing_name)
            msg += u"Mã định danh riêng '{}' đã được lưu vào tham biến Mark của tấm tường này.".format(mark_val)
            forms.alert(msg, title="Thông báo trùng Assembly Type")
        else:
            t2 = DB.Transaction(doc, "Rename Type")
            t2.Start()
            asm_type = doc.GetElement(assembly.GetTypeId())
            final_name = set_type_name(asm_type, mark_val) if asm_type else mark_val
            t2.Commit()

            uidoc.Selection.SetElementIds(List[DB.ElementId]([assembly.Id]))
            tg.Assimilate()
            forms.alert(u"Tạo thành công Assembly: {}\n(Gồm {} cấu kiện)".format(
                final_name or mark_val, valid_ids.Count), title="Thành công")
    except Exception as ex:
        tg.RollBack()
        forms.alert(u"Lỗi khi tạo Assembly:\n{}".format(str(ex)), title="Lỗi")

# --- Main Flow ---
def main():
    selection = revit.get_selection()
    
    # Kiểm tra Shift-Click để chạy chế độ tạo nhanh thủ công 100% giống tool cũ
    if getattr(EXEC_PARAMS, "config_mode", False):
        quick_create_manual(selection)
        return

    # Nếu chưa chọn đối tượng nào, cho phép người dùng quét chọn trên màn hình
    if not selection:
        try:
            sel_refs = uidoc.Selection.PickObjects(
                UI.Selection.ObjectType.Element,
                "Quét chọn các tấm tường (Wall Panels) và phụ kiện để tạo Assembly..."
            )
            selection = [doc.GetElement(r.ElementId) for r in sel_refs]
        except Exception:
            # Người dùng bấm ESC
            return

    if not selection:
        UI.TaskDialog.Show("Thông báo", "Không có đối tượng nào được chọn.")
        return

    # Lọc danh sách tường chưa thuộc Assembly
    wall_elements = []
    other_elements = []
    
    for el in selection:
        if el.AssemblyInstanceId != DB.ElementId.InvalidElementId:
            continue
        if el.Category is None or el.Category.CategoryType != DB.CategoryType.Model:
            continue
            
        if el.Category.Id.IntegerValue == DB.ElementId(DB.BuiltInCategory.OST_Walls).IntegerValue:
            wall_elements.append(el)
        elif el.Category.Id.IntegerValue in [
            DB.ElementId(DB.BuiltInCategory.OST_StructuralColumns).IntegerValue,
            DB.ElementId(DB.BuiltInCategory.OST_Columns).IntegerValue
        ]:
            # Hỗ trợ thêm cột nếu người dùng chọn cột
            wall_elements.append(el)
        else:
            other_elements.append(el)

    if not wall_elements and not other_elements:
        UI.TaskDialog.Show("Lỗi", "Tất cả các đối tượng được chọn đều không hợp lệ hoặc đã thuộc Assembly khác.")
        return

    cfg = script.get_config("CreateAssemblyBatch")
    ext_path = get_extension_path()
    ui_path = os.path.join(os.path.dirname(__file__), "ui.xaml")
    
    # Trường hợp 1: Có tấm tường (Wall) -> Hộp thoại tạo Assembly thông minh
    if wall_elements:
        wall_items = []
        for w in wall_elements:
            p_mark = w.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
            m_val = p_mark.AsString().strip() if (p_mark and p_mark.AsString()) else "Wall_{}".format(w.Id.IntegerValue)
            wall_items.append(WallItemModel(w, sanitize_name(m_val)))
            
        with codecs.open(ui_path, 'r', 'utf-8-sig') as f:
            xaml_str = f.read()
        xaml_str = xaml_str.replace('%EXTENSION_PATH%', ext_path).strip()
        if xaml_str.startswith(u'\ufeff'):
            xaml_str = xaml_str[1:]
        
        while True:
            window = CreateAssemblyBatchWindow(xaml_str, wall_items, other_elements, cfg)
            window.ShowDialog()
            
            if window.pick_requested:
                try:
                    sel_refs = uidoc.Selection.PickObjects(
                        UI.Selection.ObjectType.Element,
                        "Chọn thêm các component, bản mã, phụ kiện... (Bấm Finish hoặc ESC khi xong)"
                    )
                    picked_ids = set(el.Id.IntegerValue for el in other_elements)
                    wall_ids = set(w.Id.IntegerValue for w in wall_elements)
                    added = 0
                    for r in sel_refs:
                        el = doc.GetElement(r.ElementId)
                        if el and el.Id.IntegerValue not in picked_ids and el.Id.IntegerValue not in wall_ids:
                            if not is_void_family(el) and el.AssemblyInstanceId == DB.ElementId.InvalidElementId:
                                other_elements.append(el)
                                picked_ids.add(el.Id.IntegerValue)
                                added += 1
                    if added > 0:
                        forms.alert(u"Đã thêm {} component mới vào danh sách!".format(added), title="Thông báo")
                except Exception:
                    pass
                continue
                
            if not window.result:
                return
            break
            
        # Thu thập cấu kiện được chọn để tạo Assembly
        active_items = [it for it in window.wall_items if it.IsChecked]
        if not active_items:
            return
            
        claimed_ids = set()
        created_assembly_ids = []
        skipped_names = []
        existing_types_map = {}
        try:
            col = DB.FilteredElementCollector(doc).OfClass(DB.AssemblyType).ToElements()
            for t in col:
                existing_types_map[t.Id.IntegerValue] = get_type_name(t)
        except Exception:
            pass
        matched_warnings = []
        
        tg = DB.TransactionGroup(doc, "Batch Create Precast Assemblies")
        tg.Start()
        
        try:
            total_embeds_count = 0
            
            for item in active_items:
                host_wall = item.wall
                target_name = item.AssemblyName
                tol_ft = window.tolerance_mm / 304.8
                
                embed_ids = []
                
                if window.is_manual_mode:
                    # Chế độ thủ công: Chỉ gom đúng các component người dùng đã chọn tay
                    if len(active_items) == 1:
                        # 1 tường: Gán 100% other_elements cho tường này
                        for o_el in other_elements:
                            if o_el.Id.IntegerValue not in claimed_ids:
                                if is_void_family(o_el):
                                    continue
                                embed_ids.append(o_el.Id)
                                claimed_ids.add(o_el.Id.IntegerValue)
                    else:
                        # Nhiều tường: Gán component cho tường gần nhất
                        for o_el in other_elements:
                            if o_el.Id.IntegerValue not in claimed_ids:
                                if is_void_family(o_el):
                                    continue
                                if is_element_in_wall_zone(o_el, host_wall, max(tol_ft, 0.5)):
                                    embed_ids.append(o_el.Id)
                                    claimed_ids.add(o_el.Id.IntegerValue)
                else:
                    # Chế độ tự động: Quét lân cận theo dung sai
                    auto_ids = find_neighboring_embeds(
                        host_wall, 
                        window.tolerance_mm, 
                        window.auto_embeds, 
                        window.auto_rebar, 
                        claimed_ids
                    )
                    embed_ids.extend(auto_ids)
                    
                    for o_el in other_elements:
                        if o_el.Id.IntegerValue not in claimed_ids:
                            if is_void_family(o_el):
                                continue
                            if is_element_in_wall_zone(o_el, host_wall, tol_ft):
                                embed_ids.append(o_el.Id)
                                claimed_ids.add(o_el.Id.IntegerValue)
                                
                total_embeds_count += len(embed_ids)
                
                members = List[DB.ElementId]()
                members.Add(host_wall.Id)
                claimed_ids.add(host_wall.Id.IntegerValue)
                for eid in embed_ids:
                    members.Add(eid)
                    
                naming_cat_id = host_wall.Category.Id
                if not DB.AssemblyInstance.IsValidNamingCategory(doc, naming_cat_id, members):
                    skipped_names.append(target_name)
                    continue
                    
                # BƯỚC 1: Tạo Assembly Instance
                t1 = DB.Transaction(doc, "Create Assembly Instance")
                t1.Start()
                assembly = DB.AssemblyInstance.Create(doc, members, naming_cat_id)
                t1.Commit()
                
                type_id = assembly.GetTypeId()
                is_matched = (type_id.IntegerValue in existing_types_map)
                
                if is_matched:
                    existing_type_name = existing_types_map[type_id.IntegerValue]
                    matched_warnings.append(u"• Tường '{}' (ID: {}) -> Trùng hình học với Assembly '{}' (Revit gộp chung Type '{}')".format(
                        target_name, host_wall.Id.IntegerValue, existing_type_name, existing_type_name
                    ))
                    # Gán Mark riêng cho Instance để quản lý trên mặt bằng
                    t_mark = DB.Transaction(doc, "Set Instance Mark")
                    t_mark.Start()
                    p_inst_mark = assembly.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
                    if p_inst_mark and not p_inst_mark.IsReadOnly:
                        p_inst_mark.Set(target_name)
                    t_mark.Commit()
                else:
                    # BƯỚC 2: Đổi tên Assembly Type mới
                    t2 = DB.Transaction(doc, "Rename Assembly Type")
                    t2.Start()
                    asm_type = doc.GetElement(assembly.GetTypeId())
                    final_name = set_type_name(asm_type, target_name) if asm_type else target_name
                    t2.Commit()
                    if asm_type:
                        existing_types_map[type_id.IntegerValue] = final_name
                
                created_assembly_ids.append(assembly.Id)
                
            tg.Assimilate()
            
            # Chọn các Assembly vừa tạo trên khung nhìn
            if created_assembly_ids:
                uidoc.Selection.SetElementIds(List[DB.ElementId](created_assembly_ids))
                
            mode_desc = u"thủ công (tự chọn component)" if window.is_manual_mode else u"tự động quét lân cận"
            msg = u"Đã tạo thành công {} Assembly ({})!\n".format(len(created_assembly_ids), mode_desc)
            if total_embeds_count > 0:
                msg += u"Tổng cộng {} chi tiết bản mã / phụ kiện kèm theo.\n".format(total_embeds_count)
            if matched_warnings:
                msg += u"\n⚠️ THÔNG BÁO TRÙNG ASSEMBLY HÌNH HỌC:\n"
                msg += u"\n".join(matched_warnings) + u"\n\n(Revit tự động gộp các tấm có chi tiết giống nhau vào cùng 1 Type. Mã định danh riêng đã được lưu vào tham số Mark của từng tấm)."
            if skipped_names:
                msg += u"\nBỏ qua {} tường không hợp lệ:\n{}".format(len(skipped_names), ", ".join(skipped_names))
                
            forms.alert(msg, title="Thành công")
            
        except Exception as ex:
            tg.RollBack()
            import traceback
            print(traceback.format_exc())
            forms.alert(u"Đã xảy ra lỗi khi tạo Assembly:\n{}".format(str(ex)), title="Lỗi")

    else:
        # Trường hợp 2: Không có Wall nào, chỉ có các cấu kiện khác (Fallback tạo đơn lẻ như cũ)
        quick_create_manual(selection)

if __name__ == "__main__":
    main()