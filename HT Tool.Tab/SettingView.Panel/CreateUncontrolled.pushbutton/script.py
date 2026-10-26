# -*- coding: utf-8 -*-
"""
HT Tool - Create UNCONTROLLED Model
Tự động dọn dẹp và tạo file UNCONTROLLED sạch cho tư vấn/khách hàng.
Cho phép người dùng trực quan chọn danh sách Views/Sheets cần giữ lại.
Author: Hai To
"""

__title__ = "Create\nUncontrolled"
__doc__ = """Tự động tạo file UNCONTROLLED sạch:
- Cho phép người dùng trực quan chọn danh sách Views/Sheets muốn giữ lại.
- Tự động tích chọn sẵn (Pre-checked) các view chuẩn: Starting View ('XX. HPCE_PAGE'), logo 'HPCE.JPG', {3D}, và các 3D view 'STRUCT_*'.
- Tùy chọn xóa sạch Revit Links, CAD Imports, Point Clouds, Images/PDFs.
- Tự động chạy Multi-Pass Purge Unused để làm sạch hoàn toàn mô hình."""
__author__ = "Hai To"

import os
import re
import codecs
import traceback
import clr
import System

clr.AddReference("System")
try:
    clr.AddReference("System.Core")
except Exception:
    pass
clr.AddReference("PresentationCore")
clr.AddReference("PresentationFramework")
clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")

from System.Collections.Generic import List
try:
    from System.Collections.Generic import HashSet
except Exception:
    try:
        import System
        clr.AddReference("System.Core")
        from System.Collections.Generic import HashSet
    except Exception:
        HashSet = None
from Autodesk.Revit import DB
from Autodesk.Revit.UI import TaskDialog, TaskDialogCommonButtons, TaskDialogResult
from pyrevit import revit, forms

doc = revit.doc
uidoc = revit.uidoc

# Bản đồ phân loại ViewType hiển thị thân thiện
VIEW_TYPE_MAP = {
    DB.ViewType.ThreeD: ("3D View", "3D Views"),
    DB.ViewType.FloorPlan: ("Mặt bằng (Floor Plan)", "Mặt bằng (Plans)"),
    DB.ViewType.CeilingPlan: ("Mặt bằng trần (Ceiling)", "Mặt bằng (Plans)"),
    DB.ViewType.EngineeringPlan: ("Mặt bằng kết cấu (Struct)", "Mặt bằng (Plans)"),
    DB.ViewType.AreaPlan: ("Mặt bằng diện tích (Area)", "Mặt bằng (Plans)"),
    DB.ViewType.Section: ("Mặt cắt (Section)", "Mặt cắt & Mặt đứng"),
    DB.ViewType.Elevation: ("Mặt đứng (Elevation)", "Mặt cắt & Mặt đứng"),
    DB.ViewType.DraftingView: ("Bản vẽ 2D (Drafting)", "Drafting & Details"),
    DB.ViewType.Detail: ("Chi tiết (Detail)", "Drafting & Details"),
    DB.ViewType.Legend: ("Chú thích (Legend)", "Schedules & Legends"),
    DB.ViewType.Schedule: ("Bảng thống kê (Schedule)", "Schedules & Legends"),
    DB.ViewType.ColumnSchedule: ("Bảng thống kê cột (Schedule)", "Schedules & Legends"),
    DB.ViewType.PanelSchedule: ("Bảng mạch điện (Schedule)", "Schedules & Legends"),
    DB.ViewType.CostReport: ("Báo cáo chi phí (Report)", "Schedules & Legends"),
    DB.ViewType.LoadsReport: ("Báo cáo tải trọng (Report)", "Schedules & Legends"),
    DB.ViewType.DrawingSheet: ("Bản vẽ phát hành (Sheet)", "Sheets (Bản vẽ)"),
}


class ViewItemWrapper(object):
    """Lớp chứa dữ liệu của từng View hiển thị trên giao diện WPF."""
    def __init__(self, view, is_checked, is_default_keep, type_display, filter_group, badge=""):
        self.View = view
        self.Id = view.Id
        self.Name = view.Name
        self.ViewType = view.ViewType
        self.TypeDisplay = type_display
        self.FilterGroup = filter_group
        self.Badge = badge
        self.IsDefaultKeep = is_default_keep
        self.IsChecked = is_checked


class CreateUncontrolledWindow(forms.WPFWindow):
    """Cửa sổ WPF cho phép người dùng lựa chọn Views cần giữ lại."""
    def __init__(self, xaml_str, view_items):
        forms.WPFWindow.__init__(self, xaml_str, literal_string=True)
        
        self.all_views = view_items
        self.current_display_list = list(self.all_views)
        
        self.is_accepted = False
        self.purge_links = True
        self.purge_cad = True
        self.purge_images = True
        self.purge_pc = True
        self.purge_unused = True

        # Thiết lập ComboBox lọc loại View
        categories = [
            "Tất cả loại View (All)",
            "3D Views",
            "Mặt bằng (Plans)",
            "Mặt cắt & Mặt đứng",
            "Drafting & Details",
            "Schedules & Legends",
            "Sheets (Bản vẽ)"
        ]
        self.CboViewType.ItemsSource = categories
        self.CboViewType.SelectedIndex = 0

        # Gán ItemsSource ban đầu
        self.LstViews.ItemsSource = self.current_display_list
        self.update_summary()

        # Đăng ký sự kiện
        self.TxtSearch.TextChanged += self.on_filter_changed
        self.CboViewType.SelectionChanged += self.on_filter_changed
        
        self.BtnSelectAll.Click += self.on_select_all
        self.BtnDeselectAll.Click += self.on_deselect_all
        self.BtnDefaultKeep.Click += self.on_default_keep
        
        self.BtnApply.Click += self.on_apply
        self.BtnCancel.Click += self.on_cancel

    def update_summary(self):
        """Cập nhật dòng tóm tắt số lượng View."""
        total = len(self.all_views)
        keep = sum(1 for v in self.all_views if v.IsChecked)
        delete = total - keep
        self.TxtSummary.Text = "Tổng cộng: {} views | Đang chọn GIỮ LẠI: {} views | Sẽ XÓA: {} views".format(
            total, keep, delete
        )

    def refresh_list(self):
        """Làm mới ItemsSource của ListView để cập nhật ngay lập tức giao diện."""
        self.LstViews.ItemsSource = None
        self.LstViews.ItemsSource = self.current_display_list
        self.update_summary()

    def on_filter_changed(self, sender, args):
        """Xử lý tìm kiếm thời gian thực và lọc theo nhóm View."""
        keyword = self.TxtSearch.Text.strip().lower() if self.TxtSearch.Text else ""
        selected_cat = self.CboViewType.SelectedItem if self.CboViewType.SelectedItem else "Tất cả loại View (All)"

        filtered = []
        for item in self.all_views:
            # Lọc theo danh mục
            if selected_cat != "Tất cả loại View (All)" and item.FilterGroup != selected_cat:
                continue
            
            # Lọc theo từ khóa
            if keyword:
                name_match = keyword in item.Name.lower()
                type_match = keyword in item.TypeDisplay.lower()
                if not (name_match or type_match):
                    continue

            filtered.append(item)

        self.current_display_list = filtered
        self.refresh_list()

    def on_select_all(self, sender, args):
        """Tích chọn tất cả các view đang hiển thị trong bộ lọc."""
        for item in self.current_display_list:
            item.IsChecked = True
        self.refresh_list()

    def on_deselect_all(self, sender, args):
        """Bỏ tích tất cả các view đang hiển thị trong bộ lọc."""
        for item in self.current_display_list:
            item.IsChecked = False
        self.refresh_list()

    def on_default_keep(self, sender, args):
        """Khôi phục về trạng thái mặc định chuẩn (Starting View, {3D}, STRUCT_*)."""
        for item in self.all_views:
            item.IsChecked = item.IsDefaultKeep
        self.refresh_list()

    def on_cancel(self, sender, args):
        """Đóng cửa sổ không thực hiện."""
        self.is_accepted = False
        self.Close()

    def on_apply(self, sender, args):
        """Xác nhận và tiến hành thực hiện."""
        keep_count = sum(1 for v in self.all_views if v.IsChecked)
        total_count = len(self.all_views)
        delete_count = total_count - keep_count

        if keep_count == 0:
            forms.alert(
                "Bạn cần giữ lại ít nhất một View (ví dụ Starting View hoặc {3D}) để mô hình có thể hiển thị!",
                title="Cảnh báo",
                warn_icon=True
            )
            return

        confirm_msg = (
            "XÁC NHẬN TẠO FILE UNCONTROLLED:\n\n"
            "• Tổng số View trong dự án: {}\n"
            "• Số View được CHỌN GIỮ LẠI: {}\n"
            "• Số View SẼ BỊ XÓA: {}\n"
            "• Xóa Revit Links: {}\n"
            "• Xóa CAD Imports/Links: {}\n"
            "• Xóa Images/PDFs: {}\n"
            "• Multi-Pass Purge Unused: {}\n\n"
            "Bạn có chắc chắn muốn tiến hành xóa và làm sạch mô hình không?".format(
                total_count,
                keep_count,
                delete_count,
                "CÓ" if self.ChkPurgeLinks.IsChecked else "KHÔNG",
                "CÓ" if self.ChkPurgeCAD.IsChecked else "KHÔNG",
                "CÓ" if self.ChkPurgeImages.IsChecked else "KHÔNG",
                "CÓ" if self.ChkPurgeUnused.IsChecked else "KHÔNG"
            )
        )

        confirm = forms.alert(confirm_msg, title="Xác nhận thực hiện", yes=True, no=True)
        if not confirm:
            return

        # Lưu lại trạng thái các tùy chọn footer
        self.purge_links = bool(self.ChkPurgeLinks.IsChecked)
        self.purge_cad = bool(self.ChkPurgeCAD.IsChecked)
        self.purge_images = bool(self.ChkPurgeImages.IsChecked)
        self.purge_pc = bool(self.ChkPurgePointClouds.IsChecked)
        self.purge_unused = bool(self.ChkPurgeUnused.IsChecked)

        self.is_accepted = True
        self.Close()


def main():
    if not doc:
        forms.alert("Không tìm thấy dự án Revit nào đang mở!", title="Create Uncontrolled", exitscript=True)
        return

    try:
        # 1. Thu thập thông tin View đang mở và Starting View
        open_view_ids = [uv.ViewId for uv in uidoc.GetOpenUIViews()]
        starting_v_settings = DB.StartingViewSettings.GetStartingViewSettings(doc)
        starting_v_id = starting_v_settings.ViewId if starting_v_settings else DB.ElementId.InvalidElementId

        # 2. Quét toàn bộ Views & Sheets trong mô hình
        all_views_collector = DB.FilteredElementCollector(doc).OfClass(DB.View).ToElements()
        
        view_items = []
        for v in all_views_collector:
            # Bỏ qua View Templates và System Browser
            if v.IsTemplate:
                continue
            if v.ViewType in [DB.ViewType.ProjectBrowser, DB.ViewType.SystemBrowser, DB.ViewType.Undefined, DB.ViewType.Internal]:
                continue
            # Bỏ qua Sheet Placeholder rác
            if hasattr(v, "IsPlaceholder") and v.IsPlaceholder:
                continue

            v_id = v.Id
            v_name = v.Name
            v_type = v.ViewType

            # Xác định quy tắc mặc định chuẩn (Default Keep)
            is_starting = (v_id == starting_v_id or v_name == "XX. HPCE_PAGE")
            is_open_3d = (v_id in open_view_ids and v_type == DB.ViewType.ThreeD)
            is_struct_3d = (v_type == DB.ViewType.ThreeD and (v_name in ["{3D}", "{3D - HAI}"] or v_name.startswith("STRUCT_")))

            is_default_keep = is_starting or is_open_3d or is_struct_3d

            # Tạo nhãn phân loại hiển thị
            type_info = VIEW_TYPE_MAP.get(v_type, (str(v_type), "Khác"))
            type_display = type_info[0]
            filter_group = type_info[1]

            badge = ""
            if is_starting:
                badge = "[Starting View]"
            elif is_struct_3d:
                badge = "[3D Publish]"
            elif is_open_3d:
                badge = "[3D Đang mở]"

            # Thêm vào danh sách ViewItem
            view_items.append(ViewItemWrapper(
                view=v,
                is_checked=is_default_keep,
                is_default_keep=is_default_keep,
                type_display=type_display,
                filter_group=filter_group,
                badge=badge
            ))

        # Sắp xếp danh sách: View mặc định lên đầu, sau đó theo Tên
        view_items.sort(key=lambda x: (0 if x.IsDefaultKeep else 1, x.TypeDisplay, x.Name))

        # 3. Đọc file XAML và khởi chạy cửa sổ WPF
        xaml_path = os.path.join(os.path.dirname(__file__), "ui.xaml")
        if not os.path.exists(xaml_path):
            forms.alert("Không tìm thấy file giao diện ui.xaml tại:\n" + xaml_path, title="Lỗi", exitscript=True)
            return

        with codecs.open(xaml_path, "r", encoding="utf-8") as f:
            xaml_str = f.read()

        win = CreateUncontrolledWindow(xaml_str, view_items)
        win.ShowDialog()

        if not win.is_accepted:
            return

        # 4. Tập hợp danh sách các phần tử cần xóa
        ids_to_keep = set([item.Id for item in win.all_views if item.IsChecked])
        ids_to_delete = List[DB.ElementId]()
        deleted_summary = {}

        # A. Xóa các Views/Sheets không được chọn
        for item in win.all_views:
            if item.Id not in ids_to_keep:
                ids_to_delete.Add(item.Id)
                grp = item.FilterGroup
                deleted_summary[grp] = deleted_summary.get(grp, 0) + 1

        # B. Xử lý an toàn Active View: Nếu Active View hiện tại nằm trong danh sách bị xóa,
        # cần chuyển Active View sang một trong các View được giữ lại trước khi xóa!
        if uidoc and uidoc.ActiveView and uidoc.ActiveView.Id in ids_to_delete:
            switched = False
            for item in win.all_views:
                if item.Id in ids_to_keep and item.ViewType != DB.ViewType.DrawingSheet:
                    try:
                        uidoc.ActiveView = item.View
                        switched = True
                        break
                    except Exception:
                        pass
            if not switched:
                # Nếu không có 2D/3D view nào khác, thử chuyển sang view đầu tiên được giữ
                for item in win.all_views:
                    if item.Id in ids_to_keep:
                        try:
                            uidoc.ActiveView = item.View
                            break
                        except Exception:
                            pass

        # C. Thu thập Links & CAD Imports
        if win.purge_links:
            rvt_inst = list(DB.FilteredElementCollector(doc).OfClass(DB.RevitLinkInstance))
            rvt_type = list(DB.FilteredElementCollector(doc).OfClass(DB.RevitLinkType))
            for inst in rvt_inst:
                ids_to_delete.Add(inst.Id)
            for lt in rvt_type:
                ids_to_delete.Add(lt.Id)
            if rvt_inst or rvt_type:
                deleted_summary["Revit Links"] = len(rvt_inst) + len(rvt_type)

        if win.purge_cad:
            cad_imports = list(DB.FilteredElementCollector(doc).OfClass(DB.ImportInstance))
            for imp in cad_imports:
                ids_to_delete.Add(imp.Id)
            if cad_imports:
                deleted_summary["CAD Imports/Links"] = len(cad_imports)

        # D. Thu thập Images / PDFs (Bảo vệ HPCE.JPG)
        if win.purge_images:
            img_count = 0
            for img in DB.FilteredElementCollector(doc).OfClass(DB.ImageType):
                param = img.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
                img_name = param.AsString() if param else str(img.Id)
                if "HPCE.JPG" not in img_name.upper():
                    ids_to_delete.Add(img.Id)
                    img_count += 1
            if img_count > 0:
                deleted_summary["Images / PDFs"] = img_count

        # E. Thu thập Point Clouds
        if win.purge_pc:
            try:
                pc_list = list(DB.FilteredElementCollector(doc).OfClass(DB.PointCloudInstance))
                for pc in pc_list:
                    ids_to_delete.Add(pc.Id)
                if pc_list:
                    deleted_summary["Point Clouds"] = len(pc_list)
            except Exception:
                pass

        # 5. Tiến hành Xóa đối tượng trong Transaction
        total_deleted = 0
        if ids_to_delete.Count > 0:
            with revit.Transaction("HT Tool - Create Uncontrolled Model"):
                del_result = doc.Delete(ids_to_delete)
                total_deleted = len(del_result)

        # 6. Multi-Pass Purge Unused triệt để
        total_purged = 0
        purge_passes = 0
        if win.purge_unused and hasattr(doc, 'GetUnusedElements'):
            pass_num = 1
            while True:
                if HashSet is not None:
                    unused_ids = doc.GetUnusedElements(HashSet[DB.ElementId]())
                else:
                    unused_ids = doc.GetUnusedElements(List[DB.ElementId]())
                if not unused_ids or len(unused_ids) == 0:
                    break

                with revit.Transaction("HT Tool - Purge Unused (Pass {})".format(pass_num)):
                    purged = doc.Delete(unused_ids)
                    total_purged += len(purged)

                pass_num += 1
                if pass_num > 10:
                    break
            purge_passes = pass_num - 1

        # 7. Báo cáo kết quả chi tiết
        kept_names = [item.Name for item in win.all_views if item.IsChecked]
        kept_preview = ", ".join(kept_names[:8])
        if len(kept_names) > 8:
            kept_preview += " ... (và {} view khác)".format(len(kept_names) - 8)

        summary_lines = []
        for k, v in sorted(deleted_summary.items()):
            summary_lines.append("  • {}: {} elements".format(k, v))
        summary_text = "\n".join(summary_lines) if summary_lines else "  • Không có đối tượng nào cần xóa."

        msg = (
            "ĐÃ TẠO FILE UNCONTROLLED THÀNH CÔNG!\n\n"
            "1. Các View được GIỮ LẠI (Tổng {} views):\n"
            "   {}\n\n"
            "2. Các thành phần ĐÃ XÓA (Tổng {} elements):\n"
            "{}\n\n"
            "3. Multi-Pass Purge Unused:\n"
            "   • Số vòng quét: {}\n"
            "   • Đã dọn sạch: {} unused elements.\n\n"
            "Mô hình đã được làm sạch hoàn toàn theo đúng lựa chọn của bạn!"
        ).format(len(kept_names), kept_preview, total_deleted, summary_text, purge_passes, total_purged)

        forms.alert(msg, title="Hoàn tất Create Uncontrolled", warn_icon=False)

    except Exception as e:
        forms.alert(
            "Đã xảy ra lỗi trong quá trình xử lý:\n{}\n\n{}".format(str(e), traceback.format_exc()),
            title="Lỗi xử lý",
            warn_icon=True
        )


if __name__ == "__main__":
    main()
