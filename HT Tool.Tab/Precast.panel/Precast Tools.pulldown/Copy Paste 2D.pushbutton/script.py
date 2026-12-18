# -*- coding: utf-8 -*-
__persistentengine__ = True
"""Copy and Paste 2D Annotations & Details across views with arbitrary angles.

Supports arbitrary 3D wall angles, Section-to-Section alignment,
and multi-category 2D elements (Lines, Text, Detail Items, Regions, Tags, Dims).
"""
__title__ = 'Copy / Paste\n2D'
__author__ = "Hai To"

import os
import json
import tempfile
import codecs
import math

import clr
clr.AddReference('RevitAPI')
clr.AddReference('RevitAPIUI')
clr.AddReference('PresentationCore')
clr.AddReference('PresentationFramework')
clr.AddReference('System.Windows.Forms')

from Autodesk.Revit import DB, UI
from Autodesk.Revit.UI import IExternalEventHandler, ExternalEvent
from System.Collections.Generic import List
import System

from pyrevit import revit, forms

# Self-healing monkey-patch for pyRevit v7.0.0 multi-workstation compatibility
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


_ACTIVE_WINDOW = None


def get_id_val(eid):
    """Get integer value of ElementId safely across Revit 2020-2025+."""
    if eid is None:
        return -1
    try:
        return int(eid.Value)
    except AttributeError:
        try:
            return int(eid.IntegerValue)
        except Exception:
            return -1


def create_element_id(val):
    """Create ElementId safely across Revit 2020-2025+."""
    try:
        return DB.ElementId(System.Int64(int(val)))
    except Exception:
        return DB.ElementId(int(val))


def ensure_sketch_plane(doc, view):
    """Ensure active 2D view has a valid SketchPlane so PickPoint does not fail on Sections/Elevations."""
    if view is None:
        return
    if view.ViewType in [DB.ViewType.DraftingView, DB.ViewType.DrawingSheet, DB.ViewType.Legend]:
        return
    try:
        if view.SketchPlane is not None:
            return
    except Exception:
        pass

    t = DB.Transaction(doc, "Setup View Work Plane")
    try:
        t.Start()
        try:
            plane = DB.Plane.CreateByNormalAndOrigin(view.ViewDirection, view.Origin)
        except AttributeError:
            plane = DB.Plane(view.ViewDirection, view.Origin)
        sp = DB.SketchPlane.Create(doc, plane)
        view.SketchPlane = sp
        t.Commit()
    except Exception:
        if t.HasStarted():
            t.RollBack()


def rotate_pasted_elements(doc, pasted_ids, axis_line, angle_rad):
    """Rotate pasted elements safely; if batch rotation fails, rotate element-by-element."""
    if not pasted_ids or len(pasted_ids) == 0 or abs(angle_rad) <= 1e-6:
        return

    st = DB.SubTransaction(doc)
    try:
        st.Start()
        DB.ElementTransformUtils.RotateElements(doc, pasted_ids, axis_line, angle_rad)
        st.Commit()
        return
    except Exception:
        if st.HasStarted():
            st.RollBack()

    # Fallback: rotate each element individually so one constrained item doesn't block others
    for eid in pasted_ids:
        st_single = DB.SubTransaction(doc)
        try:
            st_single.Start()
            single_list = List[DB.ElementId]([eid])
            DB.ElementTransformUtils.RotateElements(doc, single_list, axis_line, angle_rad)
            st_single.Commit()
        except Exception:
            if st_single.HasStarted():
                st_single.RollBack()


class IgnoreDuplicateTypeNames(DB.IDuplicateTypeNamesHandler):
    def OnDuplicateTypeNamesFound(self, args):
        return DB.DuplicateTypeAction.UseDestinationTypes


def do_copy(uiapp):
    try:
        uidoc = uiapp.ActiveUIDocument
        if not uidoc:
            return
        doc = uidoc.Document
        active_view = doc.ActiveView

        # Validate that the active view is a 2D graphics view
        if active_view.ViewType in [DB.ViewType.ThreeD]:
            forms.alert("Chỉ hỗ trợ Copy trên các View 2D (Section, Elevation, Plan, Drafting View).")
            return

        selected_ids = list(uidoc.Selection.GetElementIds())

        # If user didn't pre-select, prompt them to pick/box-select elements
        if not selected_ids:
            try:
                refs = uidoc.Selection.PickObjects(
                    UI.Selection.ObjectType.Element,
                    "Quét chọn các đối tượng 2D cần Copy (rồi bấm Finish hoặc Enter)"
                )
                if refs:
                    selected_ids = [r.ElementId for r in refs]
            except Exception as ex:
                if "OperationCanceledException" in str(type(ex)) or "cancel" in str(ex).lower():
                    return
                forms.alert("Lỗi khi chọn đối tượng: " + str(ex))
                return

        if not selected_ids:
            forms.alert("Bạn chưa chọn đối tượng nào để Copy.")
            return

        valid_ids = []
        elem_summary = {}

        allowed_cat_ids = [
            int(DB.BuiltInCategory.OST_Lines),
            int(DB.BuiltInCategory.OST_TextNotes),
            int(DB.BuiltInCategory.OST_DetailComponents),
            int(DB.BuiltInCategory.OST_Dimensions),
            int(DB.BuiltInCategory.OST_SpotElevations),
            int(DB.BuiltInCategory.OST_GenericAnnotation),
            int(DB.BuiltInCategory.OST_Tags),
            int(DB.BuiltInCategory.OST_RevisionClouds),
            int(DB.BuiltInCategory.OST_MaskingRegion),
        ]

        excluded_cat_ids = [
            int(DB.BuiltInCategory.OST_Viewports),
            int(DB.BuiltInCategory.OST_Views),
            int(DB.BuiltInCategory.OST_Cameras),
            int(DB.BuiltInCategory.OST_Viewers),
        ]

        for eid in selected_ids:
            el = doc.GetElement(eid)
            if not el:
                continue

            # Exclude Viewports, View symbols, Cameras, Callouts/Section markers
            cat = el.Category
            if cat:
                cat_id = get_id_val(cat.Id)
                if cat_id in excluded_cat_ids:
                    continue

            is_valid_2d = False
            is_view_specific = getattr(el, 'ViewSpecific', False)
            owner_view_id = getattr(el, 'OwnerViewId', DB.ElementId.InvalidElementId)

            if is_view_specific and get_id_val(owner_view_id) == get_id_val(active_view.Id):
                is_valid_2d = True
            elif cat and get_id_val(cat.Id) in allowed_cat_ids:
                is_valid_2d = True
            elif isinstance(el, (DB.TextNote, DB.DetailCurve, DB.Dimension, DB.SpotDimension, DB.IndependentTag, DB.FilledRegion)):
                is_valid_2d = True

            eid_val = get_id_val(eid)
            if is_valid_2d and eid_val not in valid_ids:
                valid_ids.append(eid_val)
                cname = cat.Name if cat else "2D Element"
                elem_summary[cname] = elem_summary.get(cname, 0) + 1

        if not valid_ids:
            forms.alert("Không có đối tượng 2D (Text, Line, Detail Item, Dim, Tag, Region...) hợp lệ nào trong vùng chọn.")
            return

        # Ensure view has a valid SketchPlane before PickPoint
        ensure_sketch_plane(doc, active_view)

        # Pick Base Point
        try:
            base_point = uidoc.Selection.PickPoint("Chọn điểm gốc (Base Point) để Copy")
        except Exception as ex:
            if "OperationCanceledException" in str(type(ex)) or "cancel" in str(ex).lower():
                return
            forms.alert("Lỗi khi chọn điểm gốc: " + str(ex))
            return

        summary_parts = ["{} {}".format(v, k) for k, v in elem_summary.items()]
        summary_str = ", ".join(summary_parts)

        temp_dir = tempfile.gettempdir()
        data_file = os.path.join(temp_dir, "pyrevit_ht_copy2d.json")
        data = {
            "source_view_id": get_id_val(active_view.Id),
            "source_view_name": active_view.Name,
            "element_ids": valid_ids,
            "base_point": [base_point.X, base_point.Y, base_point.Z],
            "summary": summary_str,
            "count": len(valid_ids),
            "doc_path": doc.PathName or doc.Title
        }
        with open(data_file, 'w') as f:
            json.dump(data, f)

    except Exception as e:
        forms.alert("Lỗi Copy: " + str(e))


def do_paste(uiapp, auto_align=False, manual_angle_deg=0.0):
    try:
        uidoc = uiapp.ActiveUIDocument
        if not uidoc:
            return
        doc = uidoc.Document
        active_view = doc.ActiveView

        if active_view.ViewType in [DB.ViewType.ThreeD]:
            forms.alert("Chỉ hỗ trợ Paste trên các View 2D (Section, Elevation, Plan, Drafting View).")
            return

        temp_dir = tempfile.gettempdir()
        data_file = os.path.join(temp_dir, "pyrevit_ht_copy2d.json")
        if not os.path.exists(data_file):
            forms.alert("Bộ nhớ tạm đang trống. Vui lòng bấm '1. Copy 2D' trước.")
            return

        with open(data_file, 'r') as f:
            try:
                data = json.load(f)
            except Exception:
                forms.alert("Không thể đọc dữ liệu từ bộ nhớ tạm.")
                return

        saved_doc_path = data.get("doc_path")
        current_doc_path = doc.PathName or doc.Title
        if saved_doc_path and saved_doc_path != current_doc_path:
            forms.alert(
                "Dữ liệu đang lưu trong bộ nhớ tạm thuộc về file dự án khác:\n[{}]\n\n"
                "Vui lòng thực hiện Copy lại trong file hiện tại.".format(saved_doc_path)
            )
            return

        source_view_id_val = data.get("source_view_id", -1)
        element_ids_val = data.get("element_ids", [])
        if not element_ids_val:
            forms.alert("Không có đối tượng nào trong bộ nhớ tạm để Paste.")
            return

        source_view_id = create_element_id(source_view_id_val)
        source_view = doc.GetElement(source_view_id)
        if not source_view or not isinstance(source_view, DB.View):
            forms.alert("View nguồn không tồn tại trong file dự án hiện tại.")
            return

        # Filter only existing elements (in case user deleted some after copying)
        element_ids = []
        for eid_int in element_ids_val:
            eid = create_element_id(eid_int)
            if doc.GetElement(eid) is not None:
                element_ids.append(eid)

        if not element_ids:
            forms.alert("Các đối tượng đã Copy không còn tồn tại trong mô hình. Vui lòng Copy lại.")
            return

        base_pt_data = data.get("base_point")
        if not base_pt_data or len(base_pt_data) < 3:
            forms.alert("Dữ liệu điểm gốc bị lỗi.")
            return

        base_point = DB.XYZ(base_pt_data[0], base_pt_data[1], base_pt_data[2])

        # Guard against accidental duplicate in-place paste on the exact same view
        if auto_align and get_id_val(source_view.Id) == get_id_val(active_view.Id) and abs(manual_angle_deg) < 0.001:
            confirm = forms.alert(
                "Bạn đang chọn 'Paste Tự Động (Cùng Tọa Độ View)' ngay trên chính View nguồn [{}].\n"
                "Các đối tượng mới sẽ đè trùng khít lên vị trí đối tượng gốc.\n\n"
                "Bạn có chắc chắn muốn tiếp tục không?".format(active_view.Name),
                yes=True, no=True
            )
            if not confirm:
                return

        # Pick Target Point (unless auto_align is requested)
        target_point = None
        if not auto_align:
            ensure_sketch_plane(doc, active_view)
            try:
                target_point = uidoc.Selection.PickPoint("Chọn điểm đích (Target Point) để Paste")
            except Exception as ex:
                if "OperationCanceledException" in str(type(ex)) or "cancel" in str(ex).lower():
                    return
                forms.alert("Lỗi khi chọn điểm đích: " + str(ex))
                return

        # =========================================================================
        # IN-PLANE TRANSFORMATION:
        # Revit API's CopyElements(source_view, ..., active_view, additionalTransform, options)
        # ALREADY internally maps from source_view's 2D screen coordinates to active_view's
        # 2D screen coordinates!
        #
        # Therefore, 'additionalTransform' MUST be a purely IN-PLANE translation of active_view.
        # Its component along active_view.ViewDirection MUST BE EXACTLY ZERO!
        # =========================================================================

        # 1. Calculate 2D screen coordinates (u, v) of base_point in source_view:
        u_base = (base_point - source_view.Origin).DotProduct(source_view.RightDirection)
        v_base = (base_point - source_view.Origin).DotProduct(source_view.UpDirection)

        if auto_align or target_point is None:
            # Auto-align places elements at the exact same (u, v) relative to view origin
            transform = DB.Transform.Identity
            rot_center = active_view.Origin + (active_view.RightDirection * u_base) + (active_view.UpDirection * v_base)
        else:
            # 2. Calculate 2D screen coordinates (u, v) of target_point in active_view:
            u_target = (target_point - active_view.Origin).DotProduct(active_view.RightDirection)
            v_target = (target_point - active_view.Origin).DotProduct(active_view.UpDirection)

            # 3. Shift required on active_view screen:
            delta_u = u_target - u_base
            delta_v = v_target - v_base

            # 4. Construct purely in-plane translation vector (Zero normal component):
            shift_vector = (active_view.RightDirection * delta_u) + (active_view.UpDirection * delta_v)
            transform = DB.Transform.CreateTranslation(shift_vector)
            rot_center = active_view.Origin + (active_view.RightDirection * u_target) + (active_view.UpDirection * v_target)

        # CopyPasteOptions with duplicate type handler to prevent blocking dialogs
        options = DB.CopyPasteOptions()
        options.SetDuplicateTypeNamesHandler(IgnoreDuplicateTypeNames())

        ids_list = List[DB.ElementId](element_ids)
        angle_rad = manual_angle_deg * math.pi / 180.0
        axis_line = DB.Line.CreateUnbound(rot_center, active_view.ViewDirection)

        pasted = None
        t = DB.Transaction(doc, "Paste 2D Annotations")
        t.Start()
        try:
            # Attempt 1: Copy all selected elements together
            pasted = DB.ElementTransformUtils.CopyElements(source_view, ids_list, active_view, transform, options)
            if abs(manual_angle_deg) > 0.001 and pasted and len(pasted) > 0:
                rotate_pasted_elements(doc, pasted, axis_line, angle_rad)
            doc.Regenerate()
            t.Commit()
        except Exception as ex_all:
            if t.HasStarted():
                t.RollBack()

            # Attempt 2: Fallback - Separate pure 2D details from host-dependent elements (Dimensions, Spots, Tags)
            pure_2d_ids = []
            host_dep_ids = []
            for eid in element_ids:
                el = doc.GetElement(eid)
                if not el:
                    continue
                if isinstance(el, (DB.Dimension, DB.SpotDimension, DB.IndependentTag, DB.SpatialElementTag)):
                    host_dep_ids.append(eid)
                else:
                    pure_2d_ids.append(eid)

            if pure_2d_ids or host_dep_ids:
                t2 = DB.Transaction(doc, "Paste 2D Annotations (Fallback)")
                t2.Start()
                try:
                    combined_pasted = List[DB.ElementId]()
                    skipped_count = 0

                    # 2A. Copy all pure 2D elements together
                    if pure_2d_ids:
                        pure_list = List[DB.ElementId](pure_2d_ids)
                        pasted_pure = DB.ElementTransformUtils.CopyElements(
                            source_view, pure_list, active_view, transform, options
                        )
                        if pasted_pure:
                            for pid in pasted_pure:
                                combined_pasted.Add(pid)

                    # 2B. Try each host-dependent element (Dim/Spot/Tag) individually so valid ones still copy
                    for hd_id in host_dep_ids:
                        st_hd = DB.SubTransaction(doc)
                        try:
                            st_hd.Start()
                            hd_list = List[DB.ElementId]([hd_id])
                            pasted_hd = DB.ElementTransformUtils.CopyElements(
                                source_view, hd_list, active_view, transform, options
                            )
                            if pasted_hd and len(pasted_hd) > 0:
                                st_hd.Commit()
                                for pid in pasted_hd:
                                    combined_pasted.Add(pid)
                            else:
                                st_hd.RollBack()
                                skipped_count += 1
                        except Exception:
                            if st_hd.HasStarted():
                                st_hd.RollBack()
                            skipped_count += 1

                    if len(combined_pasted) == 0:
                        t2.RollBack()
                        forms.alert("Không thể Paste đối tượng sang View này: " + str(ex_all))
                        return

                    if abs(manual_angle_deg) > 0.001:
                        rotate_pasted_elements(doc, combined_pasted, axis_line, angle_rad)

                    doc.Regenerate()
                    t2.Commit()
                    pasted = combined_pasted

                    if skipped_count > 0:
                        forms.alert(
                            "Đã Paste thành công {} đối tượng 2D.\n\n"
                            "* Lưu ý: Có {} Kích thước / Tag gắn với cấu kiện 3D của View cũ "
                            "không thể tự liên kết sang View mới nên đã được bỏ qua an toàn.".format(
                                len(pasted), skipped_count
                            ),
                            title="Copy Paste 2D Pro"
                        )
                except Exception as ex_pure:
                    if t2.HasStarted():
                        t2.RollBack()
                    forms.alert("Không thể Paste đối tượng sang View này: " + str(ex_pure))
                    return
            else:
                forms.alert("Lỗi khi Paste: " + str(ex_all))
                return

        if pasted and len(pasted) > 0:
            try:
                uidoc.Selection.SetElementIds(pasted)
            except Exception:
                pass
            try:
                uidoc.RefreshActiveView()
            except Exception:
                pass

    except Exception as e:
        forms.alert("Lỗi Paste chung: " + str(e))


class CopyPasteHandler(IExternalEventHandler):
    def __init__(self):
        self.action = None
        self.window = None
        self.angle = 0.0

    def Execute(self, uiapp):
        try:
            if self.window:
                self.window.Hide()
                System.Windows.Forms.Application.DoEvents()

            if self.action == 'copy':
                do_copy(uiapp)
            elif self.action == 'paste':
                do_paste(uiapp, auto_align=False, manual_angle_deg=self.angle)
            elif self.action == 'paste_auto':
                do_paste(uiapp, auto_align=True, manual_angle_deg=self.angle)

        finally:
            self.action = None
            if self.window:
                self.window.update_status()
                self.window.Show()

    def GetName(self):
        return "CopyPaste2DEventHandler"


class CopyPasteWindow(forms.WPFWindow):
    def __init__(self, xaml_path):
        with codecs.open(xaml_path, 'r', encoding='utf-8-sig') as f:
            xaml_str = f.read()
        xaml_str = xaml_str.strip()
        if xaml_str.startswith(u'\ufeff'):
            xaml_str = xaml_str[1:]

        forms.WPFWindow.__init__(self, xaml_str, literal_string=True)

        # Wire event handlers
        self.btn_copy.Click += self.btn_copy_Click
        self.btn_paste.Click += self.btn_paste_Click
        self.btn_paste_auto.Click += self.btn_paste_auto_Click
        self.btn_close.Click += self.btn_close_Click

        # Setup External Event for Modeless Dialog
        self.handler = CopyPasteHandler()
        self.handler.window = self
        self.ext_event = ExternalEvent.Create(self.handler)

        self.update_status()

    def update_status(self):
        temp_dir = tempfile.gettempdir()
        data_file = os.path.join(temp_dir, "pyrevit_ht_copy2d.json")
        if os.path.exists(data_file):
            try:
                with open(data_file, 'r') as f:
                    data = json.load(f)
                count = data.get("count", len(data.get("element_ids", [])))
                vname = data.get("source_view_name", "View")
                summary = data.get("summary", "")
                if count > 0:
                    text_info = u"Đang lưu {} đối tượng từ [{}].\nChi tiết: {}".format(count, vname, summary)
                    self.lbl_status.Text = text_info
                    self.lbl_status.Foreground = System.Windows.Media.Brushes.DarkGreen
                    return
            except Exception:
                pass
        self.lbl_status.Text = u"Trạng thái: Chưa có dữ liệu trong bộ nhớ tạm."
        self.lbl_status.Foreground = System.Windows.Media.Brushes.Gray

    def get_angle(self):
        try:
            val = self.cbo_angle.Text.strip()
            return float(val)
        except Exception:
            return 0.0

    def btn_copy_Click(self, sender, e):
        self.handler.action = 'copy'
        self.ext_event.Raise()

    def btn_paste_Click(self, sender, e):
        self.handler.angle = self.get_angle()
        self.handler.action = 'paste'
        self.ext_event.Raise()

    def btn_paste_auto_Click(self, sender, e):
        self.handler.angle = self.get_angle()
        self.handler.action = 'paste_auto'
        self.ext_event.Raise()

    def btn_close_Click(self, sender, e):
        self.Close()


def main():
    global _ACTIVE_WINDOW
    try:
        if _ACTIVE_WINDOW is not None:
            _ACTIVE_WINDOW.Close()
    except Exception:
        pass

    xaml_path = os.path.join(os.path.dirname(__file__), 'ui.xaml')
    _ACTIVE_WINDOW = CopyPasteWindow(xaml_path)
    _ACTIVE_WINDOW.Show()


if __name__ == '__main__':
    main()
