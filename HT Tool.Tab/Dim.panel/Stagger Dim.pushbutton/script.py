# -*- coding: utf-8 -*-
"""
Stagger Dim (HT Tool - Dim.panel)
Tự động đẩy so le (offset xuống phía dưới đường Dim) các con số bị chồng chữ
trong chuỗi Dimension liên tục, mặc định bắt đầu từ số thứ 2 (2, 4, 6, 8...).

- Click thường (1-Click): Thực thi ngay cho các Dimension đang chọn sẵn, hoặc
  cho phép quét chọn chuỗi Dimension rồi thực thi theo cấu hình đã lưu.
- Shift + Click: Mở bảng cấu hình chọn chế độ (Xen kẽ 2-4-6 / Xen kẽ 1-3-5 /
  Auto-Overlap / Reset), khoảng cách Offset trên giấy và tắt/bật Leader.
"""

__title__ = "Stagger\nDim"
__author__ = "Hai To"

import os
import math
import codecs
import traceback

import clr
clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")
clr.AddReference("PresentationCore")
clr.AddReference("PresentationFramework")

from Autodesk.Revit.DB import (
    Dimension, Line, XYZ, BuiltInParameter, Transaction
)
from Autodesk.Revit.UI import TaskDialog
from Autodesk.Revit.UI.Selection import ObjectType, ISelectionFilter
from Autodesk.Revit.Exceptions import OperationCanceledException
from pyrevit import revit, forms, script

# --- Safeguard pyRevit v7.0 contrast engine on unpatched workstations (GEMINI.md Lesson 10) ---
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

FEET_TO_MM = 304.8
MM_TO_FEET = 1.0 / FEET_TO_MM


class DimSelectionFilter(ISelectionFilter):
    def AllowElement(self, element):
        return isinstance(element, Dimension)

    def AllowReference(self, reference, position):
        return False


def get_preselected_dims(doc, uidoc):
    dims = []
    try:
        for eid in uidoc.Selection.GetElementIds():
            el = doc.GetElement(eid)
            if isinstance(el, Dimension) and el.IsValidObject:
                dims.append(el)
    except Exception:
        pass
    return dims


def load_settings():
    cfg = script.get_config()
    return {
        "mode": cfg.get_option("stagger_mode", "alternate_even"),
        "offset_mode": cfg.get_option("offset_mode", "auto"),
        "custom_offset_mm": float(cfg.get_option("custom_offset_mm", 3.5)),
        "extra_gap_mm": float(cfg.get_option("extra_gap_mm", 0.5)),
        "disable_leader": bool(cfg.get_option("disable_leader", True)),
    }


def save_settings(settings):
    try:
        cfg = script.get_config()
        cfg.set_option("stagger_mode", settings["mode"])
        cfg.set_option("offset_mode", settings["offset_mode"])
        cfg.set_option("custom_offset_mm", float(settings["custom_offset_mm"]))
        cfg.set_option("extra_gap_mm", float(settings["extra_gap_mm"]))
        cfg.set_option("disable_leader", bool(settings["disable_leader"]))
        script.save_config()
    except Exception:
        pass


def get_dim_text_metrics_paper_ft(dim):
    """Đọc Text Size, Text Offset và Width Factor (theo đơn vị giấy feet) từ DimensionType."""
    text_size_ft = 2.5 * MM_TO_FEET
    text_dist_ft = 1.0 * MM_TO_FEET
    width_factor = 0.85
    try:
        dt = dim.DimensionType
        if dt:
            p_sz = dt.get_Parameter(BuiltInParameter.TEXT_SIZE)
            if p_sz and p_sz.HasValue and p_sz.AsDouble() > 0:
                text_size_ft = p_sz.AsDouble()
            p_dt = dt.get_Parameter(BuiltInParameter.TEXT_DIST_TO_LINE)
            if p_dt and p_dt.HasValue:
                text_dist_ft = p_dt.AsDouble()
            p_wf = dt.get_Parameter(BuiltInParameter.TEXT_WIDTH_SCALE)
            if p_wf and p_wf.HasValue and p_wf.AsDouble() > 0:
                width_factor = p_wf.AsDouble()
    except Exception:
        pass
    return text_size_ft, text_dist_ft, width_factor


def get_reading_axes(dim, view):
    """
    Trả về (u_read, n_up_fallback) chuẩn hóa theo góc đọc bản vẽ kỹ thuật (-90 deg, +90 deg]
    (GEMINI.md Lesson 9):
    - Dim ngang / nghiêng: u_read hướng Trái -> Phải, n_up_fallback hướng lên trên.
    - Dim đứng: u_read hướng Dưới -> Lên, n_up_fallback hướng sang trái (phía trên khi xoay 90°).
    """
    curve = dim.Curve
    if not isinstance(curve, Line):
        return None, None

    v_right = view.RightDirection.Normalize()
    v_up = view.UpDirection.Normalize()
    v_dir = view.ViewDirection.Normalize()

    # Chiếu direction của đường dim vào mặt phẳng View
    raw_dir = curve.Direction
    u_r = raw_dir.DotProduct(v_right)
    u_u = raw_dir.DotProduct(v_up)
    proj_len = math.hypot(u_r, u_u)
    if proj_len < 1e-9:
        return None, None

    u_read = (v_right * (u_r / proj_len) + v_up * (u_u / proj_len)).Normalize()
    ang = math.atan2(u_read.DotProduct(v_up), u_read.DotProduct(v_right))

    # Chuẩn hóa góc đọc về (-pi/2, +pi/2]
    if ang > (math.pi / 2.0 + 1e-4) or ang <= (-math.pi / 2.0 + 1e-4):
        u_read = u_read.Negate()

    # Pháp tuyến trong mặt phẳng View hướng "trên / trái" (chuẩn đọc của Revit)
    n_up_fallback = v_dir.CrossProduct(u_read)
    if n_up_fallback.GetLength() < 1e-9:
        n_up_fallback = v_up
    else:
        n_up_fallback = n_up_fallback.Normalize()
        # Với dim gần ngang (cos >= 0.05), ưu tiên hướng lên (+v_up); với dim đứng, ưu tiên hướng trái (-v_right)
        if abs(u_read.DotProduct(v_right)) > 0.05:
            if n_up_fallback.DotProduct(v_up) < 0:
                n_up_fallback = n_up_fallback.Negate()
        else:
            if n_up_fallback.DotProduct(v_right) > 0:
                n_up_fallback = n_up_fallback.Negate()

    return u_read, n_up_fallback


def disable_dim_leader_if_requested(dim, disable_leader):
    if not disable_leader:
        return
    try:
        p_ldr = dim.get_Parameter(BuiltInParameter.DIM_LEADER)
        if p_ldr and not p_ldr.IsReadOnly:
            p_ldr.Set(0)
    except Exception:
        pass


def stagger_single_dimension(doc, dim, settings):
    """
    Xử lý 1 chuỗi Dimension nhiều đoạn theo cấu hình:
    - mode == 'reset': Trả toàn bộ đoạn về vị trí mặc định.
    - mode == 'alternate_even': Giữ đoạn 1, 3, 5... ở trên; đẩy đoạn 2, 4, 6... xuống dưới.
    - mode == 'alternate_odd': Đẩy đoạn 1, 3, 5... xuống dưới; giữ đoạn 2, 4, 6... ở trên.
    - mode == 'auto_overlap': Tự động phát hiện đoạn bị chồng chữ và chỉ đẩy đoạn bị chồng xuống dưới.
    """
    if not dim or not dim.IsValidObject:
        return 0, 0

    try:
        num_segs = dim.NumberOfSegments
    except Exception:
        return 0, 0

    if num_segs < 2:
        return 0, 0

    view = doc.GetElement(dim.OwnerViewId)
    if not view:
        return 0, 0

    u_read, n_up_fallback = get_reading_axes(dim, view)
    if u_read is None:
        return 0, 0

    # Thu thập và sắp xếp các DimensionSegment tăng dần từ Trái->Phải (hoặc Dưới->Lên)
    seg_list = []
    for seg in dim.Segments:
        try:
            org = seg.Origin
            if org is None:
                continue
            u_coord = org.DotProduct(u_read)
            seg_list.append((u_coord, seg))
        except Exception:
            continue

    if len(seg_list) < 2:
        return 0, 0

    seg_list.sort(key=lambda item: item[0])
    sorted_segs = [item[1] for item in seg_list]
    sorted_u = [item[0] for item in seg_list]

    mode = settings.get("mode", "alternate_even")

    # Bước 1: Reset toàn bộ các đoạn về vị trí chuẩn trước để đo chính xác hướng chữ mặc định của Revit
    for seg in sorted_segs:
        try:
            if seg.IsTextPositionAdjustable():
                seg.ResetTextPosition()
        except Exception:
            pass

    if mode == "reset":
        return 1, len(sorted_segs)

    # Regenerate nhẹ để Revit cập nhật lại seg.TextPosition mặc định sau khi ResetTextPosition()
    doc.Regenerate()

    # Tắt Leader nếu được chọn (để chữ nằm sát dưới đường dim gọn sạch như Hình 2)
    disable_dim_leader_if_requested(dim, settings.get("disable_leader", True))

    view_scale = float(getattr(view, "Scale", 1) or 1)
    text_size_paper_ft, text_dist_paper_ft, width_factor = get_dim_text_metrics_paper_ft(dim)

    # Đo trực tiếp vector mặc định (TextPosition - Origin) chiếu lên pháp tuyến n_up_fallback
    measured_d_up = None
    dir_up = n_up_fallback
    for seg in sorted_segs:
        try:
            p_def = seg.TextPosition
            p_org = seg.Origin
            if p_def is not None and p_org is not None:
                v_diff = p_def - p_org
                proj_n = v_diff.DotProduct(n_up_fallback)
                if abs(proj_n) > 1e-4:
                    if proj_n < 0:
                        dir_up = n_up_fallback.Negate()
                        measured_d_up = abs(proj_n)
                    else:
                        dir_up = n_up_fallback
                        measured_d_up = proj_n
                    break
        except Exception:
            continue

    dir_down = dir_up.Negate()

    # Tính khoảng cách dịch từ đường Dim (seg.Origin) xuống CHÂN DƯỚI của chữ (seg.TextPosition)
    # Lưu ý quan trọng Revit API (GEMINI.md Lesson 26):
    #   seg.TextPosition là điểm ĐÁY-GIỮA (Baseline) của chữ, KHÔNG PHẢI tâm chữ!
    #   Ở mặc định: chân chữ ở +TextDist, thân chữ cao TextSize vươn lên đến +(TextDist + TextSize).
    #   Do đó để ĐỈNH chữ nằm cách phía dưới đường Dim khoảng (TextDist + extra_gap),
    #   thì CHÂN chữ (seg.TextPosition) phải đặt tại -(TextSize + TextDist + extra_gap).
    offset_mode = settings.get("offset_mode", "auto")
    extra_gap_ft = float(settings.get("extra_gap_mm", 0.5)) * MM_TO_FEET * view_scale
    text_height_model_ft = text_size_paper_ft * view_scale

    if offset_mode == "custom":
        # Người dùng nhập khoảng hở từ đường dim xuống ĐỈNH chữ hoặc tổng offset đáy chữ
        custom_paper_ft = max(0.5, float(settings.get("custom_offset_mm", 3.5))) * MM_TO_FEET
        down_dist_ft = custom_paper_ft * view_scale
    else:
        base_dist_ft = measured_d_up if (measured_d_up is not None and measured_d_up > 1e-4) else (text_dist_paper_ft * view_scale)
        down_dist_ft = text_height_model_ft + base_dist_ft + extra_gap_ft

    # Bước 2: Xác định tập các chỉ số đoạn cần đẩy xuống dưới
    indices_to_drop = set()

    if mode == "alternate_even":
        # Bắt đầu từ con số dim thứ 2: index 1, 3, 5, 7...
        for idx in range(1, len(sorted_segs), 2):
            indices_to_drop.add(idx)

    elif mode == "alternate_odd":
        # Bắt đầu từ con số dim thứ 1: index 0, 2, 4, 6...
        for idx in range(0, len(sorted_segs), 2):
            indices_to_drop.add(idx)

    elif mode == "auto_overlap":
        # Ước lượng bề rộng chữ thực tế của từng đoạn trên mô hình (feet)
        char_w_ft = text_size_paper_ft * 0.68 * width_factor * view_scale
        pad_ft = 0.6 * text_size_paper_ft * view_scale

        def est_text_half_width(seg):
            txt = ""
            try:
                txt = seg.ValueOverride or seg.ValueString or ""
            except Exception:
                txt = ""
            if not txt:
                txt = "000"
            return 0.5 * (len(txt) * char_w_ft + pad_ft)

        half_widths = [est_text_half_width(s) for s in sorted_segs]
        # Theo dõi mép phải của chữ gần nhất trên từng tầng (row 0 = trên, row 1 = dưới)
        last_right_top = sorted_u[0] + half_widths[0]
        last_right_bot = -1e18

        for idx in range(1, len(sorted_segs)):
            u_c = sorted_u[idx]
            hw = half_widths[idx]
            left_edge = u_c - hw
            right_edge = u_c + hw

            if left_edge < last_right_top:
                # Chồng lên chữ gần nhất ở hàng trên -> đẩy xuống hàng dưới
                indices_to_drop.add(idx)
                last_right_bot = max(last_right_bot, right_edge)
            else:
                # Không chồng ở hàng trên -> giữ ở hàng trên
                last_right_top = max(last_right_top, right_edge)

    # Bước 3: Áp dụng vị trí TextPosition mới cho các đoạn cần đẩy xuống dưới
    moved_segs = 0
    for idx in sorted(indices_to_drop):
        seg = sorted_segs[idx]
        try:
            if not seg.IsTextPositionAdjustable():
                continue
            p_org = seg.Origin
            if p_org is None:
                continue
            new_pos = p_org + dir_down * down_dist_ft
            seg.TextPosition = new_pos
            moved_segs += 1
        except Exception:
            continue

    return 1, moved_segs


class StaggerDimSettingsWindow(forms.WPFWindow):
    def __init__(self, xaml_str, settings, preselected_count):
        forms.WPFWindow.__init__(self, xaml_str, literal_string=True)
        self.action = "CANCEL"
        self.settings = dict(settings)

        if preselected_count > 0:
            self.lblSelectionInfo.Text = u"Đang chọn sẵn {} chuỗi Dimension • Lưu & Thực hiện ngay".format(preselected_count)
        else:
            self.lblSelectionInfo.Text = u"Chưa chọn sẵn Dim • Bấm 'Lưu & Thực Hiện' để quét chọn trên View"

        mode = settings.get("mode", "alternate_even")
        if mode == "alternate_odd":
            self.rbAlternateOdd.IsChecked = True
        elif mode == "auto_overlap":
            self.rbAutoOverlap.IsChecked = True
        elif mode == "reset":
            self.rbReset.IsChecked = True
        else:
            self.rbAlternateEven.IsChecked = True

        if settings.get("offset_mode", "auto") == "custom":
            self.rbOffsetCustom.IsChecked = True
        else:
            self.rbOffsetAuto.IsChecked = True

        self.txtCustomOffsetMm.Text = str(settings.get("custom_offset_mm", 3.5))
        self.txtExtraGapMm.Text = str(settings.get("extra_gap_mm", 0.5))
        self.chkDisableLeader.IsChecked = bool(settings.get("disable_leader", True))

        self.btnSaveOnly.Click += self._on_save_only
        self.btnRun.Click += self._on_run
        self.btnCancel.Click += self._on_cancel

    def _collect_settings(self):
        if self.rbAlternateOdd.IsChecked:
            mode = "alternate_odd"
        elif self.rbAutoOverlap.IsChecked:
            mode = "auto_overlap"
        elif self.rbReset.IsChecked:
            mode = "reset"
        else:
            mode = "alternate_even"

        offset_mode = "custom" if self.rbOffsetCustom.IsChecked else "auto"

        try:
            custom_mm = float(self.txtCustomOffsetMm.Text.strip().replace(",", "."))
        except Exception:
            custom_mm = 3.5

        try:
            extra_mm = float(self.txtExtraGapMm.Text.strip().replace(",", "."))
        except Exception:
            extra_mm = 0.5

        self.settings = {
            "mode": mode,
            "offset_mode": offset_mode,
            "custom_offset_mm": custom_mm,
            "extra_gap_mm": extra_mm,
            "disable_leader": bool(self.chkDisableLeader.IsChecked),
        }
        save_settings(self.settings)

    def _on_save_only(self, sender, e):
        self._collect_settings()
        self.action = "SAVE_ONLY"
        self.Close()

    def _on_run(self, sender, e):
        self._collect_settings()
        self.action = "RUN"
        self.Close()

    def _on_cancel(self, sender, e):
        self.action = "CANCEL"
        self.Close()


def is_shift_pressed():
    try:
        from System.Windows.Input import Keyboard, Key
        return Keyboard.IsKeyDown(Key.LeftShift) or Keyboard.IsKeyDown(Key.RightShift)
    except Exception:
        return False


def main():
    try:
        doc = revit.doc
        uidoc = revit.uidoc
        if not doc or not uidoc:
            return

        settings = load_settings()
        target_dims = get_preselected_dims(doc, uidoc)

        # Giữ Shift + Click -> mở hộp thoại WPF cấu hình
        if is_shift_pressed():
            ui_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui.xaml")
            with codecs.open(ui_path, "r", "utf-8-sig") as f:
                xaml_str = f.read().strip()
            if xaml_str.startswith(u"\ufeff"):
                xaml_str = xaml_str[1:]

            win = StaggerDimSettingsWindow(xaml_str, settings, len(target_dims))
            win.ShowDialog()
            if win.action != "RUN":
                return
            settings = win.settings

        # Nếu chưa chọn sẵn Dimension -> cho phép quét/pick trực tiếp trên màn hình Revit
        if not target_dims:
            try:
                refs = uidoc.Selection.PickObjects(
                    ObjectType.Element,
                    DimSelectionFilter(),
                    "Chọn các chuỗi Dimension cần xếp so le chữ (Bấm Finish khi chọn xong):"
                )
                for r in refs:
                    el = doc.GetElement(r.ElementId)
                    if isinstance(el, Dimension) and el.IsValidObject:
                        target_dims.append(el)
            except OperationCanceledException:
                return

        if not target_dims:
            return

        # Lọc các chuỗi có từ 2 đoạn trở lên
        multi_dims = []
        for d in target_dims:
            try:
                if d.NumberOfSegments >= 2:
                    multi_dims.append(d)
            except Exception:
                pass

        if not multi_dims:
            TaskDialog.Show("Stagger Dim", u"Vui lòng chọn chuỗi Dimension liên tục có từ 2 đoạn trở lên.")
            return

        tx_name = "Stagger Dimension Text ({})".format(settings.get("mode", "alternate_even"))
        t = Transaction(doc, tx_name)
        total_dims = 0
        total_segs = 0
        try:
            t.Start()
            for d in multi_dims:
                d_cnt, s_cnt = stagger_single_dimension(doc, d, settings)
                total_dims += d_cnt
                total_segs += s_cnt
            # GEMINI.md Lesson 7: Luôn gọi doc.Regenerate() trước t.Commit()
            doc.Regenerate()
            t.Commit()
        except Exception as tx_err:
            if t.HasStarted() and not t.HasEnded():
                t.RollBack()
            raise tx_err

        try:
            uidoc.RefreshActiveView()
        except Exception:
            pass

    except Exception as ex:
        TaskDialog.Show("Stagger Dim - Lỗi", u"{}\n\n{}".format(ex, traceback.format_exc()))


if __name__ == "__main__":
    main()
