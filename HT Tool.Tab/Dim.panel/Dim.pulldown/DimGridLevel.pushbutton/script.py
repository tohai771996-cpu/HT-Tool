# -*- coding: utf-8 -*-
"""
pyRevit Script: Dim Grid & Level (Kích Thước Lưới Trục & Cao Độ)
Tác giả: Antigravity AI
Chức năng: Tự động đánh kích thước (Dim) cho hệ Lưới Trục (Grid) và Cao Độ (Level) với tính năng ghi nhớ lựa chọn người dùng.
"""

import os
import sys
import json
import clr

clr.AddReference('RevitAPI')
clr.AddReference('RevitAPIUI')

from Autodesk.Revit.DB import (
    FilteredElementCollector,
    Grid,
    Level,
    View,
    ViewType,
    XYZ,
    Line,
    Reference,
    ReferenceArray,
    DatumExtentType,
    Transaction,
    BuiltInCategory
)
from Autodesk.Revit.UI.Selection import ObjectType, ISelectionFilter
from Autodesk.Revit.Exceptions import OperationCanceledException

from pyrevit import revit, DB, UI, forms, script

logger = script.get_logger()
doc = revit.doc
uidoc = revit.uidoc

current_dir = os.path.dirname(os.path.abspath(__file__))
xaml_file = os.path.join(current_dir, "ui.xaml")
settings_file = os.path.join(current_dir, "settings.json")

def load_settings():
    defaults = {
        "check_grid": True,
        "check_level": True,
        "do_segment": True,
        "do_overall": True,
        "grid_dir_choice": "both",
        "offset_val": "3.0",
        "use_pick_point": True,
        "scope_active": True
    }
    try:
        from ht_core import user_config
        return user_config.load_config("DimGridLevel", defaults=defaults, default_json_path=settings_file)
    except Exception:
        if os.path.exists(settings_file):
            try:
                with open(settings_file, "r") as f:
                    defaults.update(json.load(f))
            except Exception:
                pass
        return defaults

def save_settings(data):
    try:
        from ht_core import user_config
        user_config.save_config("DimGridLevel", data)
    except Exception as ex:
        logger.warning(u"Không thể lưu settings: {}".format(ex))

class GridLevelSelectionFilter(ISelectionFilter):
    def __init__(self, allow_grid, allow_level):
        self.allow_grid = allow_grid
        self.allow_level = allow_level

    def AllowElement(self, elem):
        if not elem:
            return False
        if self.allow_grid and isinstance(elem, Grid):
            return True
        if self.allow_level and isinstance(elem, Level):
            return True
        return False

    def AllowReference(self, ref, pos):
        return False

class DimGridLevelView(forms.WPFWindow):
    def __init__(self, xaml_path, settings):
        forms.WPFWindow.__init__(self, xaml_path)
        self.is_accepted = False

        # Restore saved settings
        try:
            self.ChkGrid.IsChecked = settings.get("check_grid", True)
            self.ChkLevel.IsChecked = settings.get("check_level", True)
            self.ChkSegmentDim.IsChecked = settings.get("do_segment", True)
            self.ChkOverallDim.IsChecked = settings.get("do_overall", True)

            grid_dir = settings.get("grid_dir_choice", "both")
            if grid_dir == "vert":
                self.RadioGridVert.IsChecked = True
            elif grid_dir == "horiz":
                self.RadioGridHoriz.IsChecked = True
            else:
                self.RadioGridBoth.IsChecked = True

            self.ChkPickPoint.IsChecked = settings.get("use_pick_point", True)
            self.TxtOffset.Text = str(settings.get("offset_val", "3.0"))

            if settings.get("scope_active", True):
                self.RadioScopeActiveView.IsChecked = True
            else:
                self.RadioScopeSelection.IsChecked = True
        except Exception as ex:
            logger.warning(u"Lỗi khi khôi phục tùy chọn: {}".format(ex))

        self.BtnExecute.Click += self.on_execute
        self.BtnCancel.Click += self.on_cancel

    def on_execute(self, sender, args):
        self.is_accepted = True
        self.Close()

    def on_cancel(self, sender, args):
        self.Close()

def create_grid_dimensions(grids, active_view, do_segment, do_overall, grid_dir_choice, picked_pt, offset_val):
    if not grids or len(grids) < 2:
        return 0

    right_dir = active_view.RightDirection
    up_dir = active_view.UpDirection

    vert_grids = []   # Trục dọc (chạy dọc Y, phân bố theo X)
    horiz_grids = []  # Trục ngang (chạy ngang X, phân bố theo Y)

    for g in grids:
        try:
            if g.IsHidden(active_view):
                continue
            curves = g.GetCurvesInView(DatumExtentType.ViewSpecific, active_view)
            if not curves or len(curves) == 0:
                curves = [g.Curve]
            
            c = curves[0]
            if not isinstance(c, Line):
                continue

            p0 = c.GetEndPoint(0)
            p1 = c.GetEndPoint(1)
            dir_vec = (p1 - p0).Normalize()

            dot_up = abs(dir_vec.DotProduct(up_dir))
            dot_right = abs(dir_vec.DotProduct(right_dir))

            mid_pt = (p0 + p1) * 0.5
            proj_x = mid_pt.DotProduct(right_dir)
            proj_y = mid_pt.DotProduct(up_dir)

            if dot_up > 0.7:  # Trục dọc
                vert_grids.append((proj_x, g, p0, p1))
            elif dot_right > 0.7: # Trục ngang
                horiz_grids.append((proj_y, g, p0, p1))
        except Exception as ex:
            logger.warning(u"Lỗi kiểm tra Grid ID {}: {}".format(g.Id, ex))

    dims_created = 0

    # 1. XỬ LÝ TRỤC DỌC (Vertical Grids) -> Tạo đường Dim Ngang
    if (grid_dir_choice in ['both', 'vert']) and len(vert_grids) >= 2:
        vert_grids.sort(key=lambda item: item[0])
        
        unique_vert = []
        for item in vert_grids:
            if not unique_vert or abs(item[0] - unique_vert[-1][0]) > 0.01:
                unique_vert.append(item)

        if len(unique_vert) >= 2:
            if picked_pt:
                y_dim_base = picked_pt.DotProduct(up_dir)
            else:
                max_y = max(max(item[2].DotProduct(up_dir), item[3].DotProduct(up_dir)) for item in unique_vert)
                y_dim_base = max_y + offset_val

            origin = active_view.Origin

            # Dim chuỗi từng khoảng
            if do_segment:
                ref_arr = ReferenceArray()
                for item in unique_vert:
                    try:
                        ref_arr.Append(Reference(item[1]))
                    except Exception:
                        pass
                
                if ref_arr.Size >= 2:
                    start_pt = origin + right_dir * (unique_vert[0][0] - 10) + up_dir * (y_dim_base - origin.DotProduct(up_dir))
                    end_pt = origin + right_dir * (unique_vert[-1][0] + 10) + up_dir * (y_dim_base - origin.DotProduct(up_dir))
                    dim_line = Line.CreateBound(start_pt, end_pt)
                    doc.Create.NewDimension(active_view, dim_line, ref_arr)
                    dims_created += 1

            # Dim tổng
            if do_overall:
                ref_arr_overall = ReferenceArray()
                try:
                    ref_arr_overall.Append(Reference(unique_vert[0][1]))
                    ref_arr_overall.Append(Reference(unique_vert[-1][1]))
                except Exception:
                    pass

                if ref_arr_overall.Size == 2:
                    y_overall = y_dim_base + (offset_val if do_segment else 0.0)
                    start_pt = origin + right_dir * (unique_vert[0][0] - 10) + up_dir * (y_overall - origin.DotProduct(up_dir))
                    end_pt = origin + right_dir * (unique_vert[-1][0] + 10) + up_dir * (y_overall - origin.DotProduct(up_dir))
                    dim_line_overall = Line.CreateBound(start_pt, end_pt)
                    doc.Create.NewDimension(active_view, dim_line_overall, ref_arr_overall)
                    dims_created += 1

    # 2. XỬ LÝ TRỤC NGANG (Horizontal Grids) -> Tạo đường Dim Dọc
    if (grid_dir_choice in ['both', 'horiz']) and len(horiz_grids) >= 2:
        horiz_grids.sort(key=lambda item: item[0])

        unique_horiz = []
        for item in horiz_grids:
            if not unique_horiz or abs(item[0] - unique_horiz[-1][0]) > 0.01:
                unique_horiz.append(item)

        if len(unique_horiz) >= 2:
            if picked_pt:
                x_dim_base = picked_pt.DotProduct(right_dir)
            else:
                min_x = min(min(item[2].DotProduct(right_dir), item[3].DotProduct(right_dir)) for item in unique_horiz)
                x_dim_base = min_x - offset_val

            origin = active_view.Origin

            # Dim chuỗi từng khoảng
            if do_segment:
                ref_arr = ReferenceArray()
                for item in unique_horiz:
                    try:
                        ref_arr.Append(Reference(item[1]))
                    except Exception:
                        pass

                if ref_arr.Size >= 2:
                    start_pt = origin + right_dir * (x_dim_base - origin.DotProduct(right_dir)) + up_dir * (unique_horiz[0][0] - 10)
                    end_pt = origin + right_dir * (x_dim_base - origin.DotProduct(right_dir)) + up_dir * (unique_horiz[-1][0] + 10)
                    dim_line = Line.CreateBound(start_pt, end_pt)
                    doc.Create.NewDimension(active_view, dim_line, ref_arr)
                    dims_created += 1

            # Dim tổng
            if do_overall:
                ref_arr_overall = ReferenceArray()
                try:
                    ref_arr_overall.Append(Reference(unique_horiz[0][1]))
                    ref_arr_overall.Append(Reference(unique_horiz[-1][1]))
                except Exception:
                    pass

                if ref_arr_overall.Size == 2:
                    x_overall = x_dim_base - (offset_val if do_segment else 0.0)
                    start_pt = origin + right_dir * (x_overall - origin.DotProduct(right_dir)) + up_dir * (unique_horiz[0][0] - 10)
                    end_pt = origin + right_dir * (x_overall - origin.DotProduct(right_dir)) + up_dir * (unique_horiz[-1][0] + 10)
                    dim_line_overall = Line.CreateBound(start_pt, end_pt)
                    doc.Create.NewDimension(active_view, dim_line_overall, ref_arr_overall)
                    dims_created += 1

    return dims_created

def create_level_dimensions(levels, active_view, do_segment, do_overall, picked_pt, offset_val):
    if not levels or len(levels) < 2:
        return 0

    if active_view.ViewType not in [ViewType.Elevation, ViewType.Section]:
        logger.warning(u"Dim Level chỉ thực hiện được trong View Mặt đứng (Elevation) hoặc Mặt cắt (Section)!")
        return 0

    right_dir = active_view.RightDirection
    up_dir = active_view.UpDirection

    level_list = []
    for l in levels:
        try:
            if l.IsHidden(active_view):
                continue
            elev = l.Elevation
            level_list.append((elev, l))
        except Exception:
            pass

    if len(level_list) < 2:
        return 0

    level_list.sort(key=lambda item: item[0])

    unique_levels = []
    for item in level_list:
        if not unique_levels or abs(item[0] - unique_levels[-1][0]) > 0.01:
            unique_levels.append(item)

    if len(unique_levels) < 2:
        return 0

    origin = active_view.Origin
    dims_created = 0

    if picked_pt:
        x_dim_base = picked_pt.DotProduct(right_dir)
    else:
        x_dim_base = origin.DotProduct(right_dir) - offset_val

    # 1. Dim chuỗi từng cao độ
    if do_segment:
        ref_arr = ReferenceArray()
        for item in unique_levels:
            try:
                ref_arr.Append(Reference(item[1]))
            except Exception:
                pass

        if ref_arr.Size >= 2:
            start_pt = origin + right_dir * (x_dim_base - origin.DotProduct(right_dir)) + up_dir * (unique_levels[0][0] - 10)
            end_pt = origin + right_dir * (x_dim_base - origin.DotProduct(right_dir)) + up_dir * (unique_levels[-1][0] + 10)
            dim_line = Line.CreateBound(start_pt, end_pt)
            doc.Create.NewDimension(active_view, dim_line, ref_arr)
            dims_created += 1

    # 2. Dim tổng từ tầng thấp nhất đến tầng cao nhất
    if do_overall:
        ref_arr_overall = ReferenceArray()
        try:
            ref_arr_overall.Append(Reference(unique_levels[0][1]))
            ref_arr_overall.Append(Reference(unique_levels[-1][1]))
        except Exception:
            pass

        if ref_arr_overall.Size == 2:
            x_overall = x_dim_base - (offset_val if do_segment else 0.0)
            start_pt = origin + right_dir * (x_overall - origin.DotProduct(right_dir)) + up_dir * (unique_levels[0][0] - 10)
            end_pt = origin + right_dir * (x_overall - origin.DotProduct(right_dir)) + up_dir * (unique_levels[-1][0] + 10)
            dim_line_overall = Line.CreateBound(start_pt, end_pt)
            doc.Create.NewDimension(active_view, dim_line_overall, ref_arr_overall)
            dims_created += 1

    return dims_created

def main():
    if not os.path.exists(xaml_file):
        forms.alert(u"Không tìm thấy tệp giao diện ui.xaml!", exitscript=True)

    saved_settings = load_settings()

    try:
        ui = DimGridLevelView(xaml_file, saved_settings)
        ui.show_dialog()
    except Exception as ex:
        logger.error(u"Lỗi khi tải giao diện ui.xaml: {}".format(ex))
        forms.alert(u"Lỗi khi tải giao diện ui.xaml:\n{}".format(ex), exitscript=True)

    if not ui.is_accepted:
        script.exit()

    check_grid = ui.ChkGrid.IsChecked
    check_level = ui.ChkLevel.IsChecked

    if not check_grid and not check_level:
        forms.alert(u"Vui lòng chọn ít nhất 1 loại đối tượng (Lưới Trục hoặc Cao Độ)!", exitscript=True)

    do_segment = ui.ChkSegmentDim.IsChecked
    do_overall = ui.ChkOverallDim.IsChecked

    if not do_segment and not do_overall:
        forms.alert(u"Vui lòng chọn ít nhất 1 loại đường Dim (Dim chuỗi hoặc Dim tổng)!", exitscript=True)

    grid_dir_choice = 'both'
    if ui.RadioGridVert.IsChecked:
        grid_dir_choice = 'vert'
    elif ui.RadioGridHoriz.IsChecked:
        grid_dir_choice = 'horiz'

    try:
        offset_val = float(ui.TxtOffset.Text)
    except Exception:
        offset_val = 3.0

    use_pick_point = ui.ChkPickPoint.IsChecked
    scope_active = ui.RadioScopeActiveView.IsChecked

    # Save user choices for next time
    new_settings = {
        "check_grid": bool(check_grid),
        "check_level": bool(check_level),
        "do_segment": bool(do_segment),
        "do_overall": bool(do_overall),
        "grid_dir_choice": grid_dir_choice,
        "offset_val": str(ui.TxtOffset.Text),
        "use_pick_point": bool(use_pick_point),
        "scope_active": bool(scope_active)
    }
    save_settings(new_settings)

    active_view = doc.ActiveView

    grids_to_dim = []
    levels_to_dim = []

    if scope_active:
        if check_grid:
            grids_to_dim = list(FilteredElementCollector(doc, active_view.Id).OfClass(Grid).ToElements())
        if check_level:
            levels_to_dim = list(FilteredElementCollector(doc, active_view.Id).OfClass(Level).ToElements())
    else:
        sel_filter = GridLevelSelectionFilter(check_grid, check_level)
        selected_ids = uidoc.Selection.GetElementIds()

        if selected_ids:
            for eid in selected_ids:
                el = doc.GetElement(eid)
                if isinstance(el, Grid) and check_grid:
                    grids_to_dim.append(el)
                elif isinstance(el, Level) and check_level:
                    levels_to_dim.append(el)

        if not grids_to_dim and not levels_to_dim:
            try:
                refs = uidoc.Selection.PickObjects(
                    ObjectType.Element,
                    sel_filter,
                    u"Quét chọn các đối tượng Lưới trục (Grid) và Cao độ (Level) cần Dim (Nhấn Finish/ESC khi xong)..."
                )
                for r in refs:
                    el = doc.GetElement(r)
                    if isinstance(el, Grid) and check_grid:
                        grids_to_dim.append(el)
                    elif isinstance(el, Level) and check_level:
                        levels_to_dim.append(el)
            except OperationCanceledException:
                script.exit()

    picked_pt = None
    if use_pick_point:
        try:
            picked_pt = uidoc.Selection.PickPoint(u"Click chọn vị trí đặt đường kích thước (Dimension Line)...")
        except OperationCanceledException:
            script.exit()

    total_dims = 0
    with revit.Transaction("Dim Grids & Levels"):
        if check_grid and grids_to_dim:
            grid_dims = create_grid_dimensions(grids_to_dim, active_view, do_segment, do_overall, grid_dir_choice, picked_pt, offset_val)
            total_dims += grid_dims

        if check_level and levels_to_dim:
            level_dims = create_level_dimensions(levels_to_dim, active_view, do_segment, do_overall, picked_pt, offset_val)
            total_dims += level_dims

    if total_dims > 0:
        msg = u"HOÀN TẤT THAO TÁC:\n-------------------------\n📌 Đã tạo thành công: {} đường kích thước.".format(total_dims)
        print(msg)
        forms.toast(msg, title="Dim Grid & Level")
    else:
        forms.alert(u"Không tạo được đường kích thước nào! Vui lòng kiểm tra lại góc nhìn (View) hoặc chọn đủ từ 2 trục/cao độ trở lên.", title="Dim Grid & Level")

if __name__ == '__main__':
    main()
