# -*- coding: utf-8 -*-
"""
HT Tool - Auto Tag Bracing Props (Center-Aligned Family)
Tự động gắn & căn giữa tag cây chống (Bracing Props) với giao diện người dùng:
- Tương thích tối ưu với Family Tag có Label căn Center / Middle
- Lựa chọn loại Tag (Family & Type chứa 'PROP')
- Tùy chỉnh khoảng cách cách thân (mm) & đảo chiều offset
- Tùy chỉnh vị trí dọc theo thân (% chiều dài, mặc định 50% - chính giữa thân)
- Chọn phạm vi: Toàn bộ Active View hoặc Pick chọn bằng chuột
- Tùy chọn căn chỉnh lại các tag đã có (Re-align)
- Tự động chuẩn hóa góc xoay (-90° đến 90°) song song theo hướng nhìn bản vẽ
- Tự động làm mới khung nhìn (RefreshActiveView) để hiển thị góc xoay ngay lập tức
- Tự động ghi nhớ cấu hình vào config.json
"""

import os
import json
import math
import codecs
import clr

clr.AddReference('RevitAPI')
clr.AddReference('RevitAPIUI')

from Autodesk.Revit.DB import (
    FilteredElementCollector,
    BuiltInCategory,
    BuiltInParameter,
    FamilySymbol,
    FamilyInstance,
    IndependentTag,
    TagOrientation,
    Reference,
    Transaction,
    Options,
    GeometryInstance,
    Line,
    XYZ,
    ViewType
)
from Autodesk.Revit.UI import (
    TaskDialog,
    TaskDialogCommonButtons
)
from Autodesk.Revit.UI.Selection import (
    ISelectionFilter,
    ObjectType
)

from pyrevit import revit, forms

# Self-healing WPF Window patch for pyRevit v7 (Lesson 10)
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



CONFIG_FILE = os.path.join(os.path.dirname(__file__), "config.json")
DEFAULT_CONFIG = {
    "tag_symbol_id": -1,
    "offset_dist_mm": 190.0,
    "length_ratio": 50.0,
    "flip_offset": False,
    "scope_all": True,
    "realign_existing": False
}


def load_config():
    """Tải cấu hình đã lưu từ %APPDATA%\\HT_Tool (mặc định từ config.json)."""
    try:
        from ht_core import user_config
        return user_config.load_config("TagBracing", defaults=DEFAULT_CONFIG, default_json_path=CONFIG_FILE)
    except Exception:
        if os.path.exists(CONFIG_FILE):
            try:
                with codecs.open(CONFIG_FILE, "r", "utf-8") as f:
                    config = DEFAULT_CONFIG.copy()
                    config.update(json.load(f))
                    return config
            except Exception:
                pass
        return DEFAULT_CONFIG.copy()


def save_config(config):
    """Lưu cấu hình hiện tại vào %APPDATA%\\HT_Tool\\TagBracing.json."""
    try:
        from ht_core import user_config
        user_config.save_config("TagBracing", config)
    except Exception:
        pass



def get_type_name(elem):
    if not elem: return ""
    try:
        p = elem.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
        if p and p.AsString(): return p.AsString()
    except Exception: pass
    try:
        from Autodesk.Revit.DB import Element
        val = Element.Name.__get__(elem)
        if val: return val
    except Exception: pass
    try: return elem.Name
    except Exception: return ""

def get_prop_tag_symbols(doc):
    """
    Lấy danh sách các FamilySymbol thuộc Category OST_GenericModelTags
    có chứa từ khóa 'PROP' trong tên Family.
    Trả về dict: {display_name: symbol}
    """
    collector = (
        FilteredElementCollector(doc)
        .OfClass(FamilySymbol)
        .OfCategory(BuiltInCategory.OST_GenericModelTags)
    )
    
    symbols_map = {}
    for sym in collector:
        fam_name = sym.FamilyName
        if "PROP" in fam_name.upper():
            type_name = get_type_name(sym)
            display_name = "{} : {}".format(fam_name, type_name)
            symbols_map[display_name] = sym

    # Fallback: nếu dự án chưa có tag nào tên PROP, lấy tất cả Generic Model Tags
    if not symbols_map:
        for sym in collector:
            fam_name = sym.FamilyName
            type_name = get_type_name(sym)
            display_name = "{} : {}".format(fam_name, type_name)
            symbols_map[display_name] = sym

    return symbols_map


class PropSelectionFilter(ISelectionFilter):
    """Bộ lọc chỉ cho phép chọn Generic Model là Bracing Prop."""
    def AllowElement(self, element):
        try:
            if element and element.Category and element.Category.Id.IntegerValue == int(BuiltInCategory.OST_GenericModel):
                fam_name = element.Symbol.FamilyName.upper()
                return "PROP" in fam_name or "BRACING" in fam_name
        except Exception:
            pass
        return False

    def AllowReference(self, reference, position):
        return False


def get_prop_geom_info(prop, view):
    """
    Trích xuất hình học 2D của cây chống:
    - p0: Điểm liên kết tại chân tường
    - p1: Điểm đế cây chống dưới sàn
    - v: Vector từ p0 đến p1 trong mặt phẳng view
    - facing: Vector pháp tuyến vuông góc (FacingOrientation)
    - norm_ang: Góc xoay chuẩn drafting trong khoảng (-pi/2, pi/2]
    """
    h_offset = 0.0
    p_offset = prop.LookupParameter("HORIZONTAL OFFSET")
    if p_offset:
        h_offset = p_offset.AsDouble()
    
    opt = Options()
    opt.View = view
    opt.IncludeNonVisibleObjects = True
    geom = prop.get_Geometry(opt)
    
    vr = getattr(view, "RightDirection", XYZ(1, 0, 0))
    vu = getattr(view, "UpDirection", XYZ(0, 1, 0))
    
    target_line = None
    best_len = 0.0
    
    if geom:
        for obj in geom:
            if isinstance(obj, GeometryInstance):
                for iobj in obj.GetInstanceGeometry():
                    if isinstance(iobj, Line):
                        p0_t = iobj.GetEndPoint(0)
                        p1_t = iobj.GetEndPoint(1)
                        d_v = p1_t - p0_t
                        len_2d = math.sqrt((d_v.DotProduct(vr))**2 + (d_v.DotProduct(vu))**2)
                        if len_2d > 1.0:
                            if h_offset > 0.05 and abs(len_2d - h_offset) < 0.2:
                                target_line = iobj
                                best_len = len_2d
                                break
                            elif len_2d > best_len:
                                best_len = len_2d
                                target_line = iobj
                if target_line and (h_offset <= 0.05 or abs(best_len - h_offset) < 0.2):
                    break
            elif isinstance(obj, Line):
                p0_t = obj.GetEndPoint(0)
                p1_t = obj.GetEndPoint(1)
                d_v = p1_t - p0_t
                len_2d = math.sqrt((d_v.DotProduct(vr))**2 + (d_v.DotProduct(vu))**2)
                if len_2d > 1.0:
                    if h_offset > 0.05 and abs(len_2d - h_offset) < 0.2:
                        target_line = obj
                        best_len = len_2d
                        break
                    elif len_2d > best_len:
                        best_len = len_2d
                        target_line = obj

    loc = prop.Location.Point
    facing = prop.FacingOrientation
    
    if target_line:
        p0 = target_line.GetEndPoint(0)
        p1 = target_line.GetEndPoint(1)
        if loc.DistanceTo(p0) > loc.DistanceTo(p1):
            p0, p1 = p1, p0
        v = p1 - p0
        # Chiếu vector v lên mặt phẳng view (loại bỏ hoàn toàn thành phần vuông góc Z)
        v = vr * v.DotProduct(vr) + vu * v.DotProduct(vu)
    else:
        length = h_offset if h_offset > 0.1 else 6.56168
        u_along = XYZ(-facing.Y, facing.X, 0)
        v = u_along * length
        p0 = loc
        p1 = loc + v
    
    raw_ang = math.atan2(v.DotProduct(vu), v.DotProduct(vr))
    
    # Chuẩn hóa góc xoay vào khoảng (-90° đến +90°] theo tiêu chuẩn bản vẽ kỹ thuật
    norm_ang = raw_ang
    while norm_ang > (math.pi / 2.0 + 1e-6):
        norm_ang -= math.pi
    while norm_ang <= (-math.pi / 2.0 + 1e-6):
        norm_ang += math.pi
        
    return p0, v, facing, norm_ang


class TagBracingUI(forms.WPFWindow):
    """Cửa sổ giao diện cấu hình Tag Bracing."""
    def __init__(self, xaml_source, symbols_map, config):
        forms.WPFWindow.__init__(self, xaml_source, literal_string=True)
        self.symbols_map = symbols_map
        self.config = config
        self.dialog_ok = False
        
        # Populate ComboBox Tag Types
        sorted_keys = sorted(self.symbols_map.keys())
        self.CmbTagType.ItemsSource = sorted_keys
        
        # Restore selected symbol
        selected_index = 0
        target_id = self.config.get("tag_symbol_id", -1)
        for idx, k in enumerate(sorted_keys):
            sym = self.symbols_map[k]
            if sym.Id.IntegerValue == target_id:
                selected_index = idx
                break
            elif "TAG PROP_V3" in k and "MINI" in k:
                selected_index = idx
        
        if sorted_keys:
            self.CmbTagType.SelectedIndex = selected_index
            
        # Restore input fields
        self.TxtOffsetDist.Text = str(self.config.get("offset_dist_mm", 190.0))
        self.TxtLengthRatio.Text = str(self.config.get("length_ratio", 50.0))
        self.ChkFlipOffset.IsChecked = bool(self.config.get("flip_offset", False))
        
        if self.config.get("scope_all", True):
            self.RadActiveView.IsChecked = True
            self.RadPickSelection.IsChecked = False
        else:
            self.RadActiveView.IsChecked = False
            self.RadPickSelection.IsChecked = True
            
        self.ChkRealignExisting.IsChecked = bool(self.config.get("realign_existing", False))
        
        # Bind events
        self.BtnApply.Click += self.on_apply
        self.BtnCancel.Click += self.on_cancel

    def on_apply(self, sender, args):
        # Validate inputs
        try:
            offset_val = float(self.TxtOffsetDist.Text.strip())
            if offset_val <= 0:
                TaskDialog.Show("HT Tool - Cảnh Báo", "Khoảng cách cách thân phải lớn hơn 0 mm.")
                return
        except ValueError:
            TaskDialog.Show("HT Tool - Lỗi Nhập Liệu", "Vui lòng nhập giá trị khoảng cách (mm) hợp lệ.")
            return

        try:
            ratio_val = float(self.TxtLengthRatio.Text.strip())
            if not (0.0 < ratio_val < 100.0):
                TaskDialog.Show("HT Tool - Cảnh Báo", "Tỷ lệ vị trí dọc theo thân phải nằm trong khoảng (1% - 99%).")
                return
        except ValueError:
            TaskDialog.Show("HT Tool - Lỗi Nhập Liệu", "Vui lòng nhập tỷ lệ chiều dài (%) hợp lệ.")
            return

        if not self.CmbTagType.SelectedItem:
            TaskDialog.Show("HT Tool - Cảnh Báo", "Vui lòng chọn loại Tag.")
            return

        selected_sym = self.symbols_map[self.CmbTagType.SelectedItem]

        # Update config
        self.config["tag_symbol_id"] = selected_sym.Id.IntegerValue
        self.config["offset_dist_mm"] = offset_val
        self.config["length_ratio"] = ratio_val
        self.config["flip_offset"] = bool(self.ChkFlipOffset.IsChecked)
        self.config["scope_all"] = bool(self.RadActiveView.IsChecked)
        self.config["realign_existing"] = bool(self.ChkRealignExisting.IsChecked)
        
        save_config(self.config)
        self.dialog_ok = True
        self.Close()

    def on_cancel(self, sender, args):
        self.dialog_ok = False
        self.Close()


def main():
    doc = revit.doc
    uidoc = revit.uidoc
    view = revit.active_view
    
    if not doc or not view:
        TaskDialog.Show("HT Tool - Tag Bracing", "Không tìm thấy Document hoặc Active View đang mở.")
        return

    # Tự động nhận diện Mặt bằng nếu người dùng đang đứng ở Sheet
    invalid_view_types = [
        ViewType.ThreeD,
        ViewType.Schedule,
        ViewType.DrawingSheet,
        ViewType.Legend,
        ViewType.Internal,
        ViewType.Rendering
    ]
    if view.ViewType == ViewType.DrawingSheet:
        vp_ids = list(view.GetAllViewports())
        plan_views = []
        for vpid in vp_ids:
            vp = doc.GetElement(vpid)
            v = doc.GetElement(vp.ViewId)
            if v and v.ViewType not in invalid_view_types:
                plan_views.append(v)
        if len(plan_views) == 1:
            view = plan_views[0]
        elif len(plan_views) > 1:
            # Ưu tiên view có chữ BRACING hoặc PLAN
            bracing_v = [v for v in plan_views if "BRACING" in v.Name.upper()]
            if len(bracing_v) == 1:
                view = bracing_v[0]
            else:
                names = [v.Name for v in plan_views]
                sel_name = forms.SelectFromList.show(names, title="Chọn mặt bằng trên Sheet để gắn Tag Bracing:", multiselect=False)
                if not sel_name:
                    return
                view = next((v for v in plan_views if v.Name == sel_name), None)
                if not view:
                    return
        else:
            TaskDialog.Show(
                "HT Tool - Tag Bracing",
                "Không tìm thấy mặt bằng (Plan View) nào trên Sheet '{}'.".format(view.Name)
            )
            return

    if view.ViewType in invalid_view_types:
        TaskDialog.Show(
            "HT Tool - Tag Bracing",
            "Công cụ này chỉ hoạt động trên Mặt bằng (Plan View).\n"
            "View hiện tại: '{}' ({})\n\n"
            "Vui lòng kích hoạt một mặt bằng trước khi chạy.".format(view.Name, view.ViewType)
        )
        return

    # 1. Quét danh sách FamilySymbol của Tag
    symbols_map = get_prop_tag_symbols(doc)
    if not symbols_map:
        TaskDialog.Show(
            "HT Tool - Lỗi Tag Bracing",
            "Không tìm thấy Family Tag Generic Model nào trong dự án!\n\n"
            "Vui lòng Load Family 'TAG PROP_V3' vào dự án rồi thử lại."
        )
        return

    # 2. Đọc file UI XAML an toàn qua codecs
    xaml_path = os.path.join(os.path.dirname(__file__), "ui.xaml")
    if not os.path.exists(xaml_path):
        TaskDialog.Show("HT Tool - Lỗi", "Không tìm thấy file giao diện ui.xaml.")
        return

    with codecs.open(xaml_path, "r", "utf-8") as f:
        xaml_str = f.read()

    # 3. Mở UI cho người dùng cấu hình
    config = load_config()
    ui = TagBracingUI(xaml_str, symbols_map, config)
    ui.ShowDialog()

    if not ui.dialog_ok:
        return

    # 4. Lấy thông số đã được xác nhận từ UI
    selected_sym_id = config["tag_symbol_id"]
    tag_sym = doc.GetElement(revit.DB.ElementId(selected_sym_id))
    if not tag_sym:
        TaskDialog.Show("HT Tool - Lỗi", "Không tìm thấy Tag Symbol đã chọn.")
        return

    offset_mm = config["offset_dist_mm"]
    offset_ft = (offset_mm / 304.8) * (-1.0 if config["flip_offset"] else 1.0)
    length_ratio = config["length_ratio"] / 100.0
    scope_all = config["scope_all"]
    realign_existing = config["realign_existing"]

    # 5. Thu thập đối tượng Bracing Props theo Scope
    target_props = []
    if scope_all:
        prop_collector = (
            FilteredElementCollector(doc, view.Id)
            .OfClass(FamilyInstance)
            .OfCategory(BuiltInCategory.OST_GenericModel)
        )
        for elem in prop_collector:
            fam_name = elem.Symbol.FamilyName.upper()
            if "PROP" in fam_name or "BRACING" in fam_name:
                target_props.append(elem)
    else:
        # Pick chọn bằng chuột
        try:
            sel_refs = uidoc.Selection.PickObjects(
                ObjectType.Element,
                PropSelectionFilter(),
                "Chọn các cây chống cần gắn tag (nhấn Finish sau khi chọn xong):"
            )
            for r in sel_refs:
                elem = doc.GetElement(r.ElementId)
                if elem:
                    target_props.append(elem)
        except Exception:
            # Người dùng bấm Esc để hủy
            return

    if not target_props:
        TaskDialog.Show(
            "HT Tool - Tag Bracing",
            "Không tìm thấy cây chống (Bracing Prop) nào để xử lý trong View: '{}'.".format(view.Name)
        )
        return

    # 6. Quét các tag đang có trong view để phân loại
    tag_collector = (
        FilteredElementCollector(doc, view.Id)
        .OfClass(IndependentTag)
    )
    tagged_map = {}  # host_id -> tag element
    for tag in tag_collector:
        try:
            for hid in tag.GetTaggedLocalElementIds():
                tagged_map[hid.IntegerValue] = tag
        except Exception:
            try:
                for hid in tag.GetTaggedElementIds():
                    tagged_map[hid.IntegerValue] = tag
            except Exception:
                pass

    # 7. Thực hiện gắn tag & căn chỉnh trong Transaction
    created_count = 0
    realigned_count = 0
    failed_count = 0

    t = Transaction(doc, "HT Tool - Auto Tag Bracing Props")
    t.Start()
    try:
        if not tag_sym.IsActive:
            tag_sym.Activate()
            doc.Regenerate()

        for prop in target_props:
            prop_id = prop.Id.IntegerValue
            p0, v, facing, norm_ang = get_prop_geom_info(prop, view)
            
            # Tọa độ đặt tag (vì Family đã chỉnh Center/Middle nên đặt trực tiếp tại tâm tính toán)
            head_pos = p0 + length_ratio * v + offset_ft * facing
            
            # Nếu đã có tag
            if prop_id in tagged_map:
                if realign_existing:
                    existing_tag = tagged_map[prop_id]
                    try:
                        existing_tag.RotationAngle = norm_ang
                        existing_tag.TagHeadPosition = head_pos
                        realigned_count += 1
                    except Exception:
                        failed_count += 1
                continue

            # Nếu chưa có tag -> Tạo mới
            try:
                tag = IndependentTag.Create(
                    doc,
                    tag_sym.Id,
                    view.Id,
                    Reference(prop),
                    False,  # addLeader = False
                    TagOrientation.AnyModelDirection,
                    head_pos
                )
                tag.RotationAngle = norm_ang
                created_count += 1
            except Exception:
                failed_count += 1

        doc.Regenerate()
        t.Commit()

        # Làm mới khung nhìn canvas để Revit cập nhật góc xoay ngay lập tức trên màn hình
        try:
            uidoc.RefreshActiveView()
        except Exception:
            pass

    except Exception as ex:
        if t.HasStarted():
            t.RollBack()
        TaskDialog.Show("HT Tool - Lỗi Transaction", "Không thể hoàn tất gắn tag:\n{}".format(str(ex)))
        return

    # 8. Báo cáo tổng kết
    skipped_count = len(target_props) - created_count - realigned_count

    summary_msg = (
        "Đã hoàn thành xử lý tag cây chống trong View:\n"
        "\"{}\"\n\n"
        "- Tổng số cây chống được quét: {}\n"
        "- Đã gắn mới & căn giữa: {}\n".format(
            view.Name, len(target_props), created_count
        )
    )
    if realign_existing:
        summary_msg += "- Đã căn chỉnh lại tag cũ (Re-align): {}\n".format(realigned_count)
    else:
        summary_msg += "- Đã có tag từ trước (bỏ qua): {}\n".format(skipped_count)

    if failed_count > 0:
        summary_msg += "- Thất bại: {}\n".format(failed_count)

    summary_msg += "\nLoại Tag: {} ({})\nKhoảng cách: {} mm (Vị trí: {}%)".format(
        tag_sym.FamilyName,
        tag_sym.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM).AsString(),
        offset_mm,
        config["length_ratio"]
    )

    TaskDialog.Show("HT Tool - Tag Bracing Hoàn Thành", summary_msg)


if __name__ == "__main__":
    try:
        main()
    except Exception as ex:
        TaskDialog.Show("HT Tool - Lỗi", "Phát sinh lỗi không xác định:\n{}".format(str(ex)))
