# -*- coding: utf-8 -*-
"""
HT Tool - Copy Parameter
Sao chép giá trị từ Parameter này sang Parameter khác (Instance & Type) theo Category, Family & Type.
Hỗ trợ lấy chuỗi hiển thị thực tế (AsValueString) và ghi đè 1:1 an toàn.
Author: Hai To
"""

__title__ = "Copy\nParameter"
__author__ = "Hai To"

import os
import sys
import json
import codecs
import traceback
import clr

clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")

from Autodesk.Revit import DB
from Autodesk.Revit import UI
from pyrevit import revit, forms
from pyrevit.forms import WPFWindow

doc = revit.doc
uidoc = revit.uidoc

SCRIPT_DIR = os.path.dirname(__file__)
CONFIG_PATH = os.path.join(SCRIPT_DIR, "config.json")
XAML_PATH = os.path.join(SCRIPT_DIR, "ui.xaml")

ALL_FAMILIES_LABEL = u"<Tất cả Family>"
ALL_TYPES_LABEL = u"<Tất cả Type>"


def load_config():
    default_cfg = {
        "category_name": "",
        "family_name": ALL_FAMILIES_LABEL,
        "type_name": ALL_TYPES_LABEL,
        "source_param": "",
        "target_param": "",
        "skip_empty": True,
        "overwrite": True,
        "prefix": "",
        "suffix": "",
        "scope": "view"  # "selection", "view", "project"
    }
    try:
        from ht_core import user_config
        return user_config.load_config("Copy_Parameter", defaults=default_cfg, default_json_path=CONFIG_PATH)
    except Exception:
        if os.path.exists(CONFIG_PATH):
            try:
                with codecs.open(CONFIG_PATH, "r", "utf-8") as f:
                    default_cfg.update(json.load(f))
            except Exception:
                pass
        return default_cfg


def save_config(cfg):
    try:
        from ht_core import user_config
        user_config.save_config("Copy_Parameter", cfg)
    except Exception:
        pass


def get_elem_family_and_type_name(el, doc_ref):
    """
    Trích xuất (family_name, type_name) an toàn tuyệt đối cho mọi loại đối tượng.
    """
    if el is None:
        return (u"General", u"Default")

    try:
        # 1. AssemblyInstance
        if isinstance(el, DB.AssemblyInstance):
            try:
                type_id = el.GetTypeId()
                t_elem = doc_ref.GetElement(type_id) if type_id != DB.ElementId.InvalidElementId else None
                type_name = t_elem.Name if t_elem else el.Name
                return (u"Assembly", type_name or u"Assembly Type")
            except:
                return (u"Assembly", el.Name or u"Assembly")

        # 2. FamilyInstance (Loadable families)
        if isinstance(el, DB.FamilyInstance):
            try:
                symbol = el.Symbol
                if symbol:
                    fam = symbol.Family
                    fam_name = fam.Name if fam else u"Family"
                    type_name = symbol.Name or u"Type"
                    return (fam_name, type_name)
            except:
                pass

        # 3. System families / Other elements with Type
        try:
            type_id = el.GetTypeId()
            if type_id and type_id != DB.ElementId.InvalidElementId:
                t_elem = doc_ref.GetElement(type_id)
                if t_elem:
                    type_name = u"Type"
                    try:
                        type_name = t_elem.Name
                    except:
                        pass
                    
                    fam_name = ""
                    try:
                        fam_param = t_elem.get_Parameter(DB.BuiltInParameter.ALL_MODEL_FAMILY_NAME)
                        if fam_param and fam_param.AsString():
                            fam_name = fam_param.AsString()
                    except:
                        pass
                    
                    if not fam_name:
                        try:
                            if hasattr(t_elem, "FamilyName") and t_elem.FamilyName:
                                fam_name = t_elem.FamilyName
                        except:
                            pass
                    
                    if not fam_name:
                        try:
                            if el.Category and el.Category.Name:
                                fam_name = el.Category.Name
                        except:
                            pass

                    return (fam_name or u"System Family", type_name or u"Default")
        except:
            pass

        cat_name = u"General"
        try:
            if el.Category and el.Category.Name:
                cat_name = el.Category.Name
        except:
            pass
        return (cat_name, u"Default")
    except:
        return (u"General", u"Default")


def get_param_display_value(elem, param_info, doc_ref):
    """
    Trích xuất giá trị hiển thị thực tế của tham số (ưu tiên AsValueString).
    """
    if elem is None or param_info is None:
        return None

    try:
        if param_info.get("is_type_name", False):
            try:
                type_id = elem.GetTypeId()
                if type_id and type_id != DB.ElementId.InvalidElementId:
                    t_elem = doc_ref.GetElement(type_id)
                    if t_elem:
                        return t_elem.Name
            except:
                pass
            return None

        target_elem = elem
        if param_info.get("is_type", False):
            try:
                type_id = elem.GetTypeId()
                if type_id and type_id != DB.ElementId.InvalidElementId:
                    target_elem = doc_ref.GetElement(type_id)
                else:
                    return None
            except:
                return None

        if not target_elem:
            return None

        param_name = param_info.get("name", "")
        param = target_elem.LookupParameter(param_name)
        if not param:
            for p in target_elem.Parameters:
                if p.Definition and p.Definition.Name == param_name:
                    param = p
                    break

        if not param or not param.HasValue:
            return None

        # Ưu tiên AsValueString (chuỗi có đơn vị hiển thị thực tế của dự án)
        try:
            vs = param.AsValueString()
            if vs and vs.strip():
                return vs.strip()
        except:
            pass

        st = param.StorageType
        try:
            if st == DB.StorageType.String:
                return param.AsString() or ""
            elif st == DB.StorageType.Integer:
                return str(param.AsInteger())
            elif st == DB.StorageType.Double:
                return str(round(param.AsDouble(), 4))
            elif st == DB.StorageType.ElementId:
                eid = param.AsElementId()
                if eid and eid != DB.ElementId.InvalidElementId:
                    ref_el = doc_ref.GetElement(eid)
                    if ref_el:
                        return ref_el.Name
                    return str(eid.IntegerValue if hasattr(eid, "IntegerValue") else eid.Value)
                return ""
        except:
            pass
    except:
        pass

    return None


def set_param_value(elem, param_info, new_value_str, overwrite, doc_ref):
    """
    Gán giá trị vào Target Parameter với kiểm tra quyền ghi và ép kiểu an toàn.
    """
    if elem is None or param_info is None or new_value_str is None:
        return False, "Dữ liệu không hợp lệ"

    try:
        target_elem = elem
        if param_info.get("is_type", False):
            try:
                type_id = elem.GetTypeId()
                if type_id and type_id != DB.ElementId.InvalidElementId:
                    target_elem = doc_ref.GetElement(type_id)
                else:
                    return False, "Không tìm thấy Type"
            except:
                return False, "Lỗi lấy Type"

        if not target_elem:
            return False, "Đối tượng đích không tồn tại"

        param_name = param_info.get("name", "")
        param = target_elem.LookupParameter(param_name)
        if not param:
            for p in target_elem.Parameters:
                if p.Definition and p.Definition.Name == param_name:
                    param = p
                    break

        if not param:
            return False, "Không tìm thấy tham số đích"

        if param.IsReadOnly:
            return False, "Tham số đích là Read-Only"

        if not overwrite and param.HasValue:
            curr_val = get_param_display_value(elem, param_info, doc_ref)
            if curr_val and curr_val.strip():
                return False, "Đã có giá trị (bỏ qua ghi đè)"

        st = param.StorageType
        try:
            if st == DB.StorageType.String:
                param.Set(new_value_str)
                return True, ""
            elif st == DB.StorageType.Double:
                try:
                    if hasattr(param, "SetValueString") and param.SetValueString(new_value_str):
                        return True, ""
                except:
                    pass
                cleaned = new_value_str.replace("mm", "").replace("m", "").replace("\"", "").replace("'", "").strip()
                val_float = float(cleaned)
                param.Set(val_float)
                return True, ""
            elif st == DB.StorageType.Integer:
                val_int = int(float(new_value_str.strip()))
                param.Set(val_int)
                return True, ""
            elif st == DB.StorageType.ElementId:
                return False, "Không hỗ trợ gán tự động tham số kiểu ElementId"
        except Exception as ex:
            return False, str(ex)
    except Exception as ex:
        return False, str(ex)

    return False, "Không tương thích kiểu dữ liệu"


class CopyParameterWindow(WPFWindow):
    def __init__(self, xaml_str, config):
        WPFWindow.__init__(self, xaml_str, literal_string=True)
        self.config = config
        self.result = False
        self._is_updating = False
        
        self.category_map = {}   # cat_name -> list_of_elements
        self.selected_category_elements = []
        self.selected_family_elements = []
        self.selected_final_elements = []
        
        self.family_map = {}     # fam_name -> list_of_elements
        self.type_map = {}       # type_name -> list_of_elements

        self.source_params_list = []
        self.target_params_list = []
        
        # Init controls events
        self.RadScopeSelection.Checked += self.on_scope_changed
        self.RadScopeActiveView.Checked += self.on_scope_changed
        self.RadScopeEntireProject.Checked += self.on_scope_changed
        
        self.CmbCategory.SelectionChanged += self.on_category_changed
        self.CmbFamily.SelectionChanged += self.on_family_changed
        self.CmbType.SelectionChanged += self.on_type_changed
        
        self.CmbSourceParam.SelectionChanged += self.on_source_param_changed
        self.CmbTargetParam.SelectionChanged += self.on_target_param_changed
        
        self.BtnRun.Click += self.on_run_click
        self.BtnClose.Click += self.on_close_click

        # Set initial scope from config / current selection
        sel_ids = uidoc.Selection.GetElementIds()
        if len(sel_ids) > 0 and self.config.get("scope") != "project" and self.config.get("scope") != "view":
            self.RadScopeSelection.IsChecked = True
        elif self.config.get("scope") == "project":
            self.RadScopeEntireProject.IsChecked = True
        else:
            self.RadScopeActiveView.IsChecked = True

        self.ChkSkipEmpty.IsChecked = self.config.get("skip_empty", True)
        self.ChkOverwrite.IsChecked = self.config.get("overwrite", True)
        self.TxtPrefix.Text = self.config.get("prefix", "")
        self.TxtSuffix.Text = self.config.get("suffix", "")

        self.refresh_categories()

    def get_current_scope_elements(self):
        elements = []
        try:
            if self.RadScopeSelection.IsChecked:
                sel_ids = uidoc.Selection.GetElementIds()
                for eid in sel_ids:
                    try:
                        el = doc.GetElement(eid)
                        if el and not el.ViewSpecific:
                            elements.append(el)
                    except:
                        pass
            elif self.RadScopeActiveView.IsChecked:
                active_view = doc.ActiveView
                if active_view:
                    col = DB.FilteredElementCollector(doc, active_view.Id).WhereElementIsNotElementType()
                    for el in col:
                        try:
                            if el.Category and el.Category.CategoryType == DB.CategoryType.Model:
                                elements.append(el)
                            elif isinstance(el, DB.AssemblyInstance):
                                elements.append(el)
                        except:
                            pass
            else:  # Entire project
                col = DB.FilteredElementCollector(doc).WhereElementIsNotElementType()
                for el in col:
                    try:
                        if el.Category and el.Category.CategoryType == DB.CategoryType.Model:
                            elements.append(el)
                        elif isinstance(el, DB.AssemblyInstance):
                            elements.append(el)
                    except:
                        pass
        except:
            pass
        return elements

    def refresh_categories(self):
        self._is_updating = True
        try:
            elements = self.get_current_scope_elements()
            self.category_map = {}
            
            for el in elements:
                cat_name = ""
                try:
                    cat = el.Category
                    if cat:
                        cat_name = cat.Name
                    elif isinstance(el, DB.AssemblyInstance):
                        cat_name = "Assemblies"
                except:
                    pass

                if not cat_name:
                    continue

                if cat_name not in self.category_map:
                    self.category_map[cat_name] = []
                self.category_map[cat_name].append(el)

            self.CmbCategory.Items.Clear()
            sorted_names = sorted(self.category_map.keys())
            
            target_idx = 0
            saved_cat = self.config.get("category_name", "")
            for i, name in enumerate(sorted_names):
                count = len(self.category_map[name])
                item_display = u"{} ({} đối tượng)".format(name, count)
                self.CmbCategory.Items.Add(item_display)
                if name == saved_cat:
                    target_idx = i

            if len(sorted_names) > 0:
                self.CmbCategory.SelectedIndex = target_idx
            else:
                self.TxtStatus.Text = u"Không tìm thấy đối tượng nào trong phạm vi đã chọn."
                self.CmbFamily.Items.Clear()
                self.CmbType.Items.Clear()
                self.CmbSourceParam.Items.Clear()
                self.CmbTargetParam.Items.Clear()
        finally:
            self._is_updating = False

        if len(self.category_map) > 0:
            self.on_category_changed(None, None)

    def on_scope_changed(self, sender, e):
        if self._is_updating:
            return
        self.refresh_categories()

    def on_category_changed(self, sender, e):
        if self._is_updating:
            return
        idx = self.CmbCategory.SelectedIndex
        if idx < 0 or idx >= len(self.category_map):
            return

        sorted_names = sorted(self.category_map.keys())
        cat_name = sorted_names[idx]
        self.selected_category_elements = self.category_map[cat_name]
        
        self.refresh_families()

    def refresh_families(self):
        self._is_updating = True
        try:
            self.family_map = {}
            for el in self.selected_category_elements:
                fam_name, _ = get_elem_family_and_type_name(el, doc)
                if fam_name not in self.family_map:
                    self.family_map[fam_name] = []
                self.family_map[fam_name].append(el)

            self.CmbFamily.Items.Clear()
            
            total_cat_count = len(self.selected_category_elements)
            self.CmbFamily.Items.Add(u"{} ({} đối tượng)".format(ALL_FAMILIES_LABEL, total_cat_count))

            sorted_families = sorted(self.family_map.keys())
            target_idx = 0
            saved_fam = self.config.get("family_name", ALL_FAMILIES_LABEL)
            
            for i, fam in enumerate(sorted_families):
                count = len(self.family_map[fam])
                self.CmbFamily.Items.Add(u"{} ({} đối tượng)".format(fam, count))
                if fam == saved_fam:
                    target_idx = i + 1

            self.CmbFamily.SelectedIndex = target_idx
        finally:
            self._is_updating = False

        self.on_family_changed(None, None)

    def on_family_changed(self, sender, e):
        if self._is_updating:
            return
        idx = self.CmbFamily.SelectedIndex
        if idx < 0:
            return

        if idx == 0:
            self.selected_family_elements = self.selected_category_elements
        else:
            sorted_families = sorted(self.family_map.keys())
            if idx - 1 < len(sorted_families):
                fam_name = sorted_families[idx - 1]
                self.selected_family_elements = self.family_map.get(fam_name, [])
            else:
                self.selected_family_elements = self.selected_category_elements

        self.refresh_types()

    def refresh_types(self):
        self._is_updating = True
        try:
            self.type_map = {}
            for el in self.selected_family_elements:
                _, type_name = get_elem_family_and_type_name(el, doc)
                if type_name not in self.type_map:
                    self.type_map[type_name] = []
                self.type_map[type_name].append(el)

            self.CmbType.Items.Clear()
            
            total_fam_count = len(self.selected_family_elements)
            self.CmbType.Items.Add(u"{} ({} đối tượng)".format(ALL_TYPES_LABEL, total_fam_count))

            sorted_types = sorted(self.type_map.keys())
            target_idx = 0
            saved_type = self.config.get("type_name", ALL_TYPES_LABEL)
            
            for i, t_name in enumerate(sorted_types):
                count = len(self.type_map[t_name])
                self.CmbType.Items.Add(u"{} ({} đối tượng)".format(t_name, count))
                if t_name == saved_type:
                    target_idx = i + 1

            self.CmbType.SelectedIndex = target_idx
        finally:
            self._is_updating = False

        self.on_type_changed(None, None)

    def on_type_changed(self, sender, e):
        if self._is_updating:
            return
        idx = self.CmbType.SelectedIndex
        if idx < 0:
            return

        if idx == 0:
            self.selected_final_elements = self.selected_family_elements
        else:
            sorted_types = sorted(self.type_map.keys())
            if idx - 1 < len(sorted_types):
                t_name = sorted_types[idx - 1]
                self.selected_final_elements = self.type_map.get(t_name, [])
            else:
                self.selected_final_elements = self.selected_family_elements

        cat_idx = self.CmbCategory.SelectedIndex
        cat_name = sorted(self.category_map.keys())[cat_idx] if cat_idx >= 0 and cat_idx < len(self.category_map) else ""
        
        self.TxtStatus.Text = u"Đã lọc: {} đối tượng (Cat: {})".format(len(self.selected_final_elements), cat_name)
        self.load_parameters_for_filtered_elements()

    def load_parameters_for_filtered_elements(self):
        self._is_updating = True
        try:
            if not self.selected_final_elements:
                self.CmbSourceParam.Items.Clear()
                self.CmbTargetParam.Items.Clear()
                self.TxtSourcePreview.Text = u"Giá trị mẫu: -"
                self.TxtTargetPreview.Text = u"Giá trị hiện tại mẫu: -"
                return

            sample_elements = self.selected_final_elements[:15]
            
            source_param_dict = {}
            target_param_dict = {}

            source_param_dict["[Type] Type Name"] = {
                "name": "Type Name",
                "display": "[Type] Type Name",
                "is_type": True,
                "is_type_name": True,
                "is_readonly": True
            }

            for el in sample_elements:
                try:
                    # 1. Instance Parameters
                    for p in el.Parameters:
                        if not p.Definition:
                            continue
                        p_name = p.Definition.Name
                        disp_src = u"[Instance] " + p_name
                        disp_tgt = u"[Instance] " + p_name
                        
                        if disp_src not in source_param_dict:
                            source_param_dict[disp_src] = {
                                "name": p_name,
                                "display": disp_src,
                                "is_type": False,
                                "is_type_name": False,
                                "is_readonly": p.IsReadOnly
                            }

                        if not p.IsReadOnly and disp_tgt not in target_param_dict:
                            target_param_dict[disp_tgt] = {
                                "name": p_name,
                                "display": disp_tgt,
                                "is_type": False,
                                "is_type_name": False,
                                "is_readonly": False
                            }
                except:
                    pass

                try:
                    # 2. Type Parameters
                    type_id = el.GetTypeId()
                    if type_id and type_id != DB.ElementId.InvalidElementId:
                        t_elem = doc.GetElement(type_id)
                        if t_elem:
                            for p in t_elem.Parameters:
                                if not p.Definition:
                                    continue
                                p_name = p.Definition.Name
                                disp_src = u"[Type] " + p_name
                                disp_tgt = u"[Type] " + p_name

                                if disp_src not in source_param_dict:
                                    source_param_dict[disp_src] = {
                                        "name": p_name,
                                        "display": disp_src,
                                        "is_type": True,
                                        "is_type_name": False,
                                        "is_readonly": p.IsReadOnly
                                    }

                                if not p.IsReadOnly and disp_tgt not in target_param_dict:
                                    target_param_dict[disp_tgt] = {
                                        "name": p_name,
                                        "display": disp_tgt,
                                        "is_type": True,
                                        "is_type_name": False,
                                        "is_readonly": False
                                    }
                except:
                    pass

            # Source ComboBox
            self.CmbSourceParam.Items.Clear()
            self.source_params_list = sorted(source_param_dict.values(), key=lambda x: x["display"])
            
            src_target_idx = 0
            saved_src = self.config.get("source_param", "")
            for i, p_info in enumerate(self.source_params_list):
                self.CmbSourceParam.Items.Add(p_info["display"])
                if p_info["name"] == saved_src or p_info["display"] == saved_src:
                    src_target_idx = i

            if len(self.source_params_list) > 0:
                self.CmbSourceParam.SelectedIndex = src_target_idx

            # Target ComboBox
            self.CmbTargetParam.Items.Clear()
            self.target_params_list = sorted(target_param_dict.values(), key=lambda x: x["display"])
            
            tgt_target_idx = 0
            saved_tgt = self.config.get("target_param", "")
            for i, p_info in enumerate(self.target_params_list):
                self.CmbTargetParam.Items.Add(p_info["display"])
                if p_info["name"] == saved_tgt or p_info["display"] == saved_tgt:
                    tgt_target_idx = i

            if len(self.target_params_list) > 0:
                self.CmbTargetParam.SelectedIndex = tgt_target_idx
        finally:
            self._is_updating = False

        self.on_source_param_changed(None, None)
        self.on_target_param_changed(None, None)

    def on_source_param_changed(self, sender, e):
        if self._is_updating:
            return
        idx = self.CmbSourceParam.SelectedIndex
        if idx < 0 or idx >= len(self.source_params_list) or not self.selected_final_elements:
            self.TxtSourcePreview.Text = u"Giá trị mẫu: -"
            return

        param_info = self.source_params_list[idx]
        sample_el = self.selected_final_elements[0]
        val = get_param_display_value(sample_el, param_info, doc)
        if val is None or val == "":
            self.TxtSourcePreview.Text = u"Giá trị mẫu: (Trống / Không có giá trị)"
        else:
            self.TxtSourcePreview.Text = u"Giá trị mẫu: \"{}\"".format(val)

    def on_target_param_changed(self, sender, e):
        if self._is_updating:
            return
        idx = self.CmbTargetParam.SelectedIndex
        if idx < 0 or idx >= len(self.target_params_list) or not self.selected_final_elements:
            self.TxtTargetPreview.Text = u"Giá trị hiện tại mẫu: -"
            return

        param_info = self.target_params_list[idx]
        sample_el = self.selected_final_elements[0]
        val = get_param_display_value(sample_el, param_info, doc)
        if val is None or val == "":
            self.TxtTargetPreview.Text = u"Giá trị hiện tại mẫu: (Trống)"
        else:
            self.TxtTargetPreview.Text = u"Giá trị hiện tại mẫu: \"{}\"".format(val)

    def on_run_click(self, sender, e):
        if not self.selected_final_elements:
            forms.alert(u"Không có đối tượng nào phù hợp với bộ lọc hiện tại.", title=u"Chưa có đối tượng")
            return

        if self.CmbSourceParam.SelectedIndex < 0:
            forms.alert(u"Vui lòng chọn Tham số Nguồn (Source Parameter).", title=u"Thiếu thông tin")
            return

        if self.CmbTargetParam.SelectedIndex < 0:
            forms.alert(u"Vui lòng chọn Tham số Đích (Target Parameter).", title=u"Thiếu thông tin")
            return

        self.selected_source_info = self.source_params_list[self.CmbSourceParam.SelectedIndex]
        self.selected_target_info = self.target_params_list[self.CmbTargetParam.SelectedIndex]
        
        sorted_names = sorted(self.category_map.keys())
        cat_name = sorted_names[self.CmbCategory.SelectedIndex] if self.CmbCategory.SelectedIndex >= 0 and self.CmbCategory.SelectedIndex < len(sorted_names) else ""
        
        fam_name = ALL_FAMILIES_LABEL
        if self.CmbFamily.SelectedIndex > 0:
            sorted_fams = sorted(self.family_map.keys())
            if self.CmbFamily.SelectedIndex - 1 < len(sorted_fams):
                fam_name = sorted_fams[self.CmbFamily.SelectedIndex - 1]

        type_name = ALL_TYPES_LABEL
        if self.CmbType.SelectedIndex > 0:
            sorted_types = sorted(self.type_map.keys())
            if self.CmbType.SelectedIndex - 1 < len(sorted_types):
                type_name = sorted_types[self.CmbType.SelectedIndex - 1]

        scope_str = "view"
        if self.RadScopeSelection.IsChecked:
            scope_str = "selection"
        elif self.RadScopeEntireProject.IsChecked:
            scope_str = "project"

        self.config["category_name"] = cat_name
        self.config["family_name"] = fam_name
        self.config["type_name"] = type_name
        self.config["source_param"] = self.selected_source_info["name"]
        self.config["target_param"] = self.selected_target_info["name"]
        self.config["skip_empty"] = bool(self.ChkSkipEmpty.IsChecked)
        self.config["overwrite"] = bool(self.ChkOverwrite.IsChecked)
        self.config["prefix"] = self.TxtPrefix.Text or ""
        self.config["suffix"] = self.TxtSuffix.Text or ""
        self.config["scope"] = scope_str
        save_config(self.config)

        self.result = True
        self.Close()

    def on_close_click(self, sender, e):
        self.result = False
        self.Close()


def main():
    try:
        cfg = load_config()

        if not os.path.exists(XAML_PATH):
            UI.TaskDialog.Show("Lỗi", "Không tìm thấy file giao diện ui.xaml")
            return

        with codecs.open(XAML_PATH, "r", "utf-8") as f:
            xaml_str = f.read()

        win = CopyParameterWindow(xaml_str, cfg)
        win.ShowDialog()

        if not win.result:
            return

        elements = win.selected_final_elements
        source_info = win.selected_source_info
        target_info = win.selected_target_info
        skip_empty = win.config.get("skip_empty", True)
        overwrite = win.config.get("overwrite", True)
        prefix = win.config.get("prefix", "")
        suffix = win.config.get("suffix", "")
        cat_name = win.config.get("category_name", "Đối tượng")
        fam_name = win.config.get("family_name", ALL_FAMILIES_LABEL)
        type_name = win.config.get("type_name", ALL_TYPES_LABEL)

        success_count = 0
        skip_count = 0
        error_count = 0
        errors_list = []

        with revit.Transaction("Copy Parameter Values"):
            for el in elements:
                try:
                    src_val = get_param_display_value(el, source_info, doc)

                    if src_val is None or src_val == "":
                        if skip_empty:
                            skip_count += 1
                            continue
                        else:
                            src_val = ""

                    final_val = prefix + src_val + suffix

                    ok, err_msg = set_param_value(el, target_info, final_val, overwrite, doc)
                    if ok:
                        success_count += 1
                    else:
                        if u"bỏ qua" in err_msg.lower() or u"đã có giá trị" in err_msg.lower():
                            skip_count += 1
                        else:
                            error_count += 1
                            if len(errors_list) < 5:
                                errors_list.append(u"ID {}: {}".format(el.Id, err_msg))
                except Exception as ex:
                    error_count += 1
                    if len(errors_list) < 5:
                        errors_list.append(u"ID {}: {}".format(el.Id, str(ex)))

        # Thông báo hoàn thành
        filter_desc = cat_name
        if fam_name != ALL_FAMILIES_LABEL:
            filter_desc += u" > Family: " + fam_name
        if type_name != ALL_TYPES_LABEL:
            filter_desc += u" > Type: " + type_name

        msg_lines = []
        msg_lines.append(u"Đã hoàn thành sao chép tham số:")
        msg_lines.append(u"• Bộ lọc: {}".format(filter_desc))
        msg_lines.append(u"• Nguồn: {} ➔ Đích: {}".format(source_info["display"], target_info["display"]))
        msg_lines.append(u"• Thành công: {} đối tượng".format(success_count))

        if skip_count > 0:
            msg_lines.append(u"• Bỏ qua: {} đối tượng (Do nguồn rỗng hoặc không ghi đè)".format(skip_count))

        if error_count > 0:
            msg_lines.append(u"\nCó {} đối tượng gặp lỗi:".format(error_count))
            for err in errors_list:
                msg_lines.append(u"- " + err)
            if error_count > len(errors_list):
                msg_lines.append(u"- ... và {} lỗi khác.".format(error_count - len(errors_list)))

        forms.alert(u"\n".join(msg_lines), title=u"Copy Parameter - Hoàn tất", warn_icon=(error_count > 0))

    except Exception as ex:
        err_detail = traceback.format_exc()
        UI.TaskDialog.Show("Lỗi Copy Parameter", "Đã xảy ra lỗi khi khởi chạy công cụ:\n\n" + str(err_detail))


if __name__ == "__main__":
    main()
