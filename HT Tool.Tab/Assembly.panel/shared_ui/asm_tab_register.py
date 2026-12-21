# -*- coding: utf-8 -*-
"""Tab 3 (Drawing Register / Sổ Bản Vẽ) mixin for AssemblyManagerWindow."""

import codecs
import datetime

from Autodesk.Revit import DB
from System.Collections.Generic import List
from pyrevit import forms

import drawing_register_core as DRC
from rev_cloud_audit import RevisionCloudAuditEngine


class DrawingRegisterTabMixin(object):
    """Controller & event handlers for Tab 3 — Sổ Bản Vẽ (Drawing Register)."""

    # ==========================================================================
    # TAB 3: SỔ BẢN VẼ (DRAWING REGISTER) CONTROLLERS & EVENTS
    # ==========================================================================

    def init_register_tab(self):
        if not hasattr(self, "lvDrawingRegister") or self.lvDrawingRegister is None:
            return

        self.txtRegSearch.TextChanged += self.on_reg_filter_changed
        self.cboRegKindFilter.SelectionChanged += self.on_reg_filter_changed
        self.cboRegGroupFilter.SelectionChanged += self.on_reg_filter_changed
        self.cboRegIssueFilter.SelectionChanged += self.on_reg_filter_changed
        self.cboRegRevFilter.SelectionChanged += self.on_reg_filter_changed
        self.chkRegSortAsmByName.Checked += self.on_reg_filter_changed
        self.chkRegSortAsmByName.Unchecked += self.on_reg_filter_changed
        if hasattr(self, "chkRegOnlyChecked") and self.chkRegOnlyChecked is not None:
            self.chkRegOnlyChecked.Checked += self.on_reg_filter_changed
            self.chkRegOnlyChecked.Unchecked += self.on_reg_filter_changed

        self.btnRegSelectAll.Click += self.on_reg_select_all
        self.btnRegDeselectAll.Click += self.on_reg_deselect_all
        self.btnRegRefresh.Click += self.on_refresh

        if hasattr(self, "btnRegAddRevision") and self.btnRegAddRevision is not None:
            self.btnRegAddRevision.Click += self.on_add_new_revision
        if hasattr(self, "btnRegSetRevision") and self.btnRegSetRevision is not None:
            self.btnRegSetRevision.Click += self.on_reg_set_revision
        if hasattr(self, "btnRegRemoveRevision") and self.btnRegRemoveRevision is not None:
            self.btnRegRemoveRevision.Click += self.on_reg_remove_revision

        self.btnRegExportExcel.Click += self.on_reg_export_excel
        self.btnRegExportCsv.Click += self.on_reg_export_csv
        self.btnRegCreatePrintSet.Click += self.on_reg_create_print_set
        self.btnRegOpenSheet.Click += self.on_reg_open_sheet
        self.btnRegClose.Click += self.on_close

        self.lvDrawingRegister.PreviewKeyDown += self.on_reg_keydown
        self.lvDrawingRegister.MouseDoubleClick += self.on_reg_double_click

        self._reg_refresh_pending = False
        try:
            import System.Windows as SW
            import System.Windows.Controls as Controls
            import System.Windows.Controls.Primitives as Primitives
            # Use ButtonBase.ClickEvent (user clicks only) instead of CheckedEvent/UncheckedEvent,
            # which also fire during WPF binding & ListView container regeneration and can loop.
            self.lvDrawingRegister.AddHandler(
                Primitives.ButtonBase.ClickEvent,
                SW.RoutedEventHandler(self.on_reg_checkbox_changed)
            )
        except Exception:
            pass

        self.populate_register_combos()
        self.on_reg_filter_changed(None, None)
        self.update_register_kpi()

    def apply_new_register_data(self, reg_data, selected_target_rev_id=None):
        if not reg_data:
            return
        prev_checked = set(
            r.sheet_id_int for r in self.reg_all_rows if getattr(r, "IsChecked", False)
        )
        self.register_data = reg_data
        self.reg_all_rows = list(reg_data.get("rows", []))
        self.reg_revisions = list(reg_data.get("revisions", []))
        self.reg_groups = list(reg_data.get("groups", []))
        self.reg_proj_name = reg_data.get("proj_name", u"PROJECT")
        self.reg_proj_number = reg_data.get("proj_number", u"")

        if prev_checked:
            for r in self.reg_all_rows:
                if r.sheet_id_int in prev_checked:
                    r.IsChecked = True

        self.populate_register_combos(selected_target_rev_id=selected_target_rev_id)
        self.on_reg_filter_changed(None, None)
        self.update_register_kpi()

    def populate_register_combos(self, selected_target_rev_id=None):
        import System.Windows.Controls as Controls
        self._suppress_reg_filter = True
        try:
            prev_grp = None
            if hasattr(self, "cboRegGroupFilter") and self.cboRegGroupFilter.SelectedItem is not None:
                prev_grp = getattr(self.cboRegGroupFilter.SelectedItem, "Tag", None)

            self.cboRegGroupFilter.Items.Clear()
            all_grp_item = Controls.ComboBoxItem()
            all_grp_item.Content = u"Tất cả Nhóm / Tầng"
            all_grp_item.Tag = None
            self.cboRegGroupFilter.Items.Add(all_grp_item)
            sel_grp_idx = 0
            for idx, grp in enumerate(self.reg_groups):
                it = Controls.ComboBoxItem()
                it.Content = grp
                it.Tag = grp
                self.cboRegGroupFilter.Items.Add(it)
                if prev_grp and grp == prev_grp:
                    sel_grp_idx = idx + 1
            self.cboRegGroupFilter.SelectedIndex = sel_grp_idx

            prev_rev_id = None
            if hasattr(self, "cboRegRevFilter") and self.cboRegRevFilter.SelectedItem is not None:
                prev_rev_id = getattr(self.cboRegRevFilter.SelectedItem, "Tag", None)

            revs_desc = sorted(self.reg_revisions, key=lambda x: x.get("seq", 0), reverse=True)

            self.cboRegRevFilter.Items.Clear()
            all_rev_item = Controls.ComboBoxItem()
            all_rev_item.Content = u"Tất cả đợt Revision"
            all_rev_item.Tag = None
            self.cboRegRevFilter.Items.Add(all_rev_item)
            sel_rev_idx = 0
            add_idx = 1
            for rev in revs_desc:
                it = Controls.ComboBoxItem()
                it.Content = rev.get("combo_label") or u"Seq {:02d}".format(rev.get("seq", 0))
                it.Tag = rev.get("id_int")
                self.cboRegRevFilter.Items.Add(it)
                if prev_rev_id is not None and rev.get("id_int") == prev_rev_id:
                    sel_rev_idx = add_idx
                add_idx += 1
            self.cboRegRevFilter.SelectedIndex = sel_rev_idx

            # Target Revision ComboBox (for batch Assign / Remove on checked sheets)
            if hasattr(self, "cboRegTargetRevision") and self.cboRegTargetRevision is not None:
                keep_rev_int = None
                if selected_target_rev_id is not None:
                    keep_rev_int = DRC.get_id_val(selected_target_rev_id)
                elif self.cboRegTargetRevision.SelectedItem is not None:
                    prev_tag = getattr(self.cboRegTargetRevision.SelectedItem, "Tag", None)
                    if prev_tag is not None:
                        keep_rev_int = DRC.get_id_val(prev_tag)

                self.cboRegTargetRevision.Items.Clear()
                if not revs_desc:
                    empty_it = Controls.ComboBoxItem()
                    empty_it.Content = u"(Dự án chưa có Revision)"
                    empty_it.Tag = None
                    self.cboRegTargetRevision.Items.Add(empty_it)
                    self.cboRegTargetRevision.SelectedIndex = 0
                else:
                    target_sel_idx = 0
                    for idx, rev in enumerate(revs_desc):
                        parts = [u"Seq {:02d}".format(rev.get("seq", 0))]
                        desc = (rev.get("desc") or u"").strip()
                        if desc:
                            parts.append(desc)
                        lbl = u" — ".join(parts)
                        dt = (rev.get("date_raw") or u"").strip()
                        if dt:
                            lbl += u" ({})".format(dt)
                        it = Controls.ComboBoxItem()
                        it.Content = lbl
                        it.Tag = rev.get("id")
                        self.cboRegTargetRevision.Items.Add(it)
                        if keep_rev_int is not None and rev.get("id_int") == keep_rev_int:
                            target_sel_idx = idx
                    self.cboRegTargetRevision.SelectedIndex = target_sel_idx
        finally:
            self._suppress_reg_filter = False

    def update_register_kpi(self):
        try:
            self.lblRegKpiTotal.Text = str(self.register_data.get("total_sheets", len(self.reg_all_rows)))
            self.lblRegKpiNormal.Text = str(self.register_data.get("normal_sheets", 0))
            self.lblRegKpiAsm.Text = str(self.register_data.get("assembly_sheets", 0))
            self.lblRegKpiRevCount.Text = str(self.register_data.get("active_rev_count", 0))
        except Exception:
            pass
        self.update_register_checked_count()

    def update_register_checked_count(self):
        try:
            total_checked = sum(1 for r in self.reg_all_rows if getattr(r, "IsChecked", False))
            disp_checked = sum(1 for r in self.reg_displayed_rows if getattr(r, "IsChecked", False))
            disp_total = len(self.reg_displayed_rows)
            if hasattr(self, "lblRegKpiChecked") and self.lblRegKpiChecked:
                self.lblRegKpiChecked.Text = str(total_checked)
            if hasattr(self, "lblRegSelectedCount") and self.lblRegSelectedCount:
                self.lblRegSelectedCount.Text = u"{} / {}".format(disp_checked, disp_total)
        except Exception:
            pass

    def on_reg_filter_changed(self, sender, args):
        if getattr(self, "_suppress_reg_filter", False):
            return

        q = self.txtRegSearch.Text if hasattr(self, "txtRegSearch") else u""
        kind_idx = self.cboRegKindFilter.SelectedIndex if hasattr(self, "cboRegKindFilter") else 0
        kind_map = {0: "all", 1: "normal", 2: "assembly"}
        kind_filter = kind_map.get(kind_idx, "all")

        grp_filter = None
        if hasattr(self, "cboRegGroupFilter") and self.cboRegGroupFilter.SelectedItem is not None:
            grp_filter = getattr(self.cboRegGroupFilter.SelectedItem, "Tag", None)

        issue_idx = self.cboRegIssueFilter.SelectedIndex if hasattr(self, "cboRegIssueFilter") else 0
        issue_map = {0: "all", 1: u"IFC", 2: u"IFA", 3: u"PREPARATION", 4: "unmarked"}
        issue_filter = issue_map.get(issue_idx, "all")

        rev_id_filter = None
        if hasattr(self, "cboRegRevFilter") and self.cboRegRevFilter.SelectedItem is not None:
            rev_id_filter = getattr(self.cboRegRevFilter.SelectedItem, "Tag", None)

        sort_by_name = True
        try:
            sort_by_name = bool(self.chkRegSortAsmByName.IsChecked)
        except Exception:
            pass

        only_checked = False
        try:
            if hasattr(self, "chkRegOnlyChecked") and self.chkRegOnlyChecked is not None:
                only_checked = bool(self.chkRegOnlyChecked.IsChecked)
        except Exception:
            pass

        self.reg_displayed_rows = DRC.filter_register_rows(
            self.reg_all_rows,
            kind_filter=kind_filter,
            group_filter=grp_filter,
            issue_filter=issue_filter,
            rev_id_int=rev_id_filter,
            query=q,
            sort_assembly_by_name=sort_by_name,
            only_checked=only_checked,
        )
        self.lvDrawingRegister.ItemsSource = self.reg_displayed_rows
        self.update_register_checked_count()

    def _flush_reg_filter_refresh(self):
        self._reg_refresh_pending = False
        self.on_reg_filter_changed(None, None)

    def on_reg_select_all(self, sender, args):
        for r in self.reg_displayed_rows:
            r.IsChecked = True
        self.lvDrawingRegister.Items.Refresh()
        self.update_register_checked_count()

    def on_reg_deselect_all(self, sender, args):
        for r in self.reg_displayed_rows:
            r.IsChecked = False
        if hasattr(self, "chkRegOnlyChecked") and self.chkRegOnlyChecked is not None and bool(self.chkRegOnlyChecked.IsChecked):
            self.on_reg_filter_changed(None, None)
        else:
            self.lvDrawingRegister.Items.Refresh()
            self.update_register_checked_count()

    def on_reg_checkbox_changed(self, sender, args):
        import System.Windows.Controls as Controls
        cb = getattr(args, "OriginalSource", None) or getattr(args, "Source", None)
        if not isinstance(cb, Controls.CheckBox):
            return
        new_state = bool(cb.IsChecked)
        try:
            row = getattr(cb, "DataContext", None)
            if row and hasattr(row, "IsChecked"):
                row.IsChecked = new_state
        except Exception:
            pass
        if (
            not new_state
            and hasattr(self, "chkRegOnlyChecked")
            and self.chkRegOnlyChecked is not None
            and bool(self.chkRegOnlyChecked.IsChecked)
        ):
            if not getattr(self, "_reg_refresh_pending", False):
                self._reg_refresh_pending = True
                try:
                    from System import Action
                    self.Dispatcher.BeginInvoke(Action(self._flush_reg_filter_refresh))
                except Exception:
                    self._flush_reg_filter_refresh()
        else:
            self.update_register_checked_count()

    def on_reg_keydown(self, sender, args):
        try:
            import System.Windows.Input as Input
            if args.Key == Input.Key.Space:
                sel_items = list(self.lvDrawingRegister.SelectedItems)
                if sel_items:
                    first_state = getattr(sel_items[0], "IsChecked", False)
                    new_state = not first_state
                    for item in sel_items:
                        item.IsChecked = new_state
                    if hasattr(self, "chkRegOnlyChecked") and self.chkRegOnlyChecked is not None and bool(self.chkRegOnlyChecked.IsChecked):
                        self.on_reg_filter_changed(None, None)
                    else:
                        self.lvDrawingRegister.Items.Refresh()
                        self.update_register_checked_count()
                    args.Handled = True
        except Exception:
            pass

    def _get_reg_target_rows(self, fallback_to_selected=False, action_label=u"thực hiện"):
        from pyrevit import forms
        rows = [r for r in self.reg_displayed_rows if getattr(r, "IsChecked", False)]
        if not rows and fallback_to_selected:
            sel = list(self.lvDrawingRegister.SelectedItems) if hasattr(self, "lvDrawingRegister") else []
            if sel:
                rows = sel
        if not rows:
            hidden_cnt = sum(
                1 for r in self.reg_all_rows
                if getattr(r, "IsChecked", False) and r not in self.reg_displayed_rows
            )
            if hidden_cnt > 0:
                forms.alert(
                    u"Đang có {} Sheet đã tích chọn nhưng đang bị ẩn bởi bộ lọc hiện tại.\n"
                    u"Hãy xóa bớt bộ lọc hoặc tích chọn trong danh sách đang hiển thị để {}.".format(hidden_cnt, action_label),
                    title=u"Chưa có Sheet hiển thị được chọn"
                )
            else:
                forms.alert(
                    u"Vui lòng tích chọn ít nhất 1 Sheet trong Sổ Bản Vẽ để {}.".format(action_label),
                    title=u"Thông báo"
                )
            return []
        return rows

    def on_reg_set_revision(self, sender, args):
        from pyrevit import forms
        sel_item = self.cboRegTargetRevision.SelectedItem if hasattr(self, "cboRegTargetRevision") else None
        if not sel_item or getattr(sel_item, "Tag", None) is None:
            forms.alert(u"Vui lòng chọn một đợt Revision hợp lệ (hoặc nhấn '+ Tạo' để thêm mới).", title=u"Thông báo")
            return

        target_rev_id = sel_item.Tag
        rev_display = getattr(sel_item, "Content", u"Revision")
        rows = self._get_reg_target_rows(fallback_to_selected=False, action_label=u"gán Revision")
        if not rows:
            return

        sheet_ids = []
        norm_cnt = 0
        asm_cnt = 0
        for r in rows:
            if getattr(r, "sheet_id", None) and r.sheet_id not in sheet_ids:
                sheet_ids.append(r.sheet_id)
                if r.is_assembly:
                    asm_cnt += 1
                else:
                    norm_cnt += 1

        confirm = forms.alert(
            u"Bạn có muốn gán Revision:\n'{}'\ncho {} Sheet đang chọn ({} Thường, {} Assembly) không?".format(
                rev_display, len(sheet_ids), norm_cnt, asm_cnt
            ),
            title=u"Xác nhận gán Revision (Drawing Register)",
            yes=True, no=True
        )
        if not confirm:
            return

        win_self = self
        def do_reg_set_revision(uiapp):
            import Autodesk.Revit.DB as DB
            uidoc = uiapp.ActiveUIDocument
            if not uidoc:
                return
            doc = uidoc.Document

            target_rev = doc.GetElement(target_rev_id)
            if not target_rev:
                return

            rev_num_str = ""
            try:
                rev_num_str = target_rev.RevisionNumber
            except Exception:
                rev_num_str = ""
            if not rev_num_str:
                rev_num_str = str(getattr(target_rev, "SequenceNumber", 1))

            # Collect TitleBlocks once for all target sheets (O(N))
            target_id_ints = set(DRC.get_id_val(sid) for sid in sheet_ids)
            tbs_by_sheet = {}
            for tb in DB.FilteredElementCollector(doc).OfCategory(DB.BuiltInCategory.OST_TitleBlocks).WhereElementIsNotElementType().ToElements():
                try:
                    oid = getattr(tb, "OwnerViewId", None)
                    oid_int = DRC.get_id_val(oid)
                    if oid_int in target_id_ints:
                        tbs_by_sheet.setdefault(oid_int, []).append(tb)
                except Exception:
                    pass

            t = DB.Transaction(doc, "Drawing Register: Batch Set Revision")
            updated_cnt = 0
            try:
                t.Start()
                for sid in sheet_ids:
                    sh = doc.GetElement(sid)
                    if sh and isinstance(sh, DB.ViewSheet):
                        applied, _ = win_self._apply_revision_to_sheet(
                            target_rev, sh, tbs_by_sheet.get(DRC.get_id_val(sid), []), rev_num_str
                        )
                        if applied:
                            updated_cnt += 1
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
            msg = u"Đã gán thành công Revision '{}' cho {} Sheet bản vẽ!\n(Cả 3 tab đã được đồng bộ tự động.)".format(
                rev_display, updated_cnt
            )
            win_self.safe_ui_invoke(lambda: (
                win_self.apply_new_register_data(new_reg_data),
                win_self.post_refresh_done(new_rows, new_revs, new_cloud_data, None),
                win_self._show_reg_alert(msg, u"Gán Revision Thành Công")
            ))

        self.run_in_revit(do_reg_set_revision, "Drawing Register: Batch Set Revision")

    def on_reg_remove_revision(self, sender, args):
        from pyrevit import forms
        sel_item = self.cboRegTargetRevision.SelectedItem if hasattr(self, "cboRegTargetRevision") else None
        if not sel_item or getattr(sel_item, "Tag", None) is None:
            forms.alert(u"Vui lòng chọn đợt Revision cần gỡ khỏi các Sheet đang tích.", title=u"Thông báo")
            return

        target_rev_id = sel_item.Tag
        target_rev_int = DRC.get_id_val(target_rev_id)
        rev_display = getattr(sel_item, "Content", u"Revision")
        rows = self._get_reg_target_rows(fallback_to_selected=False, action_label=u"gỡ Revision")
        if not rows:
            return

        sheet_ids = []
        for r in rows:
            if getattr(r, "sheet_id", None) and r.sheet_id not in sheet_ids:
                sheet_ids.append(r.sheet_id)

        confirm = forms.alert(
            u"Bạn có chắc chắn muốn gỡ tick tay đợt Revision:\n'{}'\nkhỏi {} Sheet đang chọn không?\n\n"
            u"(Nếu Sheet nào có đám mây Revision Cloud của đợt này thì sẽ giữ nguyên Cloud và báo lại cho bạn.)".format(
                rev_display, len(sheet_ids)
            ),
            title=u"Xác nhận gỡ Revision (Drawing Register)",
            yes=True, no=True
        )
        if not confirm:
            return

        win_self = self
        def do_reg_remove_revision(uiapp):
            import Autodesk.Revit.DB as DB
            from System.Collections.Generic import List
            uidoc = uiapp.ActiveUIDocument
            if not uidoc:
                return
            doc = uidoc.Document

            # Map revisions actually owned by RevisionClouds on each sheet
            cloud_revs_by_sheet = {}
            for cl in DB.FilteredElementCollector(doc).OfClass(DB.RevisionCloud).WhereElementIsNotElementType().ToElements():
                try:
                    rid = cl.RevisionId
                    rid_int = DRC.get_id_val(rid)
                    if rid_int <= 0:
                        continue
                    for sid in cl.GetSheetIds():
                        cloud_revs_by_sheet.setdefault(DRC.get_id_val(sid), set()).add(rid_int)
                except Exception:
                    pass

            target_id_ints = set(DRC.get_id_val(sid) for sid in sheet_ids)
            tbs_by_sheet = {}
            for tb in DB.FilteredElementCollector(doc).OfCategory(DB.BuiltInCategory.OST_TitleBlocks).WhereElementIsNotElementType().ToElements():
                try:
                    oid_int = DRC.get_id_val(getattr(tb, "OwnerViewId", None))
                    if oid_int in target_id_ints:
                        tbs_by_sheet.setdefault(oid_int, []).append(tb)
                except Exception:
                    pass

            t = DB.Transaction(doc, "Drawing Register: Batch Remove Revision")
            removed_cnt = 0
            cloud_kept_cnt = 0
            untouched_cnt = 0
            modified_sheets = []
            try:
                t.Start()
                for sid in sheet_ids:
                    sh = doc.GetElement(sid)
                    if not (sh and isinstance(sh, DB.ViewSheet)):
                        continue
                    sid_int = DRC.get_id_val(sid)
                    has_cloud = target_rev_int in cloud_revs_by_sheet.get(sid_int, set())
                    curr_add = list(sh.GetAdditionalRevisionIds())
                    has_manual = any(DRC.get_id_val(rid) == target_rev_int for rid in curr_add)

                    if has_cloud:
                        cloud_kept_cnt += 1
                    elif has_manual:
                        kept_add = [rid for rid in curr_add if DRC.get_id_val(rid) != target_rev_int]
                        sh.SetAdditionalRevisionIds(List[DB.ElementId](kept_add))
                        modified_sheets.append((sh, sid_int))
                        removed_cnt += 1
                    else:
                        untouched_cnt += 1

                if modified_sheets:
                    doc.Regenerate()
                    for sh, sid_int in modified_sheets:
                        tbs = tbs_by_sheet.get(sid_int, [])
                        new_curr = DRC._get_sheet_current_revision(sh, tbs)
                        val_str = u"" if new_curr == u"—" else new_curr
                        win_self._set_fallback_revision_params(sh, val_str)
                        for tb in tbs:
                            win_self._set_fallback_revision_params(tb, val_str)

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
            lines = [u"Kết quả gỡ Revision '{}':".format(rev_display)]
            lines.append(u"• Đã gỡ tick tay: {} Sheet".format(removed_cnt))
            if cloud_kept_cnt > 0:
                lines.append(u"• Giữ nguyên (có đám mây Cloud): {} Sheet".format(cloud_kept_cnt))
            if untouched_cnt > 0:
                lines.append(u"• Không có đợt Rev này: {} Sheet".format(untouched_cnt))
            lines.append(u"\n(Cả 3 tab đã được đồng bộ tự động.)")
            msg = u"\n".join(lines)
            win_self.safe_ui_invoke(lambda: (
                win_self.apply_new_register_data(new_reg_data),
                win_self.post_refresh_done(new_rows, new_revs, new_cloud_data, None),
                win_self._show_reg_alert(msg, u"Hoàn tất gỡ Revision")
            ))

        self.run_in_revit(do_reg_remove_revision, "Drawing Register: Batch Remove Revision")

    def _show_reg_alert(self, msg, title):
        from pyrevit import forms
        forms.alert(msg, title=title)

    def on_reg_double_click(self, sender, args):
        sel = self.lvDrawingRegister.SelectedItem if hasattr(self, "lvDrawingRegister") else None
        if sel and getattr(sel, "sheet_id", None):
            self._open_sheets_in_revit([sel.sheet_id])

    def on_reg_open_sheet(self, sender, args):
        from pyrevit import forms
        rows = self._get_reg_target_rows(fallback_to_selected=True, action_label=u"mở bản vẽ")
        if not rows:
            return
        sheet_ids = []
        for r in rows:
            if getattr(r, "sheet_id", None) and r.sheet_id not in sheet_ids:
                sheet_ids.append(r.sheet_id)
        if not sheet_ids:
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

    def on_reg_create_print_set(self, sender, args):
        import datetime
        rows = self._get_reg_target_rows(fallback_to_selected=True, action_label=u"tạo Set In")
        if not rows:
            return
        sheet_ids = []
        for r in rows:
            if getattr(r, "sheet_id", None) and r.sheet_id not in sheet_ids:
                sheet_ids.append(r.sheet_id)

        stages = set(r.IssueStatus for r in rows if r.IssueStatus and r.IssueStatus not in (u"—", u"Chưa tick"))
        if len(stages) == 1:
            stage_str = list(stages)[0]
        elif u"IFC" in stages:
            stage_str = u"IFC"
        elif u"IFA" in stages:
            stage_str = u"IFA"
        elif u"PREPARATION" in stages:
            stage_str = u"PREP"
        else:
            stage_str = u"REGISTER"

        today_str = datetime.datetime.now().strftime("%Y-%m-%d")
        default_name = u"HT_DR_{}_{}".format(stage_str, today_str)
        prompt_text = u"Nhập tên Set In cho {} Sheet bản vẽ được chọn từ Sổ Bản Vẽ\n(Dùng cho lệnh Print Ctrl+P hoặc Export PDF / DWG):".format(
            len(sheet_ids)
        )
        self._create_print_set_from_sheet_ids(sheet_ids, default_name, prompt_text)

    def on_reg_export_csv(self, sender, args):
        from pyrevit import forms
        import datetime

        rows = self._get_reg_target_rows(fallback_to_selected=False, action_label=u"xuất CSV")
        if not rows:
            return

        drop_unused = True
        try:
            drop_unused = bool(self.chkRegDropEmptyRevs.IsChecked)
        except Exception:
            pass

        sort_by_name = True
        try:
            sort_by_name = bool(self.chkRegSortAsmByName.IsChecked)
        except Exception:
            pass

        ordered_rows = DRC.sort_sheet_items(rows, sort_assembly_by_name=sort_by_name)
        export_revs = DRC.resolve_active_revisions(self.reg_revisions, ordered_rows, drop_unused=drop_unused)
        if not export_revs:
            export_revs = sorted(self.reg_revisions, key=lambda x: x.get("seq", 0))

        base_tag = self.sanitize_name(self.reg_proj_number or self.reg_proj_name or u"Project")
        default_fname = u"{}_Drawing_Register_{}.csv".format(base_tag, datetime.datetime.now().strftime("%Y%m%d_%H%M"))
        save_path = forms.save_file(
            file_ext="csv",
            files_filter="CSV Excel UTF-8 (*.csv)|*.csv",
            default_name=default_fname
        )
        if not save_path:
            return

        try:
            DRC.export_drawing_register_csv(ordered_rows, export_revs, save_path)
            forms.alert(
                u"Đã xuất thành công {} Sheet ({} cột Revision) ra file CSV:\n{}".format(
                    len(ordered_rows), len(export_revs), save_path
                ),
                title=u"Xuất CSV Thành Công"
            )
        except Exception as ex:
            forms.alert(u"Lỗi khi xuất file CSV Drawing Register:\n{}".format(ex), title=u"Lỗi")

    def on_reg_export_excel(self, sender, args):
        from pyrevit import forms
        import datetime

        rows = self._get_reg_target_rows(fallback_to_selected=False, action_label=u"xuất Excel Drawing Register")
        if not rows:
            return

        drop_unused = True
        try:
            drop_unused = bool(self.chkRegDropEmptyRevs.IsChecked)
        except Exception:
            pass

        sort_by_name = True
        try:
            sort_by_name = bool(self.chkRegSortAsmByName.IsChecked)
        except Exception:
            pass

        open_after = True
        try:
            open_after = bool(self.chkRegOpenAfterExport.IsChecked)
        except Exception:
            pass

        ordered_rows = DRC.sort_sheet_items(rows, sort_assembly_by_name=sort_by_name)
        export_revs = DRC.resolve_active_revisions(self.reg_revisions, ordered_rows, drop_unused=drop_unused)
        if not export_revs:
            forms.alert(
                u"Dự án chưa có đợt Revision nào có Ngày phát hành (RevisionDate).\n"
                u"Vui lòng nhập ngày Revision trong Revit (hoặc Tab 1 → Tạo Đợt Rev) trước khi xuất Excel chuẩn HPCE.",
                title=u"Thiếu Ngày Revision"
            )
            return

        base_tag = self.sanitize_name(self.reg_proj_number or self.reg_proj_name or u"Project")
        default_fname = u"{}_Drawing_Issue_Register_{}.xlsx".format(
            base_tag, datetime.datetime.now().strftime("%Y%m%d")
        )
        save_path = forms.save_file(
            file_ext="xlsx",
            files_filter="Excel Workbook (*.xlsx)|*.xlsx",
            default_name=default_fname
        )
        if not save_path:
            return

        try:
            import System.Windows.Input as Input
            self.Cursor = Input.Cursors.Wait
        except Exception:
            pass

        try:
            DRC.export_drawing_register_xlsx(
                ordered_rows,
                export_revs,
                save_path,
                self.reg_proj_name,
                self.reg_proj_number
            )
        except Exception as ex:
            try:
                self.Cursor = None
            except Exception:
                pass
            forms.alert(u"Lỗi khi xuất Excel Drawing Register:\n{}".format(ex), title=u"Lỗi Xuất Excel")
            return

        try:
            self.Cursor = None
        except Exception:
            pass

        if open_after:
            try:
                import System.Diagnostics as Diag
                Diag.Process.Start(save_path)
            except Exception:
                pass

        forms.alert(
            u"Đã xuất thành công Drawing Issue Register!\n\n"
            u"• Số bản vẽ đã xuất: {} Sheet\n"
            u"• Số cột Revision: {} đợt\n"
            u"• Đường dẫn: {}".format(len(ordered_rows), len(export_revs), save_path),
            title=u"Xuất Drawing Register Thành Công"
        )

