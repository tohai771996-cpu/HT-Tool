# -*- coding: utf-8 -*-
__title__ = "Change Scale"
__doc__ = """Đổi tỷ lệ bản vẽ mà vẫn giữ nguyên vị trí, khoảng cách của Dimension, Text Note và Tag theo mép cấu kiện bê tông trên giấy in.
- Khóa vị trí Text Note đi kèm trực tiếp theo đường Dim tương ứng.
- Giữ nguyên 100% các Dim, Text và Tag nội bộ bên trong thân panel."""

from pyrevit import revit, DB, UI, forms, script
from System.Collections.Generic import List
import os
import sys
import codecs
import re
import math
import clr
clr.AddReference('PresentationFramework')
from System.Windows import Visibility

# --- Safeguard pyRevit v7.0 contrast engine on unpatched workstations (Rule 10) ---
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
    """Lấy tên Type an toàn tuyệt đối trong Revit API / IronPython (Rule 14)."""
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

def to_view_coords(xyz_pt, view_origin, x_vec, y_vec):
    """Chuyển đổi điểm XYZ 3D sang tọa độ 2D (u, v) trên mặt phẳng View."""
    vec = xyz_pt - view_origin
    u = vec.DotProduct(x_vec)
    v = vec.DotProduct(y_vec)
    return u, v

def get_host_panel_bounds(view):
    """Xác định chính xác 4 biên mép bê tông (u_min, u_max, v_min, v_max) của tấm Panel tường trong View."""
    view_origin = view.Origin
    x_vec = view.RightDirection
    y_vec = view.UpDirection

    elements_to_check = []

    # Ưu tiên 1: Nếu là Assembly View -> Lấy các phần tử Wall thuộc Assembly
    aid = getattr(view, "AssociatedAssemblyInstanceId", None)
    if aid is None:
        aid = getattr(view, "AssemblyInstanceId", DB.ElementId.InvalidElementId)

    if aid and aid != DB.ElementId.InvalidElementId:
        asm = doc.GetElement(aid)
        if asm:
            for mid in asm.GetMemberIds():
                m = doc.GetElement(mid)
                if m and isinstance(m, DB.Wall):
                    elements_to_check.append(m)
            # Nếu Assembly không có Wall -> Lấy tất cả member
            if not elements_to_check:
                for mid in asm.GetMemberIds():
                    m = doc.GetElement(mid)
                    if m:
                        elements_to_check.append(m)

    # Ưu tiên 2: Nếu không phải Assembly View -> Lấy các tường (Wall) trong View
    if not elements_to_check:
        col = DB.FilteredElementCollector(doc, view.Id).OfClass(DB.Wall).WhereElementIsNotElementType().ToElements()
        elements_to_check = list(col)

    u_min, u_max = float("inf"), float("-inf")
    v_min, v_max = float("inf"), float("-inf")

    for el in elements_to_check:
        try:
            bbox = el.get_BoundingBox(view)
            if not bbox:
                continue
            corners = [
                DB.XYZ(bbox.Min.X, bbox.Min.Y, bbox.Min.Z),
                DB.XYZ(bbox.Min.X, bbox.Min.Y, bbox.Max.Z),
                DB.XYZ(bbox.Min.X, bbox.Max.Y, bbox.Min.Z),
                DB.XYZ(bbox.Min.X, bbox.Max.Y, bbox.Max.Z),
                DB.XYZ(bbox.Max.X, bbox.Min.Y, bbox.Min.Z),
                DB.XYZ(bbox.Max.X, bbox.Min.Y, bbox.Max.Z),
                DB.XYZ(bbox.Max.X, bbox.Max.Y, bbox.Min.Z),
                DB.XYZ(bbox.Max.X, bbox.Max.Y, bbox.Max.Z)
            ]
            for pt in corners:
                # Chuyển đổi local box point sang world space qua bbox.Transform
                pt_world = bbox.Transform.OfPoint(pt)
                u, v = to_view_coords(pt_world, view_origin, x_vec, y_vec)
                if u < u_min: u_min = u
                if u > u_max: u_max = u
                if v < v_min: v_min = v
                if v > v_max: v_max = v
        except Exception:
            pass

    if math.isinf(u_min) or math.isinf(u_max):
        cb = view.CropBox
        return cb.Min.X, cb.Max.X, cb.Min.Y, cb.Max.Y

    return u_min, u_max, v_min, v_max

# --- WPF Window ---
class ChangeScaleWindow(forms.WPFWindow):
    def __init__(self, xaml_str, target_view):
        forms.WPFWindow.__init__(self, xaml_str, literal_string=True)
        self.target_view = target_view
        self.old_scale = target_view.Scale
        
        # Binding View Info
        self.lblViewName.Text = target_view.Name
        self.lblCurrentScale.Text = "1:{}".format(self.old_scale)

        # Preselect reasonable target scale
        default_idx = 3 # 1:25
        for i, item in enumerate(self.cboTargetScale.Items):
            txt = getattr(item, "Content", str(item))
            if txt == "1:25" and self.old_scale == 50:
                default_idx = i
            elif txt == "1:50" and self.old_scale == 25:
                default_idx = i
        self.cboTargetScale.SelectedIndex = default_idx

        # Events
        self.cboTargetScale.SelectionChanged += self.on_scale_selection_changed
        self.btnApply.Click += self.on_apply
        self.btnClose.Click += self.on_close

    def on_scale_selection_changed(self, sender, args):
        sel = self.cboTargetScale.SelectedItem
        if sel:
            txt = getattr(sel, "Content", str(sel))
            if "Custom" in txt:
                self.txtCustomScale.Visibility = Visibility.Visible
            else:
                self.txtCustomScale.Visibility = Visibility.Collapsed

    def get_target_scale(self):
        sel = self.cboTargetScale.SelectedItem
        if not sel:
            return None
        txt = getattr(sel, "Content", str(sel))
        if "Custom" in txt:
            try:
                val = int(self.txtCustomScale.Text.strip())
                return val if val > 0 else None
            except Exception:
                return None
        else:
            m = re.search(r'1:(\d+)', txt)
            if m:
                return int(m.group(1))
        return None

    def on_apply(self, sender, args):
        new_scale = self.get_target_scale()
        if not new_scale:
            forms.alert(u"Vui lòng chọn hoặc nhập tỷ lệ hợp lệ (số nguyên dương).", title=u"Thông báo")
            return

        if new_scale == self.old_scale:
            forms.alert(u"Tỷ lệ đích (1:{}) trùng với tỷ lệ hiện tại của View!".format(new_scale), title=u"Thông báo")
            return

        do_dim = self.chkMoveDim.IsChecked
        do_text = self.chkMoveText.IsChecked
        do_tags = self.chkMoveTags.IsChecked
        do_crop = self.chkUpdateCrop.IsChecked

        self.Close()
        execute_change_scale(self.target_view, self.old_scale, new_scale, do_dim, do_text, do_tags, do_crop)

    def on_close(self, sender, args):
        self.Close()

# --- Execution Engine ---
def execute_change_scale(view, old_scale, new_scale, do_dim, do_text, do_tags, do_crop):
    k = float(new_scale) / float(old_scale)

    view_origin = view.Origin
    x_vec = view.RightDirection
    y_vec = view.UpDirection
    z_vec = view.ViewDirection

    # Lấy 4 biên mép bê tông của panel
    bounds = get_host_panel_bounds(view)
    u_min, u_max, v_min, v_max = bounds

    dim_count = 0
    text_count = 0
    tag_count = 0

    moved_h_dims = [] # Danh sách các dim ngang bên ngoài: {'v_orig': v, 'shift_v': dv, 'shift_vec': t}
    moved_v_dims = [] # Danh sách các dim dọc bên ngoài: {'u_orig': u, 'shift_u': du, 'shift_vec': t}

    # Theo dõi bounds mở rộng cho Crop Box
    crop_u_min = u_min
    crop_u_max = u_max
    crop_v_min = v_min
    crop_v_max = v_max

    try:
        with revit.Transaction("Smart Change View Scale"):
            # --- BƯỚC 1: Đổi Tỷ lệ View (View Scale) ---
            if view.ViewTemplateId != DB.ElementId.InvalidElementId:
                try:
                    view.Scale = new_scale
                except Exception:
                    view.ViewTemplateId = DB.ElementId.InvalidElementId
                    view.Scale = new_scale
            else:
                view.Scale = new_scale

            # --- BƯỚC 2: Xử lý Dimension mép ngoài ---
            if do_dim:
                dims = DB.FilteredElementCollector(doc, view.Id).OfClass(DB.Dimension).WhereElementIsNotElementType().ToElements()
                for d in dims:
                    try:
                        if d.Pinned:
                            continue

                        dim_curve = getattr(d, "Curve", None)
                        if not dim_curve or not isinstance(dim_curve, DB.Line):
                            continue

                        line_dir = dim_curve.Direction.Normalize()
                        dim_norm = z_vec.CrossProduct(line_dir).Normalize()

                        # Lấy điểm định vị an toàn của đường Dim
                        dim_pt = getattr(d, "Origin", None)
                        if not dim_pt:
                            try:
                                dim_pt = dim_curve.Evaluate(0.0, False)
                            except Exception:
                                pass
                        if not dim_pt:
                            continue

                        u, v = to_view_coords(dim_pt, view_origin, x_vec, y_vec)

                        # BẢO TỒN NỘI BỘ: Dimension bên trong thân panel -> Giữ nguyên 100%
                        is_inside = (u_min - 0.05 <= u <= u_max + 0.05) and (v_min - 0.05 <= v <= v_max + 0.05)
                        if is_inside:
                            continue

                        is_horiz = abs(line_dir.DotProduct(x_vec)) > 0.7
                        is_vert = abs(line_dir.DotProduct(y_vec)) > 0.7

                        if is_horiz:
                            # Dim ngang: Dời theo trục Y_v ra xa mép trên hoặc mép dưới
                            dv = 0.0
                            if v > v_max:
                                # Mép trên: dời lên trên
                                dv = (v - v_max) * (k - 1.0)
                            elif v < v_min:
                                # Mép dưới: dời xuống dưới
                                dv = -(v_min - v) * (k - 1.0)

                            if abs(dv) > 1e-5:
                                t_vec = y_vec.Multiply(dv)
                                DB.ElementTransformUtils.MoveElement(doc, d.Id, t_vec)
                                dim_count += 1
                                moved_h_dims.append({
                                    'v_orig': v,
                                    'v_new': v + dv,
                                    'shift_v': dv,
                                    'shift_vec': t_vec
                                })
                                v_new = v + dv
                                if v_new < crop_v_min: crop_v_min = v_new
                                if v_new > crop_v_max: crop_v_max = v_new

                        elif is_vert:
                            # Dim dọc: Dời theo trục X_v ra xa mép trái hoặc mép phải
                            du = 0.0
                            if u > u_max:
                                # Mép phải: dời sang phải
                                du = (u - u_max) * (k - 1.0)
                            elif u < u_min:
                                # Mép trái: dời sang trái
                                du = -(u_min - u) * (k - 1.0)

                            if abs(du) > 1e-5:
                                t_vec = x_vec.Multiply(du)
                                DB.ElementTransformUtils.MoveElement(doc, d.Id, t_vec)
                                dim_count += 1
                                moved_v_dims.append({
                                    'u_orig': u,
                                    'u_new': u + du,
                                    'shift_u': du,
                                    'shift_vec': t_vec
                                })
                                u_new = u + du
                                if u_new < crop_u_min: crop_u_min = u_new
                                if u_new > crop_u_max: crop_u_max = u_new

                    except Exception:
                        pass

            # --- BƯỚC 3: Xử lý TextNote (Khóa chính xác theo đường Dim tương ứng) ---
            if do_text:
                text_notes = DB.FilteredElementCollector(doc, view.Id).OfClass(DB.TextNote).WhereElementIsNotElementType().ToElements()
                for tn in text_notes:
                    try:
                        if tn.Pinned:
                            continue
                        pt = tn.Coord
                        u, v = to_view_coords(pt, view_origin, x_vec, y_vec)

                        # A. Text bên trong thân panel (VD: 13@400 5200) -> Giữ nguyên 100%
                        is_inside = (u_min <= u <= u_max) and (v_min <= v <= v_max)
                        if is_inside:
                            continue

                        # B. Khóa Text vào Dimension tương ứng
                        # Khóa theo Dim ngang (Cùng cao độ Y trong khoảng nửa bước Dim ~0.65 ft / 200mm)
                        matched_h = None
                        best_d_v = float("inf")
                        for md in moved_h_dims:
                            diff = abs(v - md['v_orig'])
                            if diff < 0.65 and diff < best_d_v:
                                best_d_v = diff
                                matched_h = md

                        if matched_h:
                            # Text note đi theo Dim ngang: Dời Y đúng bằng độ dời của đường Dim đó!
                            # Giữ nguyên tọa độ X để text không bị văng lệch khỏi đầu dim!
                            v_shift = matched_h['shift_v']
                            t_text = y_vec.Multiply(v_shift)
                            if t_text.GetLength() > 1e-5:
                                DB.ElementTransformUtils.MoveElement(doc, tn.Id, t_text)
                                text_count += 1
                                v_new = v + v_shift
                                if v_new < crop_v_min: crop_v_min = v_new
                                if v_new > crop_v_max: crop_v_max = v_new
                            continue

                        # Khóa theo Dim dọc (Cùng trục X trong khoảng ~0.65 ft)
                        matched_v = None
                        best_d_u = float("inf")
                        for md in moved_v_dims:
                            diff = abs(u - md['u_orig'])
                            if diff < 0.65 and diff < best_d_u:
                                best_d_u = diff
                                matched_v = md

                        if matched_v:
                            # Text note đi theo Dim dọc: Dời X đúng bằng độ dời của đường Dim dọc đó!
                            u_shift = matched_v['shift_u']
                            t_text = x_vec.Multiply(u_shift)
                            if t_text.GetLength() > 1e-5:
                                DB.ElementTransformUtils.MoveElement(doc, tn.Id, t_text)
                                text_count += 1
                                u_new = u + u_shift
                                if u_new < crop_u_min: crop_u_min = u_new
                                if u_new > crop_u_max: crop_u_max = u_new
                            continue

                        # C. Text ghi chú độc lập có leader trỏ vào bê tông (không đi theo dim nào):
                        # Giữ nguyên vị trí để leader không bị lệch khỏi vị trí chỉ điểm trên bê tông!

                    except Exception:
                        pass

            # --- BƯỚC 4: Xử lý IndependentTag ngoài panel ---
            if do_tags:
                tags = DB.FilteredElementCollector(doc, view.Id).OfClass(DB.IndependentTag).WhereElementIsNotElementType().ToElements()
                for tg_elem in tags:
                    try:
                        if tg_elem.Pinned:
                            continue
                        pt = tg_elem.TagHeadPosition
                        u, v = to_view_coords(pt, view_origin, x_vec, y_vec)

                        # Tag trong thân panel -> Giữ nguyên 100%
                        is_inside = (u_min <= u <= u_max) and (v_min <= v <= v_max)
                        if is_inside:
                            continue

                        # Tag ngoài panel gióng theo Dim ngang
                        matched_h = None
                        best_d_v = float("inf")
                        for md in moved_h_dims:
                            diff = abs(v - md['v_orig'])
                            if diff < 0.65 and diff < best_d_v:
                                best_d_v = diff
                                matched_h = md

                        if matched_h:
                            v_shift = matched_h['shift_v']
                            t_tag = y_vec.Multiply(v_shift)
                            if t_tag.GetLength() > 1e-5:
                                DB.ElementTransformUtils.MoveElement(doc, tg_elem.Id, t_tag)
                                tag_count += 1
                            continue

                        # Tag ngoài panel gióng theo Dim dọc
                        matched_v = None
                        best_d_u = float("inf")
                        for md in moved_v_dims:
                            diff = abs(u - md['u_orig'])
                            if diff < 0.65 and diff < best_d_u:
                                best_d_u = diff
                                matched_v = md

                        if matched_v:
                            u_shift = matched_v['shift_u']
                            t_tag = x_vec.Multiply(u_shift)
                            if t_tag.GetLength() > 1e-5:
                                DB.ElementTransformUtils.MoveElement(doc, tg_elem.Id, t_tag)
                                tag_count += 1
                            continue

                    except Exception:
                        pass

            # --- BƯỚC 5: Cập nhật Crop Region ---
            if do_crop:
                try:
                    view.CropBoxActive = True
                    view.CropBoxVisible = True
                    # Khoảng lề an toàn 25mm trên giấy
                    margin_ft = (25.0 * new_scale) / 304.8
                    crop = view.CropBox
                    crop.Min = DB.XYZ(crop_u_min - margin_ft, crop_v_min - margin_ft, crop.Min.Z)
                    crop.Max = DB.XYZ(crop_u_max + margin_ft, crop_v_max + margin_ft, crop.Max.Z)
                    view.CropBox = crop
                except Exception:
                    pass

            # Ép Revit tái tạo các phần tử TRƯỚC KHI commit Transaction (Rule 7)
            try:
                doc.Regenerate()
            except Exception:
                pass

        # Sau khi Transaction đã commit, render lại Canvas Viewport (Rule 7)
        try:
            uidoc.RefreshActiveView()
        except Exception:
            pass

        lines = [
            u"Đã đổi tỷ lệ View thành công từ 1:{} -> 1:{}!".format(old_scale, new_scale),
            u"",
            u"• Dimension ngoài đã dời: {} chuỗi".format(dim_count),
            u"• Text Note khóa theo Dim: {} ghi chú".format(text_count),
            u"• Tag / Mác ngoài đã dời: {} đối tượng".format(tag_count),
            u"• Tất cả Dim & Text bên trong panel: Được bảo toàn 100%."
        ]
        msg = u"\n".join(lines)
        forms.alert(msg, title=u"Thành công")

    except Exception as ex:
        import traceback
        print(traceback.format_exc())
        err_msg = u"Đã xảy ra lỗi khi đổi tỷ lệ View:\n" + str(ex)
        forms.alert(err_msg, title=u"Lỗi")

# --- Main Entry Point ---
def main():
    active_view = revit.active_view
    if not active_view:
        forms.alert(u"Không tìm thấy View nào đang mở.", title=u"Lỗi")
        return

    invalid_types = [
        DB.ViewType.ThreeD,
        DB.ViewType.Schedule,
        DB.ViewType.DrawingSheet,
        DB.ViewType.SystemBrowser,
        DB.ViewType.ProjectBrowser
    ]
    if active_view.ViewType in invalid_types:
        forms.alert(
            u"Tool chỉ hỗ trợ các View 2D (Mặt đứng, Mặt bằng, Mặt cắt, View chi tiết Assembly).\nView hiện tại không hợp lệ ({})".format(str(active_view.ViewType)),
            title=u"View không hợp lệ"
        )
        return

    ext_path = get_extension_path()
    ui_path = os.path.join(os.path.dirname(__file__), "ui.xaml")

    with codecs.open(ui_path, 'r', 'utf-8-sig') as f:
        xaml_str = f.read()
    xaml_str = xaml_str.replace('%EXTENSION_PATH%', ext_path).strip()
    if xaml_str.startswith(u'\ufeff'):
        xaml_str = xaml_str[1:]

    window = ChangeScaleWindow(xaml_str, active_view)
    window.ShowDialog()

if __name__ == "__main__":
    main()
