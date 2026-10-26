# -*- coding: utf-8 -*-
"""
Flip & Fix Dimension Witness Lines (HT Tool)
- Chế độ chẩn đoán & Ghi Log thời gian thực vào debug_log.txt
- Tự động bắt lỗi bằng Revit Native TaskDialog (không thể bị màn hình trắng)
- Tự động Fallback sang giao diện nhẹ pyRevit nếu WPF gặp sự cố
"""

import os
import sys
import clr
import codecs
import datetime
import traceback

# ---------------------------------------------------------------------------
# 1. BỘ GHI LOG THỜI GIAN THỰC (REAL-TIME DIAGNOSTIC LOGGER)
# ---------------------------------------------------------------------------
LOG_PATH = os.path.join(os.path.dirname(__file__), "debug_log.txt")

def log(message):
    try:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        with codecs.open(LOG_PATH, "a", "utf-8") as f:
            f.write(u"[{}] {}\r\n".format(ts, message))
    except Exception:
        pass

# Reset log cho mỗi lần click tool
try:
    with codecs.open(LOG_PATH, "w", "utf-8") as f:
        f.write(u"=== FLIP DIM DIAGNOSTIC LOG: {} ===\r\n".format(
            datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ))
except Exception:
    pass

log("START: Script.py da duoc goi thanh cong.")

# ---------------------------------------------------------------------------
# 2. NAP THU VIEN REVIT API & SYSTEM
# ---------------------------------------------------------------------------
try:
    clr.AddReference('RevitAPI')
    clr.AddReference('RevitAPIUI')
    clr.AddReference('PresentationFramework')
    clr.AddReference('PresentationCore')
    log("PASS: AddReference RevitAPI & PresentationFramework OK.")
except Exception as ex_ref:
    log("FAIL: AddReference bi loi: {}".format(ex_ref))

from Autodesk.Revit.DB import (
    Dimension, DimensionType, Line, ReferenceArray,
    FilteredElementCollector, BuiltInParameter, ViewType
)
from Autodesk.Revit.UI import TaskDialog, TaskDialogCommonButtons, TaskDialogResult
from Autodesk.Revit.UI.Selection import ObjectType, ISelectionFilter
from Autodesk.Revit.Exceptions import OperationCanceledException
from pyrevit import revit, forms, script
from pyrevit.forms import WPFWindow

FEET_TO_MM = 304.8
MM_TO_FEET = 1.0 / FEET_TO_MM

doc = revit.doc
uidoc = revit.uidoc
log("PASS: Imports Revit API & pyrevit OK. Doc: {}".format(getattr(doc, 'Title', 'None')))

# ---------------------------------------------------------------------------
# 3. BO LOC & HAM XU LY DIMENSION
# ---------------------------------------------------------------------------
class DimSelectionFilter(ISelectionFilter):
    def AllowElement(self, element):
        return isinstance(element, Dimension)

    def AllowReference(self, reference, position):
        return False


def get_preselected_dims():
    try:
        sel_ids = uidoc.Selection.GetElementIds()
        dims = []
        for eid in sel_ids:
            elem = doc.GetElement(eid)
            if isinstance(elem, Dimension):
                dims.append(elem)
        return dims
    except Exception as ex_sel:
        log("WARN: get_preselected_dims gap loi: {}".format(ex_sel))
        return []


def flip_single_dimension(doc, dim):
    """Recreate dimension with reversed line vector to flip witness lines 180°."""
    old_id = getattr(dim, 'Id', None)
    try:
        curve = dim.Curve
        if not isinstance(curve, Line):
            log("WARN: Dim Id {} curve khong phai Line (type={})".format(old_id, type(curve)))
            return dim

        # Xu ly curve: trong Revit API, dim.Curve thuong la Unbound Line
        if curve.IsBound:
            p1 = curve.GetEndPoint(0)
            p2 = curve.GetEndPoint(1)
            new_line = Line.CreateBound(p2, p1)
            log("INFO: Dim Id {} curve la Bound Line. Dao chieu p2->p1.".format(old_id))
        else:
            origin = curve.Origin
            direction = curve.Direction
            # Tao bound line theo huong nguoc lai (-direction), giu nguyen tam origin
            span = 10.0 # feet
            p_start = origin + direction * span
            p_end = origin - direction * span
            new_line = Line.CreateBound(p_start, p_end)
            log("INFO: Dim Id {} curve la Unbound Line. Tao Bound Line dao chieu (-Dir).".format(old_id))

        ref_arr = ReferenceArray()
        for ref in dim.References:
            ref_arr.Append(ref)

        dim_type = dim.DimensionType
        view = doc.GetElement(dim.OwnerViewId)

        seg_info = []
        if dim.NumberOfSegments > 1:
            for seg in dim.Segments:
                seg_info.append({
                    'override': seg.ValueOverride,
                    'prefix': seg.Prefix,
                    'suffix': seg.Suffix,
                    'above': seg.Above,
                    'below': seg.Below
                })
        else:
            seg_info.append({
                'override': dim.ValueOverride,
                'prefix': dim.Prefix,
                'suffix': dim.Suffix,
                'above': dim.Above,
                'below': dim.Below
            })

        # Thu tao NewDimension voi new_line
        new_dim = None
        try:
            new_dim = doc.Create.NewDimension(view, new_line, ref_arr, dim_type)
        except Exception as ex_bound:
            log("WARN: Tao voi Bound Line loi: {}. Thu dung Unbound Line dao chieu...".format(ex_bound))
            unbound_rev = Line.CreateUnbound(curve.Origin, -curve.Direction)
            new_dim = doc.Create.NewDimension(view, unbound_rev, ref_arr, dim_type)

        if not new_dim:
            log("FAIL: NewDimension tra ve None cho Dim Id {}".format(old_id))
            return dim

        if dim.NumberOfSegments > 1 and new_dim.NumberOfSegments == len(seg_info):
            rev_seg_info = list(reversed(seg_info))
            for i, seg in enumerate(new_dim.Segments):
                info = rev_seg_info[i]
                if info.get('override'): seg.ValueOverride = info['override']
                if info.get('prefix'): seg.Prefix = info['prefix']
                if info.get('suffix'): seg.Suffix = info['suffix']
                if info.get('above'): seg.Above = info['above']
                if info.get('below'): seg.Below = info['below']
        elif dim.NumberOfSegments <= 1 and len(seg_info) == 1:
            info = seg_info[0]
            if info.get('override'): new_dim.ValueOverride = info['override']
            if info.get('prefix'): new_dim.Prefix = info['prefix']
            if info.get('suffix'): new_dim.Suffix = info['suffix']
            if info.get('above'): new_dim.Above = info['above']
            if info.get('below'): new_dim.Below = info['below']

        doc.Delete(old_id)
        log("PASS: Da lat thanh cong Dim Id {} -> Dim moi Id {}".format(old_id, new_dim.Id))
        return new_dim
    except Exception as ex_flip:
        log("FAIL: Loi khi lat dim {}: {}".format(old_id, traceback.format_exc()))
        return dim


def get_or_create_fixed_dim_type(doc, orig_type, length_mm=6.0):
    """Ensure DimensionType uses Witness Line Control = Fixed to Dimension Line (1)."""
    orig_name = getattr(orig_type, 'Name', '')
    if not orig_name:
        p = orig_type.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
        if p and p.HasValue:
            orig_name = p.AsString()

    p_ctrl = orig_type.get_Parameter(BuiltInParameter.DIM_WITNS_LINE_CNTRL)
    if p_ctrl and p_ctrl.AsInteger() == 1:
        p_len = orig_type.get_Parameter(BuiltInParameter.DIM_WITNS_LINE_EXTENSION_BELOW)
        if p_len and not p_len.IsReadOnly:
            p_len.Set(length_mm * MM_TO_FEET)
        return orig_type

    target_name = "{} - Fixed {:.0f}mm".format(orig_name, length_mm)

    collector = FilteredElementCollector(doc).OfClass(DimensionType).ToElements()
    for dt in collector:
        name = getattr(dt, 'Name', '')
        if not name:
            p = dt.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
            if p and p.HasValue:
                name = p.AsString()
        if name == target_name:
            return dt

    try:
        new_type = orig_type.Duplicate(target_name)
        p_c = new_type.get_Parameter(BuiltInParameter.DIM_WITNS_LINE_CNTRL)
        if p_c and not p_c.IsReadOnly:
            p_c.Set(1)
        p_l = new_type.get_Parameter(BuiltInParameter.DIM_WITNS_LINE_EXTENSION_BELOW)
        if p_l and not p_l.IsReadOnly:
            p_l.Set(length_mm * MM_TO_FEET)
        return new_type
    except Exception:
        try:
            if p_ctrl and not p_ctrl.IsReadOnly:
                p_ctrl.Set(1)
            p_len = orig_type.get_Parameter(BuiltInParameter.DIM_WITNS_LINE_EXTENSION_BELOW)
            if p_len and not p_len.IsReadOnly:
                p_len.Set(length_mm * MM_TO_FEET)
        except Exception:
            pass
        return orig_type


def process_dimensions(doc, dim_list, mode, length_mm=6.0):
    count = 0
    for dim in dim_list:
        if not dim or not dim.IsValidObject:
            continue
        cur_dim = dim
        if mode in ['flip_only', 'both']:
            cur_dim = flip_single_dimension(doc, cur_dim)

        if mode in ['fixed_only', 'both'] and cur_dim and cur_dim.IsValidObject:
            try:
                fixed_type = get_or_create_fixed_dim_type(doc, cur_dim.DimensionType, length_mm)
                if fixed_type:
                    cur_dim.ChangeTypeId(fixed_type.Id)
            except Exception:
                pass
        count += 1
    return count


# ---------------------------------------------------------------------------
# 4. GIAO DIEN WPF WINDOW
# ---------------------------------------------------------------------------
class FlipDimWindow(WPFWindow):
    def __init__(self, xaml_source, literal_string=True, preselected_dims=None):
        log("FlipDimWindow: Dang khoi tao base WPFWindow...")
        WPFWindow.__init__(self, xaml_source, literal_string=literal_string)
        log("FlipDimWindow: Base WPFWindow khoi tao thanh cong.")

        self.action = None
        self.mode = 'both'
        self.witness_length = 6.0
        self.loop_pick = False
        self.preselected_dims = preselected_dims if preselected_dims else []

        try:
            config = script.get_config()
            self.txtWitnessLength.Text = str(config.get_option("witness_length", 6.0))

            saved_mode = config.get_option("flip_mode", "both")
            if saved_mode == "fixed_only":
                self.rbFixedOnly.IsChecked = True
            elif saved_mode == "flip_only":
                self.rbFlipOnly.IsChecked = True
            else:
                self.rbBoth.IsChecked = True

            self.chkLoop.IsChecked = bool(config.get_option("loop_pick", False))
        except Exception as ex_cfg:
            log("WARN: Loi doc config: {}".format(ex_cfg))

        sel_count = len(self.preselected_dims)
        log("FlipDimWindow: So luong preselected: {}".format(sel_count))
        if sel_count > 0:
            self.lblSelectionInfo.Text = u"Đang chọn sẵn: {} đường Dim (Sẵn sàng thực hiện)".format(sel_count)
            self.btnApply.IsEnabled = True
            self.btnApply.Content = u"THỰC HIỆN CHO {} DIM ĐANG CHỌN".format(sel_count)
            self.btnApply.Opacity = 1.0
        else:
            self.lblSelectionInfo.Text = u"Chưa chọn Dim nào (Bấm Quét Chọn bên dưới)"
            self.btnApply.IsEnabled = False
            self.btnApply.Content = u"THỰC HIỆN CHO DIM ĐANG CHỌN (Chưa chọn)"
            self.btnApply.Opacity = 0.5

        self.btnApply.Click += self._on_apply
        self.btnPick.Click += self._on_pick
        self.btnClose.Click += self._on_close
        log("FlipDimWindow: Dang ky Event Handlers thanh cong.")

    def _read_inputs(self):
        if self.rbFixedOnly.IsChecked:
            self.mode = 'fixed_only'
        elif self.rbFlipOnly.IsChecked:
            self.mode = 'flip_only'
        else:
            self.mode = 'both'

        try:
            self.witness_length = float(self.txtWitnessLength.Text)
        except ValueError:
            self.witness_length = 6.0

        self.loop_pick = bool(self.chkLoop.IsChecked)

        try:
            config = script.get_config()
            config.set_option("flip_mode", self.mode)
            config.set_option("witness_length", self.witness_length)
            config.set_option("loop_pick", self.loop_pick)
            script.save_config()
        except Exception:
            pass

    def _on_apply(self, sender, e):
        self._read_inputs()
        self.action = 'APPLY_PRESELECTED'
        self.Close()

    def _on_pick(self, sender, e):
        self._read_inputs()
        self.action = 'PICK_OBJECTS'
        self.Close()

    def _on_close(self, sender, e):
        self.action = 'CLOSE'
        self.Close()


# ---------------------------------------------------------------------------
# 5. CHE DO CHUAN DOAN (SELF-TEST KHI GIU SHIFT)
# ---------------------------------------------------------------------------
def run_diagnostic_self_test(xaml_path, preselected_dims):
    log("DIAGNOSTIC: Bat dau Self-Test...")
    active_view = doc.ActiveView
    report = []
    report.append(u"1. Revit Version: {}".format(revit.doc.Application.VersionName))
    report.append(u"2. Document: {}".format(doc.Title))
    report.append(u"3. Active View: {} ({})".format(active_view.Name, active_view.ViewType))
    report.append(u"4. So luong Dim pre-selected: {}".format(len(preselected_dims)))
    report.append(u"5. File ui.xaml ton tai: {}".format(os.path.exists(xaml_path)))
    if os.path.exists(xaml_path):
        report.append(u"   Size ui.xaml: {} bytes".format(os.path.getsize(xaml_path)))

    all_dims = FilteredElementCollector(doc, active_view.Id).OfClass(Dimension).ToElements()
    report.append(u"6. Tong so Dimension trong View hien tai: {}".format(len(all_dims)))

    msg = u"\n".join(report)
    log("DIAGNOSTIC REPORT:\n" + msg)
    TaskDialog.Show("HT Tool - Flip Dim Chẩn Đoán", msg)


# ---------------------------------------------------------------------------
# 6. HAM MAIN EXECUTION
# ---------------------------------------------------------------------------
def main():
    try:
        xaml_path = os.path.join(os.path.dirname(__file__), "ui.xaml")
        log("MAIN: Duong dan ui.xaml: {}".format(xaml_path))

        if not os.path.exists(xaml_path):
            log("FAIL: Khong tim thay file ui.xaml!")
            TaskDialog.Show("Flip Dim - Lỗi", u"Không tìm thấy file ui.xaml tại:\n" + xaml_path)
            return

        preselected_dims = get_preselected_dims()
        log("MAIN: Preselected dims count = {}".format(len(preselected_dims)))

        # Kiem tra Shift key de chay Self-Test neu can
        try:
            from pyrevit.framework import Input
            if Input.Keyboard.IsKeyDown(Input.Key.LeftShift) or Input.Keyboard.IsKeyDown(Input.Key.RightShift):
                run_diagnostic_self_test(xaml_path, preselected_dims)
                return
        except Exception as ex_shift:
            log("WARN: check_shift loi: {}".format(ex_shift))

        # Doc noi dung XAML bang UTF-8
        with codecs.open(xaml_path, 'r', 'utf-8') as f:
            xaml_str = f.read()
        log("MAIN: Doc xaml_str thanh cong (length = {} chars)".format(len(xaml_str)))

        # Khoi tao va mo WPF Window
        mode = 'both'
        witness_length = 6.0
        loop_pick = False
        user_action = None

        try:
            log("MAIN: Dang goi FlipDimWindow...")
            win = FlipDimWindow(xaml_str, literal_string=True, preselected_dims=preselected_dims)
            log("MAIN: Goi win.ShowDialog()...")
            win.ShowDialog()
            log("MAIN: win.ShowDialog() da dong. Action = {}".format(win.action))

            user_action = win.action
            mode = win.mode
            witness_length = win.witness_length
            loop_pick = win.loop_pick

        except Exception as ex_wpf:
            err_details = traceback.format_exc()
            log("CRITICAL ERROR IN WPF: {}".format(err_details))
            TaskDialog.Show("Flip Dim - Lỗi Giao Diện WPF",
                            u"Phát hiện lỗi nạp WPF Window:\n{}\n\nĐang tự động chuyển sang Giao diện Dự phòng nhẹ...".format(ex_wpf))

            # FALLBACK SANG PYREVIT COMMANDSWITCH (KHONG BAO GIO BI TRANG)
            ops = [
                u"[3] Siêu tốc: Vừa lật vừa cắt cố định 6mm (Khuyên dùng)",
                u"[1] Chỉ lật hướng chân Dim (Flip 180°)",
                u"[2] Chỉ cắt chân Dim cố định (Fixed 6mm)"
            ]
            sel_op = forms.CommandSwitchWindow.show(ops, message=u"Chọn chế độ xử lý Dimension:")
            if not sel_op:
                log("MAIN: Nguoi dung huy Fallback menu.")
                return

            if "[1]" in sel_op:
                mode = 'flip_only'
            elif "[2]" in sel_op:
                mode = 'fixed_only'
            else:
                mode = 'both'

            witness_length = 6.0
            loop_pick = False
            user_action = 'APPLY_PRESELECTED' if preselected_dims else 'PICK_OBJECTS'
            log("MAIN: Fallback option = {}, user_action = {}".format(mode, user_action))

        # XU LY HANH DONG CUA NGUOI DUNG
        if user_action == 'APPLY_PRESELECTED':
            if preselected_dims:
                log("MAIN: Dang chay transaction cho preselected dims...")
                with revit.Transaction("Flip & Fix Dimension"):
                    cnt = process_dimensions(doc, preselected_dims, mode, witness_length)
                log("MAIN: Hoan thanh transaction. So luong = {}".format(cnt))
                TaskDialog.Show("HT Tool - Flip Dim", u"✔ Đã xử lý thành công {} đường Dim!".format(cnt))

        elif user_action == 'PICK_OBJECTS':
            total_processed = 0
            while True:
                log("MAIN: Revit bat dau PickObjects tren man hinh...")
                try:
                    refs = uidoc.Selection.PickObjects(
                        ObjectType.Element,
                        DimSelectionFilter(),
                        "Quét chọn các đường Dimension cần xử lý (Bấm Finish trên thanh Options Bar khi chọn xong):"
                    )
                    picked_dims = [doc.GetElement(r.ElementId) for r in refs if doc.GetElement(r.ElementId)]
                    log("MAIN: Da pick {} elements.".format(len(picked_dims)))
                except OperationCanceledException:
                    log("MAIN: Nguoi dung bam ESC hoac Cancel.")
                    break
                except Exception as ex_pick:
                    log("WARN: Pick gap loi: {}".format(ex_pick))
                    break

                if not picked_dims:
                    break

                with revit.Transaction("Flip & Fix Dimension"):
                    cnt = process_dimensions(doc, picked_dims, mode, witness_length)
                total_processed += cnt
                log("MAIN: Da xu ly {} dims trong dot nay. Tong = {}".format(cnt, total_processed))

                if not loop_pick:
                    break

            if total_processed > 0:
                TaskDialog.Show("HT Tool - Flip Dim", u"✔ Đã xử lý thành công tổng cộng {} đường Dim!".format(total_processed))

        log("FINISH: main() da ket thuc binh thuong.")

    except Exception as ex_global:
        err_msg = traceback.format_exc()
        log("FATAL ERROR: {}".format(err_msg))
        TaskDialog.Show("Flip Dim - Lỗi Hệ Thống", u"Gặp lỗi chưa bắt được:\n" + err_msg)


if __name__ == '__main__':
    main()
