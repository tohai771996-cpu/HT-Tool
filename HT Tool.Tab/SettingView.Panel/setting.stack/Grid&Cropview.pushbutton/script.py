# -*- coding: utf-8 -*-
import os
from System.Collections.Generic import List
from Autodesk.Revit.DB import *
from pyrevit import revit, forms, script
from grid_sync_view import GridSyncView

doc = revit.doc
active_view = doc.ActiveView

def master_sync_grid_presentation():
    # 1. KIỂM TRA VIEW HIỆN TẠI
    if not isinstance(active_view, ViewPlan):
        forms.alert("Vui lòng mở một View Mặt Bằng (Plan View) để làm mẫu.", exitscript=True)

    # 2. LỌC CHUẨN REVIT API
    all_plan_views = FilteredElementCollector(doc)\
                     .OfClass(ViewPlan)\
                     .WhereElementIsNotElementType()\
                     .ToElements()

    candidate_views = sorted(
        [v for v in all_plan_views if not v.IsTemplate and v.Id != active_view.Id],
        key=lambda v: v.Name
    )

    if not candidate_views:
        forms.alert("Không tìm thấy View Mặt Bằng phù hợp nào khác trong dự án.", exitscript=True)

    # 3. MỞ GIAO DIỆN WPF
    xaml_file = os.path.join(os.path.dirname(__file__), 'grid_sync.xaml')
    ui = GridSyncView(xaml_file, active_view, candidate_views)
    ui.show_dialog()
    
    if not ui.is_sync:
        return # Người dùng bấm Hủy
        
    target_views = ui.get_selected_views()
    if not target_views:
        forms.alert("Bạn chưa chọn View đích nào!", exitscript=True)
        
    do_sync_crop = ui.ChkSyncCrop.IsChecked
    do_sync_length = ui.ChkSyncLength.IsChecked
    do_sync_bubbles = ui.ChkSyncBubbles.IsChecked

    # Chỉ bật cửa sổ Output báo cáo sau khi UI tắt
    output = script.get_output()
    output.print_md("## BÁO CÁO ĐỒNG BỘ TỪ VIEW MẪU: **{}**".format(active_view.Name))

    with revit.Transaction("Đồng bộ Grid & Crop View"):
        all_grids = FilteredElementCollector(doc)\
                    .OfCategory(BuiltInCategory.OST_Grids)\
                    .WhereElementIsNotElementType().ToElements()

        visible_grids_in_template = FilteredElementCollector(doc, active_view.Id)\
                                    .OfCategory(BuiltInCategory.OST_Grids)\
                                    .WhereElementIsNotElementType().ToElementIds()

        for t_view in target_views:
            output.print_md("---")
            output.print_md("### 🎯 Đang xử lý View Đích: **{}**".format(t_view.Name))
            
            count_crop = 0
            count_sync = 0
            error_list = []

            # A. ĐỒNG BỘ CROP VIEW
            if do_sync_crop:
                scope_box_param = t_view.get_Parameter(BuiltInParameter.VIEWER_VOLUME_OF_INTEREST_CROP)
                if scope_box_param and scope_box_param.AsElementId() == ElementId.InvalidElementId:
                    t_view.CropBoxActive = active_view.CropBoxActive
                    t_view.CropBoxVisible = active_view.CropBoxVisible
                    if active_view.CropBoxActive:
                        t_view.CropBox = active_view.CropBox
                    count_crop = 1

            # B. LỌC GRIDS CẦN ĐỒNG BỘ & CHUYỂN 2D
            grids_to_sync = []
            for grid in all_grids:
                if grid.Id in visible_grids_in_template:
                    if grid.IsHidden(t_view):
                        unhide_list = List[ElementId]()
                        unhide_list.Add(grid.Id)
                        t_view.UnhideElements(unhide_list)
                    
                    if do_sync_length or do_sync_bubbles:
                        grid.SetDatumExtentType(DatumEnds.End0, t_view, DatumExtentType.ViewSpecific)
                        grid.SetDatumExtentType(DatumEnds.End1, t_view, DatumExtentType.ViewSpecific)
                        
                    grids_to_sync.append(grid)

            doc.Regenerate()

            # C. ĐỒNG BỘ CHIỀU DÀI & BUBBLE
            for grid in grids_to_sync:
                try:
                    if do_sync_length:
                        curves_src = grid.GetCurvesInView(DatumExtentType.ViewSpecific, active_view)
                        curves_tgt = grid.GetCurvesInView(DatumExtentType.ViewSpecific, t_view)

                        if curves_src and curves_tgt:
                            c_src = curves_src[0]
                            c_tgt = curves_tgt[0]

                            expected_z = c_tgt.GetEndPoint(0).Z

                            if isinstance(c_src, Line):
                                p0 = c_src.GetEndPoint(0)
                                p1 = c_src.GetEndPoint(1)
                                new_curve = Line.CreateBound(XYZ(p0.X, p0.Y, expected_z), XYZ(p1.X, p1.Y, expected_z))
                                grid.SetCurveInView(DatumExtentType.ViewSpecific, t_view, new_curve)
                                
                            elif isinstance(c_src, Arc):
                                p0 = c_src.GetEndPoint(0)
                                p1 = c_src.GetEndPoint(1)
                                pmid = c_src.Evaluate(0.5, True)
                                new_curve = Arc.Create(
                                    XYZ(p0.X, p0.Y, expected_z), 
                                    XYZ(p1.X, p1.Y, expected_z), 
                                    XYZ(pmid.X, pmid.Y, expected_z)
                                )
                                grid.SetCurveInView(DatumExtentType.ViewSpecific, t_view, new_curve)

                    # BONG BÓNG ĐẦU TRỤC (BUBBLE)
                    if do_sync_bubbles:
                        if grid.IsBubbleVisibleInView(DatumEnds.End0, active_view):
                            grid.ShowBubbleInView(DatumEnds.End0, t_view)
                        else:
                            grid.HideBubbleInView(DatumEnds.End0, t_view)

                        if grid.IsBubbleVisibleInView(DatumEnds.End1, active_view):
                            grid.ShowBubbleInView(DatumEnds.End1, t_view)
                        else:
                            grid.HideBubbleInView(DatumEnds.End1, t_view)
                        
                    count_sync += 1

                except Exception as e:
                    error_list.append("- Lỗi Grid ID {}: {}".format(grid.Id, str(e)))

            # D. BÁO CÁO KẾT QUẢ
            if do_sync_crop:
                print("✅ Đã xử lý Crop View: {}".format("Thành công" if count_crop else "Bỏ qua (Do có Scope Box)"))
            if do_sync_length or do_sync_bubbles:
                print("✅ Đã đồng bộ 2D & Bubble: {} trục".format(count_sync))
            
            if error_list:
                output.print_md("**⚠️ Cảnh báo trong quá trình khớp tọa độ:**")
                for err in error_list:
                    print(err)

    output.print_md("---")
    output.print_md("### 🎉 HOÀN TẤT TOÀN BỘ!")

try:
    master_sync_grid_presentation()
except Exception:
    forms.error_text(traceback.format_exc(), title="Lỗi Script Hệ Thống")