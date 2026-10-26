# -*- coding: utf-8 -*-
"""
pyRevit Script: Match Viewport, Schedule & Text All (Giao Diện WPF Window)
Tác giả: Antigravity AI
Chức năng: Tích hợp Giao diện WPF UI tùy chỉnh (Search, Check All, Options).
"""

import os
import sys
import re
import clr

clr.AddReference('RevitAPI')
clr.AddReference('RevitAPIUI')

from Autodesk.Revit.DB import (
    FilteredElementCollector,
    ViewSheet,
    Viewport,
    ScheduleSheetInstance,
    TextNote,
    TextNoteOptions,
    View,
    ViewDuplicateOption,
    XYZ,
    BuiltInParameter,
    ElementId,
    ElementTransformUtils
)
from Autodesk.Revit.UI.Selection import ObjectType, ISelectionFilter
from Autodesk.Revit.Exceptions import OperationCanceledException

from pyrevit import revit, DB, UI, forms, script

logger = script.get_logger()
doc = revit.doc
uidoc = revit.uidoc

current_dir = os.path.dirname(os.path.abspath(__file__))
shared_ui_dir = os.path.abspath(os.path.join(current_dir, "..", "shared_ui"))
if os.path.exists(shared_ui_dir) and shared_ui_dir not in sys.path:
    sys.path.insert(0, shared_ui_dir)

try:
    from match_viewport_view import MatchViewportView
    has_wpf_ui = True
except Exception:
    has_wpf_ui = False

class SheetElementSelectionFilter(ISelectionFilter):
    """Bộ lọc cho phép chọn Viewport, ScheduleSheetInstance, và TextNote trên Sheet."""
    def AllowElement(self, elem):
        return isinstance(elem, (DB.Viewport, DB.ScheduleSheetInstance, DB.TextNote))
    
    def AllowReference(self, ref, pos):
        return False

def get_selected_reference_elements():
    """Lấy danh sách các đối tượng mẫu trên Sheet (Viewport, Schedule, TextNote)."""
    selected_elems = []
    
    sel_ids = uidoc.Selection.GetElementIds()
    if sel_ids:
        for eid in sel_ids:
            elem = doc.GetElement(eid)
            if isinstance(elem, (DB.Viewport, DB.ScheduleSheetInstance, DB.TextNote)):
                selected_elems.append(elem)

    if selected_elems:
        return selected_elems

    try:
        refs = uidoc.Selection.PickObjects(
            ObjectType.Element,
            SheetElementSelectionFilter(),
            u"Chon cac doi tuong MAU (Viewport, Schedule, Text) tren Sheet -> Nhan Finish"
        )
        for r in refs:
            elem = doc.GetElement(r.ElementId)
            if isinstance(elem, (DB.Viewport, DB.ScheduleSheetInstance, DB.TextNote)):
                selected_elems.append(elem)
    except OperationCanceledException:
        script.exit()

    return selected_elems

def get_sheets(doc_obj):
    sheets = FilteredElementCollector(doc_obj) \
        .OfCategory(BuiltInParameter.OST_Sheets if hasattr(BuiltInParameter, "OST_Sheets") else DB.BuiltInCategory.OST_Sheets) \
        .WhereElementIsNotElementType() \
        .ToElements()
    return sorted(sheets, key=lambda x: x.SheetNumber)

def get_detail_number(vp):
    p = vp.get_Parameter(BuiltInParameter.VIEWPORT_DETAIL_NUMBER)
    return p.AsString() if p else ""

def get_scope_box_id(view):
    p = view.get_Parameter(BuiltInParameter.VIEWER_VOLUME_OF_INTEREST_CROP)
    return p.AsElementId() if p else ElementId.InvalidElementId

def set_scope_box_id(view, scope_box_id):
    p = view.get_Parameter(BuiltInParameter.VIEWER_VOLUME_OF_INTEREST_CROP)
    if p and not p.IsReadOnly:
        try:
            p.Set(scope_box_id)
        except Exception:
            pass

def can_view_be_placed_on_sheet(doc, sheet_id, view):
    if not view or view.IsTemplate:
        return False

    if view.ViewType == DB.ViewType.Legend:
        return True

    if hasattr(DB.Viewport, "CanBePlacedOnSheet"):
        try:
            return DB.Viewport.CanBePlacedOnSheet(doc, sheet_id, view.Id)
        except Exception:
            pass

    p_sheet = view.get_Parameter(BuiltInParameter.VIEWPORT_SHEET_NUMBER)
    if not p_sheet or not p_sheet.AsString():
        p_sheet = view.get_Parameter(BuiltInParameter.VIEW_SHEET_NUMBER)
        
    if p_sheet and p_sheet.AsString():
        return False

    return True

def move_schedule_safely(doc, sched_inst, target_pt):
    try:
        curr_pt = sched_inst.Point
        move_vec = target_pt - curr_pt
        if not move_vec.IsZeroLength():
            ElementTransformUtils.MoveElement(doc, sched_inst.Id, move_vec)
        return True
    except Exception as ex:
        logger.warning(u"Loi khi di chuyen Schedule: {}".format(ex))
        return False

def move_text_note_safely(doc, text_note, target_coord):
    try:
        curr_coord = text_note.Coord
        move_vec = target_coord - curr_coord
        if not move_vec.IsZeroLength():
            ElementTransformUtils.MoveElement(doc, text_note.Id, move_vec)
        return True
    except Exception as ex:
        logger.warning(u"Loi khi di chuyen Text Note: {}".format(ex))
        return False

def create_text_note_on_sheet(doc, sheet_id, coord, text, type_id):
    try:
        opts = TextNoteOptions(type_id)
        return TextNote.Create(doc, sheet_id, coord, text, opts)
    except Exception as ex:
        logger.warning(u"Khong the tao TextNote: {}".format(ex))
        return None

def smart_match_vp_score(ref_vp_data, target_vp, ref_sheet, target_sheet):
    ref_view = ref_vp_data['view']
    target_view = doc.GetElement(target_vp.ViewId)
    if not target_view:
        return 0

    ref_name = ref_view.Name.upper()
    target_name = target_view.Name.upper()

    if ref_name == target_name:
        return 100

    if ref_sheet and target_sheet:
        sub_name = ref_name.replace(ref_sheet.SheetNumber.upper(), target_sheet.SheetNumber.upper())
        if sub_name == target_name:
            return 95

    ref_detail_num = ref_vp_data['detail_num']
    target_detail_num = get_detail_number(target_vp)
    if ref_detail_num and target_detail_num and ref_detail_num == target_detail_num:
        return 85

    if ref_view.ViewType == target_view.ViewType:
        ref_words = set(re.findall(r'\w+', ref_name))
        target_words = set(re.findall(r'\w+', target_name))
        common_words = ref_words.intersection(target_words)
        if len(common_words) >= 2:
            return 70
        elif len(common_words) >= 1:
            return 50

    return 0

def main():
    try:
        revit_version = int(doc.Application.VersionNumber)
    except Exception:
        revit_version = 2024
    
    is_revit_2024_or_newer = (revit_version >= 2024)

    ref_elems = get_selected_reference_elements()
    if not ref_elems:
        forms.alert(u"Ban chua chon doi tuong mau nao!", exitscript=True)

    ref_vps_data = []
    ref_scheds_data = []
    ref_texts_data = []
    ref_sheet = None

    for elem in ref_elems:
        if not ref_sheet:
            ref_sheet = doc.GetElement(elem.OwnerViewId)

        if isinstance(elem, DB.Viewport):
            v = doc.GetElement(elem.ViewId)
            ref_vps_data.append({
                'elem': elem,
                'view': v,
                'center': elem.GetBoxCenter(),
                'type_id': elem.GetTypeId(),
                'offset': elem.LabelOffset,
                'length': elem.LabelLineLength,
                'detail_num': get_detail_number(elem),
                'scale': v.Scale if (v and hasattr(v, 'Scale')) else None,
                'template_id': v.ViewTemplateId if (v and hasattr(v, 'ViewTemplateId')) else ElementId.InvalidElementId,
                'scope_box_id': get_scope_box_id(v) if v else ElementId.InvalidElementId,
                'crop_active': v.CropBoxActive if (v and hasattr(v, 'CropBoxActive')) else False,
                'crop_visible': v.CropBoxVisible if (v and hasattr(v, 'CropBoxVisible')) else False,
            })

        elif isinstance(elem, DB.ScheduleSheetInstance):
            sched_view = doc.GetElement(elem.ScheduleId)
            ref_scheds_data.append({
                'elem': elem,
                'schedule_id': elem.ScheduleId,
                'schedule_name': sched_view.Name if sched_view else "",
                'point': elem.Point,
            })

        elif isinstance(elem, DB.TextNote):
            ref_texts_data.append({
                'elem': elem,
                'text_content': elem.Text,
                'coord': elem.Coord,
                'type_id': elem.GetTypeId(),
            })

    print("=" * 60)
    print(u"DA CHON DU LIEU MAU TU SHEET: {} - {}".format(
        ref_sheet.SheetNumber if ref_sheet else "N/A",
        ref_sheet.Name if ref_sheet else "N/A"
    ))
    print(u" - Viewport mau: {} doi tuong".format(len(ref_vps_data)))
    print(u" - Schedule mau: {} doi tuong".format(len(ref_scheds_data)))
    print(u" - Text Note mau: {} doi tuong".format(len(ref_texts_data)))
    print("=" * 60)

    # -------------------------------------------------------------
    # HIỂN THỊ GIAO DIỆN WPF UI (WPF WINDOW)
    # -------------------------------------------------------------
    xaml_file = os.path.join(shared_ui_dir, "match_viewport_ui.xaml")
    ui_success = False

    if has_wpf_ui and os.path.exists(xaml_file):
        try:
            all_target_sheets = [s for s in get_sheets(doc) if ref_sheet and s.Id != ref_sheet.Id]
            ui = MatchViewportView(xaml_file, all_target_sheets)
            ui.show_dialog()
            
            if not ui.is_accepted:
                script.exit()
                
            target_sheets = ui.selected_sheets
            if not target_sheets:
                forms.alert(u"Ban chua chon Sheet muc tieu nao!", exitscript=True)
                
            opts = ui.sync_options
            sync_pos = opts.get('pos', True)
            sync_type = opts.get('type', True)
            sync_title = opts.get('title', False)
            sync_view_prop = opts.get('view_prop', False)
            auto_unpin = opts.get('unpin', False)
            auto_place = opts.get('auto_place', False)
            ui_success = True
        except Exception as ex:
            logger.warning(u"Loi hien thi giao dien WPF UI: {}".format(ex))
            print(u"Loi hien thi giao dien WPF UI: {}".format(ex))

    if not ui_success:
        # Fallback dialog nếu WPF không khả dụng hoặc bị lỗi
        OPT_POS = u"[★ MẶC ĐỊNH] VI TRI VIEWPORT & TEN VIEW (Box Center & Label Offset)"
        OPT_TYPE = u"[★ MẶC ĐỊNH] KIEU VIEWPORT TYPE (Title Style / Family Type)"
        OPT_TITLE = u"[3] Tieu de Viewport (Label Offset & Line Length)"
        OPT_VIEW_PROP = u"[4] Thuoc tinh View (Scale, Scope Box, Template, Crop)"
        OPT_UNPIN = u"[5] Tu dong go ghim (Auto-Unpin) cac doi tuong Pinned"
        OPT_AUTO_PLACE = u"[6] Tu dong chen moi neu chua co (View, Schedule, Text Note)"

        all_options = [OPT_POS, OPT_TYPE, OPT_TITLE, OPT_VIEW_PROP, OPT_UNPIN, OPT_AUTO_PLACE]
        default_selected = [OPT_POS, OPT_TYPE]

        selected_options = forms.SelectFromList.show(
            all_options,
            title=u"Chon cac thuoc tinh muon dong bo:",
            multiselect=True,
            default_options=default_selected,
            button_name=u"Tiep tuc"
        )

        if not selected_options:
            script.exit()

        sync_pos = OPT_POS in selected_options
        sync_type = OPT_TYPE in selected_options
        sync_title = OPT_TITLE in selected_options
        sync_view_prop = OPT_VIEW_PROP in selected_options
        auto_unpin = OPT_UNPIN in selected_options
        auto_place = OPT_AUTO_PLACE in selected_options

        target_sheets = forms.select_sheets(
            title=u"Chon cac Sheet muc tieu can dong bo",
            button_name=u"Dong Bo Ngay"
        )

        if not target_sheets:
            script.exit()

        target_sheets = [s for s in target_sheets if ref_sheet and s.Id != ref_sheet.Id]

    all_views_dict = {}
    if auto_place and ref_vps_data:
        collector_views = FilteredElementCollector(doc).OfClass(View).ToElements()
        for v in collector_views:
            if not v.IsTemplate and v.ViewType != DB.ViewType.Internal:
                all_views_dict[v.Name.upper()] = v

    all_project_sched_insts = FilteredElementCollector(doc).OfClass(ScheduleSheetInstance).ToElements()
    placed_schedule_ids = set(inst.ScheduleId for inst in all_project_sched_insts)

    vp_success_count = 0
    vp_created_count = 0
    sched_success_count = 0
    sched_created_count = 0
    text_success_count = 0
    text_created_count = 0
    pinned_handled_count = 0
    error_count = 0

    with revit.Transaction("Match All Sheet Elements"):
        for target_sheet in target_sheets:

            # 1. VIEWPORT (ĐỒNG BỘ VỊ TRÍ & TEN VIEWPORT & TYPE)
            if ref_vps_data:
                target_vps = [doc.GetElement(vpid) for vpid in target_sheet.GetAllViewports()]
                matched_target_vps = set()

                for ref_data in ref_vps_data:
                    best_match_vp = None
                    best_score = 0

                    for tvp in target_vps:
                        if tvp.Id in matched_target_vps:
                            continue
                        score = smart_match_vp_score(ref_data, tvp, ref_sheet, target_sheet)
                        if score > best_score and score >= 50:
                            best_score = score
                            best_match_vp = tvp

                    if best_match_vp:
                        matched_target_vps.add(best_match_vp.Id)
                        tview = doc.GetElement(best_match_vp.ViewId)

                        was_pinned = best_match_vp.Pinned
                        if was_pinned:
                            if auto_unpin:
                                best_match_vp.Pinned = False
                                pinned_handled_count += 1
                            else:
                                continue

                        try:
                            # ⭐ ĐỒNG BỘ VỊ TRÍ VIEWPORT VÀ VỊ TRÍ TÊN VIEWPORT (LABEL OFFSET)
                            if sync_pos:
                                best_match_vp.SetBoxCenter(ref_data['center'])
                                if ref_data['offset']:
                                    best_match_vp.LabelOffset = ref_data['offset']
                                if ref_data['length']:
                                    best_match_vp.LabelLineLength = ref_data['length']
                            
                            # ⭐ ĐỒNG BỘ KIỂU VIEWPORT TYPE
                            if sync_type and ref_data['type_id']:
                                best_match_vp.ChangeTypeId(ref_data['type_id'])

                            if sync_title:
                                if ref_data['offset']:
                                    best_match_vp.LabelOffset = ref_data['offset']
                                if ref_data['length']:
                                    best_match_vp.LabelLineLength = ref_data['length']

                            if sync_view_prop and tview:
                                if ref_data['scale'] and hasattr(tview, 'IsTemplate') and not tview.IsTemplate:
                                    try: tview.Scale = ref_data['scale']
                                    except Exception: pass
                                set_scope_box_id(tview, ref_data['scope_box_id'])
                                try:
                                    if hasattr(tview, 'CropBoxActive'): tview.CropBoxActive = ref_data['crop_active']
                                    if hasattr(tview, 'CropBoxVisible'): tview.CropBoxVisible = ref_data['crop_visible']
                                except Exception: pass
                                if ref_data['template_id'] != ElementId.InvalidElementId and hasattr(tview, 'IsTemplateSupported') and tview.IsTemplateSupported():
                                    try: tview.ViewTemplateId = ref_data['template_id']
                                    except Exception: pass

                            vp_success_count += 1
                        except Exception as ex:
                            logger.warning(u"Loi dong bo Viewport ID {} tren Sheet {}: {}".format(best_match_vp.Id, target_sheet.SheetNumber, ex))
                            error_count += 1
                        finally:
                            if was_pinned and auto_unpin:
                                best_match_vp.Pinned = True

                    elif auto_place:
                        ref_vname = ref_data['view'].Name
                        target_vname_guess = ref_vname.replace(ref_sheet.SheetNumber, target_sheet.SheetNumber)
                        target_view_to_place = all_views_dict.get(target_vname_guess.upper())

                        if not target_view_to_place and ref_data['view'].ViewType == DB.ViewType.Legend:
                            target_view_to_place = ref_data['view']

                        if target_view_to_place and can_view_be_placed_on_sheet(doc, target_sheet.Id, target_view_to_place):
                            try:
                                new_vp = Viewport.Create(doc, target_sheet.Id, target_view_to_place.Id, ref_data['center'])
                                if sync_type and ref_data['type_id']:
                                    new_vp.ChangeTypeId(ref_data['type_id'])
                                if sync_pos or sync_title:
                                    if ref_data['offset']:
                                        new_vp.LabelOffset = ref_data['offset']
                                    if ref_data['length']:
                                        new_vp.LabelLineLength = ref_data['length']
                                vp_created_count += 1
                                vp_success_count += 1
                            except Exception as ex:
                                logger.warning(u"Loi chen View {} len Sheet {}: {}".format(target_view_to_place.Name, target_sheet.SheetNumber, ex))
                                error_count += 1

            # 2. SCHEDULE
            if ref_scheds_data:
                target_sched_insts = FilteredElementCollector(doc, target_sheet.Id).OfClass(ScheduleSheetInstance).ToElements()
                matched_target_scheds = set()

                for ref_sched in ref_scheds_data:
                    found_sched_inst = None
                    for t_inst in target_sched_insts:
                        if t_inst.Id in matched_target_scheds:
                            continue
                        if t_inst.ScheduleId == ref_sched['schedule_id']:
                            found_sched_inst = t_inst
                            break
                        else:
                            t_sched_view = doc.GetElement(t_inst.ScheduleId)
                            if t_sched_view and t_sched_view.Name == ref_sched['schedule_name']:
                                found_sched_inst = t_inst
                                break

                    if found_sched_inst:
                        matched_target_scheds.add(found_sched_inst.Id)
                        was_pinned = found_sched_inst.Pinned
                        if was_pinned:
                            if auto_unpin:
                                found_sched_inst.Pinned = False
                                pinned_handled_count += 1
                            else:
                                continue

                        try:
                            if sync_pos:
                                move_schedule_safely(doc, found_sched_inst, ref_sched['point'])
                            sched_success_count += 1
                        except Exception as ex:
                            logger.warning(u"Loi dong bo Schedule tren Sheet {}: {}".format(target_sheet.SheetNumber, ex))
                            error_count += 1
                        finally:
                            if was_pinned and auto_unpin:
                                found_sched_inst.Pinned = True

                    elif auto_place:
                        sched_view = doc.GetElement(ref_sched['schedule_id'])
                        target_sched_id = ref_sched['schedule_id']

                        if not is_revit_2024_or_newer:
                            is_already_placed = ref_sched['schedule_id'] in placed_schedule_ids
                            is_revision_sched = getattr(sched_view, "IsTitleblockRevisionSchedule", False) if sched_view else False
                            
                            if is_already_placed and not is_revision_sched and sched_view:
                                try:
                                    dup_id = sched_view.Duplicate(ViewDuplicateOption.Duplicate)
                                    dup_view = doc.GetElement(dup_id)
                                    if dup_view:
                                        dup_view.Name = u"{} - {}".format(sched_view.Name, target_sheet.SheetNumber)
                                        target_sched_id = dup_id
                                except Exception as ex:
                                    logger.warning(u"Không thể duplicate Schedule {}: {}".format(sched_view.Name, ex))

                        try:
                            new_sched_inst = ScheduleSheetInstance.Create(doc, target_sheet.Id, target_sched_id, ref_sched['point'])
                            if new_sched_inst:
                                placed_schedule_ids.add(target_sched_id)
                                sched_created_count += 1
                                sched_success_count += 1
                        except Exception as ex:
                            logger.warning(u"Khong the chen Schedule {} len Sheet {}: {}".format(ref_sched['schedule_name'], target_sheet.SheetNumber, ex))
                            error_count += 1

            # 3. TEXT NOTE
            if ref_texts_data:
                target_texts = FilteredElementCollector(doc, target_sheet.Id).OfClass(TextNote).ToElements()
                matched_target_texts = set()

                for ref_txt in ref_texts_data:
                    found_txt = None
                    for t_txt in target_texts:
                        if t_txt.Id in matched_target_texts:
                            continue
                        if t_txt.Text == ref_txt['text_content']:
                            found_txt = t_txt
                            break

                    if found_txt:
                        matched_target_texts.add(found_txt.Id)
                        was_pinned = found_txt.Pinned
                        if was_pinned:
                            if auto_unpin:
                                found_txt.Pinned = False
                                pinned_handled_count += 1
                            else:
                                continue

                        try:
                            if sync_pos:
                                move_text_note_safely(doc, found_txt, ref_txt['coord'])
                            if sync_type and ref_txt['type_id']:
                                found_txt.ChangeTypeId(ref_txt['type_id'])
                            text_success_count += 1
                        except Exception as ex:
                            logger.warning(u"Loi dong bo Text Note tren Sheet {}: {}".format(target_sheet.SheetNumber, ex))
                            error_count += 1
                        finally:
                            if was_pinned and auto_unpin:
                                found_txt.Pinned = True

                    elif auto_place:
                        try:
                            new_t = create_text_note_on_sheet(doc, target_sheet.Id, ref_txt['coord'], ref_txt['text_content'], ref_txt['type_id'])
                            if new_t:
                                text_created_count += 1
                                text_success_count += 1
                        except Exception as ex:
                            logger.warning(u"Loi tao Text Note tren Sheet {}: {}".format(target_sheet.SheetNumber, ex))
                            error_count += 1

    result_summary = (
        u"BAO CAO DONG BO DA DOI TUONG TREN SHEET:\n"
        u"--------------------------------------------------\n"
        u"Viewport:   {} thanh cong (+{} chen moi)\n"
        u"Schedule:   {} thanh cong (+{} chen moi)\n"
        u"Text Note:  {} thanh cong (+{} chen moi)\n"
        u"Pinned:     {} doi tuong da xu ly mo khoa\n"
        u"Sheet dich: {} Sheet muc tieu"
    ).format(
        vp_success_count, vp_created_count,
        sched_success_count, sched_created_count,
        text_success_count, text_created_count,
        pinned_handled_count, len(target_sheets)
    )

    if error_count > 0:
        result_summary += u"\nLoi phat sinh: {} truong hop.".format(error_count)

    print(result_summary)
    forms.toast(result_summary, title="Match Sheet Elements All")

if __name__ == "__main__":
    main()
