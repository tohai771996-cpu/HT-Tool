# -*- coding: utf-8 -*-
"""
HT Tool - Family Converter & Parameter Mapper
Chuyển đổi Family cũ sang Family mới và tự động ánh xạ gán tham số tương ứng (Instance Parameters).
Hỗ trợ tương thích toàn diện Revit 2024, 2025, 2026.
Author: Hai To
"""

__title__ = "Convert\nFamily"
__author__ = "Hai To"

import os
import re
import json
import codecs
import clr

clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
clr.AddReference("System.Windows.Forms")

from Autodesk.Revit.DB import (
    FilteredElementCollector,
    BuiltInCategory,
    BuiltInParameter,
    FamilyInstance,
    FamilySymbol,
    StorageType,
    ElementId,
    Transaction,
    SubTransaction,
    Category,
    FamilyInstanceFilter,
)
from Autodesk.Revit.UI import TaskDialog
from pyrevit import revit
from pyrevit.forms import WPFWindow
from System.Windows.Forms import SaveFileDialog, OpenFileDialog, DialogResult
from System.Windows.Controls import (
    Grid as WpfGrid,
    ColumnDefinition,
    TextBlock,
    ComboBox as WpfComboBox,
    Border as WpfBorder,
)
from System.Windows import (
    GridLength,
    GridUnitType,
    Thickness,
    CornerRadius,
    VerticalAlignment,
    HorizontalAlignment,
    FontStyles,
    FontWeights,
)
from System.Windows.Media import SolidColorBrush, Color

doc = revit.doc
uidoc = revit.uidoc

SCRIPT_DIR = os.path.dirname(__file__)
XAML_PATH = os.path.join(SCRIPT_DIR, "ui.xaml")
PRESETS_DIR = os.path.join(SCRIPT_DIR, "presets")

if not os.path.exists(PRESETS_DIR):
    try:
        os.makedirs(PRESETS_DIR)
    except Exception:
        pass


def get_id_val(eid_or_elem):
    if eid_or_elem is None:
        return 0
    if hasattr(eid_or_elem, "Id"):
        eid = eid_or_elem.Id
    else:
        eid = eid_or_elem
    if hasattr(eid, "Value"):
        return eid.Value
    elif hasattr(eid, "IntegerValue"):
        return eid.IntegerValue
    try:
        return int(eid)
    except Exception:
        return 0


def get_storage_type_name(st):
    if st == StorageType.Double:
        return "Số thực / Kích thước"
    elif st == StorageType.Integer:
        return "Số nguyên / YesNo"
    elif st == StorageType.String:
        return "Chuỗi ký tự (Text)"
    elif st == StorageType.ElementId:
        return "Element ID / Vật liệu"
    return "Không xác định"


def is_param_similar(old_name, new_name):
    """Kiểm tra độ tương đồng giữa hai tên tham số bất kể hoa thường, dấu cách, tiền tố."""
    norm_old = re.sub(r"[^a-zA-Z0-9]", "", old_name.lower())
    norm_new = re.sub(r"[^a-zA-Z0-9]", "", new_name.lower())
    if norm_old == norm_new:
        return True
    if old_name.strip().lower() == new_name.strip().lower():
        return True
    # Nhận diện thông minh các cặp tương đồng chuyên biệt
    if ("vertical" in norm_old and "offset" in norm_old) and ("vertical" in norm_new and "offset" in norm_new):
        return True
    if ("prop" in norm_old and "height" in norm_old) and ("prop" in norm_new and "height" in norm_new):
        return True
    if ("bottom" in norm_old and "height" in norm_old) and ("bottom" in norm_new and "height" in norm_new):
        return True
    if ("horizontal" in norm_old and "offset" in norm_old) and ("horizontal" in norm_new and "offset" in norm_new):
        return True
    return False


def assign_raw_value_to_param(p_new, st_old, val_old, val_str_old):
    """Gán giá trị nguyên thủy từ snapshot vào tham số mới an toàn tuyệt đối."""
    if not p_new or p_new.IsReadOnly:
        return False

    st_new = p_new.StorageType
    try:
        if st_old == st_new:
            if st_new == StorageType.Double:
                p_new.Set(float(val_old))
                return True
            elif st_new == StorageType.Integer:
                p_new.Set(int(val_old))
                return True
            elif st_new == StorageType.String:
                p_new.Set(str(val_old))
                return True
            elif st_new == StorageType.ElementId:
                p_new.Set(val_old)
                return True
        else:
            # Khác StorageType
            if st_old == StorageType.Double and st_new == StorageType.String:
                p_new.Set(val_str_old or "{0:g}".format(val_old))
                return True
            elif st_old == StorageType.Integer and st_new == StorageType.String:
                p_new.Set(str(val_old))
                return True
            elif st_old == StorageType.String and st_new == StorageType.Double:
                clean_num = re.sub(r"[^\d.,\-+]", "", str(val_old)).replace(",", ".")
                if clean_num:
                    p_new.Set(float(clean_num))
                    return True
            elif st_old == StorageType.String and st_new == StorageType.Integer:
                clean_num = re.sub(r"[^\d\-+]", "", str(val_old))
                if clean_num:
                    p_new.Set(int(clean_num))
                    return True
    except Exception:
        return False
    return False


class ConvertFamilyUI(WPFWindow):
    def __init__(self, xaml_file):
        with codecs.open(xaml_file, "r", "utf-8") as f:
            xaml_str = f.read()
        WPFWindow.__init__(self, xaml_str, literal_string=True)

        self._is_updating = False
        self.continue_action = False
        self.category_dict = {}
        self.old_family_dict = {}
        self.old_type_dict = {}
        self.new_family_dict = {}
        self.new_type_dict = {}

        self.old_instance_params = []
        self.new_instance_params = []
        self.mapping_controls = {}

        # Event Bindings
        self.CmbCategory.SelectionChanged += self.on_category_changed
        self.CmbOldFamily.SelectionChanged += self.on_old_family_changed
        self.CmbOldType.SelectionChanged += self.on_old_type_changed
        self.CmbNewFamily.SelectionChanged += self.on_new_family_changed
        self.CmbNewType.SelectionChanged += self.on_new_type_changed

        self.RadScopeActiveView.Checked += self.on_scope_changed
        self.RadScopeSelection.Checked += self.on_scope_changed
        self.RadScopeProject.Checked += self.on_scope_changed

        self.BtnAutoMatch.Click += self.on_auto_match
        self.BtnClearMap.Click += self.on_clear_map
        self.BtnSavePreset.Click += self.on_save_preset
        self.BtnLoadPreset.Click += self.on_load_preset

        self.BtnConvert.Click += self.on_convert
        self.BtnCancel.Click += self.on_cancel

        self._populate_categories()

    def _populate_categories(self):
        try:
            self._is_updating = True
            self.CmbCategory.Items.Clear()
            self.category_dict.clear()

            # Quét tất cả các FamilySymbols trong dự án để gom Category
            symbols = (
                FilteredElementCollector(doc)
                .OfClass(FamilySymbol)
                .ToElements()
            )
            cat_ids = set()
            for s in symbols:
                if s.Category:
                    cat_ids.add(s.Category.Id)

            cat_list = []
            for cid in cat_ids:
                try:
                    cat = doc.GetElement(cid) if hasattr(doc, "GetElement") else None
                    if not cat:
                        cat = Category.GetCategory(doc, cid)
                    if cat and cat.Name:
                        cat_list.append((cat.Name, cid))
                except Exception:
                    pass

            cat_list.sort(key=lambda x: x[0])
            for name, cid in cat_list:
                self.category_dict[name] = cid
                self.CmbCategory.Items.Add(name)

            default_index = 0
            for i, (name, cid) in enumerate(cat_list):
                if "GENERIC MODEL" in name.upper():
                    default_index = i
                    break
            if self.CmbCategory.Items.Count > 0:
                self.CmbCategory.SelectedIndex = default_index
        except Exception as ex:
            TaskDialog.Show("HT Tool - Lỗi nạp Category", str(ex))
        finally:
            self._is_updating = False

        if self.CmbCategory.Items.Count > 0:
            self.on_category_changed(None, None)

    def on_category_changed(self, sender, e):
        if self._is_updating:
            return

        try:
            self._is_updating = True
            sel_cat_name = self.CmbCategory.SelectedItem
            if not sel_cat_name:
                return

            cat_id = self.category_dict.get(sel_cat_name)
            if not cat_id:
                return

            symbols = (
                FilteredElementCollector(doc)
                .OfClass(FamilySymbol)
                .OfCategoryId(cat_id)
                .ToElements()
            )
            fam_to_symbols = {}
            for s in symbols:
                try:
                    fname = s.FamilyName
                    fam_to_symbols.setdefault(fname, []).append(s)
                except Exception:
                    pass

            sorted_fams = sorted(fam_to_symbols.keys())

            self.old_family_dict = fam_to_symbols
            self.CmbOldFamily.Items.Clear()
            for f in sorted_fams:
                self.CmbOldFamily.Items.Add(f)

            self.new_family_dict = fam_to_symbols
            self.CmbNewFamily.Items.Clear()
            for f in sorted_fams:
                self.CmbNewFamily.Items.Add(f)

            if self.CmbOldFamily.Items.Count > 0:
                self.CmbOldFamily.SelectedIndex = 0
            if self.CmbNewFamily.Items.Count > 1:
                self.CmbNewFamily.SelectedIndex = 1
            elif self.CmbNewFamily.Items.Count > 0:
                self.CmbNewFamily.SelectedIndex = 0

        except Exception as ex:
            TaskDialog.Show("HT Tool - Lỗi chọn Category", str(ex))
        finally:
            self._is_updating = False

        # Cập nhật danh sách con an toàn
        self.on_old_family_changed(None, None)
        self.on_new_family_changed(None, None)

    def on_old_family_changed(self, sender, e):
        if self._is_updating:
            return

        try:
            self._is_updating = True
            fname = self.CmbOldFamily.SelectedItem
            self.CmbOldType.Items.Clear()
            self.old_type_dict.clear()

            if not fname or fname not in self.old_family_dict:
                return

            self.CmbOldType.Items.Add("<Tất cả các Type của Family này>")
            for s in self.old_family_dict[fname]:
                try:
                    p = s.get_Parameter(BuiltInParameter.ALL_MODEL_TYPE_NAME)
                    tname = p.AsString() if p else s.Name
                    self.old_type_dict[tname] = s
                    self.CmbOldType.Items.Add(tname)
                except Exception:
                    pass

            self.CmbOldType.SelectedIndex = 0
        except Exception as ex:
            TaskDialog.Show("HT Tool - Lỗi chọn Family cũ", str(ex))
        finally:
            self._is_updating = False

        self._update_elements_count()
        self._extract_old_instance_params()

    def on_old_type_changed(self, sender, e):
        if self._is_updating:
            return
        self._update_elements_count()
        self._extract_old_instance_params()

    def on_new_family_changed(self, sender, e):
        if self._is_updating:
            return

        try:
            self._is_updating = True
            fname = self.CmbNewFamily.SelectedItem
            self.CmbNewType.Items.Clear()
            self.new_type_dict.clear()

            if not fname or fname not in self.new_family_dict:
                return

            for s in self.new_family_dict[fname]:
                try:
                    p = s.get_Parameter(BuiltInParameter.ALL_MODEL_TYPE_NAME)
                    tname = p.AsString() if p else s.Name
                    self.new_type_dict[tname] = s
                    self.CmbNewType.Items.Add(tname)
                except Exception:
                    pass

            if self.CmbNewType.Items.Count > 0:
                self.CmbNewType.SelectedIndex = 0
        except Exception as ex:
            TaskDialog.Show("HT Tool - Lỗi chọn Family mới", str(ex))
        finally:
            self._is_updating = False

        self._extract_new_instance_params()

    def on_new_type_changed(self, sender, e):
        if self._is_updating:
            return
        self._extract_new_instance_params()

    def on_scope_changed(self, sender, e):
        if self._is_updating:
            return
        self._update_elements_count()

    def _get_target_elements(self):
        try:
            sel_cat = self.CmbCategory.SelectedItem
            sel_old_fam = self.CmbOldFamily.SelectedItem
            sel_old_type = self.CmbOldType.SelectedItem

            if not sel_cat or not sel_old_fam:
                return []

            cat_id = self.category_dict.get(sel_cat)
            if not cat_id:
                return []

            if self.RadScopeActiveView.IsChecked:
                collector = (
                    FilteredElementCollector(doc, doc.ActiveView.Id)
                    .OfCategoryId(cat_id)
                    .WhereElementIsNotElementType()
                )
            elif self.RadScopeSelection.IsChecked:
                sel_ids = uidoc.Selection.GetElementIds()
                if not sel_ids or sel_ids.Count == 0:
                    return []
                collector = [
                    doc.GetElement(eid)
                    for eid in sel_ids
                    if doc.GetElement(eid) and not isinstance(doc.GetElement(eid), revit.DB.ElementType)
                ]
            else:
                collector = (
                    FilteredElementCollector(doc)
                    .OfCategoryId(cat_id)
                    .WhereElementIsNotElementType()
                )

            matched = []
            is_all_types = str(sel_old_type).startswith("<Tất cả")
            for inst in collector:
                try:
                    sym = getattr(inst, "Symbol", None)
                    if sym and sym.FamilyName == sel_old_fam:
                        if is_all_types:
                            matched.append(inst)
                        else:
                            p = sym.get_Parameter(BuiltInParameter.ALL_MODEL_TYPE_NAME)
                            tname = p.AsString() if p else sym.Name
                            if tname == sel_old_type:
                                matched.append(inst)
                except Exception:
                    pass
            return matched
        except Exception:
            return []

    def _update_elements_count(self):
        try:
            matched = self._get_target_elements()
            count = len(matched)
            self.TxtCountInfo.Text = "Tìm thấy: {} cấu kiện".format(count)
            if count == 0:
                self.TxtCountInfo.Foreground = SolidColorBrush(Color.FromRgb(220, 38, 38))
            else:
                self.TxtCountInfo.Foreground = SolidColorBrush(Color.FromRgb(2, 132, 199))
        except Exception:
            pass

    def _extract_old_instance_params(self):
        try:
            self.old_instance_params = []
            matched = self._get_target_elements()
            sample_inst = None
            if matched:
                sample_inst = matched[0]
            else:
                sel_old_fam = self.CmbOldFamily.SelectedItem
                if sel_old_fam and sel_old_fam in self.old_family_dict:
                    cat_id = self.category_dict.get(self.CmbCategory.SelectedItem)
                    if cat_id:
                        all_insts = (
                            FilteredElementCollector(doc)
                            .OfCategoryId(cat_id)
                            .WhereElementIsNotElementType()
                            .ToElements()
                        )
                        for inst in all_insts:
                            sym = getattr(inst, "Symbol", None)
                            if sym and sym.FamilyName == sel_old_fam:
                                sample_inst = inst
                                break

            # Danh sách các tham số hệ thống / IFC không cần thiết ánh xạ
            ignored_params = set([
                "Family and Type", "Family", "Type", "Type Id", "Family Name",
                "Design Option", "Edited by", "Export to IFC", "Export to IFC As",
                "IfcGUID", "IFC Predefined Type", "Workset", "Schedule Level",
                "Image", "Default Elevation"
            ])

            if sample_inst:
                for p in sample_inst.Parameters:
                    try:
                        pname = p.Definition.Name if p.Definition else ""
                        if not pname or pname.startswith("ELEM_") or pname.startswith("HOST_"):
                            continue
                        if pname in ignored_params:
                            continue
                        st_name = get_storage_type_name(p.StorageType)
                        if not any(x["name"] == pname for x in self.old_instance_params):
                            self.old_instance_params.append({
                                "name": pname,
                                "storage_type": p.StorageType,
                                "type_desc": st_name,
                            })
                    except Exception:
                        pass

            self.old_instance_params.sort(key=lambda x: x["name"])
        except Exception:
            self.old_instance_params = []

        self._build_mapping_table()

    def _extract_new_instance_params(self):
        try:
            self.new_instance_params = []
            sel_new_type = self.CmbNewType.SelectedItem
            target_sym = self.new_type_dict.get(sel_new_type)
            if not target_sym:
                fname = self.CmbNewFamily.SelectedItem
                if fname and fname in self.new_family_dict and len(self.new_family_dict[fname]) > 0:
                    target_sym = self.new_family_dict[fname][0]

            ignored_params = set([
                "Family and Type", "Family", "Type", "Type Id", "Family Name",
                "Design Option", "Edited by", "Export to IFC", "Export to IFC As",
                "IfcGUID", "IFC Predefined Type", "Workset", "Schedule Level",
                "Image", "Default Elevation"
            ])

            sample_inst = None
            sel_new_fam = self.CmbNewFamily.SelectedItem
            if sel_new_fam:
                cat_id = self.category_dict.get(self.CmbCategory.SelectedItem)
                if cat_id:
                    all_insts = (
                        FilteredElementCollector(doc)
                        .OfCategoryId(cat_id)
                        .WhereElementIsNotElementType()
                        .ToElements()
                    )
                    for inst in all_insts:
                        sym = getattr(inst, "Symbol", None)
                        if sym and sym.FamilyName == sel_new_fam:
                            sample_inst = inst
                            break

            # TRƯỜNG HỢP 1: Trong model đã có sẵn ít nhất 1 instance của Family Mới
            if sample_inst:
                for p in sample_inst.Parameters:
                    try:
                        if not p.IsReadOnly:
                            pname = p.Definition.Name if p.Definition else ""
                            if not pname or pname.startswith("ELEM_") or pname.startswith("HOST_"):
                                continue
                            if pname in ignored_params:
                                continue
                            st_name = get_storage_type_name(p.StorageType)
                            if not any(x["name"] == pname for x in self.new_instance_params):
                                self.new_instance_params.append({
                                    "name": pname,
                                    "storage_type": p.StorageType,
                                    "type_desc": st_name,
                                })
                    except Exception:
                        pass

            # TRƯỜNG HỢP 2: Trong model CHƯA CÓ instance nào của Family Mới
            # Dùng kỹ thuật Temporary Swap trên 1 instance mẫu của Family Cũ trong toàn bộ project!
            if not self.new_instance_params and target_sym:
                old_sample = None
                sel_old_fam = self.CmbOldFamily.SelectedItem
                if sel_old_fam:
                    for el in FilteredElementCollector(doc).OfClass(FamilyInstance).WhereElementIsNotElementType():
                        sym = getattr(el, "Symbol", None)
                        if sym and sym.FamilyName == sel_old_fam:
                            old_sample = el
                            break

                # Nếu vẫn chưa thấy, tìm 1 instance bất kỳ thuộc cùng Category
                if not old_sample:
                    cat_id = self.category_dict.get(self.CmbCategory.SelectedItem)
                    if cat_id:
                        for el in FilteredElementCollector(doc).OfClass(FamilyInstance).OfCategoryId(cat_id).WhereElementIsNotElementType():
                            old_sample = el
                            break

                if old_sample:
                    trans = SubTransaction(doc) if doc.IsModifiable else Transaction(doc, "HT Tool: Inspect New Family Params")
                    trans.Start()
                    try:
                        if not target_sym.IsActive:
                            target_sym.Activate()
                        old_sample.Symbol = target_sym
                        for p in old_sample.Parameters:
                            try:
                                if not p.IsReadOnly:
                                    pname = p.Definition.Name if p.Definition else ""
                                    if not pname or pname.startswith("ELEM_") or pname.startswith("HOST_"):
                                        continue
                                    if pname in ignored_params:
                                        continue
                                    st_name = get_storage_type_name(p.StorageType)
                                    if not any(x["name"] == pname for x in self.new_instance_params):
                                        self.new_instance_params.append({
                                            "name": pname,
                                            "storage_type": p.StorageType,
                                            "type_desc": st_name,
                                        })
                            except Exception:
                                pass
                    finally:
                        trans.RollBack()

            # TRƯỜNG HỢP 3: Fallback nếu hoàn toàn chưa có cấu kiện nào trong model
            if not self.new_instance_params and target_sym:
                for p in target_sym.Parameters:
                    try:
                        pname = p.Definition.Name if p.Definition else ""
                        if pname and not p.IsReadOnly and pname not in ignored_params:
                            st_name = get_storage_type_name(p.StorageType)
                            if not any(x["name"] == pname for x in self.new_instance_params):
                                self.new_instance_params.append({
                                    "name": pname,
                                    "storage_type": p.StorageType,
                                    "type_desc": st_name,
                                })
                    except Exception:
                        pass

            self.new_instance_params.sort(key=lambda x: x["name"])
        except Exception:
            self.new_instance_params = []

        self._build_mapping_table()

    def _build_mapping_table(self):
        try:
            self.PnlMappingRows.Children.Clear()
            self.mapping_controls.clear()

            count = len(self.old_instance_params)
            self.TxtMappingCount.Text = " ({} tham số nguồn)".format(count)

            if count == 0:
                empty_tb = TextBlock()
                empty_tb.Text = "Chưa tìm thấy tham số Instance nào (hoặc dự án chưa có cấu kiện mẫu để đọc tham số)."
                empty_tb.Foreground = SolidColorBrush(Color.FromRgb(148, 163, 184))
                empty_tb.FontStyle = FontStyles.Italic
                empty_tb.Margin = Thickness(10, 20, 10, 10)
                empty_tb.HorizontalAlignment = HorizontalAlignment.Center
                self.PnlMappingRows.Children.Add(empty_tb)
                return

            new_param_names = [x["name"] for x in self.new_instance_params]

            for idx, item in enumerate(self.old_instance_params):
                old_name = item["name"]
                st_desc = item["type_desc"]

                row_grid = WpfGrid()
                row_grid.Margin = Thickness(0, 2, 0, 2)
                c0 = ColumnDefinition()
                c0.Width = GridLength(280, GridUnitType.Pixel)
                c1 = ColumnDefinition()
                c1.Width = GridLength(40, GridUnitType.Pixel)
                c2 = ColumnDefinition()
                c2.Width = GridLength(1, GridUnitType.Star)
                row_grid.ColumnDefinitions.Add(c0)
                row_grid.ColumnDefinitions.Add(c1)
                row_grid.ColumnDefinitions.Add(c2)

                # Left: Old param display box
                border_left = WpfBorder()
                bg_hex = (
                    Color.FromRgb(248, 250, 252)
                    if idx % 2 == 0
                    else Color.FromRgb(255, 255, 255)
                )
                border_left.Background = SolidColorBrush(bg_hex)
                border_left.BorderBrush = SolidColorBrush(Color.FromRgb(226, 232, 240))
                border_left.BorderThickness = Thickness(1)
                border_left.CornerRadius = CornerRadius(3)
                border_left.Padding = Thickness(8, 4, 8, 4)

                sp_left = WpfGrid()
                sp_left.ColumnDefinitions.Add(ColumnDefinition())
                sp_c1 = ColumnDefinition()
                sp_c1.Width = GridLength(1, GridUnitType.Auto)
                sp_left.ColumnDefinitions.Add(sp_c1)

                tb_name = TextBlock()
                tb_name.Text = old_name
                tb_name.FontWeight = FontWeights.SemiBold
                tb_name.Foreground = SolidColorBrush(Color.FromRgb(30, 41, 59))
                WpfGrid.SetColumn(tb_name, 0)
                sp_left.Children.Add(tb_name)

                tb_type = TextBlock()
                tb_type.Text = " [" + st_desc + "]"
                tb_type.FontSize = 10
                tb_type.Foreground = SolidColorBrush(Color.FromRgb(100, 116, 139))
                WpfGrid.SetColumn(tb_type, 1)
                sp_left.Children.Add(tb_type)

                border_left.Child = sp_left
                WpfGrid.SetColumn(border_left, 0)
                row_grid.Children.Add(border_left)

                # Center: Arrow
                tb_arrow = TextBlock()
                tb_arrow.Text = "➔"
                tb_arrow.HorizontalAlignment = HorizontalAlignment.Center
                tb_arrow.VerticalAlignment = VerticalAlignment.Center
                tb_arrow.Foreground = SolidColorBrush(Color.FromRgb(148, 163, 184))
                WpfGrid.SetColumn(tb_arrow, 1)
                row_grid.Children.Add(tb_arrow)

                # Right: ComboBox New param
                cmb_target = WpfComboBox()
                cmb_target.Height = 26
                cmb_target.Margin = Thickness(4, 0, 0, 0)
                cmb_target.Items.Add("<Bỏ qua / Không map>")

                match_index = 0
                for n_idx, n_name in enumerate(new_param_names):
                    cmb_target.Items.Add(n_name)
                    if is_param_similar(old_name, n_name):
                        match_index = n_idx + 1

                cmb_target.SelectedIndex = match_index

                WpfGrid.SetColumn(cmb_target, 2)
                row_grid.Children.Add(cmb_target)

                self.mapping_controls[old_name] = cmb_target
                self.PnlMappingRows.Children.Add(row_grid)
        except Exception as ex:
            TaskDialog.Show("HT Tool - Lỗi dựng bảng ánh xạ", str(ex))

    def on_auto_match(self, sender, e):
        try:
            matched_count = 0
            new_names = [x["name"] for x in self.new_instance_params]

            for old_name, cmb in self.mapping_controls.items():
                found_idx = 0
                for idx, n_name in enumerate(new_names):
                    if is_param_similar(old_name, n_name):
                        found_idx = idx + 1
                        break
                if found_idx > 0:
                    cmb.SelectedIndex = found_idx
                    matched_count += 1

            TaskDialog.Show(
                "HT Tool - Auto Match",
                "Đã tự động khớp thành công {} cặp tham số tương đồng!".format(
                    matched_count
                ),
            )
        except Exception as ex:
            TaskDialog.Show("HT Tool - Lỗi Auto Match", str(ex))

    def on_clear_map(self, sender, e):
        for cmb in self.mapping_controls.values():
            cmb.SelectedIndex = 0

    def on_save_preset(self, sender, e):
        try:
            old_fam = self.CmbOldFamily.SelectedItem or "OldFamily"
            new_fam = self.CmbNewFamily.SelectedItem or "NewFamily"
            default_file = "{}_to_{}.json".format(old_fam, new_fam)

            sfd = SaveFileDialog()
            sfd.Title = "Lưu cấu hình ánh xạ tham số (Preset)"
            sfd.Filter = "JSON Preset (*.json)|*.json"
            sfd.InitialDirectory = PRESETS_DIR
            sfd.FileName = default_file

            if sfd.ShowDialog() == DialogResult.OK:
                preset_data = {}
                for old_name, cmb in self.mapping_controls.items():
                    sel = str(cmb.SelectedItem)
                    if sel and not sel.startswith("<Bỏ qua"):
                        preset_data[old_name] = sel

                with codecs.open(sfd.FileName, "w", "utf-8") as f:
                    json.dump(preset_data, f, indent=2, ensure_ascii=False)
                TaskDialog.Show(
                    "HT Tool", "Đã lưu mẫu ánh xạ thành công vào:\n" + sfd.FileName
                )
        except Exception as ex:
            TaskDialog.Show("HT Tool - Lỗi", "Không thể lưu file: " + str(ex))

    def on_load_preset(self, sender, e):
        try:
            ofd = OpenFileDialog()
            ofd.Title = "Chọn file Preset ánh xạ tham số"
            ofd.Filter = "JSON Preset (*.json)|*.json"
            ofd.InitialDirectory = PRESETS_DIR

            if ofd.ShowDialog() == DialogResult.OK:
                with codecs.open(ofd.FileName, "r", "utf-8") as f:
                    preset_data = json.load(f)

                applied = 0
                for old_name, target_name in preset_data.items():
                    if old_name in self.mapping_controls:
                        cmb = self.mapping_controls[old_name]
                        for i in range(cmb.Items.Count):
                            if str(cmb.Items[i]).strip() == str(target_name).strip():
                                cmb.SelectedIndex = i
                                applied += 1
                                break

                TaskDialog.Show(
                    "HT Tool",
                    "Đã áp dụng thành công {} cặp tham số từ file Preset!".format(
                        applied
                    ),
                )
        except Exception as ex:
            TaskDialog.Show("HT Tool - Lỗi", "Lỗi đọc file Preset: " + str(ex))

    def on_convert(self, sender, e):
        try:
            sel_new_type = self.CmbNewType.SelectedItem
            if not sel_new_type or sel_new_type not in self.new_type_dict:
                TaskDialog.Show(
                    "HT Tool", "Vui lòng chọn Type Family Mới (Đích) cần áp dụng!"
                )
                return

            elements = self._get_target_elements()
            if not elements:
                TaskDialog.Show(
                    "HT Tool",
                    "Không tìm thấy cấu kiện nào phù hợp với phạm vi đã chọn để chuyển đổi!",
                )
                return

            valid_map = {}
            for old_name, cmb in self.mapping_controls.items():
                sel = str(cmb.SelectedItem)
                if sel and not sel.startswith("<Bỏ qua"):
                    valid_map[old_name] = sel

            self.selected_new_symbol = self.new_type_dict[sel_new_type]
            self.target_elements = elements
            self.parameter_map = valid_map
            self.continue_action = True
            self.Close()
        except Exception as ex:
            TaskDialog.Show("HT Tool - Lỗi Chuyển Đổi", str(ex))

    def on_cancel(self, sender, e):
        self.continue_action = False
        self.Close()


def run():
    try:
        win = ConvertFamilyUI(XAML_PATH)
        win.ShowDialog()

        if not win.continue_action:
            return

        elements = win.target_elements
        new_symbol = win.selected_new_symbol
        param_map = win.parameter_map

        total_count = len(elements)
        if total_count == 0:
            return

        t = Transaction(doc, "HT Tool: Convert Family & Map Parameters")
        t.Start()

        success_count = 0
        failed_count = 0
        mapped_param_count = 0

        try:
            if not new_symbol.IsActive:
                new_symbol.Activate()
                doc.Regenerate()

            for inst in elements:
                try:
                    snapshot = {}
                    for old_name, new_name in param_map.items():
                        p_old = inst.LookupParameter(old_name)
                        if p_old and p_old.HasValue:
                            st = p_old.StorageType
                            val = None
                            if st == StorageType.Double:
                                val = p_old.AsDouble()
                            elif st == StorageType.Integer:
                                val = p_old.AsInteger()
                            elif st == StorageType.String:
                                val = p_old.AsString() or ""
                            elif st == StorageType.ElementId:
                                val = p_old.AsElementId()
                            val_str = p_old.AsValueString()
                            snapshot[new_name] = (st, val, val_str)

                    inst.Symbol = new_symbol

                    for new_name, data in snapshot.items():
                        p_new = inst.LookupParameter(new_name)
                        if p_new and not p_new.IsReadOnly:
                            st_old, val_old, val_str_old = data
                            if assign_raw_value_to_param(p_new, st_old, val_old, val_str_old):
                                mapped_param_count += 1

                    success_count += 1
                except Exception:
                    failed_count += 1

            doc.Regenerate()
            t.Commit()

            if uidoc:
                uidoc.RefreshActiveView()

            msg = (
                "Chuyển đổi Family hoàn tất!\n\n"
                "- Tổng cấu kiện chuyển đổi: {}/{}\n"
                "- Số tham số ánh xạ thành công: {}\n"
                "- Family mới áp dụng: {}\n"
                "- Type mới áp dụng: {}".format(
                    success_count,
                    total_count,
                    mapped_param_count,
                    new_symbol.FamilyName,
                    new_symbol.get_Parameter(
                        BuiltInParameter.ALL_MODEL_TYPE_NAME
                    ).AsString()
                    or new_symbol.Name,
                )
            )
            if failed_count > 0:
                msg += "\n\n(Lưu ý: Có {} cấu kiện thất bại do lỗi ràng buộc)".format(
                    failed_count
                )

            TaskDialog.Show("HT Tool - Convert Family", msg)

        except Exception as ex:
            if t.HasStarted() and not t.HasEnded():
                t.RollBack()
            TaskDialog.Show("HT Tool - Lỗi", "Có lỗi xảy ra: " + str(ex))

    except Exception as ex:
        TaskDialog.Show("HT Tool - Lỗi Khởi Chạy", "Không thể mở giao diện: " + str(ex))


if __name__ == "__main__":
    run()
