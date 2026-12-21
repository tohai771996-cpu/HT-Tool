# -*- coding: utf-8 -*-
import os
from pyrevit import revit, DB, forms, script
from Autodesk.Revit.UI.Selection import ObjectType, ISelectionFilter
from Autodesk.Revit.Exceptions import OperationCanceledException
from numbering_view import SttBsView

doc = revit.doc
uidoc = revit.uidoc

class ElementSelectionFilter(ISelectionFilter):
    def AllowElement(self, elem):
        if not elem:
            return False
        return isinstance(elem, (DB.Wall, DB.FamilyInstance, DB.Floor, DB.Ceiling, DB.RoofBase))
    def AllowReference(self, ref, pos):
        return False

def get_alpha(index):
    if index < 0: index = 0
    result = ""
    while index >= 0:
        result = chr((index % 26) + 65) + result
        index = index // 26 - 1
    return result

def get_alpha_index(char_str):
    char_str = char_str.upper()
    index = 0
    for i, char in enumerate(reversed(char_str)):
        index += (ord(char) - 64) * (26 ** i)
    return index - 1

def clean_input_val(val_str, prefix, suffix):
    val_str = val_str.strip()
    if prefix and val_str.upper().startswith(prefix.upper()):
        val_str = val_str[len(prefix):]
    if suffix and val_str.upper().endswith(suffix.upper()):
        val_str = val_str[:-len(suffix)]
    return val_str.strip()

def main():
    try:
        msg1 = "BƯỚC 1: Click chọn 1 đối tượng MẪU (Tường, Cột, Dầm...) để thiết lập Parameter và Category"
        sample_ref = uidoc.Selection.PickObject(
            ObjectType.Element, 
            ElementSelectionFilter(), 
            msg1
        )
        sample_el = doc.GetElement(sample_ref)
    except OperationCanceledException:
        script.exit() 

    writeable_params = []
    for p in sample_el.Parameters:
        if not p.IsReadOnly and p.StorageType == DB.StorageType.String:
            writeable_params.append(p.Definition.Name)

    writeable_params = list(set(writeable_params))
    writeable_params.sort()

    if not writeable_params:
        forms.alert("Đối tượng này không có parameter dạng Text để ghi.", exitscript=True)

    # Hiển thị WPF UI
    xaml_file = os.path.join(os.path.dirname(__file__), 'numbering_ui.xaml')
    ui = SttBsView(xaml_file, writeable_params, sample_el)
    ui.show_dialog()
    
    if not ui.is_start:
        script.exit()

    # Nhận dữ liệu từ UI
    selected_param_name = ui.CmbParameters.SelectedItem
    
    if ui.RadShiftRange.IsChecked: mode = 'shift_range'
    elif ui.RadInsert.IsChecked: mode = 'insert_and_shift'
    else: mode = 'renumber_click'
    
    style = 'num' if ui.RadNum.IsChecked else 'alpha'
    is_reverse = ui.ChkReverse.IsChecked
    
    prefix = ui.TxtPrefix.Text.strip()
    suffix = ui.TxtSuffix.Text.strip()

    cat_id = sample_el.Category.Id

    if mode == 'shift_range':
        old_start_str = ui.TxtOldStart.Text.strip()
        if not old_start_str: forms.alert("Cần nhập Số cũ bắt đầu!", exitscript=True)
        old_start_clean = clean_input_val(old_start_str, prefix, suffix)

        new_start_str = ui.TxtNewStart.Text.strip()
        if not new_start_str: forms.alert("Cần nhập Số thay thế!", exitscript=True)
        new_start_clean = clean_input_val(new_start_str, prefix, suffix)

        if style == 'num':
            try:
                old_start_idx = int(old_start_clean)
                new_start_idx = int(new_start_clean)
            except:
                forms.alert("Số nhập vào phải là số nguyên hợp lệ!", exitscript=True)
            padding_len = len(new_start_clean)
        else:
            old_start_idx = get_alpha_index(old_start_clean)
            new_start_idx = get_alpha_index(new_start_clean)
            padding_len = 0

        delta = new_start_idx - old_start_idx 

        collector = DB.FilteredElementCollector(doc).OfCategoryId(cat_id).WhereElementIsNotElementType()
        elements_to_update = []

        for el in collector:
            param = el.LookupParameter(selected_param_name)
            if not param or param.IsReadOnly: continue

            val = param.AsString()
            if not val: continue

            if prefix and not val.startswith(prefix): continue
            if suffix and not val.endswith(suffix): continue

            core_str = val
            if prefix: core_str = core_str[len(prefix):]
            if suffix: core_str = core_str[:-len(suffix)]

            if style == 'num':
                if not core_str.isdigit(): continue
                idx = int(core_str)
            else:
                if not core_str.isalpha(): continue
                idx = get_alpha_index(core_str)

            if idx >= old_start_idx:
                target_idx = idx + delta
                if style == 'num':
                    new_core = str(target_idx).zfill(padding_len) if target_idx >= 0 else str(target_idx)
                else:
                    new_core = get_alpha(target_idx)
                
                target_val = "{}{}{}".format(prefix, new_core, suffix)
                elements_to_update.append((el, val, target_val, idx, target_idx))

        if not elements_to_update:
            forms.alert("Không tìm thấy cấu kiện nào phù hợp.", exitscript=True)

        with revit.Transaction("Thay đổi số thứ tự bắt đầu"):
            for el, old_val, new_val, old_idx, new_idx in elements_to_update:
                param = el.LookupParameter(selected_param_name)
                param.Set("__TEMP__" + new_val)
            for el, old_val, new_val, old_idx, new_idx in elements_to_update:
                param = el.LookupParameter(selected_param_name)
                param.Set(new_val)

        forms.alert("Hoàn tất! Đã cập nhật {} cấu kiện.".format(len(elements_to_update)))

    elif mode == 'insert_and_shift':
        start_val_str = ui.TxtNewStart.Text.strip()
        if not start_val_str: forms.alert("Cần nhập Số bắt đầu chèn!", exitscript=True)
        start_clean = clean_input_val(start_val_str, prefix, suffix)

        step_str = ui.TxtStep.Text.strip()
        try: base_step = int(step_str)
        except: forms.alert("Bước nhảy phải là số nguyên!", exitscript=True)
        
        step = -abs(base_step) if is_reverse else abs(base_step)

        if style == 'num':
            try: current_index = int(start_clean)
            except: current_index = 1
            padding_len = len(start_clean)
        else:
            current_index = get_alpha_index(start_clean)
            padding_len = 0

        ordered_elements = []
        selected_ids = set()

        while True:
            if style == 'num':
                next_num = current_index + (len(ordered_elements) * step)
                next_val = str(next_num).zfill(padding_len) if next_num >= 0 else str(next_num)
            else:
                next_val = get_alpha(current_index + (len(ordered_elements) * step))
                
            preview_text = "{}{}{}".format(prefix, next_val, suffix)
            prompt_msg = "Click chọn các cấu kiện CẦN CHÈN MỚI: [{}] (Nhấn ESC để hoàn thành)".format(preview_text)
            
            try:
                ref = uidoc.Selection.PickObject(ObjectType.Element, ElementSelectionFilter(), prompt_msg)
                el_id = ref.ElementId
                if el_id not in selected_ids:
                    ordered_elements.append(doc.GetElement(el_id))
                    selected_ids.add(el_id)
            except OperationCanceledException:
                break 

        if not ordered_elements:
            forms.alert("Bạn chưa chọn đối tượng nào để chèn.", exitscript=True)

        shift_amount = len(ordered_elements) * abs(step)
        collector = DB.FilteredElementCollector(doc).OfCategoryId(cat_id).WhereElementIsNotElementType()
        elements_to_shift = []

        for el in collector:
            if el.Id in selected_ids: continue
            param = el.LookupParameter(selected_param_name)
            if not param or param.IsReadOnly: continue

            val = param.AsString()
            if not val: continue
            if prefix and not val.startswith(prefix): continue
            if suffix and not val.endswith(suffix): continue

            core_str = val
            if prefix: core_str = core_str[len(prefix):]
            if suffix: core_str = core_str[:-len(suffix)]

            if style == 'num':
                if not core_str.isdigit(): continue
                idx = int(core_str)
            else:
                if not core_str.isalpha(): continue
                idx = get_alpha_index(core_str)

            if idx >= current_index:
                new_idx = idx + shift_amount
                if style == 'num':
                    new_core = str(new_idx).zfill(padding_len)
                else:
                    new_core = get_alpha(new_idx)
                target_val = "{}{}{}".format(prefix, new_core, suffix)
                elements_to_shift.append((el, target_val))

        with revit.Transaction("Chèn số và Tịnh tiến tự động"):
            for el, target_val in elements_to_shift:
                param = el.LookupParameter(selected_param_name)
                param.Set("__TEMP__" + target_val)
            for el, target_val in elements_to_shift:
                param = el.LookupParameter(selected_param_name)
                param.Set(target_val)

            idx_assign = current_index
            for el in ordered_elements:
                param = el.LookupParameter(selected_param_name)
                if style == 'num':
                    new_core = str(idx_assign).zfill(padding_len) if idx_assign >= 0 else str(idx_assign)
                else:
                    new_core = get_alpha(idx_assign)
                param.Set("{}{}{}".format(prefix, new_core, suffix))
                idx_assign += step

        forms.alert(
            "Hoàn tất!\n"
            "- Đã chèn số cho: {} cấu kiện mới.\n"
            "- Đã tịnh tiến: {} cấu kiện cũ.".format(len(ordered_elements), len(elements_to_shift))
        )

    elif mode == 'renumber_click':
        start_val_str = ui.TxtNewStart.Text.strip()
        if not start_val_str: forms.alert("Cần nhập Số bắt đầu!", exitscript=True)
        start_clean = clean_input_val(start_val_str, prefix, suffix)

        step_str = ui.TxtStep.Text.strip()
        try: base_step = int(step_str)
        except: forms.alert("Bước nhảy phải là số nguyên!", exitscript=True)

        step = -abs(base_step) if is_reverse else abs(base_step)

        if style == 'num':
            try: current_index = int(start_clean)
            except: current_index = 1
            padding_len = len(start_clean)
        else:
            current_index = get_alpha_index(start_clean)
            padding_len = 0

        ordered_elements = []
        selected_ids = set()

        while True:
            if style == 'num':
                next_num = current_index + (len(ordered_elements) * step)
                next_val = str(next_num).zfill(padding_len) if next_num >= 0 else str(next_num)
            else:
                next_val = get_alpha(current_index + (len(ordered_elements) * step))
                
            preview_text = "{}{}{}".format(prefix, next_val, suffix)
            prompt_msg = "Click chọn các cấu kiện THEO THỨ TỰ: [{}] (Nhấn ESC để kết thúc)".format(preview_text)
            
            try:
                ref = uidoc.Selection.PickObject(ObjectType.Element, ElementSelectionFilter(), prompt_msg)
                el_id = ref.ElementId
                if el_id not in selected_ids:
                    ordered_elements.append(doc.GetElement(el_id))
                    selected_ids.add(el_id)
            except OperationCanceledException:
                break 

        if not ordered_elements:
            forms.alert("Bạn chưa chọn đối tượng nào.", exitscript=True)

        with revit.Transaction("Đánh số thứ tự liên tục"):
            idx_assign = current_index
            for el in ordered_elements:
                param = el.LookupParameter(selected_param_name)
                param.Set("__TEMP__renumber")
            for el in ordered_elements:
                param = el.LookupParameter(selected_param_name)
                if style == 'num':
                    new_core = str(idx_assign).zfill(padding_len) if idx_assign >= 0 else str(idx_assign)
                else:
                    new_core = get_alpha(idx_assign)
                param.Set("{}{}{}".format(prefix, new_core, suffix))
                idx_assign += step

        direction_text = "số lùi (giảm dần)" if is_reverse else "số tăng dần"
        forms.alert("Hoàn tất! Đã đánh lại {} cho {} cấu kiện.".format(direction_text, len(ordered_elements)))

if __name__ == '__main__':
    main()