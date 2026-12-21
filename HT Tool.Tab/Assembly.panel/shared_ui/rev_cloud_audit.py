# -*- coding: utf-8 -*-
"""Revision Cloud control & sheet audit engine for Assembly Manager (Tab 2)."""

import clr
clr.AddReference('RevitAPI')

from Autodesk.Revit import DB

from asm_models import AssemblyRowModel


# ==============================================================================
# REVISION CLOUD AUDIT ENGINE (SHEET AUDIT ROW & INDIVIDUAL CLOUD DETAIL ROW)
# ==============================================================================
class SheetCloudAuditRow(object):
    """Mô hình dữ liệu 1 dòng = 1 Bản vẽ (ViewSheet) hoặc nhóm Cloud mồ côi trong Tab Kiểm Soát Revision Clouds."""
    def __init__(self, sheet, asm_name, cloud_items, manual_only_rev_infos, all_rev_infos, is_orphan_bucket=False, orphan_view_name=u""):
        self.IsChecked = False
        self.IsSheetMode = True
        self.IsOrphanBucket = is_orphan_bucket
        self.sheet = sheet
        self.sheet_id = sheet.Id if sheet else None
        self.cloud_items = list(cloud_items)
        self.manual_only_rev_infos = list(manual_only_rev_infos)
        self.all_rev_infos = list(all_rev_infos)

        if is_orphan_bucket:
            self.SheetNumber = u"⚠️ (Chưa lên Sheet)"
            self.SheetName = u"View: {}".format(orphan_view_name or u"Chưa đặt lên Sheet")
        else:
            self.SheetNumber = getattr(sheet, "SheetNumber", u"") or u""
            self.SheetName = getattr(sheet, "Name", u"") or u""

        self.AssemblyName = asm_name if asm_name else u"—"
        self.IsAssemblyRelated = bool(asm_name and asm_name != u"—")

        self.CloudCount = len(self.cloud_items)
        self.HasClouds = (self.CloudCount > 0)
        if self.CloudCount > 0:
            self.CloudCountDisplay = u"☁️ {} Cloud{}".format(self.CloudCount, "s" if self.CloudCount > 1 else "")
        else:
            self.CloudCountDisplay = u"0"

        # Tập hợp các Revision từ Cloud trên Sheet này (mới nhất -> cũ nhất theo SequenceNumber)
        rev_counts = {}
        rev_order = []
        rev_labels_map = {}
        rev_seq_map = {}
        for c in self.cloud_items:
            rid = c["rev_id_int"]
            if rid not in rev_counts:
                rev_counts[rid] = 0
                rev_order.append(rid)
                rev_labels_map[rid] = c["rev_short_label"]
                r_info = c.get("rev_info") or {}
                rev_seq_map[rid] = r_info.get("seq", 0)
            rev_counts[rid] += 1

        rev_order_desc = sorted(rev_order, key=lambda rid: rev_seq_map.get(rid, 0), reverse=True)
        self.cloud_rev_ids = set(rev_order)
        self.IsMultiRevCloud = (len(self.cloud_rev_ids) >= 2)

        if rev_order_desc:
            parts = []
            for rid in rev_order_desc:
                cnt = rev_counts[rid]
                lbl = rev_labels_map[rid]
                parts.append(u"{} ({})".format(lbl, cnt))
            self.CloudRevisionsDisplay = u", ".join(parts)
        else:
            self.CloudRevisionsDisplay = u"—"

        # Tập hợp các Revision tick tay (AdditionalRevisionIds) nhưng không có Cloud nào (mới nhất -> cũ nhất)
        self.manual_rev_ids = set(r["id"] for r in self.manual_only_rev_infos)
        self.HasManualNoCloud = (len(self.manual_rev_ids) > 0)
        if self.manual_only_rev_infos:
            sorted_manual_revs = sorted(
                self.manual_only_rev_infos,
                key=lambda r: r.get("seq", 0),
                reverse=True,
            )
            m_parts = [r["short_label"] for r in sorted_manual_revs]
            self.ManualRevisionsDisplay = u"⚠️ " + u", ".join(m_parts)
        else:
            self.ManualRevisionsDisplay = u"—"

        # Vị trí View chứa Cloud
        view_counts = {}
        view_order = []
        for c in self.cloud_items:
            v_lbl = c["owner_view_label"]
            if v_lbl not in view_counts:
                view_counts[v_lbl] = 0
                view_order.append(v_lbl)
            view_counts[v_lbl] += 1
        if view_order:
            v_parts = [u"{} ({})".format(vl, view_counts[vl]) if view_counts[vl] > 1 else vl for vl in view_order]
            self.OwnerViewsDisplay = u", ".join(v_parts)
        else:
            self.OwnerViewsDisplay = u"—"

        # Mark & Comments
        notes_list = []
        for c in self.cloud_items:
            mc = c["mark_comment_str"]
            if mc and mc not in notes_list:
                notes_list.append(mc)
        self.CommentsAndMarkDisplay = u" | ".join(notes_list) if notes_list else u"—"

        # Kiểm tra ẩn / mồ côi
        self.HiddenCloudCount = sum(1 for c in self.cloud_items if c["is_hidden"])
        self.HasOrphanOrHidden = (self.IsOrphanBucket or self.HiddenCloudCount > 0)
        self.HasNoCloudAndNoRev = (not self.HasClouds and not self.HasManualNoCloud and not self.IsOrphanBucket)

        # Trạng thái kiểm soát tổng hợp
        if self.IsOrphanBucket:
            self.AuditStatusText = u"🚨 Cloud ở View chưa lên Sheet ({})".format(self.CloudCount)
        elif self.HiddenCloudCount > 0:
            self.AuditStatusText = u"🚨 Có {} Cloud đang bị Ẩn (Hidden)!".format(self.HiddenCloudCount)
        elif self.HasClouds and self.HasManualNoCloud:
            self.AuditStatusText = u"⚠️ Có Cloud + Có Rev tick tay lẻ"
        elif self.HasManualNoCloud and not self.HasClouds:
            self.AuditStatusText = u"⚠️ Tick Rev nhưng KHÔNG có Cloud!"
        elif self.IsMultiRevCloud:
            self.AuditStatusText = u"🔀 Đang có {} đợt Rev Cloud".format(len(self.cloud_rev_ids))
        elif self.HasClouds:
            self.AuditStatusText = u"✅ Hợp lệ ({} Cloud)".format(self.CloudCount)
        else:
            self.AuditStatusText = u"⚪ Không có Cloud"

    def MatchesRevId(self, rev_id_int):
        if rev_id_int is None:
            return True
        return (rev_id_int in self.cloud_rev_ids) or (rev_id_int in self.manual_rev_ids)

    def GetTargetCloudIds(self, filter_rev_id_int=None):
        ids = []
        for c in self.cloud_items:
            if filter_rev_id_int is not None and c["rev_id_int"] != filter_rev_id_int:
                continue
            ids.append(c["cloud_id"])
        return ids

    def GetTargetSheetIds(self):
        return [self.sheet_id] if self.sheet_id else []

    def GetZoomTarget(self, filter_rev_id_int=None):
        """Trả về (owner_view_id, sheet_id, list_of_cloud_ids) để mở View và Zoom tới Cloud."""
        candidates = [c for c in self.cloud_items if (filter_rev_id_int is None or c["rev_id_int"] == filter_rev_id_int)]
        if not candidates:
            candidates = self.cloud_items
        if candidates:
            first_c = candidates[0]
            target_v_id = first_c["owner_view_id"]
            same_view_cids = [c["cloud_id"] for c in candidates if c["owner_view_id"] == target_v_id]
            return (target_v_id, self.sheet_id, same_view_cids)
        return (self.sheet_id, self.sheet_id, [])


class RevisionCloudDetailRow(object):
    """Mô hình dữ liệu 1 dòng = 1 đám mây RevisionCloud cụ thể trong Tab Kiểm Soát Revision Clouds."""
    def __init__(self, cloud_info):
        self.IsChecked = False
        self.IsSheetMode = False
        self.info = cloud_info
        self.cloud_id = cloud_info["cloud_id"]
        self.cloud_id_int = cloud_info["cloud_id_int"]
        self.rev_id_int = cloud_info["rev_id_int"]
        self.owner_view_id = cloud_info["owner_view_id"]
        self.sheet_ids = list(cloud_info["sheet_ids"])

        self.SheetNumber = cloud_info["sheet_numbers_str"]
        self.SheetName = cloud_info["sheet_names_str"]
        self.AssemblyName = cloud_info["asm_name"] or u"—"
        self.IsAssemblyRelated = bool(cloud_info["asm_name"] and cloud_info["asm_name"] != u"—")

        self.CloudCount = 1
        self.HasClouds = True
        self.CloudCountDisplay = u"#{}".format(self.cloud_id_int)
        self.CloudRevisionsDisplay = cloud_info["rev_full_label"]
        self.ManualRevisionsDisplay = u"Ngày: {}".format(cloud_info["rev_date"]) if cloud_info["rev_date"] else u"—"
        self.OwnerViewsDisplay = cloud_info["owner_view_label"]
        self.CommentsAndMarkDisplay = cloud_info["mark_comment_str"] or u"—"

        self.HasManualNoCloud = False
        self.IsMultiRevCloud = cloud_info.get("is_on_multi_rev_sheet", False)
        self.HasOrphanOrHidden = (cloud_info["is_orphan"] or cloud_info["is_hidden"])
        self.HasNoCloudAndNoRev = False

        if cloud_info["is_orphan"] and cloud_info["is_hidden"]:
            self.AuditStatusText = u"🚨 Cloud Mồ côi & Đang bị Ẩn!"
        elif cloud_info["is_orphan"]:
            self.AuditStatusText = u"🚨 Cloud ở View chưa đặt lên Sheet!"
        elif cloud_info["is_hidden"]:
            self.AuditStatusText = u"🚨 Cloud đang bị Ẩn (Hidden in View)!"
        else:
            self.AuditStatusText = u"✅ Đã đặt trên Sheet"

    def MatchesRevId(self, rev_id_int):
        if rev_id_int is None:
            return True
        return (self.rev_id_int == rev_id_int)

    def GetTargetCloudIds(self, filter_rev_id_int=None):
        if filter_rev_id_int is not None and self.rev_id_int != filter_rev_id_int:
            return []
        return [self.cloud_id]

    def GetTargetSheetIds(self):
        return list(self.sheet_ids)

    def GetZoomTarget(self, filter_rev_id_int=None):
        first_sheet_id = self.sheet_ids[0] if self.sheet_ids else None
        return (self.owner_view_id, first_sheet_id, [self.cloud_id])


class RevisionCloudAuditEngine(object):
    """Bộ máy quét toàn bộ ViewSheet, View, Assembly và RevisionCloud trong dự án."""
    @classmethod
    def format_rev_short_label(cls, rev_info, sheet=None):
        if not rev_info:
            return u"Rev ?"
        seq = rev_info.get("seq", 0)
        r_num = ""
        if sheet is not None:
            try:
                r_num = sheet.GetRevisionNumberOnSheet(rev_info["elem_id"]) or ""
            except Exception:
                r_num = ""
        if not r_num:
            r_num = rev_info.get("num", "") or ""
        if r_num and r_num != str(seq):
            return u"Rev {} [Seq {:02d}]".format(r_num, seq)
        return u"Seq {:02d}".format(seq)

    @classmethod
    def format_rev_full_label(cls, rev_info, sheet=None):
        short_lbl = cls.format_rev_short_label(rev_info, sheet)
        if not rev_info:
            return short_lbl
        desc = rev_info.get("desc", "") or ""
        if desc:
            return u"{} — {}".format(short_lbl, desc)
        return short_lbl

    @classmethod
    def collect_audit_data(cls, doc, project_revisions=None):
        import Autodesk.Revit.DB as DB
        if project_revisions is None:
            project_revisions = AssemblyRowModel.collect_project_revisions(doc)

        rev_map = {}
        for r in project_revisions:
            rev_map[r["id"]] = r

        # Kiểm tra trạng thái Visibility của từng Revision (nếu Revision bị tắt Cloud visibility)
        rev_vis_hidden_map = {}
        for r in project_revisions:
            try:
                rev_el = doc.GetElement(r["elem_id"])
                if rev_el and hasattr(rev_el, "Visibility"):
                    vis_str = str(rev_el.Visibility)
                    if "Cloud" not in vis_str:
                        rev_vis_hidden_map[r["id"]] = True
            except Exception:
                pass

        # 1. Thu thập toàn bộ Assembly Name theo AssemblyInstanceId
        asm_name_by_id = {}
        assemblies = DB.FilteredElementCollector(doc).OfClass(DB.AssemblyInstance).WhereElementIsNotElementType().ToElements()
        for asm in assemblies:
            try:
                asm_type = doc.GetElement(asm.GetTypeId())
                aname = AssemblyRowModel.get_type_name(asm_type) if asm_type else (AssemblyRowModel.get_type_name(asm) or "Assembly")
                asm_name_by_id[asm.Id.IntegerValue] = aname
            except Exception:
                pass

        # 2. Thu thập toàn bộ View & ViewSheet, xây dựng bảng ánh xạ View -> Sheets và Sheet -> AssemblyName
        all_views = DB.FilteredElementCollector(doc).OfClass(DB.View).WhereElementIsNotElementType().ToElements()
        view_by_id = {}
        all_sheets = []
        for v in all_views:
            try:
                if v.IsTemplate:
                    continue
                view_by_id[v.Id.IntegerValue] = v
                if isinstance(v, DB.ViewSheet):
                    all_sheets.append(v)
            except Exception:
                pass

        all_sheets.sort(key=lambda s: getattr(s, "SheetNumber", "") or "")

        view_to_sheets_map = {}
        sheet_asm_name_map = {}

        for sh in all_sheets:
            sh_id_val = sh.Id.IntegerValue
            asm_names_for_sheet = []

            # A. Kiểm tra AssociatedAssemblyInstanceId trực tiếp trên ViewSheet
            try:
                aid = getattr(sh, "AssociatedAssemblyInstanceId", None)
                if aid is None:
                    aid = getattr(sh, "AssemblyInstanceId", DB.ElementId.InvalidElementId)
                if aid and aid != DB.ElementId.InvalidElementId and aid.IntegerValue in asm_name_by_id:
                    asm_names_for_sheet.append(asm_name_by_id[aid.IntegerValue])
            except Exception:
                pass

            # B. Quét các View đặt trên Sheet
            try:
                placed_vids = list(sh.GetAllPlacedViews())
            except Exception:
                placed_vids = []

            for pvid in placed_vids:
                pval = pvid.IntegerValue
                if pval not in view_to_sheets_map:
                    view_to_sheets_map[pval] = []
                view_to_sheets_map[pval].append(sh)

                pv_el = view_by_id.get(pval)
                if pv_el:
                    try:
                        vaid = getattr(pv_el, "AssociatedAssemblyInstanceId", None)
                        if vaid and vaid != DB.ElementId.InvalidElementId and vaid.IntegerValue in asm_name_by_id:
                            an = asm_name_by_id[vaid.IntegerValue]
                            if an not in asm_names_for_sheet:
                                asm_names_for_sheet.append(an)
                    except Exception:
                        pass

            if len(asm_names_for_sheet) == 1:
                sheet_asm_name_map[sh_id_val] = asm_names_for_sheet[0]
            elif len(asm_names_for_sheet) > 1:
                sheet_asm_name_map[sh_id_val] = u", ".join(asm_names_for_sheet[:2]) + (u"..." if len(asm_names_for_sheet) > 2 else u"")
            else:
                sheet_asm_name_map[sh_id_val] = u"—"

        # 3. Quét toàn bộ DB.RevisionCloud trong dự án
        clouds_col = DB.FilteredElementCollector(doc).OfClass(DB.RevisionCloud).WhereElementIsNotElementType().ToElements()
        clouds_by_sheet_id = {}
        orphan_clouds_by_view_id = {}
        all_cloud_infos = []

        for cloud in clouds_col:
            try:
                cid = cloud.Id
                cid_int = cid.IntegerValue
                rev_id = cloud.RevisionId
                rev_id_int = rev_id.IntegerValue if (rev_id and rev_id != DB.ElementId.InvalidElementId) else -1
                rev_info = rev_map.get(rev_id_int)

                owner_vid = cloud.OwnerViewId
                owner_vid_int = owner_vid.IntegerValue if (owner_vid and owner_vid != DB.ElementId.InvalidElementId) else -1
                owner_view = view_by_id.get(owner_vid_int) or (doc.GetElement(owner_vid) if owner_vid_int != -1 else None)

                # Xác định các Sheet chứa Cloud này
                sheet_dict = {}
                if owner_view and isinstance(owner_view, DB.ViewSheet):
                    sheet_dict[owner_view.Id.IntegerValue] = owner_view
                else:
                    for sh in view_to_sheets_map.get(owner_vid_int, []):
                        sheet_dict[sh.Id.IntegerValue] = sh
                    try:
                        if hasattr(cloud, "GetSheetIds"):
                            for sid in cloud.GetSheetIds():
                                sval = sid.IntegerValue
                                if sval not in sheet_dict:
                                    sh_el = view_by_id.get(sval) or doc.GetElement(sid)
                                    if sh_el and isinstance(sh_el, DB.ViewSheet):
                                        sheet_dict[sval] = sh_el
                    except Exception:
                        pass

                host_sheets = sorted(sheet_dict.values(), key=lambda s: getattr(s, "SheetNumber", "") or "")
                first_sheet = host_sheets[0] if host_sheets else None
                is_orphan = (len(host_sheets) == 0)

                # Kiểm tra Cloud có bị ẩn không
                is_hidden = False
                try:
                    if owner_view and cloud.IsHidden(owner_view):
                        is_hidden = True
                except Exception:
                    pass
                if rev_vis_hidden_map.get(rev_id_int, False):
                    is_hidden = True

                # Lấy Mark & Comments
                mark_str = ""
                comm_str = ""
                try:
                    p_m = cloud.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
                    if p_m and p_m.AsString():
                        mark_str = p_m.AsString().strip()
                except Exception:
                    pass
                try:
                    p_c = cloud.get_Parameter(DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
                    if p_c and p_c.AsString():
                        comm_str = p_c.AsString().strip()
                except Exception:
                    pass

                mc_parts = []
                if mark_str:
                    mc_parts.append(u"Mark: {}".format(mark_str))
                if comm_str:
                    mc_parts.append(comm_str)
                mark_comment_str = u" — ".join(mc_parts)

                # Tên View chứa Cloud
                if owner_view:
                    if isinstance(owner_view, DB.ViewSheet):
                        owner_view_label = u"Trực tiếp trên Sheet ({})".format(owner_view.SheetNumber)
                    else:
                        owner_view_label = owner_view.Name
                else:
                    owner_view_label = u"(View không xác định)"

                # Tên Assembly liên quan
                asm_name = u"—"
                if owner_view:
                    try:
                        vaid = getattr(owner_view, "AssociatedAssemblyInstanceId", None)
                        if vaid and vaid != DB.ElementId.InvalidElementId and vaid.IntegerValue in asm_name_by_id:
                            asm_name = asm_name_by_id[vaid.IntegerValue]
                    except Exception:
                        pass
                if (not asm_name or asm_name == u"—") and first_sheet:
                    asm_name = sheet_asm_name_map.get(first_sheet.Id.IntegerValue, u"—")

                if host_sheets:
                    sheet_numbers_str = u", ".join(s.SheetNumber for s in host_sheets)
                    unique_snames = []
                    for s in host_sheets:
                        if s.Name not in unique_snames:
                            unique_snames.append(s.Name)
                    sheet_names_str = u" | ".join(unique_snames)
                else:
                    sheet_numbers_str = u"⚠️ (Chưa lên Sheet)"
                    sheet_names_str = u"View: {}".format(owner_view_label)

                rev_short_label = cls.format_rev_short_label(rev_info, first_sheet)
                rev_full_label = cls.format_rev_full_label(rev_info, first_sheet)
                rev_date = rev_info.get("date", "") if rev_info else ""

                c_info = {
                    "cloud_id": cid,
                    "cloud_id_int": cid_int,
                    "rev_id": rev_id,
                    "rev_id_int": rev_id_int,
                    "rev_info": rev_info,
                    "rev_short_label": rev_short_label,
                    "rev_full_label": rev_full_label,
                    "rev_date": rev_date,
                    "owner_view_id": owner_vid,
                    "owner_view_id_int": owner_vid_int,
                    "owner_view_label": owner_view_label,
                    "sheet_ids": [s.Id for s in host_sheets],
                    "sheet_numbers_str": sheet_numbers_str,
                    "sheet_names_str": sheet_names_str,
                    "asm_name": asm_name,
                    "mark_str": mark_str,
                    "comm_str": comm_str,
                    "mark_comment_str": mark_comment_str,
                    "is_orphan": is_orphan,
                    "is_hidden": is_hidden,
                    "is_on_multi_rev_sheet": False
                }
                all_cloud_infos.append(c_info)

                if host_sheets:
                    for sh in host_sheets:
                        sval = sh.Id.IntegerValue
                        if sval not in clouds_by_sheet_id:
                            clouds_by_sheet_id[sval] = []
                        # Bản sao nhãn Revision theo đúng số thứ tự Revision trên Sheet đó
                        sh_c_info = dict(c_info)
                        sh_c_info["rev_short_label"] = cls.format_rev_short_label(rev_info, sh)
                        sh_c_info["rev_full_label"] = cls.format_rev_full_label(rev_info, sh)
                        clouds_by_sheet_id[sval].append(sh_c_info)
                else:
                    if owner_vid_int not in orphan_clouds_by_view_id:
                        orphan_clouds_by_view_id[owner_vid_int] = []
                    orphan_clouds_by_view_id[owner_vid_int].append(c_info)
            except Exception:
                pass

        # 4. Xây dựng danh sách SheetCloudAuditRow cho toàn bộ Sheet trong dự án
        sheet_audit_rows = []
        multi_rev_sheet_id_ints = set()

        for sh in all_sheets:
            sval = sh.Id.IntegerValue
            sh_clouds = clouds_by_sheet_id.get(sval, [])
            cloud_rev_id_ints = set(c["rev_id_int"] for c in sh_clouds)
            if len(cloud_rev_id_ints) >= 2:
                multi_rev_sheet_id_ints.add(sval)

            # Kiểm tra Revisions on Sheet được tick tay (GetAdditionalRevisionIds) mà không có Cloud
            manual_only_rev_infos = []
            all_rev_infos = []
            try:
                add_rev_ids = [rid.IntegerValue for rid in sh.GetAdditionalRevisionIds()]
            except Exception:
                add_rev_ids = []
            try:
                all_sh_rev_ids = [rid.IntegerValue for rid in sh.GetAllRevisionIds()]
            except Exception:
                all_sh_rev_ids = list(add_rev_ids)

            for rid_int in add_rev_ids:
                if rid_int not in cloud_rev_id_ints:
                    r_base = rev_map.get(rid_int)
                    if r_base:
                        r_copy = dict(r_base)
                        r_copy["short_label"] = cls.format_rev_short_label(r_base, sh)
                        manual_only_rev_infos.append(r_copy)

            for rid_int in all_sh_rev_ids:
                r_base = rev_map.get(rid_int)
                if r_base:
                    r_copy = dict(r_base)
                    r_copy["short_label"] = cls.format_rev_short_label(r_base, sh)
                    all_rev_infos.append(r_copy)

            asm_name = sheet_asm_name_map.get(sval, u"—")
            row = SheetCloudAuditRow(
                sheet=sh,
                asm_name=asm_name,
                cloud_items=sh_clouds,
                manual_only_rev_infos=manual_only_rev_infos,
                all_rev_infos=all_rev_infos,
                is_orphan_bucket=False
            )
            sheet_audit_rows.append(row)

        # Thêm các dòng ảo cho Cloud mồ côi (chưa đặt lên Sheet nào) ở đầu danh sách Sheet Audit để dễ phát hiện
        orphan_bucket_rows = []
        for ovid_int, o_clouds in sorted(orphan_clouds_by_view_id.items(), key=lambda x: x[1][0]["owner_view_label"] if x[1] else ""):
            ov_label = o_clouds[0]["owner_view_label"] if o_clouds else u"Unplaced View"
            asm_n = o_clouds[0]["asm_name"] if o_clouds else u"—"
            o_row = SheetCloudAuditRow(
                sheet=None,
                asm_name=asm_n,
                cloud_items=o_clouds,
                manual_only_rev_infos=[],
                all_rev_infos=[],
                is_orphan_bucket=True,
                orphan_view_name=ov_label
            )
            orphan_bucket_rows.append(o_row)

        sheet_audit_rows = orphan_bucket_rows + sheet_audit_rows

        # 5. Xây dựng danh sách RevisionCloudDetailRow (1 dòng = 1 Cloud)
        for c_info in all_cloud_infos:
            for sid in c_info["sheet_ids"]:
                if sid.IntegerValue in multi_rev_sheet_id_ints:
                    c_info["is_on_multi_rev_sheet"] = True
                    break

        all_cloud_infos.sort(key=lambda c: (0 if c["is_orphan"] else 1, c["sheet_numbers_str"], c["rev_short_label"], c["cloud_id_int"]))
        cloud_detail_rows = [RevisionCloudDetailRow(c_info) for c_info in all_cloud_infos]

        return {
            "sheet_rows": sheet_audit_rows,
            "cloud_rows": cloud_detail_rows,
            "total_sheets": len(all_sheets),
            "sheets_with_cloud": sum(1 for r in sheet_audit_rows if not r.IsOrphanBucket and r.HasClouds),
            "total_clouds": len(cloud_detail_rows),
            "sheets_manual_no_cloud": sum(1 for r in sheet_audit_rows if not r.IsOrphanBucket and r.HasManualNoCloud),
            "orphan_or_hidden_clouds": sum(1 for r in cloud_detail_rows if r.HasOrphanOrHidden)
        }

