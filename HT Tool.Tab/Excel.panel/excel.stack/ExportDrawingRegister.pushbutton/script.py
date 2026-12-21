# -*- coding: utf-8 -*-
"""
HT Tool - Export Drawing Issue Register to Excel
Tự động xuất Sổ Đăng Ký Bản Vẽ & Ma Trận Lịch Sử Revision ra file Excel chuẩn mẫu.
Hỗ trợ lọc & sắp xếp Sheet Assembly (Sheet Name -> Sheet Number) theo từng tầng.
Hỗ trợ tương thích toàn diện Revit 2024, 2025, 2026.
Author: Hai To
"""

__title__ = "Drawing\nRegister"
__author__ = "Hai To"

import os
import re
import sys
import clr
import System

clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")
clr.AddReference("System.Windows.Forms")
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
clr.AddReference("System.Xml")

from Autodesk.Revit.UI import (
    TaskDialog,
    TaskDialogCommonButtons,
    TaskDialogResult,
)
from System.IO import StringReader
from System.Xml import XmlReader
from System.Windows import (
    CornerRadius,
    FontWeights,
    GridLength,
    GridUnitType,
    HorizontalAlignment,
    Thickness,
    VerticalAlignment,
    Visibility,
)
from System.Windows.Controls import (
    Border,
    CheckBox,
    ColumnDefinition,
    Grid,
    Orientation,
    StackPanel,
    TextBlock,
)
from System.Windows.Interop import WindowInteropHelper
from System.Windows.Markup import XamlReader
from System.Windows.Media import BrushConverter
from System.Windows.Forms import SaveFileDialog, DialogResult
from pyrevit import revit

_TAB_ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
_ASM_SHARED = os.path.join(_TAB_ROOT, "Assembly.panel", "shared_ui")
if _ASM_SHARED not in sys.path:
    sys.path.insert(0, _ASM_SHARED)

import drawing_register_core as reg_core
try:
    reload(reg_core)
except Exception:
    try:
        import imp
        reg_core = imp.reload(reg_core)
    except Exception:
        pass
natural_sort_key = reg_core.natural_sort_key
sort_sheet_items = reg_core.sort_sheet_items

doc = revit.doc
uidoc = revit.uidoc


FILTER_WINDOW_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="HT Tool - Lọc &amp; Sắp Xếp Drawing Register"
        Width="940" Height="690" MinWidth="780" MinHeight="560"
        Background="#F4F6F9" FontFamily="Segoe UI" FontSize="12.5"
        WindowStartupLocation="CenterScreen">
    <Grid Margin="14">
        <Grid.RowDefinitions>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="240"/>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="*"/>
            <RowDefinition Height="Auto"/>
        </Grid.RowDefinitions>

        <!-- HEADER -->
        <Border Grid.Row="0" Background="#1C3D6C" CornerRadius="6" Padding="14,10" Margin="0,0,0,10">
            <DockPanel LastChildFill="True">
                <TextBlock x:Name="TxtHeaderStats" DockPanel.Dock="Right" VerticalAlignment="Center"
                           Foreground="#DCE6F5" FontSize="12" FontWeight="SemiBold"/>
                <StackPanel>
                    <TextBlock Text="LỌC &amp; SẮP XẾP SỔ ĐĂNG KÝ BẢN VẼ (DRAWING REGISTER)"
                               Foreground="White" FontSize="15" FontWeight="Bold"/>
                    <TextBlock Text="Chọn nhóm tầng và Sheet Name cần xuất. Sheet Assembly mặc định sắp xếp theo Sheet Name trước, rồi đến Sheet Number."
                               Foreground="#C9D8EE" FontSize="11.5" Margin="0,2,0,0"/>
                </StackPanel>
            </DockPanel>
        </Border>

        <!-- FILTER PANELS -->
        <Grid Grid.Row="1" Margin="0,0,0,10">
            <Grid.ColumnDefinitions>
                <ColumnDefinition Width="320"/>
                <ColumnDefinition Width="10"/>
                <ColumnDefinition Width="*"/>
            </Grid.ColumnDefinitions>

            <!-- LEFT: GROUPS / LEVELS -->
            <Border Grid.Column="0" Background="White" BorderBrush="#D0D7E2" BorderThickness="1" CornerRadius="6" Padding="10">
                <Grid>
                    <Grid.RowDefinitions>
                        <RowDefinition Height="Auto"/>
                        <RowDefinition Height="Auto"/>
                        <RowDefinition Height="*"/>
                    </Grid.RowDefinitions>
                    <TextBlock Grid.Row="0" Text="1. Lọc theo Nhóm / Tầng" FontWeight="Bold" Foreground="#1C3D6C" Margin="0,0,0,6"/>
                    <StackPanel Grid.Row="1" Orientation="Horizontal" Margin="0,0,0,6">
                        <Button x:Name="BtnGrpAll" Content="Chọn tất cả" Padding="8,3" Margin="0,0,6,0"
                                Background="#EEF2F8" BorderBrush="#B8C4D8" Cursor="Hand"/>
                        <Button x:Name="BtnGrpNone" Content="Bỏ chọn" Padding="8,3"
                                Background="#F7F7F7" BorderBrush="#CCCCCC" Cursor="Hand"/>
                    </StackPanel>
                    <ScrollViewer Grid.Row="2" VerticalScrollBarVisibility="Auto">
                        <StackPanel x:Name="PnlGroups"/>
                    </ScrollViewer>
                </Grid>
            </Border>

            <!-- RIGHT: SHEET NAMES -->
            <Border Grid.Column="2" Background="White" BorderBrush="#D0D7E2" BorderThickness="1" CornerRadius="6" Padding="10">
                <Grid>
                    <Grid.RowDefinitions>
                        <RowDefinition Height="Auto"/>
                        <RowDefinition Height="Auto"/>
                        <RowDefinition Height="*"/>
                    </Grid.RowDefinitions>
                    <DockPanel Grid.Row="0" Margin="0,0,0,6">
                        <TextBlock Text="2. Lọc theo Sheet Name (Assembly &amp; Sheet thường)"
                                   FontWeight="Bold" Foreground="#1C3D6C" VerticalAlignment="Center"/>
                        <TextBox x:Name="TxtSearch" Width="210" HorizontalAlignment="Right"
                                 Padding="6,3" BorderBrush="#B8C4D8" ToolTip="Tìm nhanh theo Sheet Name"/>
                    </DockPanel>
                    <StackPanel Grid.Row="1" Orientation="Horizontal" Margin="0,0,0,6">
                        <Button x:Name="BtnNameAll" Content="Chọn tất cả" Padding="8,3" Margin="0,0,6,0"
                                Background="#EEF2F8" BorderBrush="#B8C4D8" Cursor="Hand"/>
                        <Button x:Name="BtnNameAsmOnly" Content="Chỉ Assembly" Padding="8,3" Margin="0,0,6,0"
                                Background="#E6F4EA" BorderBrush="#9AC9A7" Foreground="#175C2C" FontWeight="SemiBold" Cursor="Hand"/>
                        <Button x:Name="BtnNameNormalOnly" Content="Chỉ Sheet thường" Padding="8,3" Margin="0,0,6,0"
                                Background="#FFF4E5" BorderBrush="#E5B97C" Foreground="#7A4400" Cursor="Hand"/>
                        <Button x:Name="BtnNameNone" Content="Bỏ chọn" Padding="8,3"
                                Background="#F7F7F7" BorderBrush="#CCCCCC" Cursor="Hand"/>
                    </StackPanel>
                    <ScrollViewer Grid.Row="2" VerticalScrollBarVisibility="Auto">
                        <StackPanel x:Name="PnlSheetNames"/>
                    </ScrollViewer>
                </Grid>
            </Border>
        </Grid>

        <!-- SORT OPTION BAR -->
        <Border Grid.Row="2" Background="#EDF3FB" BorderBrush="#C2D3EA" BorderThickness="1" CornerRadius="5" Padding="10,7" Margin="0,0,0,10">
            <DockPanel LastChildFill="False">
                <CheckBox x:Name="ChkSortAsmByName" IsChecked="True" VerticalAlignment="Center"
                          FontWeight="SemiBold" Foreground="#1C3D6C"
                          Content="Sắp xếp Sheet Assembly theo Sheet Name trước, rồi đến Sheet Number (trong từng tầng)"/>
                <TextBlock x:Name="TxtPreviewCount" DockPanel.Dock="Right" VerticalAlignment="Center"
                           Foreground="#2E4A70" FontWeight="SemiBold"/>
            </DockPanel>
        </Border>

        <!-- LIVE PREVIEW -->
        <Border Grid.Row="3" Background="White" BorderBrush="#D0D7E2" BorderThickness="1" CornerRadius="6" Padding="10" Margin="0,0,0,10">
            <Grid>
                <Grid.RowDefinitions>
                    <RowDefinition Height="Auto"/>
                    <RowDefinition Height="Auto"/>
                    <RowDefinition Height="*"/>
                </Grid.RowDefinitions>
                <TextBlock Grid.Row="0" Text="3. Xem trước thứ tự xuất ra Excel" FontWeight="Bold" Foreground="#1C3D6C" Margin="0,0,0,6"/>
                <Border Grid.Row="1" Background="#1C3D6C" Padding="8,5" CornerRadius="3,3,0,0">
                    <Grid>
                        <Grid.ColumnDefinitions>
                            <ColumnDefinition Width="42"/>
                            <ColumnDefinition Width="135"/>
                            <ColumnDefinition Width="85"/>
                            <ColumnDefinition Width="165"/>
                            <ColumnDefinition Width="*"/>
                        </Grid.ColumnDefinitions>
                        <TextBlock Grid.Column="0" Text="#" Foreground="White" FontWeight="Bold"/>
                        <TextBlock Grid.Column="1" Text="NHÓM / TẦNG" Foreground="White" FontWeight="Bold"/>
                        <TextBlock Grid.Column="2" Text="LOẠI" Foreground="White" FontWeight="Bold"/>
                        <TextBlock Grid.Column="3" Text="SHEET NUMBER" Foreground="White" FontWeight="Bold"/>
                        <TextBlock Grid.Column="4" Text="SHEET NAME" Foreground="White" FontWeight="Bold"/>
                    </Grid>
                </Border>
                <ListBox x:Name="LstPreview" Grid.Row="2" BorderBrush="#D0D7E2" BorderThickness="1,0,1,1"
                         ScrollViewer.HorizontalScrollBarVisibility="Disabled"
                         HorizontalContentAlignment="Stretch"/>
            </Grid>
        </Border>

        <!-- FOOTER BUTTONS -->
        <DockPanel Grid.Row="4" LastChildFill="False">
            <TextBlock x:Name="TxtFooterSummary" DockPanel.Dock="Left" VerticalAlignment="Center"
                       Foreground="#333333" FontWeight="SemiBold"/>
            <StackPanel DockPanel.Dock="Right" Orientation="Horizontal">
                <Button x:Name="BtnCancel" Content="Hủy" Width="95" Height="34" Margin="0,0,8,0"
                        Background="#F0F0F0" BorderBrush="#BBBBBB" Cursor="Hand"/>
                <Button x:Name="BtnExport" Content="Xuất Excel" Width="170" Height="34"
                        Background="#1C3D6C" Foreground="White" FontWeight="Bold" BorderBrush="#142C4F" Cursor="Hand"/>
            </StackPanel>
        </DockPanel>
    </Grid>
</Window>
"""


def _make_brush(hex_str):
    return BrushConverter().ConvertFromString(hex_str)


def show_filter_dialog(all_items):
    """
    Hiển thị hộp thoại WPF cho người dùng chọn lọc Nhóm/Tầng & Sheet Name,
    xem trước thứ tự sắp xếp Sheet Assembly (Sheet Name -> Sheet Number),
    trả về danh sách sheet đã lọc & sắp xếp (hoặc None nếu Hủy).
    """
    win = XamlReader.Load(XmlReader.Create(StringReader(FILTER_WINDOW_XAML)))

    try:
        proc = System.Diagnostics.Process.GetCurrentProcess()
        if proc and proc.MainWindowHandle != System.IntPtr.Zero:
            WindowInteropHelper(win).Owner = proc.MainWindowHandle
    except Exception:
        pass

    txt_header_stats = win.FindName("TxtHeaderStats")
    pnl_groups = win.FindName("PnlGroups")
    pnl_sheet_names = win.FindName("PnlSheetNames")
    txt_search = win.FindName("TxtSearch")
    chk_sort_asm = win.FindName("ChkSortAsmByName")
    txt_preview_count = win.FindName("TxtPreviewCount")
    lst_preview = win.FindName("LstPreview")
    txt_footer = win.FindName("TxtFooterSummary")
    btn_grp_all = win.FindName("BtnGrpAll")
    btn_grp_none = win.FindName("BtnGrpNone")
    btn_name_all = win.FindName("BtnNameAll")
    btn_name_asm = win.FindName("BtnNameAsmOnly")
    btn_name_normal = win.FindName("BtnNameNormalOnly")
    btn_name_none = win.FindName("BtnNameNone")
    btn_cancel = win.FindName("BtnCancel")
    btn_export = win.FindName("BtnExport")

    total_all = len(all_items)
    total_asm = sum(1 for x in all_items if x["is_assembly"])
    total_norm = total_all - total_asm
    txt_header_stats.Text = "Tổng: {} bản vẽ ({} thường | {} Assembly)".format(
        total_all, total_norm, total_asm
    )

    brush_asm_bg = _make_brush("#E6F4EA")
    brush_asm_fg = _make_brush("#175C2C")
    brush_norm_bg = _make_brush("#EEF2F8")
    brush_norm_fg = _make_brush("#2E4A70")
    brush_dark = _make_brush("#1E1E1E")
    brush_muted = _make_brush("#555555")

    state = {
        "updating": False,
        "confirmed": False,
        "result": [],
    }

    # --- 1. Xây dựng danh sách checkbox Nhóm / Tầng ---
    group_counts = {}
    for x in all_items:
        gk = (x["order"], x["group_title"])
        group_counts[gk] = group_counts.get(gk, 0) + 1

    sorted_groups = sorted(group_counts.keys(), key=lambda g: g[0])
    group_checkboxes = {}  # (order, title) -> CheckBox

    for gk in sorted_groups:
        grp_label = gk[1] if gk[1] else "Bản vẽ chung / Layout"
        cb = CheckBox()
        cb.Content = "{} ({})".format(grp_label, group_counts[gk])
        cb.IsChecked = True
        cb.Margin = Thickness(2, 3, 2, 3)
        pnl_groups.Children.Add(cb)
        group_checkboxes[gk] = cb

    # --- 2. Xây dựng danh sách checkbox Sheet Name (tách rõ Assembly / Thường) ---
    name_counts = {}
    for x in all_items:
        nk = (x["is_assembly"], x["name"])
        name_counts[nk] = name_counts.get(nk, 0) + 1

    # Xếp Assembly lên trước (natural sort theo tên), rồi Sheet thường
    sorted_names = sorted(
        name_counts.keys(),
        key=lambda k: (0 if k[0] else 1, natural_sort_key(k[1]))
    )
    name_entries = []  # list of dict: {key, cb, search_text}

    for nk in sorted_names:
        is_asm, s_name = nk
        cnt = name_counts[nk]
        cb = CheckBox()
        cb.IsChecked = True
        cb.Margin = Thickness(2, 3, 2, 3)
        cb.VerticalContentAlignment = VerticalAlignment.Center

        row_sp = StackPanel()
        row_sp.Orientation = Orientation.Horizontal

        badge = Border()
        badge.CornerRadius = CornerRadius(3)
        badge.Padding = Thickness(5, 1, 5, 1)
        badge.Margin = Thickness(0, 0, 6, 0)
        badge.Background = brush_asm_bg if is_asm else brush_norm_bg
        badge_tb = TextBlock()
        badge_tb.Text = "ASM" if is_asm else "THƯỜNG"
        badge_tb.FontSize = 10.5
        badge_tb.FontWeight = FontWeights.Bold
        badge_tb.Foreground = brush_asm_fg if is_asm else brush_norm_fg
        badge.Child = badge_tb

        lbl = TextBlock()
        lbl.Text = "{}  ({})".format(s_name, cnt)
        lbl.Foreground = brush_dark
        lbl.VerticalAlignment = VerticalAlignment.Center

        row_sp.Children.Add(badge)
        row_sp.Children.Add(lbl)
        cb.Content = row_sp

        pnl_sheet_names.Children.Add(cb)
        name_entries.append({
            "key": nk,
            "cb": cb,
            "search_text": (s_name or "").lower(),
        })

    def get_filtered_sorted():
        sel_groups = set(gk for gk, cb in group_checkboxes.items() if bool(cb.IsChecked))
        sel_names = set(e["key"] for e in name_entries if bool(e["cb"].IsChecked))
        filtered = [
            x for x in all_items
            if (x["order"], x["group_title"]) in sel_groups
            and (x["is_assembly"], x["name"]) in sel_names
        ]
        return sort_sheet_items(filtered, sort_assembly_by_name=bool(chk_sort_asm.IsChecked))

    def build_preview_row(idx, item):
        g = Grid()
        g.Margin = Thickness(2, 1, 2, 1)
        widths = [
            GridLength(42),
            GridLength(135),
            GridLength(85),
            GridLength(165),
            GridLength(1, GridUnitType.Star),
        ]
        for w in widths:
            cd = ColumnDefinition()
            cd.Width = w
            g.ColumnDefinitions.Add(cd)

        grp_lbl = item["group_title"] if item["group_title"] else "Layout / Chung"
        type_lbl = "Assembly" if item["is_assembly"] else "Thường"

        tb0 = TextBlock()
        tb0.Text = str(idx)
        tb0.Foreground = brush_muted
        Grid.SetColumn(tb0, 0)

        tb1 = TextBlock()
        tb1.Text = grp_lbl
        tb1.Foreground = brush_muted
        Grid.SetColumn(tb1, 1)

        tb2 = TextBlock()
        tb2.Text = type_lbl
        tb2.FontWeight = FontWeights.SemiBold
        tb2.Foreground = brush_asm_fg if item["is_assembly"] else brush_norm_fg
        Grid.SetColumn(tb2, 2)

        tb3 = TextBlock()
        tb3.Text = item["number"]
        tb3.FontWeight = FontWeights.SemiBold
        tb3.Foreground = brush_dark
        Grid.SetColumn(tb3, 3)

        tb4 = TextBlock()
        tb4.Text = item["name"]
        tb4.Foreground = brush_dark
        Grid.SetColumn(tb4, 4)

        g.Children.Add(tb0)
        g.Children.Add(tb1)
        g.Children.Add(tb2)
        g.Children.Add(tb3)
        g.Children.Add(tb4)
        return g

    def refresh_preview(sender=None, args=None):
        if state["updating"]:
            return
        ordered = get_filtered_sorted()
        state["result"] = ordered

        lst_preview.Items.Clear()
        for i, item in enumerate(ordered, 1):
            lst_preview.Items.Add(build_preview_row(i, item))

        n_sel = len(ordered)
        n_asm = sum(1 for x in ordered if x["is_assembly"])
        n_norm = n_sel - n_asm

        txt_preview_count.Text = "Hiển thị: {} bản vẽ".format(n_sel)
        txt_footer.Text = "Đã chọn: {} / {} bản vẽ ({} thường, {} Assembly)".format(
            n_sel, total_all, n_norm, n_asm
        )
        btn_export.Content = "Xuất Excel ({})".format(n_sel)
        btn_export.IsEnabled = n_sel > 0

    def apply_search_filter(sender=None, args=None):
        q = (txt_search.Text or "").strip().lower()
        for e in name_entries:
            if (not q) or (q in e["search_text"]):
                e["cb"].Visibility = Visibility.Visible
            else:
                e["cb"].Visibility = Visibility.Collapsed

    # Gắn sự kiện cho các checkbox
    for cb in group_checkboxes.values():
        cb.Checked += refresh_preview
        cb.Unchecked += refresh_preview

    for e in name_entries:
        e["cb"].Checked += refresh_preview
        e["cb"].Unchecked += refresh_preview

    chk_sort_asm.Checked += refresh_preview
    chk_sort_asm.Unchecked += refresh_preview
    txt_search.TextChanged += apply_search_filter

    # Nút chọn nhanh nhóm tầng
    def on_grp_all(sender, args):
        state["updating"] = True
        for cb in group_checkboxes.values():
            cb.IsChecked = True
        state["updating"] = False
        refresh_preview()

    def on_grp_none(sender, args):
        state["updating"] = True
        for cb in group_checkboxes.values():
            cb.IsChecked = False
        state["updating"] = False
        refresh_preview()

    # Nút chọn nhanh Sheet Name (tác động lên các mục đang hiển thị theo ô tìm kiếm)
    def on_name_all(sender, args):
        state["updating"] = True
        for e in name_entries:
            if e["cb"].Visibility == Visibility.Visible:
                e["cb"].IsChecked = True
        state["updating"] = False
        refresh_preview()

    def on_name_none(sender, args):
        state["updating"] = True
        for e in name_entries:
            if e["cb"].Visibility == Visibility.Visible:
                e["cb"].IsChecked = False
        state["updating"] = False
        refresh_preview()

    def on_name_asm_only(sender, args):
        state["updating"] = True
        for e in name_entries:
            e["cb"].IsChecked = bool(e["key"][0])
        state["updating"] = False
        refresh_preview()

    def on_name_normal_only(sender, args):
        state["updating"] = True
        for e in name_entries:
            e["cb"].IsChecked = not bool(e["key"][0])
        state["updating"] = False
        refresh_preview()

    def on_cancel(sender, args):
        state["confirmed"] = False
        win.Close()

    def on_export(sender, args):
        state["confirmed"] = True
        win.Close()

    btn_grp_all.Click += on_grp_all
    btn_grp_none.Click += on_grp_none
    btn_name_all.Click += on_name_all
    btn_name_none.Click += on_name_none
    btn_name_asm.Click += on_name_asm_only
    btn_name_normal.Click += on_name_normal_only
    btn_cancel.Click += on_cancel
    btn_export.Click += on_export

    refresh_preview()
    win.ShowDialog()

    if not state["confirmed"]:
        return None
    return state["result"]


def run():
    if not doc:
        TaskDialog.Show("HT Tool - Drawing Register", "Không tìm thấy dự án Revit đang mở!")
        return

    # 1 & 2. Thu thập danh sách Sheets, Revision & phân nhóm theo Tầng qua shared core
    reg_data = reg_core.collect_drawing_register_data(doc, sort_assembly_by_name=True)
    all_sheet_items = reg_data["rows"]
    if not all_sheet_items:
        TaskDialog.Show("HT Tool - Drawing Register", "Không tìm thấy Sheet (Bản vẽ) nào trong dự án!")
        return

    # 3. Hộp thoại lọc & xem trước sắp xếp (Assembly: Sheet Name -> Sheet Number)
    sheets_with_group = show_filter_dialog(all_sheet_items)
    if not sheets_with_group:
        return

    # 4. Lọc danh sách đợt Revision có ngày phát hành (ưu tiên các đợt có dùng trên sheet đã chọn)
    revisions = reg_core.resolve_active_revisions(reg_data["revisions"], sheets_with_group, drop_unused=True)
    if not revisions:
        TaskDialog.Show("HT Tool - Drawing Register", "Dự án hiện tại chưa có đợt Revision hợp lệ (có ngày phát hành) nào để xuất!")
        return

    # 5. Thu thập thông tin dự án & chọn nơi lưu
    proj_name = reg_data["proj_name"]
    proj_number = reg_data["proj_number"]

    clean_pname = re.sub(r'[\\/*?:"<>|]', "_", proj_name).strip()
    clean_pnum = re.sub(r'[\\/*?:"<>|]', "_", proj_number).strip()
    default_filename = "{} - {} - Drawing Register.xlsx".format(clean_pnum, clean_pname)

    sfd = SaveFileDialog()
    sfd.Title = "Lưu Sổ Đăng Ký Bản Vẽ (Drawing Register) - HT Tool"
    sfd.Filter = "Excel Workbook (*.xlsx)|*.xlsx"
    sfd.FileName = default_filename

    if sfd.ShowDialog() != DialogResult.OK:
        return

    save_path = sfd.FileName

    try:
        reg_core.export_drawing_register_xlsx(sheets_with_group, revisions, save_path, proj_name, proj_number)

        exported_asm = sum(1 for x in sheets_with_group if x["is_assembly"])
        exported_norm = len(sheets_with_group) - exported_asm

        td = TaskDialog("HT Tool - Drawing Register")
        td.MainInstruction = "Xuất Sổ Đăng Ký Bản Vẽ Thành Công!"
        td.MainContent = (
            "Đã xuất dữ liệu ra file Excel chuẩn mẫu hoàn tất:\n\n"
            "• Tổng số bản vẽ đã xuất: {} ({} thường, {} Assembly)\n"
            "• Tổng số đợt Revision: {}\n"
            "• Đường dẫn lưu:\n{}\n\n"
            "Bạn có muốn mở file Excel ngay bây giờ không?".format(
                len(sheets_with_group),
                exported_norm,
                exported_asm,
                len(revisions),
                save_path,
            )
        )
        td.CommonButtons = TaskDialogCommonButtons.Yes | TaskDialogCommonButtons.No
        if td.Show() == TaskDialogResult.Yes:
            try:
                os.startfile(save_path)
            except Exception as open_err:
                TaskDialog.Show("HT Tool - Thông Báo", "Không thể tự động mở file: " + str(open_err))

    except Exception as ex:
        TaskDialog.Show("HT Tool - Lỗi Xuất Drawing Register", "Có lỗi xảy ra trong quá trình xuất Excel: " + str(ex))


if __name__ == "__main__":
    run()
