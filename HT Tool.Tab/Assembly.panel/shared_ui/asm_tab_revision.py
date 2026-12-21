# -*- coding: utf-8 -*-
"""Tab 2 (Revision Cloud Control & Sheet Audit) mixin for AssemblyManagerWindow."""

import codecs
import datetime
import traceback

from Autodesk.Revit import DB
from System.Collections.Generic import List
from pyrevit import forms

from rev_cloud_audit import RevisionCloudAuditEngine


class RevisionCloudTabMixin(object):
    """Controller & event handlers for Tab 2 — Kiểm Soát Revision Clouds."""

    # ==========================================================================
    # TAB 2: REVISION CLOUD CONTROL & SHEET AUDIT METHODS
    # ==========================================================================
    def init_cloud_tab(self, preselected_cloud=False):
        try:
            self.populate_cloud_revision_combos()
            if preselected_cloud and hasattr(self, "rbCloudModeDetail"):
                self.rbCloudModeDetail.IsChecked = True
                if hasattr(self, "mainTabControl"):
                    self.mainTabControl.SelectedIndex = 1
            elif not self.all_rows and hasattr(self, "mainTabControl"):
                self.mainTabControl.SelectedIndex = 1

            # Nếu dự án chưa có Cloud nào thì mặc định bộ lọc trạng thái hiển thị Tất cả Sheet để bảng không bị trống
            if self.cloud_audit_data.get("total_clouds", 0) == 0 and hasattr(self, "cboCloudStatusFilter"):
                self.cboCloudStatusFilter.SelectedIndex = 1

            self.update_cloud_kpi()
            self.on_cloud_filter_changed(None, None)

            # Wire Tab 2 Events
            self.rbCloudModeSheet.Checked += self.on_cloud_mode_changed
            self.rbCloudModeDetail.Checked += self.on_cloud_mode_changed
            self.txtCloudSearch.TextChanged += self.on_cloud_filter_changed
            self.cboCloudRevFilter.SelectionChanged += self.on_cloud_filter_changed
            self.cboCloudStatusFilter.SelectionChanged += self.on_cloud_filter_changed

            self.btnCloudSelectAll.Click += self.on_cloud_select_all
            self.btnCloudDeselectAll.Click += self.on_cloud_deselect_all
            self.btnCloudRefresh.Click += self.on_refresh

            self.btnCloudReassignRev.Click += self.on_cloud_reassign_rev
            self.btnCloudRemoveManualRev.Click += self.on_cloud_remove_manual_rev
            self.btnCloudDelete.Click += self.on_cloud_delete

            self.btnCloudExportCsv.Click += self.on_cloud_export_csv
            self.btnCloudCreatePrintSet.Click += self.on_cloud_create_print_set
            self.btnCloudZoomCloud.Click += self.on_cloud_zoom
            self.btnCloudOpenSheet.Click += self.on_cloud_open_sheet
            self.btnCloudClose.Click += self.on_close
            self.lvRevisionClouds.MouseDoubleClick += self.on_cloud_double_click

            import System.Windows as Windows
            import System.Windows.Controls.Primitives as Primitives
            cb_cloud_handler = Windows.RoutedEventHandler(self.on_cloud_checkbox_changed)
            self.lvRevisionClouds.AddHandler(Primitives.ToggleButton.CheckedEvent, cb_cloud_handler)
            self.lvRevisionClouds.AddHandler(Primitives.ToggleButton.UncheckedEvent, cb_cloud_handler)
            self.lvRevisionClouds.KeyDown += self.on_cloud_keydown
        except Exception:
            import traceback
            print(traceback.format_exc())

    def apply_new_cloud_audit_data(self, new_cloud_data):
        prev_sheet_checked = set(
            r.sheet_id.IntegerValue for r in getattr(self, "cloud_sheet_rows", [])
            if getattr(r, "IsChecked", False) and getattr(r, "sheet_id", None)
        )
        prev_cloud_checked = set(
            r.cloud_id_int for r in getattr(self, "cloud_detail_rows", [])
            if getattr(r, "IsChecked", False)
        )

        self.cloud_audit_data = new_cloud_data
        self.cloud_sheet_rows = list(new_cloud_data.get("sheet_rows", []))
        self.cloud_detail_rows = list(new_cloud_data.get("cloud_rows", []))

        for r in self.cloud_sheet_rows:
            if r.sheet_id and r.sheet_id.IntegerValue in prev_sheet_checked:
                r.IsChecked = True
        for r in self.cloud_detail_rows:
            if r.cloud_id_int in prev_cloud_checked:
                r.IsChecked = True

        self.populate_cloud_revision_combos()
        self.update_cloud_kpi()
        self.on_cloud_filter_changed(None, None)

    def populate_cloud_revision_combos(self):
        from System.Windows.Controls import ComboBoxItem
        if not hasattr(self, "cboCloudRevFilter") or not hasattr(self, "cboCloudTargetRevision"):
            return

        # Giữ lại lựa chọn Revision đang lọc hiện tại nếu có
        prev_filter_rev_id = None
        if self.cboCloudRevFilter.SelectedItem and getattr(self.cboCloudRevFilter.SelectedItem, "Tag", None) is not None:
            prev_filter_rev_id = self.cboCloudRevFilter.SelectedItem.Tag

        self.cboCloudRevFilter.Items.Clear()
        all_item = ComboBoxItem()
        all_item.Content = u"Tất cả các đợt Revision"
        all_item.Tag = None
        self.cboCloudRevFilter.Items.Add(all_item)

        self.cboCloudTargetRevision.Items.Clear()
        if not self.project_revisions:
            empty_item = ComboBoxItem()
            empty_item.Content = u"(Dự án chưa có Revision)"
            empty_item.Tag = None
            self.cboCloudTargetRevision.Items.Add(empty_item)
            self.cboCloudTargetRevision.SelectedIndex = 0
            self.cboCloudRevFilter.SelectedIndex = 0
            return

        filter_sel_idx = 0
        for i, rev in enumerate(self.project_revisions):
            r_num = rev["num"]
            r_desc = rev["desc"]
            r_date = rev["date"]
            seq = rev["seq"]

            if r_num and r_num != str(seq):
                label_prefix = u"Rev {} (Seq {:02d})".format(r_num, seq)
            else:
                label_prefix = u"Seq {:02d}".format(seq)

            parts = [label_prefix]
            if r_desc:
                parts.append(r_desc)
            display_text = u" — ".join(parts)
            if r_date:
                display_text += u" ({})".format(r_date)

            f_item = ComboBoxItem()
            f_item.Content = display_text
            f_item.Tag = rev["id"]
            self.cboCloudRevFilter.Items.Add(f_item)
            if prev_filter_rev_id is not None and rev["id"] == prev_filter_rev_id:
                filter_sel_idx = i + 1

            t_item = ComboBoxItem()
            t_item.Content = display_text
            t_item.Tag = rev["elem_id"]
            self.cboCloudTargetRevision.Items.Add(t_item)

        self.cboCloudRevFilter.SelectedIndex = filter_sel_idx
        self.cboCloudTargetRevision.SelectedIndex = len(self.project_revisions) - 1

    def get_active_cloud_source_rows(self):
        is_detail = bool(getattr(self, "rbCloudModeDetail", None) and self.rbCloudModeDetail.IsChecked)
        return self.cloud_detail_rows if is_detail else self.cloud_sheet_rows

    def get_selected_filter_rev_id_int(self):
        if hasattr(self, "cboCloudRevFilter") and self.cboCloudRevFilter.SelectedItem:
            return getattr(self.cboCloudRevFilter.SelectedItem, "Tag", None)
        return None

    def update_cloud_kpi(self):
        try:
            data = self.cloud_audit_data or {}
            if hasattr(self, "lblCloudKpiTotalSheets") and self.lblCloudKpiTotalSheets:
                self.lblCloudKpiTotalSheets.Text = str(data.get("total_sheets", 0))
            if hasattr(self, "lblCloudKpiSheetsWithCloud") and self.lblCloudKpiSheetsWithCloud:
                self.lblCloudKpiSheetsWithCloud.Text = str(data.get("sheets_with_cloud", 0))
            if hasattr(self, "lblCloudKpiTotalClouds") and self.lblCloudKpiTotalClouds:
                self.lblCloudKpiTotalClouds.Text = str(data.get("total_clouds", 0))
            if hasattr(self, "lblCloudKpiManualNoCloud") and self.lblCloudKpiManualNoCloud:
                self.lblCloudKpiManualNoCloud.Text = str(data.get("sheets_manual_no_cloud", 0))
            if hasattr(self, "lblCloudKpiOrphanHidden") and self.lblCloudKpiOrphanHidden:
                self.lblCloudKpiOrphanHidden.Text = str(data.get("orphan_or_hidden_clouds", 0))
            self.update_cloud_checked_count()
        except Exception:
            pass

    def update_cloud_checked_count(self):
        try:
            src_rows = self.get_active_cloud_source_rows()
            total_checked = sum(1 for r in src_rows if getattr(r, "IsChecked", False))
            disp_checked = sum(1 for r in self.displayed_cloud_rows if getattr(r, "IsChecked", False))
            disp_total = len(self.displayed_cloud_rows)

            if hasattr(self, "lblCloudKpiChecked") and self.lblCloudKpiChecked:
                self.lblCloudKpiChecked.Text = str(total_checked)
            if hasattr(self, "lblCloudSelectedCount") and self.lblCloudSelectedCount:
                self.lblCloudSelectedCount.Text = "{} / {}".format(disp_checked, disp_total)
        except Exception:
            pass

    def on_cloud_mode_changed(self, sender, args):
        if not hasattr(self, "lvRevisionClouds"):
            return
        self.on_cloud_filter_changed(None, None)

    def on_cloud_filter_changed(self, sender, args):
        if not hasattr(self, "lvRevisionClouds"):
            return
        search_q = self.txtCloudSearch.Text.strip().lower() if hasattr(self, "txtCloudSearch") and self.txtCloudSearch.Text else ""
        rev_id_filter = self.get_selected_filter_rev_id_int()
        status_mode = self.cboCloudStatusFilter.SelectedIndex if hasattr(self, "cboCloudStatusFilter") else 0

        src_rows = self.get_active_cloud_source_rows()
        filtered = []

        for r in src_rows:
            # 1. Lọc theo từ khóa tìm kiếm
            if search_q:
                matches_q = (
                    search_q in r.SheetNumber.lower() or
                    search_q in r.SheetName.lower() or
                    search_q in r.AssemblyName.lower() or
                    search_q in r.CloudCountDisplay.lower() or
                    search_q in r.CloudRevisionsDisplay.lower() or
                    search_q in r.ManualRevisionsDisplay.lower() or
                    search_q in r.OwnerViewsDisplay.lower() or
                    search_q in r.CommentsAndMarkDisplay.lower() or
                    search_q in r.AuditStatusText.lower()
                )
                if not matches_q:
                    continue

            # 2. Lọc theo đợt Revision cụ thể
            if rev_id_filter is not None:
                if not r.MatchesRevId(rev_id_filter):
                    continue

            # 3. Lọc theo trạng thái kiểm soát
            # 0: Có đám mây Revision Cloud
            # 1: Tất cả (Bao gồm Sheet không Cloud)
            # 2: Tick Rev trên Sheet nhưng KHÔNG có Cloud
            # 3: Có từ 2 đợt Revision Cloud trở lên
            # 4: Cloud mồ côi (Chưa lên Sheet) / Đang bị Ẩn
            # 5: Chỉ các Sheet / Cloud thuộc Assembly
            # 6: Sheet chưa có Cloud & chưa có Revision
            if status_mode == 0:
                if not r.HasClouds:
                    continue
            elif status_mode == 2:
                if not r.HasManualNoCloud:
                    continue
            elif status_mode == 3:
                if not r.IsMultiRevCloud:
                    continue
            elif status_mode == 4:
                if not r.HasOrphanOrHidden:
                    continue
            elif status_mode == 5:
                if not r.IsAssemblyRelated:
                    continue
            elif status_mode == 6:
                if not r.HasNoCloudAndNoRev:
                    continue

            filtered.append(r)

        self.displayed_cloud_rows = filtered
        self.lvRevisionClouds.ItemsSource = self.displayed_cloud_rows
        self.lvRevisionClouds.Items.Refresh()
        self.update_cloud_checked_count()

    def on_cloud_select_all(self, sender, args):
        for r in self.displayed_cloud_rows:
            r.IsChecked = True
        self.lvRevisionClouds.Items.Refresh()
        self.update_cloud_checked_count()

    def on_cloud_deselect_all(self, sender, args):
        for r in self.displayed_cloud_rows:
            r.IsChecked = False
        self.lvRevisionClouds.Items.Refresh()
        self.update_cloud_checked_count()

    def on_cloud_checkbox_changed(self, sender, args):
        try:
            cb = getattr(args, "Source", None)
            if cb and hasattr(cb, "DataContext") and hasattr(cb, "IsChecked"):
                row = cb.DataContext
                if row and hasattr(row, "IsChecked"):
                    row.IsChecked = bool(cb.IsChecked)
        except Exception:
            pass
        self.update_cloud_checked_count()

    def on_cloud_keydown(self, sender, args):
        try:
            import System.Windows.Input as Input
            if args.Key == Input.Key.Space:
                sel_items = list(self.lvRevisionClouds.SelectedItems)
                if sel_items:
                    first_state = getattr(sel_items[0], "IsChecked", False)
                    new_state = not first_state
                    for item in sel_items:
                        item.IsChecked = new_state
                    self.lvRevisionClouds.Items.Refresh()
                    self.update_cloud_checked_count()
                    args.Handled = True
        except Exception:
            pass

    def _get_active_cloud_selection_rows(self):
        checked = [r for r in self.displayed_cloud_rows if getattr(r, "IsChecked", False)]
        if not checked and self.lvRevisionClouds.SelectedItem:
            checked = [self.lvRevisionClouds.SelectedItem]
        return checked

    def on_cloud_double_click(self, sender, args):
        if not self.lvRevisionClouds.SelectedItem:
            return
        self._zoom_to_cloud_rows([self.lvRevisionClouds.SelectedItem])

    def on_cloud_zoom(self, sender, args):
        from pyrevit import forms
        rows = self._get_active_cloud_selection_rows()
        if not rows:
            forms.alert(u"Vui lòng tích chọn hoặc nhấp chọn 1 dòng trong bảng để Mở View & Zoom tới Cloud.", title=u"Thông báo")
            return
        self._zoom_to_cloud_rows(rows)

    def _zoom_to_cloud_rows(self, rows):
        from pyrevit import forms
        rev_filter = self.get_selected_filter_rev_id_int()
        first_row = rows[0]
        owner_vid, sheet_id, _ = first_row.GetZoomTarget(rev_filter)

        # Gom tất cả Cloud IDs cùng thuộc owner_vid từ các dòng đang chọn để highlight một lượt
        all_cids = []
        for r in rows:
            for cid in r.GetTargetCloudIds(rev_filter):
                if cid not in all_cids:
                    all_cids.append(cid)

        if not owner_vid and not sheet_id:
            forms.alert(u"Dòng được chọn không có View hoặc Sheet hợp lệ để mở.", title=u"Thông báo")
            return

        def do_zoom(uiapp):
            import Autodesk.Revit.DB as DB
            from System.Collections.Generic import List
            uidoc = uiapp.ActiveUIDocument
            if not uidoc:
                return
            doc = uidoc.Document

            # Nếu có cả Sheet và View con, mở Sheet trước rồi mở View chứa Cloud để kỹ sư thấy ngay tab Sheet kế bên
            if sheet_id and owner_vid and sheet_id != owner_vid:
                try:
                    sh_el = doc.GetElement(sheet_id)
                    if sh_el and isinstance(sh_el, DB.ViewSheet):
                        uidoc.ActiveView = sh_el
                except Exception:
                    pass

            target_view = doc.GetElement(owner_vid) if owner_vid else (doc.GetElement(sheet_id) if sheet_id else None)
            if target_view and isinstance(target_view, DB.View):
                try:
                    uidoc.ActiveView = target_view
                except Exception:
                    pass

            if all_cids:
                valid_cids = [cid for cid in all_cids if doc.GetElement(cid) is not None]
                if valid_cids:
                    id_list = List[DB.ElementId](valid_cids)
                    try:
                        uidoc.Selection.SetElementIds(id_list)
                    except Exception:
                        pass
                    try:
                        # Chỉ gọi ShowElements cho các Cloud nằm trên cùng target_view để tránh Revit tự nhảy sang view khác
                        same_view_cids = [
                            cid for cid in valid_cids
                            if target_view and getattr(doc.GetElement(cid), "OwnerViewId", None) == target_view.Id
                        ]
                        show_list = List[DB.ElementId](same_view_cids or valid_cids[:1])
                        uidoc.ShowElements(show_list)
                    except Exception:
                        pass

        self.run_in_revit(do_zoom, "Open View and Zoom to Revision Cloud")

    def on_cloud_open_sheet(self, sender, args):
        from pyrevit import forms
        rows = self._get_active_cloud_selection_rows()
        if not rows:
            forms.alert(u"Vui lòng tích chọn hoặc nhấp chọn ít nhất 1 dòng để mở Sheet.", title=u"Thông báo")
            return

        sheet_ids = []
        for r in rows:
            for sid in r.GetTargetSheetIds():
                if sid and sid not in sheet_ids:
                    sheet_ids.append(sid)

        if not sheet_ids:
            forms.alert(u"Các dòng đang chọn là Cloud nằm ở View chưa đặt lên Sheet nào.\nBạn hãy bấm '🔍 Mở View & Zoom Cloud' để mở trực tiếp View chứa Cloud đó.", title=u"Chưa có Sheet")
            return

        if len(sheet_ids) > 10:
            confirm = forms.alert(
                u"Bạn đang chọn mở {} Sheet cùng lúc trong Revit.\nBạn có muốn tiếp tục?".format(len(sheet_ids)),
                title=u"Xác nhận mở nhiều Sheet",
                yes=True, no=True
            )
            if not confirm:
                return

        self._open_sheets_in_revit(sheet_ids)

    def on_cloud_reassign_rev(self, sender, args):
        from pyrevit import forms
        sel_item = self.cboCloudTargetRevision.SelectedItem if hasattr(self, "cboCloudTargetRevision") else None
        if not sel_item or not getattr(sel_item, "Tag", None):
            forms.alert(u"Vui lòng chọn một đợt Revision đích hợp lệ trong danh sách.", title=u"Thông báo")
            return

        target_rev_id = sel_item.Tag
        target_rev_label = getattr(sel_item, "Content", "Revision")

        rows = [r for r in self.displayed_cloud_rows if getattr(r, "IsChecked", False)]
        if not rows:
            forms.alert(u"Vui lòng tích chọn (checkbox) ít nhất 1 dòng có đám mây Cloud để đổi đợt Revision.", title=u"Thông báo")
            return

        rev_filter = self.get_selected_filter_rev_id_int()
        cloud_ids = []
        for r in rows:
            for cid in r.GetTargetCloudIds(rev_filter):
                if cid not in cloud_ids:
                    cloud_ids.append(cid)

        if not cloud_ids:
            forms.alert(u"Các dòng được chọn không có đám mây Revision Cloud nào để đổi Revision.", title=u"Không có Cloud")
            return

        confirm = forms.alert(
            u"Bạn có chắc chắn muốn chuyển {} đám mây Revision Cloud đang chọn sang đợt:\n'{}' không?".format(
                len(cloud_ids), target_rev_label
            ),
            title=u"Xác nhận đổi Revision cho Cloud",
            yes=True, no=True
        )
        if not confirm:
            return

        win_self = self
        def do_reassign_cloud_rev(uiapp):
            import Autodesk.Revit.DB as DB
            uidoc = uiapp.ActiveUIDocument
            if not uidoc:
                return
            doc = uidoc.Document

            t = DB.Transaction(doc, "Batch Reassign Revision Clouds")
            updated_cnt = 0
            try:
                t.Start()
                for cid in cloud_ids:
                    cl = doc.GetElement(cid)
                    if cl and isinstance(cl, DB.RevisionCloud):
                        try:
                            cl.RevisionId = target_rev_id
                            updated_cnt += 1
                        except Exception:
                            pass
                doc.Regenerate()
                t.Commit()
                uidoc.RefreshActiveView()
            except Exception as ex:
                if t.HasStarted() and not t.HasEnded():
                    t.RollBack()
                raise ex

            new_rows = win_self.row_cls.collect_assembly_rows(doc)
            new_revs = win_self.row_cls.collect_project_revisions(doc)
            new_cloud_data = RevisionCloudAuditEngine.collect_audit_data(doc, new_revs)
            new_reg_data = win_self._collect_register_data(doc)
            win_self.safe_ui_invoke(lambda: (
                win_self.apply_new_register_data(new_reg_data),
                win_self.post_cloud_mutation_done(
                    new_rows, new_revs, new_cloud_data,
                    u"Đã chuyển thành công {} đám mây Revision Cloud sang '{}'!".format(updated_cnt, target_rev_label)
                )
            ))

        self.run_in_revit(do_reassign_cloud_rev, "Batch Reassign Revision Clouds")

    def on_cloud_remove_manual_rev(self, sender, args):
        from pyrevit import forms
        checked = [r for r in self.displayed_cloud_rows if getattr(r, "IsChecked", False)]
        if not checked:
            forms.alert(
                u"Vui lòng tích chọn các Sheet cần gỡ bỏ Revision tick tay thừa (những đợt Revision không có đám mây Cloud trên Sheet).",
                title=u"Thông báo"
            )
            return

        # Thu thập các Sheet có manual_rev_ids từ các dòng được chọn
        target_sheet_ids = []
        for r in checked:
            if getattr(r, "IsSheetMode", False) and getattr(r, "HasManualNoCloud", False) and r.sheet_id:
                if r.sheet_id not in target_sheet_ids:
                    target_sheet_ids.append(r.sheet_id)

        if not target_sheet_ids:
            forms.alert(
                u"Các dòng đang chọn không có đợt Revision tick tay thừa nào (hoặc bạn đang ở chế độ Từng Cloud — hãy chuyển sang chế độ '📑 Theo Sheet' để gỡ Rev tick tay).",
                title=u"Không có Rev tick tay thừa"
            )
            return

        confirm = forms.alert(
            u"Bạn có muốn tự động gỡ bỏ các đợt Revision được tick thủ công (nhưng KHÔNG có đám mây Cloud nào) trên {} Sheet đang chọn không?\n\n"
            u"(Các Revision có đám mây Cloud thật trên Sheet vẫn được giữ nguyên 100%)".format(len(target_sheet_ids)),
            title=u"Xác nhận gỡ Revision tick tay không có Cloud",
            yes=True, no=True
        )
        if not confirm:
            return

        win_self = self
        def do_clean_manual_revs(uiapp):
            import Autodesk.Revit.DB as DB
            from System.Collections.Generic import List
            uidoc = uiapp.ActiveUIDocument
            if not uidoc:
                return
            doc = uidoc.Document

            # Map các Revision thực sự có Cloud trên từng Sheet
            all_clouds = DB.FilteredElementCollector(doc).OfClass(DB.RevisionCloud).WhereElementIsNotElementType().ToElements()
            cloud_revs_by_sheet = {}
            for cl in all_clouds:
                try:
                    rid = cl.RevisionId
                    if not rid or rid == DB.ElementId.InvalidElementId:
                        continue
                    for sid in cl.GetSheetIds():
                        sval = sid.IntegerValue
                        if sval not in cloud_revs_by_sheet:
                            cloud_revs_by_sheet[sval] = set()
                        cloud_revs_by_sheet[sval].add(rid.IntegerValue)
                except Exception:
                    pass

            t = DB.Transaction(doc, "Clean Up Manual Revisions Without Clouds")
            cleaned_sheets = 0
            try:
                t.Start()
                for sid in target_sheet_ids:
                    sh = doc.GetElement(sid)
                    if sh and isinstance(sh, DB.ViewSheet):
                        cloud_rids = cloud_revs_by_sheet.get(sid.IntegerValue, set())
                        curr_add = list(sh.GetAdditionalRevisionIds())
                        kept_add = [r_id for r_id in curr_add if r_id.IntegerValue in cloud_rids]
                        if len(kept_add) != len(curr_add):
                            sh.SetAdditionalRevisionIds(List[DB.ElementId](kept_add))
                            cleaned_sheets += 1
                doc.Regenerate()
                t.Commit()
                uidoc.RefreshActiveView()
            except Exception as ex:
                if t.HasStarted() and not t.HasEnded():
                    t.RollBack()
                raise ex

            new_rows = win_self.row_cls.collect_assembly_rows(doc)
            new_revs = win_self.row_cls.collect_project_revisions(doc)
            new_cloud_data = RevisionCloudAuditEngine.collect_audit_data(doc, new_revs)
            new_reg_data = win_self._collect_register_data(doc)
            win_self.safe_ui_invoke(lambda: (
                win_self.apply_new_register_data(new_reg_data),
                win_self.post_cloud_mutation_done(
                    new_rows, new_revs, new_cloud_data,
                    u"Đã dọn sạch các đợt Revision tick tay không có Cloud trên {} Sheet!".format(cleaned_sheets)
                )
            ))

        self.run_in_revit(do_clean_manual_revs, "Clean Up Manual Revisions Without Clouds")

    def on_cloud_delete(self, sender, args):
        from pyrevit import forms
        rows = [r for r in self.displayed_cloud_rows if getattr(r, "IsChecked", False)]
        if not rows:
            forms.alert(u"Vui lòng tích chọn (checkbox) ít nhất 1 dòng có đám mây Cloud để xóa.", title=u"Thông báo")
            return

        rev_filter = self.get_selected_filter_rev_id_int()
        cloud_ids = []
        for r in rows:
            for cid in r.GetTargetCloudIds(rev_filter):
                if cid not in cloud_ids:
                    cloud_ids.append(cid)

        if not cloud_ids:
            forms.alert(u"Các dòng đang chọn không có đám mây Revision Cloud nào để xóa.", title=u"Không có Cloud")
            return

        confirm = forms.alert(
            u"⚠️ CẢNH BÁO: Bạn có chắc chắn muốn XÓA {} đám mây Revision Cloud đang chọn khỏi dự án Revit không?".format(len(cloud_ids)),
            title=u"Xác nhận xóa Revision Cloud",
            yes=True, no=True
        )
        if not confirm:
            return

        win_self = self
        def do_delete_clouds(uiapp):
            import Autodesk.Revit.DB as DB
            uidoc = uiapp.ActiveUIDocument
            if not uidoc:
                return
            doc = uidoc.Document

            t = DB.Transaction(doc, "Batch Delete Revision Clouds")
            deleted_cnt = 0
            try:
                t.Start()
                for cid in cloud_ids:
                    try:
                        if doc.GetElement(cid) is not None:
                            doc.Delete(cid)
                            deleted_cnt += 1
                    except Exception:
                        pass
                doc.Regenerate()
                t.Commit()
                uidoc.RefreshActiveView()
            except Exception as ex:
                if t.HasStarted() and not t.HasEnded():
                    t.RollBack()
                raise ex

            new_rows = win_self.row_cls.collect_assembly_rows(doc)
            new_revs = win_self.row_cls.collect_project_revisions(doc)
            new_cloud_data = RevisionCloudAuditEngine.collect_audit_data(doc, new_revs)
            new_reg_data = win_self._collect_register_data(doc)
            win_self.safe_ui_invoke(lambda: (
                win_self.apply_new_register_data(new_reg_data),
                win_self.post_cloud_mutation_done(
                    new_rows, new_revs, new_cloud_data,
                    u"Đã xóa thành công {} đám mây Revision Cloud!".format(deleted_cnt)
                )
            ))

        self.run_in_revit(do_delete_clouds, "Batch Delete Revision Clouds")

    def post_cloud_mutation_done(self, new_rows, new_revs, new_cloud_data, alert_msg):
        from pyrevit import forms
        self.post_refresh_done(new_rows, new_revs, new_cloud_data)
        if alert_msg:
            forms.alert(alert_msg, title=u"Thành công")

    def on_cloud_create_print_set(self, sender, args):
        from pyrevit import forms
        import datetime

        rows = self._get_active_cloud_selection_rows()
        sheet_ids = []
        for r in rows:
            for sid in r.GetTargetSheetIds():
                if sid and sid not in sheet_ids:
                    sheet_ids.append(sid)

        if not sheet_ids:
            forms.alert(u"Vui lòng tích chọn ít nhất 1 dòng có Sheet hợp lệ để tạo Set In.", title=u"Thông báo")
            return

        rev_filter = self.get_selected_filter_rev_id_int()
        rev_tag = "CLOUD_SHEETS"
        if rev_filter is not None:
            for rev in self.project_revisions:
                if rev["id"] == rev_filter:
                    rev_tag = "REV_SEQ{:02d}".format(rev["seq"])
                    break

        today_str = datetime.datetime.now().strftime("%Y-%m-%d")
        default_name = "HT_{}_{}".format(rev_tag, today_str)

        set_name = forms.ask_for_string(
            prompt=u"Nhập tên Set In cho {} Sheet bản vẽ có Revision Cloud được chọn\n(Dùng cho lệnh Print Ctrl+P hoặc Export PDF / DWG):".format(
                len(sheet_ids)
            ),
            default=default_name,
            title=u"Tạo Set In Theo Revision Cloud"
        )
        if not set_name or not set_name.strip():
            return

        set_name = self.sanitize_name(set_name.strip())
        win_self = self

        def do_create_cloud_set(uiapp):
            import Autodesk.Revit.DB as DB
            from pyrevit import forms
            uidoc = uiapp.ActiveUIDocument
            if not uidoc:
                return
            doc = uidoc.Document

            all_sets = DB.FilteredElementCollector(doc).OfClass(DB.ViewSheetSet).ToElements()
            existing_set = None
            for s in all_sets:
                try:
                    s_name = DB.Element.Name.__get__(s) if hasattr(DB.Element, "Name") else s.Name
                except Exception:
                    s_name = getattr(s, "Name", "")
                if s_name and s_name.strip().lower() == set_name.lower():
                    existing_set = s
                    break

            if existing_set is not None:
                confirm = forms.alert(
                    u"Set In có tên '{}' đã tồn tại trong dự án Revit.\nBạn có muốn GHI ĐÈ (Overwrite) danh sách {} bản vẽ mới này vào Set không?".format(
                        set_name, len(sheet_ids)
                    ),
                    title=u"Xác nhận ghi đè Set In",
                    yes=True, no=True
                )
                if not confirm:
                    return

            t = DB.Transaction(doc, "Create Cloud ViewSheetSet: " + set_name)
            try:
                t.Start()
                if existing_set is not None:
                    try:
                        doc.Delete(existing_set.Id)
                        doc.Regenerate()
                    except Exception:
                        pass

                v_set = DB.ViewSet()
                for sid in sheet_ids:
                    sh = doc.GetElement(sid)
                    if sh and isinstance(sh, DB.ViewSheet):
                        v_set.Insert(sh)

                print_mgr = doc.PrintManager
                v_setting = print_mgr.ViewSheetSetting
                v_setting.CurrentViewSheetSet.Views = v_set
                v_setting.SaveAs(set_name)

                doc.Regenerate()
                t.Commit()
            except Exception as ex:
                if t.HasStarted() and not t.HasEnded():
                    t.RollBack()
                raise ex

            win_self.safe_ui_invoke(lambda: win_self.post_set_created(set_name, len(sheet_ids)))

        self.run_in_revit(do_create_cloud_set, "Create Cloud ViewSheetSet")

    def on_cloud_export_csv(self, sender, args):
        from pyrevit import forms
        import datetime

        rows_to_export = [r for r in self.displayed_cloud_rows if getattr(r, "IsChecked", False)]
        if not rows_to_export:
            rows_to_export = list(self.displayed_cloud_rows)

        if not rows_to_export:
            forms.alert(u"Không có dữ liệu nào trong bảng để xuất báo cáo.", title=u"Bảng trống")
            return

        is_detail = bool(getattr(self, "rbCloudModeDetail", None) and self.rbCloudModeDetail.IsChecked)
        mode_tag = "CloudDetail" if is_detail else "SheetAudit"
        default_fname = "RevisionCloud_{}_{}.csv".format(mode_tag, datetime.datetime.now().strftime("%Y%m%d_%H%M"))

        save_path = forms.save_file(
            file_ext="csv",
            files_filter="CSV Excel UTF-8 (*.csv)|*.csv",
            default_name=default_fname
        )
        if not save_path:
            return

        def csv_esc(val):
            s = (val or u"").replace(u'"', u'""')
            return u'"{}"'.format(s)

        try:
            with codecs.open(save_path, "w", "utf-8-sig") as f:
                headers = [
                    u"Sheet Number",
                    u"Tên Sheet",
                    u"Assembly",
                    u"Số Cloud / Cloud ID",
                    u"Revision (Từ Cloud)",
                    u"Rev Tick Tay / Ngày",
                    u"Vị Trí Cloud (Owner View)",
                    u"Mark / Comments",
                    u"Trạng Thái Kiểm Soát"
                ]
                f.write(u",".join(csv_esc(h) for h in headers) + u"\r\n")
                for r in rows_to_export:
                    cols = [
                        r.SheetNumber,
                        r.SheetName,
                        r.AssemblyName,
                        r.CloudCountDisplay,
                        r.CloudRevisionsDisplay,
                        r.ManualRevisionsDisplay,
                        r.OwnerViewsDisplay,
                        r.CommentsAndMarkDisplay,
                        r.AuditStatusText
                    ]
                    f.write(u",".join(csv_esc(c) for c in cols) + u"\r\n")

            forms.alert(
                u"Đã xuất thành công báo cáo {} dòng kiểm soát Revision Cloud ra file:\n{}".format(
                    len(rows_to_export), save_path
                ),
                title=u"Xuất Báo Cáo Thành Công"
            )
        except Exception as ex:
            forms.alert(u"Lỗi khi ghi file CSV:\n{}".format(ex), title=u"Lỗi Xuất File")

