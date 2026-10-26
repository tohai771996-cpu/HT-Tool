# -*- coding: utf-8 -*-
"""
AlignRevitLink - Tự động nạp (Link) và khớp vị trí file Revit Link vào hệ trục và cao độ của Host.
Tác giả: Hai To (HT Tool)
Áp dụng: Spec-Driven Development & Revit API Best Practices
"""
import os
import sys
import math
import codecs
import traceback

import clr
clr.AddReference('System')
clr.AddReference('System.Windows.Forms')
clr.AddReference('PresentationFramework')
clr.AddReference('PresentationCore')
clr.AddReference('WindowsBase')

import System
from System.Windows import Visibility
from System.Windows.Media import Brushes
from System.Windows.Forms import OpenFileDialog, DialogResult

from Autodesk.Revit.DB import (
    XYZ, Line, Grid, Level,
    RevitLinkInstance, RevitLinkType, RevitLinkOptions,
    ModelPathUtils, FilteredElementCollector, ElementTransformUtils
)
from pyrevit import revit, DB, UI, forms, script

logger = script.get_logger()
doc = revit.doc
uidoc = revit.uidoc

SCRIPT_DIR = os.path.dirname(__file__)
XAML_PATH = os.path.join(SCRIPT_DIR, "ui.xaml")


def get_id_val(eid):
    """Lấy giá trị ID tương thích từ Revit 2018 đến 2026+"""
    if hasattr(eid, "Value"):
        return eid.Value
    return eid.IntegerValue


def get_element_name(elem):
    """Lấy tên Element an toàn trên mọi phiên bản Revit và IronPython / CPython"""
    if not elem:
        return ""
    # 1. Thử revit.query.get_name
    try:
        n = revit.query.get_name(elem)
        if n:
            return n
    except Exception:
        pass
    # 2. Thử DB.Element.Name.GetValue(elem) (IronPython Revit API)
    try:
        n = DB.Element.Name.GetValue(elem)
        if n:
            return n
    except Exception:
        pass
    # 3. Thử elem.Name trực tiếp
    try:
        if hasattr(elem, "Name"):
            return elem.Name
    except Exception:
        pass
    # 4. Thử Parameter BuiltIn
    for bp in [DB.BuiltInParameter.ALL_MODEL_TYPE_NAME, DB.BuiltInParameter.SYMBOL_NAME_PARAM, DB.BuiltInParameter.DATUM_TEXT]:
        try:
            p = elem.get_Parameter(bp)
            if p and p.AsString():
                return p.AsString()
        except Exception:
            pass
    # 5. Fallback ID
    try:
        return u"Element_{}".format(get_id_val(elem.Id))
    except Exception:
        return ""


def intersect_lines_2d(p1, d1, p2, d2):
    """
    Tính giao điểm 2 đường thẳng 2D trên mặt phẳng XY:
    p1 + t * d1 = p2 + s * d2
    Trả về XYZ giao điểm (Z=0.0) hoặc None nếu song song.
    """
    det = d1.X * d2.Y - d1.Y * d2.X
    if abs(det) < 1e-5:
        return None  # Song song hoặc trùng nhau
    delta_x = p2.X - p1.X
    delta_y = p2.Y - p1.Y
    t = (delta_x * d2.Y - delta_y * d2.X) / det
    return XYZ(p1.X + t * d1.X, p1.Y + t * d1.Y, 0.0)


def rotate_vec_2d(v, ang):
    """Xoay vector 2D quanh trục Z một góc ang (radian)"""
    ca = math.cos(ang)
    sa = math.sin(ang)
    return XYZ(v.X * ca - v.Y * sa, v.X * sa + v.Y * ca, 0.0)


def normalize_angle(ang):
    """Chuẩn hóa góc về khoảng (-pi, pi]"""
    while ang > math.pi:
        ang -= 2.0 * math.pi
    while ang <= -math.pi:
        ang += 2.0 * math.pi
    return ang


def get_grid_info(grid):
    """Trích xuất điểm mốc và vector chỉ phương 2D của Grid"""
    try:
        curve = grid.Curve
        if not curve:
            return None
        p0 = curve.GetEndPoint(0)
        p1 = curve.GetEndPoint(1)
        dx = p1.X - p0.X
        dy = p1.Y - p0.Y
        length_2d = math.sqrt(dx * dx + dy * dy)
        if length_2d < 1e-5:
            return None
        dir_2d = XYZ(dx / length_2d, dy / length_2d, 0.0)
        g_name = get_element_name(grid).strip()
        return {
            'pt': XYZ(p0.X, p0.Y, 0.0),
            'dir': dir_2d,
            'name': g_name,
            'elem': grid
        }
    except Exception:
        return None


class LinkItemWrapper(object):
    """Wrapper cho RevitLinkInstance trên UI"""
    def __init__(self, instance, link_doc):
        self.Instance = instance
        self.LinkDoc = link_doc
        self.Id = instance.Id
        
        # Lấy tên hiển thị an toàn tuyệt đối
        display_name = ""
        if link_doc:
            try:
                display_name = link_doc.Title
            except Exception:
                pass

        if not display_name:
            try:
                type_elem = doc.GetElement(instance.GetTypeId())
                if type_elem:
                    display_name = get_element_name(type_elem)
            except Exception:
                pass

        if not display_name:
            display_name = get_element_name(instance)

        self.DisplayName = u"{} (ID: {})".format(display_name, get_id_val(instance.Id))


class AlignRevitLinkWindow(forms.WPFWindow):
    def __init__(self, xaml_str, link_items):
        forms.WPFWindow.__init__(self, xaml_str, literal_string=True)
        self.link_items = link_items
        self.host_grids = {}
        self.host_levels = {}
        self.current_link_grids = {}
        self.current_link_levels = {}
        self.is_accepted = False

        # Mode: 'existing' hoặc 'external'
        self.selected_file_path = ""

        # Load dữ liệu Host
        self._load_host_data()

        # Bind danh sách Link vào ComboBox
        self.CmbLinks.ItemsSource = self.link_items
        self.CmbLinks.SelectionChanged += self.on_link_changed

        # Mode Radio Events
        self.RadExistingLink.Checked += self.on_mode_changed
        self.RadExternalFile.Checked += self.on_mode_changed
        self.BtnBrowse.Click += self.on_browse_clicked

        # Other Events
        self.CmbGrid1.SelectionChanged += self.on_grid_selection_changed
        self.CmbGrid2.SelectionChanged += self.on_grid_selection_changed
        self.ChkZ.Checked += self.on_chk_z_changed
        self.ChkZ.Unchecked += self.on_chk_z_changed
        self.BtnAutoDetect.Click += self.on_auto_detect_clicked
        self.BtnAlign.Click += self.on_align_clicked
        self.BtnClose.Click += self.on_close_clicked

        # Khởi tạo trạng thái ban đầu
        if self.link_items:
            self.CmbLinks.SelectedIndex = 0
        else:
            # Nếu chưa có Link nào trong dự án, tự động chọn mode duyệt file ngoài
            self.RadExternalFile.IsChecked = True
            self.RadExistingLink.IsEnabled = False

    def _load_host_data(self):
        """Đọc toàn bộ Grids và Levels của Host Document"""
        grids = FilteredElementCollector(doc).OfClass(Grid).WhereElementIsNotElementType().ToElements()
        for g in grids:
            info = get_grid_info(g)
            if info:
                self.host_grids[info['name'].upper()] = info

        levels = FilteredElementCollector(doc).OfClass(Level).WhereElementIsNotElementType().ToElements()
        for lvl in levels:
            name_clean = get_element_name(lvl).strip().upper()
            if name_clean:
                self.host_levels[name_clean] = lvl

    def on_mode_changed(self, sender, args):
        """Chuyển đổi giữa chế độ Link có sẵn và Link file ngoài"""
        is_external = bool(self.RadExternalFile.IsChecked)
        if is_external:
            self.PnlExistingLink.Visibility = Visibility.Collapsed
            self.PnlExternalFile.Visibility = Visibility.Visible
            self.BtnAlign.Content = u"Link & Khớp Vị Trí"
            if not self.selected_file_path:
                self.TxtLinkInfo.Text = u"Vui lòng bấm 'Duyệt file...' để chọn file Revit (.rvt) cần link."
            else:
                self.TxtLinkInfo.Text = u"Đã chọn: " + os.path.basename(self.selected_file_path)
            
            # Cung cấp danh sách Grids và Levels của Host cho người dùng xem trước
            self._populate_host_defaults()
        else:
            self.PnlExistingLink.Visibility = Visibility.Visible
            self.PnlExternalFile.Visibility = Visibility.Collapsed
            self.BtnAlign.Content = u"Khớp Vị Trí Ngay"
            self.on_link_changed(None, None)

    def on_browse_clicked(self, sender, args):
        """Mở hộp thoại chọn file .rvt từ ổ đĩa"""
        dlg = OpenFileDialog()
        dlg.Title = u"Chọn file Revit (.rvt) cần Link vào dự án"
        dlg.Filter = "Revit Files (*.rvt)|*.rvt|All Files (*.*)|*.*"
        dlg.Multiselect = False

        if dlg.ShowDialog() == DialogResult.OK:
            selected_path = dlg.FileName
            # Kiểm tra phiên bản file RVT ngay khi chọn
            try:
                bfi = DB.BasicFileInfo.Extract(selected_path)
                if bfi.IsSavedInLaterVersion:
                    curr_ver = doc.Application.VersionNumber
                    file_ver = bfi.Format if hasattr(bfi, "Format") else u"đời mới hơn"
                    forms.alert(
                        u"LỖI KHÔNG TƯƠNG THÍCH PHIÊN BẢN REVIT:\n\n"
                        u"• File bạn vừa chọn được lưu bằng: Revit {}\n"
                        u"• Phiên bản Revit bạn đang chạy: Revit {}\n\n"
                        u"Revit của Autodesk tuyệt đối KHÔNG cho phép link hoặc mở file đời mới vào đời cũ (Không có Backward Compatibility).\n\n"
                        u"👉 Giải pháp:\n"
                        u"1. Khởi động Revit {} để mở dự án và link file này.\n"
                        u"2. Hoặc xuất file từ Revit {} sang IFC / DWG để nạp vào Revit {}.\n"
                        u"3. Hoặc yêu cầu đối tác cung cấp đúng định dạng Revit {}.".format(
                            file_ver, curr_ver, file_ver, file_ver, curr_ver, curr_ver
                        ),
                        title=u"Không Thể Link File Đời Mới",
                        warn_icon=True
                    )
                    return
            except Exception:
                pass

            self.selected_file_path = selected_path
            self.TxtFilePath.Text = selected_path
            self.TxtLinkInfo.Text = u"Đã chọn: {} (Sẵn sàng link và căn chỉnh)".format(os.path.basename(selected_path))
            self.TxtLinkInfo.Foreground = Brushes.Navy

    def _populate_host_defaults(self):
        """Gợi ý các Grid và Level của Host khi ở mode Link file ngoài"""
        host_grid_names = sorted(list(self.host_grids.keys()))
        self.CmbGrid1.ItemsSource = host_grid_names
        self.CmbGrid2.ItemsSource = host_grid_names

        # Tìm 2 trục vuông góc của Host
        best_pair = self._find_best_orthogonal_grids(self.host_grids, host_grid_names)
        if best_pair:
            self.CmbGrid1.SelectedItem = best_pair[0]
            self.CmbGrid2.SelectedItem = best_pair[1]
            self.TxtGridStatus.Text = u"Trục Host mốc: [{}] cắt [{}] (Sẽ tự tìm trục tương ứng trong file Link)".format(best_pair[0], best_pair[1])
            self.TxtGridStatus.Foreground = Brushes.SeaGreen

        # Gợi ý Level mốc
        host_level_names = sorted(list(self.host_levels.keys()))
        self.CmbLevels.ItemsSource = host_level_names
        picked_lvl = self._find_primary_level(host_level_names)
        if picked_lvl:
            self.CmbLevels.SelectedItem = picked_lvl
            self.TxtLevelStatus.Text = u"Level Host mốc: [{}] (Sẽ tự tìm Level tương ứng trong file Link)".format(picked_lvl)
            self.TxtLevelStatus.Foreground = Brushes.SeaGreen

    def on_link_changed(self, sender, args):
        """Khi người dùng đổi LinkInstance được chọn"""
        selected_item = self.CmbLinks.SelectedItem
        if not selected_item:
            return

        link_doc = selected_item.LinkDoc
        self.current_link_grids.clear()
        self.current_link_levels.clear()

        # Đọc Grids của Link
        l_grids = FilteredElementCollector(link_doc).OfClass(Grid).WhereElementIsNotElementType().ToElements()
        for g in l_grids:
            info = get_grid_info(g)
            if info:
                self.current_link_grids[info['name'].upper()] = info

        # Đọc Levels của Link
        l_levels = FilteredElementCollector(link_doc).OfClass(Level).WhereElementIsNotElementType().ToElements()
        for lvl in l_levels:
            name_clean = get_element_name(lvl).strip().upper()
            if name_clean:
                self.current_link_levels[name_clean] = lvl

        self.TxtLinkInfo.Text = u"Đã nạp: {} Grids, {} Levels từ file Link.".format(
            len(self.current_link_grids), len(self.current_link_levels)
        )

        # Tự động quét và khớp Grid & Level
        self.auto_detect_grids_and_levels()

    def _find_best_orthogonal_grids(self, grid_dict, names_list):
        best_pair = None
        best_score = -1.0

        for i in range(len(names_list)):
            for j in range(i + 1, len(names_list)):
                name1 = names_list[i]
                name2 = names_list[j]
                g1 = grid_dict[name1]
                g2 = grid_dict[name2]

                det = abs(g1['dir'].X * g2['dir'].Y - g1['dir'].Y * g2['dir'].X)
                if det < 0.15:
                    continue

                bonus = 0.0
                has_digit = any(c.isdigit() for c in name1) or any(c.isdigit() for c in name2)
                has_alpha = any(c.isalpha() for c in name1) or any(c.isalpha() for c in name2)
                if has_digit and has_alpha:
                    bonus += 1.0

                score = det + bonus
                if score > best_score:
                    best_score = score
                    best_pair = (name1, name2)
        return best_pair

    def _find_primary_level(self, level_names):
        if not level_names:
            return None
        for lvl_name in level_names:
            for kw in [u"LEVEL 1", u"TẦNG 1", u"TANG 1", u"1F", u"GROUND", u"TRỆT", u"L1", u"1"]:
                if kw in lvl_name:
                    return lvl_name
        return level_names[0]

    def auto_detect_grids_and_levels(self):
        """Tự động tìm kiếm cặp Lưới trục và Level tương đồng giữa Host và Link"""
        common_grid_names = sorted(list(
            set(self.host_grids.keys()).intersection(set(self.current_link_grids.keys()))
        ))

        self.CmbGrid1.ItemsSource = common_grid_names
        self.CmbGrid2.ItemsSource = common_grid_names

        if len(common_grid_names) < 2:
            self.TxtGridStatus.Text = u"Cảnh báo: Chỉ tìm thấy {} trục trùng tên giữa 2 file. Cần tối thiểu 2 trục.".format(len(common_grid_names))
            self.TxtGridStatus.Foreground = Brushes.Crimson
            return

        best_pair = self._find_best_orthogonal_grids(self.host_grids, common_grid_names)
        if best_pair:
            self.CmbGrid1.SelectedItem = best_pair[0]
            self.CmbGrid2.SelectedItem = best_pair[1]
            self.TxtGridStatus.Text = u"Đã tự động chọn cặp trục: [{}] và [{}] (Cắt nhau)".format(best_pair[0], best_pair[1])
            self.TxtGridStatus.Foreground = Brushes.SeaGreen
        else:
            self.CmbGrid1.SelectedIndex = 0
            self.CmbGrid2.SelectedIndex = 1
            self.TxtGridStatus.Text = u"Đã chọn tạm 2 trục đầu tiên (Vui lòng kiểm tra lại góc cắt)."
            self.TxtGridStatus.Foreground = Brushes.DarkOrange

        common_level_names = sorted(list(
            set(self.host_levels.keys()).intersection(set(self.current_link_levels.keys()))
        ))

        self.CmbLevels.ItemsSource = common_level_names
        if common_level_names:
            picked_lvl = self._find_primary_level(common_level_names)
            self.CmbLevels.SelectedItem = picked_lvl
            self.TxtLevelStatus.Text = u"Đã tự động chọn Level mốc: [{}]".format(picked_lvl)
            self.TxtLevelStatus.Foreground = Brushes.SeaGreen
        else:
            self.TxtLevelStatus.Text = u"Không tìm thấy Level trùng tên! Bạn có thể tắt tùy chọn cân chỉnh Z."
            self.TxtLevelStatus.Foreground = Brushes.Crimson
            self.ChkZ.IsChecked = False

    def on_grid_selection_changed(self, sender, args):
        g1 = self.CmbGrid1.SelectedItem
        g2 = self.CmbGrid2.SelectedItem
        if g1 and g2:
            if g1 == g2:
                self.TxtGridStatus.Text = u"Lỗi: Không được chọn 2 trục trùng nhau!"
                self.TxtGridStatus.Foreground = Brushes.Crimson
            else:
                self.TxtGridStatus.Text = u"Đang dùng cặp trục: [{}] & [{}]".format(g1, g2)
                self.TxtGridStatus.Foreground = Brushes.DarkSlateGray

    def on_chk_z_changed(self, sender, args):
        self.PnlLevelSelection.IsEnabled = bool(self.ChkZ.IsChecked)

    def on_auto_detect_clicked(self, sender, args):
        if self.RadExistingLink.IsChecked:
            self.auto_detect_grids_and_levels()
        else:
            self._populate_host_defaults()

    def on_close_clicked(self, sender, args):
        self.Close()

    def on_align_clicked(self, sender, args):
        if self.RadExternalFile.IsChecked:
            if not self.selected_file_path or not os.path.exists(self.selected_file_path):
                forms.alert(u"Vui lòng chọn file Revit (.rvt) hợp lệ trước khi tiếp tục!", title=u"Thông báo")
                return

        g1 = self.CmbGrid1.SelectedItem
        g2 = self.CmbGrid2.SelectedItem
        if not g1 or not g2 or g1 == g2:
            forms.alert(u"Vui lòng chọn 2 trục hợp lệ khác nhau!", title=u"Thông báo")
            return

        if self.ChkZ.IsChecked and not self.CmbLevels.SelectedItem:
            forms.alert(u"Vui lòng chọn Level chuẩn hoặc tắt tùy chọn cân chỉnh Cao độ tầng Z!", title=u"Thông báo")
            return

        self.is_accepted = True
        self.Close()


def link_external_revit_file(file_path, is_relative):
    """
    Nạp (Link) file Revit từ ổ cứng vào Document hiện tại.
    Trả về RevitLinkInstance đã được đặt.
    """
    model_path = ModelPathUtils.ConvertUserVisiblePathToModelPath(file_path)
    link_options = RevitLinkOptions(is_relative)

    # Kiểm tra xem RevitLinkType cho file này đã tồn tại chưa
    existing_types = FilteredElementCollector(doc).OfClass(RevitLinkType).ToElements()
    target_type_id = None

    for lt in existing_types:
        try:
            ext_ref = lt.GetExternalFileReference()
            if ext_ref:
                vis_path = ModelPathUtils.ConvertModelPathToUserVisiblePath(ext_ref.GetPath())
                if os.path.normpath(vis_path).lower() == os.path.normpath(file_path).lower():
                    target_type_id = lt.Id
                    break
        except Exception:
            pass

    link_instance = None
    try:
        with revit.Transaction("Link External Revit File"):
            if not target_type_id:
                link_result = RevitLinkType.Create(doc, model_path, link_options)
                if link_result and link_result.ElementId:
                    target_type_id = link_result.ElementId

            if target_type_id:
                link_instance = RevitLinkInstance.Create(doc, target_type_id)
    except Exception as ex:
        err_str = str(ex)
        if u"later version" in err_str.lower():
            curr_ver = doc.Application.VersionNumber
            forms.alert(
                u"LỖI KHÔNG TƯƠNG THÍCH PHIÊN BẢN REVIT:\n\n"
                u"File này được tạo/lưu ở phiên bản Revit cao hơn phiên bản bạn đang chạy (Revit {}).\n"
                u"Revit tuyệt đối không hỗ trợ link file đời mới vào đời cũ.\n\n"
                u"👉 Vui lòng mở dự án trong Revit phiên bản mới hơn tương ứng!".format(curr_ver),
                title=u"Lệch Phiên Bản Revit",
                warn_icon=True
            )
            return None
        else:
            raise ex

    return link_instance


def execute_alignment(link_instance, grid1_name, grid2_name, do_rotation, do_z, level_name, do_pin, is_newly_linked=False):
    """
    Hàm tính toán hình học vector và thực hiện dịch chuyển / xoay RevitLinkInstance
    """
    link_doc = link_instance.GetLinkDocument()
    if not link_doc:
        forms.alert(u"File Link đang ở trạng thái Unloaded, không thể cân chỉnh!", exitscript=True)
        return

    # Lấy thông tin Grid trong Host
    host_grids = FilteredElementCollector(doc).OfClass(Grid).WhereElementIsNotElementType().ToElements()
    h_g1_elem = next((g for g in host_grids if get_element_name(g).strip().upper() == grid1_name), None)
    h_g2_elem = next((g for g in host_grids if get_element_name(g).strip().upper() == grid2_name), None)

    if not h_g1_elem or not h_g2_elem:
        forms.alert(u"Không tìm thấy trục trong file Host!", exitscript=True)
        return

    h_g1_info = get_grid_info(h_g1_elem)
    h_g2_info = get_grid_info(h_g2_elem)
    P_host = intersect_lines_2d(h_g1_info['pt'], h_g1_info['dir'], h_g2_info['pt'], h_g2_info['dir'])
    if not P_host:
        forms.alert(u"Hai trục trong Host song song, không thể xác định giao điểm!", exitscript=True)
        return

    # Lấy thông tin Grid trong Link
    link_grids = FilteredElementCollector(link_doc).OfClass(Grid).WhereElementIsNotElementType().ToElements()
    l_g1_elem = next((g for g in link_grids if get_element_name(g).strip().upper() == grid1_name), None)
    l_g2_elem = next((g for g in link_grids if get_element_name(g).strip().upper() == grid2_name), None)

    # Nếu file mới link mà không có đúng tên trục chỉ định, thử tự động tìm cặp trục tương đồng
    if not l_g1_elem or not l_g2_elem:
        # Tìm trục trùng tên khả dĩ
        h_names = set(get_element_name(g).strip().upper() for g in host_grids)
        l_names = set(get_element_name(g).strip().upper() for g in link_grids)
        common = sorted(list(h_names.intersection(l_names)))
        if len(common) >= 2:
            grid1_name = common[0]
            grid2_name = common[1]
            l_g1_elem = next((g for g in link_grids if get_element_name(g).strip().upper() == grid1_name), None)
            l_g2_elem = next((g for g in link_grids if get_element_name(g).strip().upper() == grid2_name), None)
            h_g1_elem = next((g for g in host_grids if get_element_name(g).strip().upper() == grid1_name), None)
            h_g2_elem = next((g for g in host_grids if get_element_name(g).strip().upper() == grid2_name), None)
            h_g1_info = get_grid_info(h_g1_elem)
            h_g2_info = get_grid_info(h_g2_elem)
            P_host = intersect_lines_2d(h_g1_info['pt'], h_g1_info['dir'], h_g2_info['pt'], h_g2_info['dir'])

    if not l_g1_elem or not l_g2_elem:
        forms.alert(u"Không tìm thấy cặp trục [{}] và [{}] trong file Link!".format(grid1_name, grid2_name), exitscript=True)
        return

    l_g1_info = get_grid_info(l_g1_elem)
    l_g2_info = get_grid_info(l_g2_elem)
    P_link_local = intersect_lines_2d(l_g1_info['pt'], l_g1_info['dir'], l_g2_info['pt'], l_g2_info['dir'])
    if not P_link_local:
        forms.alert(u"Hai trục trong Link song song, không thể xác định giao điểm!", exitscript=True)
        return

    # Tính toán cao độ Z nếu được chọn
    delta_z = 0.0
    actual_level_name = level_name
    if do_z:
        h_levels = FilteredElementCollector(doc).OfClass(Level).WhereElementIsNotElementType().ToElements()
        l_levels = FilteredElementCollector(link_doc).OfClass(Level).WhereElementIsNotElementType().ToElements()

        h_lvl = next((l for l in h_levels if get_element_name(l).strip().upper() == level_name), None)
        l_lvl = next((l for l in l_levels if get_element_name(l).strip().upper() == level_name), None)

        # Fallback level nếu file mới link chưa trùng đúng level_name
        if not l_lvl and l_levels:
            # Tìm level trùng tên bất kỳ
            for hl in h_levels:
                hl_name = get_element_name(hl).strip().upper()
                match = next((ll for ll in l_levels if get_element_name(ll).strip().upper() == hl_name), None)
                if match:
                    h_lvl = hl
                    l_lvl = match
                    actual_level_name = get_element_name(hl).strip()
                    break

        if h_lvl and l_lvl:
            z_host = h_lvl.Elevation
            z_link_local = l_lvl.Elevation
            T_init = link_instance.GetTotalTransform()
            z_link_world = T_init.OfPoint(XYZ(0.0, 0.0, z_link_local)).Z
            delta_z = z_host - z_link_world

    # Bắt đầu Transaction Group
    was_pinned = link_instance.Pinned
    total_rotated_deg = 0.0
    move_distance_ft = 0.0

    try:
        with revit.TransactionGroup("Khớp vị trí Revit Link"):
            with revit.Transaction("Align Link to Host"):
                if was_pinned:
                    link_instance.Pinned = False

                T_curr = link_instance.GetTotalTransform()
                P_link_world = T_curr.OfPoint(P_link_local)

                # 1. Tính toán và thực hiện Xoay (Rotation) nếu được bật
                if do_rotation:
                    u_h = h_g1_info['dir']
                    v_h = h_g2_info['dir']
                    u_l_world = T_curr.OfVector(l_g1_info['dir']).Normalize()
                    v_l_world = T_curr.OfVector(l_g2_info['dir']).Normalize()

                    ang_h = math.atan2(u_h.Y, u_h.X)
                    ang_l = math.atan2(u_l_world.Y, u_l_world.X)
                    theta_0 = ang_h - ang_l

                    candidates = [
                        normalize_angle(theta_0),
                        normalize_angle(theta_0 + math.pi),
                        normalize_angle(theta_0 - math.pi)
                    ]

                    best_theta = candidates[0]
                    best_score = -1e9
                    for cand in candidates:
                        u_rot = rotate_vec_2d(u_l_world, cand)
                        v_rot = rotate_vec_2d(v_l_world, cand)
                        score = u_rot.DotProduct(u_h) + v_rot.DotProduct(v_h)
                        if score > best_score:
                            best_score = score
                            best_theta = cand

                    if abs(best_theta) > 1e-5:
                        rot_axis = Line.CreateUnbound(P_link_world, XYZ.BasisZ)
                        ElementTransformUtils.RotateElement(doc, link_instance.Id, rot_axis, best_theta)
                        total_rotated_deg = math.degrees(best_theta)

                        T_curr = link_instance.GetTotalTransform()
                        P_link_world = T_curr.OfPoint(P_link_local)

                # 2. Thực hiện Tịnh tiến (Move)
                dz = delta_z if do_z else 0.0
                move_vec = XYZ(P_host.X - P_link_world.X, P_host.Y - P_link_world.Y, dz)
                move_distance_ft = move_vec.GetLength()

                if move_distance_ft > 1e-5:
                    ElementTransformUtils.MoveElement(doc, link_instance.Id, move_vec)

                # 3. Phục hồi hoặc gán trạng thái Pinned
                if do_pin:
                    link_instance.Pinned = True
                elif was_pinned:
                    link_instance.Pinned = True

                doc.Regenerate()

        uidoc.RefreshActiveView()

        # Hiển thị thông báo hoàn tất
        action_title = u"ĐÃ LINK VÀ KHỚP VỊ TRÍ THÀNH CÔNG!" if is_newly_linked else u"ĐÃ KHỚP VỊ TRÍ REVIT LINK THÀNH CÔNG!"
        msg_lines = [
            action_title,
            u"----------------------------------------",
            u"• Trục tham chiếu: [{}] cắt [{}]".format(grid1_name, grid2_name),
            u"• Dịch chuyển vị trí: {:.2f} mm".format(move_distance_ft * 304.8),
        ]
        if do_rotation and abs(total_rotated_deg) > 1e-4:
            msg_lines.append(u"• Góc xoay đã bù: {:.3f}°".format(total_rotated_deg))
        if do_z and abs(delta_z) > 1e-5:
            msg_lines.append(u"• Cao độ Z đã bù: {:.2f} mm (theo Level [{}])".format(delta_z * 304.8, actual_level_name))
        if do_pin:
            msg_lines.append(u"• Trạng thái: Đã ghim cố định (Pinned)")

        forms.alert(u"\n".join(msg_lines), title=u"Hoàn tất", ok=True)

    except Exception as ex:
        err_msg = traceback.format_exc()
        UI.TaskDialog.Show("Lỗi Khớp Vị Trí Link", "Đã xảy ra lỗi trong quá trình thực thi:\n\n" + str(err_msg))


def main():
    try:
        # Lấy danh sách RevitLinkInstance hiện có
        link_instances = FilteredElementCollector(doc).OfClass(RevitLinkInstance).ToElements()
        loaded_links = []
        for inst in link_instances:
            ldoc = inst.GetLinkDocument()
            if ldoc is not None:
                loaded_links.append(LinkItemWrapper(inst, ldoc))

        # Nạp giao diện WPF an toàn qua codecs.open UTF-8
        if not os.path.exists(XAML_PATH):
            forms.alert(u"Không tìm thấy file giao diện ui.xaml tại:\n" + XAML_PATH, title=u"Lỗi", exitscript=True)
            return

        with codecs.open(XAML_PATH, "r", "utf-8") as f:
            xaml_str = f.read()

        win = AlignRevitLinkWindow(xaml_str, loaded_links)
        win.ShowDialog()

        if not win.is_accepted:
            return

        # Đọc cấu hình từ UI
        is_external = bool(win.RadExternalFile.IsChecked)
        grid1 = str(win.CmbGrid1.SelectedItem)
        grid2 = str(win.CmbGrid2.SelectedItem)
        do_rotation = bool(win.ChkRotation.IsChecked)
        do_z = bool(win.ChkZ.IsChecked)
        level_name = str(win.CmbLevels.SelectedItem) if do_z and win.CmbLevels.SelectedItem else ""
        do_pin = bool(win.ChkPin.IsChecked)

        target_instance = None
        is_new_link = False

        if is_external:
            file_path = win.selected_file_path
            is_relative = bool(win.ChkRelativePath.IsChecked)
            target_instance = link_external_revit_file(file_path, is_relative)
            is_new_link = True
            if not target_instance:
                forms.alert(u"Không thể link file vào mô hình. Vui lòng thử lại!", title=u"Lỗi")
                return
        else:
            selected_item = win.CmbLinks.SelectedItem
            if selected_item:
                target_instance = selected_item.Instance

        if not target_instance:
            forms.alert(u"Không xác định được file Revit Link đích!", title=u"Lỗi")
            return

        # Thực thi Transaction Căn Chỉnh
        execute_alignment(
            link_instance=target_instance,
            grid1_name=grid1,
            grid2_name=grid2,
            do_rotation=do_rotation,
            do_z=do_z,
            level_name=level_name,
            do_pin=do_pin,
            is_newly_linked=is_new_link
        )

    except Exception as ex:
        err_msg = traceback.format_exc()
        UI.TaskDialog.Show("Lỗi Khởi Động Tool", "Không thể khởi động công cụ:\n\n" + str(err_msg))


if __name__ == "__main__":
    main()
