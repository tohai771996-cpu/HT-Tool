# -*- coding: utf-8 -*-
__title__ = "Change Scale"
__doc__ = """Đổi tỷ lệ bản vẽ mà vẫn giữ nguyên vị trí, khoảng cách của Dimension, Text Note và Tag theo mép cấu kiện bê tông trên giấy in.
- Hỗ trợ View chi tiết Assembly, Section, Elevation, Plan.
- Tự động mở rộng và căn chỉnh Crop Region tương ứng."""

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
    """Lấy tên Type an toàn tuyệt đối trong Revit API / IronPython."""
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
    """Xác định 4 biên (u_min, u_max, v_min, v_max) của Panel bê tông / cấu kiện chính trong View."""
    view_origin = view.Origin
    x_vec = view.RightDirection
    y_vec = view.UpDirection

    elements_to_check = []

    # Cách 1: Nếu là Assembly View -> Lấy các phần tử cấu kiện thuộc Assembly
    aid = getattr(view, "AssociatedAssemblyInstanceId", None)
    if aid is None:
        aid = getattr(view, "AssemblyInstanceId", DB.ElementId.InvalidElementId)

    if aid and aid != DB.ElementId.InvalidElementId:
        asm = doc.GetElement(aid)
        if asm:
            for mid in asm.GetMemberIds():
                m = doc.GetElement(mid)
                if m:
                    elements_to_check.append(m)

    # Cách 2: Nếu không có Assembly hoặc danh sách rỗng -> Quét Model Elements trong View
    if not elements_to_check:
        cat_ids = [
            int(DB.BuiltInCategory.OST_Walls),
            int(DB.BuiltInCategory.OST_StructuralColumns),
            int(DB.BuiltInCategory.OST_StructuralFraming),
            int(DB.BuiltInCategory.OST_Parts),
            int(DB.BuiltInCategory.OST_GenericModel),
            int(DB.BuiltInCategory.OST_Floors)
        ]
        col = DB.FilteredElementCollector(doc, view.Id).WhereElementIsNotElementType().ToElements()
        for el in col:
            if el.Category and el.Category.Id.IntegerValue in cat_ids:
                elements_to_check.append(el)

    u_min, u_max = float("inf"), float("-inf")
    v_min, v_max = float("inf"), float("-inf")

    for el in elements_to_check:
        try:
            bbox = el.get_BoundingBox(view)
            if not bbox:
                continue
            # 8 đỉnh của BoundingBox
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
                u, v = to_view_coords(pt, view_origin, x_vec, y_vec)
                if u < u_min: u_min = u
                if u > u_max: u_max = u
                if v < v_min: v_min = v
                if v > v_max: v_max = v
        except Exception:
            pass

    # Nếu không tìm thấy cấu kiện nào, fallback theo CropBox
    if math.isinf(u_min) or math.isinf(u_max):
        cb = view.CropBox
        return cb.Min.X, cb.Max.X, cb.Min.Y, cb.Max.Y

    return u_min, u_max, v_min, v_max

def calc_boundary_shift(u, v, bounds, k, x_vec, y_vec):
    """Tính vector dịch chuyển 3D để giữ nguyên khoảng cách giấy in so với mép panel."""
    u_min, u_max, v_min, v_max = bounds
    u_mid = (u_min + u_max) / 2.0
    v_mid = (v_min + v_max) / 2.0

    # Trục ngang (u)
    if u > u_max:
        # Bên phải mép panel
        du = (u - u_max) * (k - 1.0)
    elif u < u_min:
        # Bên trái mép panel
        du = -(u_min - u) * (k - 1.0)
    else:
        # Trong lòng panel
        du = (u - u_mid) * (k - 1.0)

    # Trục đứng (v)
    if v > v_max:
        # Phía trên mép panel
        dv = (v - v_max) * (k - 1.0)
    elif v < v_min:
        # Phía dưới mép panel
        dv = -(v_min - v) * (k - 1.0)
    else:
        # Trong lòng panel
        dv = (v - v_mid) * (k - 1.0)

    return x_vec.Multiply(du) + y_vec.Multiply(dv)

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
            # Format: 1:XX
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

    # Lấy 4 biên panel mép bê tông
    bounds = get_host_panel_bounds(view)

    tg = DB.TransactionGroup(doc, "Smart Change View Scale")
    tg.Start()

    try:
        dim_count = 0
        text_count = 0
        tag_count = 0

        # --- BƯỚC 1: Xử lý Dimension ---
        if do_dim:
            t_dim = DB.Transaction(doc, "Adjust Dimension Offsets")
            t_dim.Start()
            dims = DB.FilteredElementCollector(doc, view.Id).OfClass(DB.Dimension).WhereElementIsNotElementType().ToElements()
            for d in dims:
                try:
                    # Bỏ qua dim bị khóa pin
                    if d.Pinned:
                        continue

                    # Xác định vector pháp tuyến của đường Dim
                    dim_curve = getattr(d, "Curve", None)
                    if dim_curve and isinstance(dim_curve, DB.Line):
                        # Line direction
                        line_dir = dim_curve.Direction.Normalize()
                        # Normal in view plane
                        dim_norm = z_vec.CrossProduct(line_dir).Normalize()
                        
                        # Điểm giữa đường dim
                        mid_pt = dim_curve.Evaluate(0.5, True)
                        u, v = to_view_coords(mid_pt, view_origin, x_vec, y_vec)
                        
                        # Tính vector dời theo mép bê tông
                        t_vec = calc_boundary_shift(u, v, bounds, k, x_vec, y_vec)
                        
                        # Chiếu vuông góc hoàn toàn lên pháp tuyến dim
                        perp_shift = dim_norm.Multiply(t_vec.DotProduct(dim_norm))
                        
                        if perp_shift.GetLength() > 1e-5:
                            DB.ElementTransformUtils.MoveElement(doc, d.Id, perp_shift)
                            dim_count += 1
                    else:
                        # Fallback cho dim khác (Spot elevation, radial)
                        orig = getattr(d, "Origin", None)
                        if orig:
                            u, v = to_view_coords(orig, view_origin, x_vec, y_vec)
                            t_vec = calc_boundary_shift(u, v, bounds, k, x_vec, y_vec)
                            if t_vec.GetLength() > 1e-5:
                                DB.ElementTransformUtils.MoveElement(doc, d.Id, t_vec)
                                dim_count += 1
                except Exception:
                    pass
            t_dim.Commit()

        # --- BƯỚC 2: Xử lý TextNote ---
        if do_text:
            t_text = DB.Transaction(doc, "Adjust TextNote Positions")
            t_text.Start()
            text_notes = DB.FilteredElementCollector(doc, view.Id).OfClass(DB.TextNote).WhereElementIsNotElementType().ToElements()
            for tn in text_notes:
                try:
                    if tn.Pinned:
                        continue
                    pt = tn.Coord
                    u, v = to_view_coords(pt, view_origin, x_vec, y_vec)
                    t_vec = calc_boundary_shift(u, v, bounds, k, x_vec, y_vec)
                    if t_vec.GetLength() > 1e-5:
                        DB.ElementTransformUtils.MoveElement(doc, tn.Id, t_vec)
                        text_count += 1
                    
                    # Cập nhật Text width để chữ không bị xuống dòng vô lý
                    try:
                        tn.Width = tn.Width * k
                    except Exception:
                        pass
                except Exception:
                    pass
            t_text.Commit()

        # --- BƯỚC 3: Xử lý IndependentTag & SpotDimension ---
        if do_tags:
            t_tag = DB.Transaction(doc, "Adjust Tags and Spot Dimensions")
            t_tag.Start()
            tags = DB.FilteredElementCollector(doc, view.Id).OfClass(DB.IndependentTag).WhereElementIsNotElementType().ToElements()
            for tg_elem in tags:
                try:
                    if tg_elem.Pinned:
                        continue
                    pt = tg_elem.TagHeadPosition
                    u, v = to_view_coords(pt, view_origin, x_vec, y_vec)
                    t_vec = calc_boundary_shift(u, v, bounds, k, x_vec, y_vec)
                    if t_vec.GetLength() > 1e-5:
                        DB.ElementTransformUtils.MoveElement(doc, tg_elem.Id, t_vec)
                        tag_count += 1
                except Exception:
                    pass

            spots = DB.FilteredElementCollector(doc, view.Id).OfClass(DB.SpotDimension).WhereElementIsNotElementType().ToElements()
            for sp in spots:
                try:
                    if sp.Pinned:
                        continue
                    pt = sp.Origin if hasattr(sp, "Origin") else None
                    if pt:
                        u, v = to_view_coords(pt, view_origin, x_vec, y_vec)
                        t_vec = calc_boundary_shift(u, v, bounds, k, x_vec, y_vec)
                        if t_vec.GetLength() > 1e-5:
                            DB.ElementTransformUtils.MoveElement(doc, sp.Id, t_vec)
                            tag_count += 1
                except Exception:
                    pass
            t_tag.Commit()

        # --- BƯỚC 4: Đổi Tỷ lệ View (View Scale) ---
        t_scale = DB.Transaction(doc, "Change View Scale")
        t_scale.Start()
        # Kiểm tra View Template có khóa View Scale không
        if view.ViewTemplateId != DB.ElementId.InvalidElementId:
            tmpl = doc.GetElement(view.ViewTemplateId)
            # Thử gán tỷ lệ
            try:
                view.Scale = new_scale
            except Exception:
                # View template đang khóa View Scale -> Tạm gỡ View Template
                view.ViewTemplateId = DB.ElementId.InvalidElementId
                view.Scale = new_scale
        else:
            view.Scale = new_scale
        t_scale.Commit()

        # --- BƯỚC 5: Cập nhật Crop Region ---
        if do_crop:
            t_crop = DB.Transaction(doc, "Update Crop Box")
            t_crop.Start()
            try:
                view.CropBoxActive = True
                
                # Quét lại toàn bộ phần tử trong view để tính biên mới
                all_elems = DB.FilteredElementCollector(doc, view.Id).WhereElementIsNotElementType().ToElements()
                cu_min, cu_max = float("inf"), float("-inf")
                cv_min, cv_max = float("inf"), float("-inf")
                
                for el in all_elems:
                    try:
                        bbox = el.get_BoundingBox(view)
                        if not bbox:
                            continue
                        pts = [
                            DB.XYZ(bbox.Min.X, bbox.Min.Y, bbox.Min.Z),
                            DB.XYZ(bbox.Max.X, bbox.Max.Y, bbox.Max.Z)
                        ]
                        for p in pts:
                            u, v = to_view_coords(p, view_origin, x_vec, y_vec)
                            if u < cu_min: cu_min = u
                            if u > cu_max: cu_max = u
                            if v < cv_min: cv_min = v
                            if v > cv_max: cv_max = v
                    except Exception:
                        pass
                
                # Nếu tìm thấy biên hợp lệ
                if not math.isinf(cu_min) and not math.isinf(cu_max):
                    # Thêm lề an toàn 15mm trên giấy
                    margin_ft = (15.0 * new_scale) / (304.8)
                    new_crop = view.CropBox
                    new_crop.Min = DB.XYZ(cu_min - margin_ft, cv_min - margin_ft, new_crop.Min.Z)
                    new_crop.Max = DB.XYZ(cu_max + margin_ft, cv_max + margin_ft, new_crop.Max.Z)
                    view.CropBox = new_crop
                    view.CropBoxActive = True
                    view.CropBoxVisible = True
            except Exception:
                pass
            t_crop.Commit()

        # Hoàn tất
        tg.Assimilate()
        
        # Ép Revit render lại Canvas tức thì (Rule 7)
        doc.Regenerate()
        uidoc.RefreshActiveView()

        msg = u"Đã đổi tỷ lệ View thành công từ 1:{} ➔ 1:{}!\n\n".format(old_scale, new_scale)
        msg += u"• Dimension đã dời: {} chuỗi\n".format(dim_count)
        msg += u"• Text Note đã dời: {} ghi chú\n".format(text_count)
        msg += u"• Tag / Mác đã dời: {} đối tượng\n".format(tag_count)
        if do_crop:
            msg += u"• Crop Region đã được bao trọn theo tỷ lệ mới."
        forms.alert(msg, title=u"Thành công")

    except Exception as ex:
        tg.RollBack()
        import traceback
        print(traceback.format_exc())
        forms.alert(u"Đã xảy ra lỗi khi đổi tỷ lệ View:\n{}".format(str(ex)), title=u"Lỗi")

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
