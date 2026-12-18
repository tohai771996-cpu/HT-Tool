# -*- coding: utf-8 -*-
"""Dockable Sheet Browser Engine & UI Controller for HT Tool.

Provides:
- Fast filtering across Normal Sheets vs Assembly Sheets (AssociatedAssemblyInstanceId)
- Multi-token case-insensitive instant search (Number, Name, Assembly Name/Type)
- Auto-sync via ViewActivated, DocumentOpened, DocumentClosed, and targeted DocumentChanged
- Safe Modeless view switching via ExternalEvent + UIDocument.RequestViewChange
- Seamless fallback to Floating WPFWindow if pyRevit was Reloaded before Revit restart
"""

import os
import re
import codecs
import clr

clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")
clr.AddReference("PresentationCore")
clr.AddReference("PresentationFramework")
clr.AddReference("WindowsBase")

import System
from Autodesk.Revit import DB, UI
from System.Windows import Visibility, RoutedEventHandler, NameScope
from System.Windows.Input import Key
from System.Windows.Markup import XamlReader
from System.Windows.Media import BrushConverter
from System.Windows.Threading import DispatcherPriority
from pyrevit import forms, framework, script, HOST_APP


PANEL_UUID = "c7d4b3a8-5e21-4f9a-8c34-9a12e5f87b42"
PANEL_TITLE = u"Sheet Browser (HT)"
APPDOMAIN_PANEL_KEY = "HT_SHEET_BROWSER_PANEL_V1"
APPDOMAIN_CTRL_KEY = "HT_SHEET_BROWSER_CTRL_V1"

_BRUSH_CONV = BrushConverter()
_NUM_RE = re.compile(r"(\d+)")


def _make_brush(hex_color):
    try:
        b = _BRUSH_CONV.ConvertFromString(hex_color)
        if b and b.CanFreeze:
            b.Freeze()
        return b
    except Exception:
        return None


_BRUSH_ITEM_BG_NORM = _make_brush("#FFFFFF")
_BRUSH_ITEM_BG_ACTIVE = _make_brush("#EFF6FF")
_BRUSH_BORDER_NORM = _make_brush("#E2E8F0")
_BRUSH_BORDER_ACTIVE = _make_brush("#38BDF8")
_BRUSH_BADGE_STD_BG = _make_brush("#DCFCE7")
_BRUSH_BADGE_STD_FG = _make_brush("#15803D")
_BRUSH_BADGE_ASM_BG = _make_brush("#DBEAFE")
_BRUSH_BADGE_ASM_FG = _make_brush("#1D4ED8")
_BRUSH_SEL_OFF_BG = _make_brush("#FFFFFF")
_BRUSH_SEL_OFF_FG = _make_brush("#1E40AF")
_BRUSH_SEL_OFF_BD = _make_brush("#93C5FD")
_BRUSH_SEL_ON_BG = _make_brush("#2563EB")
_BRUSH_SEL_ON_FG = _make_brush("#FFFFFF")
_BRUSH_SEL_ON_BD = _make_brush("#1D4ED8")


def get_id_val(eid):
    """Cross-version Revit ElementId integer helper (Revit 2022-2026)."""
    if eid is None:
        return -1
    try:
        return int(eid.Value)
    except Exception:
        return int(eid.IntegerValue)


def get_type_name(elem):
    """Safe ElementType name getter in IronPython (Lesson 14)."""
    if not elem:
        return u""
    try:
        val = DB.Element.Name.__get__(elem)
        if val:
            return val
    except Exception:
        pass
    try:
        p = elem.get_Parameter(DB.BuiltInParameter.ALL_MODEL_TYPE_NAME)
        if p and p.AsString():
            return p.AsString()
    except Exception:
        pass
    try:
        return elem.Name or u""
    except Exception:
        return u""


def natural_sort_key(text):
    """Split text into numeric/alpha chunks so A2 sorts before A10 and GFP002 before GFP010."""
    parts = _NUM_RE.split(text or u"")
    out = []
    for p in parts:
        if not p:
            continue
        if p.isdigit():
            out.append((0, int(p), p))
        else:
            out.append((1, 0, p.lower()))
    return tuple(out)


def load_xaml_clean(xaml_path):
    """Load XAML cleanly stripping UTF-8 BOM & trailing whitespace (Lesson 12)."""
    with codecs.open(xaml_path, "r", "utf-8-sig") as f:
        s = f.read().strip()
    if s.startswith(u"\ufeff"):
        s = s[1:]
    return s


def patch_wpf_contrast_guards():
    """Guard both WPFWindow and WPFPanel contrast engine against pyRevit v7 None brush crash (Lesson 10)."""
    for cls_name in ("WPFWindow", "WPFPanel", "_WPFMixin"):
        try:
            cls = getattr(forms, cls_name, None)
            if not cls:
                continue
            orig = getattr(cls, "apply_contrast_foregrounds", None)
            if not orig or getattr(orig, "_ht_patched", False):
                continue

            def _make_safe(fn):
                def _safe(self):
                    try:
                        res = self.Resources
                        if res:
                            fg = res["pyRevitWindowForegroundBrush"]
                            bg = res["pyRevitWindowBackgroundBrush"]
                            if fg is None or not hasattr(fg, "Color") or bg is None or not hasattr(bg, "Color"):
                                return
                            fn(self)
                    except Exception:
                        pass
                _safe._ht_patched = True
                return _safe

            setattr(cls, "apply_contrast_foregrounds", _make_safe(orig))
        except Exception:
            pass


class SheetItemVM(object):
    """ViewModel representing a single Revit ViewSheet row."""

    def __init__(
        self,
        eid,
        eid_int,
        number,
        name,
        is_assembly,
        asm_label=u"",
        asm_id_int=-1,
        linked_asm_ids=None,
        linked_asm_type_ids=None,
        is_active=False,
    ):
        self.ElementIdObj = eid
        self.SheetIdInt = eid_int
        self.SheetNumber = number or u""
        self.SheetName = name or u"(Unnamed)"
        self.IsAssembly = bool(is_assembly)
        self.AssemblyIdInt = int(asm_id_int) if is_assembly else -1
        self.LinkedAssemblyIds = set(linked_asm_ids) if linked_asm_ids else (
            set([self.AssemblyIdInt]) if self.AssemblyIdInt > 0 else set()
        )
        self.LinkedAssemblyTypeIds = set(linked_asm_type_ids) if linked_asm_type_ids else set()
        self.AssemblyLabel = (u"Assembly: " + asm_label) if asm_label else u""
        self.AssemblyVisibility = Visibility.Visible if asm_label else Visibility.Collapsed

        if self.IsAssembly:
            self.TypeLabel = u"ASM"
            self.BadgeBgBrush = _BRUSH_BADGE_ASM_BG
            self.BadgeFgBrush = _BRUSH_BADGE_ASM_FG
        else:
            self.TypeLabel = u"DOC"
            self.BadgeBgBrush = _BRUSH_BADGE_STD_BG
            self.BadgeFgBrush = _BRUSH_BADGE_STD_FG

        blob = u"{} {} {}".format(self.SheetNumber, self.SheetName, asm_label or u"")
        self.SearchBlob = blob.lower()
        self.set_active(is_active)

    def set_active(self, is_active):
        self.IsActive = bool(is_active)
        if self.IsActive:
            self.ActiveVisibility = Visibility.Visible
            self.ItemBgBrush = _BRUSH_ITEM_BG_ACTIVE
            self.ItemBorderBrush = _BRUSH_BORDER_ACTIVE
        else:
            self.ActiveVisibility = Visibility.Collapsed
            self.ItemBgBrush = _BRUSH_ITEM_BG_NORM
            self.ItemBorderBrush = _BRUSH_BORDER_NORM


def collect_sheets_snapshot(doc, active_view=None):
    """Collect normal & assembly ViewSheets from doc cleanly.

    Returns dict:
      items: list[SheetItemVM]
      total_count, normal_count, assembly_count
      known_sheet_ids: set[int]
      known_asm_ids: set[int]
      doc_title: unicode
      is_family: bool
    """
    if doc is None:
        return {
            "items": [],
            "total_count": 0,
            "normal_count": 0,
            "assembly_count": 0,
            "known_sheet_ids": set(),
            "known_asm_ids": set(),
            "doc_title": u"Chưa có tài liệu Revit",
            "is_family": False,
        }

    doc_title = getattr(doc, "Title", u"Revit Document") or u"Revit Document"
    if getattr(doc, "IsFamilyDocument", False):
        return {
            "items": [],
            "total_count": 0,
            "normal_count": 0,
            "assembly_count": 0,
            "known_sheet_ids": set(),
            "known_asm_ids": set(),
            "doc_title": doc_title,
            "is_family": True,
        }

    active_id_int = get_id_val(active_view.Id) if isinstance(active_view, DB.ViewSheet) else -1
    invalid_int = get_id_val(DB.ElementId.InvalidElementId)

    sheets = DB.FilteredElementCollector(doc).OfClass(DB.ViewSheet).ToElements()
    items = []
    known_sheet_ids = set()
    known_asm_ids = set()
    norm_cnt = 0
    asm_cnt = 0
    asm_info_cache = {}
    view_asm_cache = {}

    def _get_asm_meta(aid_obj):
        if aid_obj is None:
            return None, -1, u""
        aid_i = get_id_val(aid_obj)
        if aid_i == invalid_int or aid_i <= 0:
            return None, -1, u""
        if aid_i in asm_info_cache:
            return asm_info_cache[aid_i]
        aname = u""
        atype_i = -1
        try:
            asm_el = doc.GetElement(aid_obj)
            if asm_el:
                tid = asm_el.GetTypeId()
                if tid is not None and get_id_val(tid) != invalid_int:
                    atype_i = get_id_val(tid)
                aname = getattr(asm_el, "Name", u"") or u""
                if not aname and atype_i > 0:
                    atype = doc.GetElement(tid)
                    aname = get_type_name(atype)
        except Exception:
            pass
        res = (aid_i, atype_i, aname)
        asm_info_cache[aid_i] = res
        return res

    def _get_view_asm_id(vid_obj):
        if vid_obj is None:
            return None
        vid_i = get_id_val(vid_obj)
        if vid_i in view_asm_cache:
            return view_asm_cache[vid_i]
        vaid_obj = None
        try:
            v = doc.GetElement(vid_obj)
            if v is not None:
                cand = getattr(v, "AssociatedAssemblyInstanceId", None)
                if cand is not None:
                    ci = get_id_val(cand)
                    if ci != invalid_int and ci > 0:
                        vaid_obj = cand
        except Exception:
            pass
        view_asm_cache[vid_i] = vaid_obj
        return vaid_obj

    for sh in sheets:
        if getattr(sh, "IsTemplate", False):
            continue
        if getattr(sh, "IsPlaceholder", False):
            continue

        sid_int = get_id_val(sh.Id)
        known_sheet_ids.add(sid_int)
        s_num = getattr(sh, "SheetNumber", u"") or u""
        s_name = getattr(sh, "Name", u"") or u""

        aid = getattr(sh, "AssociatedAssemblyInstanceId", None)
        aid_int = get_id_val(aid) if aid is not None else invalid_int
        is_asm = (aid is not None and aid_int != invalid_int and aid_int != -1)

        linked_asm_ids = set()
        linked_asm_type_ids = set()
        extra_asm_names = []
        seen_extra = set()

        asm_label = u""
        if is_asm:
            asm_cnt += 1
            known_asm_ids.add(aid_int)
            linked_asm_ids.add(aid_int)
            _, atype_i, aname = _get_asm_meta(aid)
            if atype_i > 0:
                linked_asm_type_ids.add(atype_i)
            # Only show sub-label if different from SheetNumber to keep list compact
            if aname and aname.strip().lower() != s_num.strip().lower():
                asm_label = aname
        else:
            norm_cnt += 1

        # Also inspect views placed on the Sheet (captures manual/duplicate 2nd Sheets of an Assembly)
        try:
            if hasattr(sh, "GetAllPlacedViews"):
                for vid in sh.GetAllPlacedViews():
                    vaid = _get_view_asm_id(vid)
                    if vaid is not None:
                        va_i, vt_i, v_aname = _get_asm_meta(vaid)
                        if va_i is not None:
                            known_asm_ids.add(va_i)
                            linked_asm_ids.add(va_i)
                            if vt_i > 0:
                                linked_asm_type_ids.add(vt_i)
                            if not is_asm and v_aname and v_aname not in seen_extra:
                                seen_extra.add(v_aname)
                                extra_asm_names.append(v_aname)
        except Exception:
            pass

        if not asm_label and extra_asm_names:
            asm_label = u", ".join(extra_asm_names[:2])
            if len(extra_asm_names) > 2:
                asm_label += u", +{}".format(len(extra_asm_names) - 2)

        items.append(
            SheetItemVM(
                eid=sh.Id,
                eid_int=sid_int,
                number=s_num,
                name=s_name,
                is_assembly=is_asm,
                asm_label=asm_label,
                asm_id_int=aid_int if is_asm else -1,
                linked_asm_ids=linked_asm_ids,
                linked_asm_type_ids=linked_asm_type_ids,
                is_active=(sid_int == active_id_int),
            )
        )

    items.sort(key=lambda it: (0 if not it.IsAssembly else 1, natural_sort_key(it.SheetNumber), it.SheetName.lower()))

    return {
        "items": items,
        "total_count": len(items),
        "normal_count": norm_cnt,
        "assembly_count": asm_cnt,
        "known_sheet_ids": known_sheet_ids,
        "known_asm_ids": known_asm_ids,
        "doc_title": doc_title,
        "is_family": False,
    }


def _describe_non_asm_element(doc, el):
    """Build concise readable label for non-assembly element (e.g. Insitu Column, Link)."""
    try:
        rlink_cls = getattr(DB, "RevitLinkInstance", None)
        if rlink_cls is not None and isinstance(el, rlink_cls):
            return u"File Link Revit"
        cat = getattr(getattr(el, "Category", None), "Name", u"") or type(el).__name__
        tid = el.GetTypeId() if hasattr(el, "GetTypeId") else None
        tname = get_type_name(doc.GetElement(tid)) if tid is not None else u""
        if tname:
            return u"{}: {}".format(cat, tname)
        return cat
    except Exception:
        return u""


def resolve_selected_assembly_ids(doc, uidoc):
    """Return dict with resolved Assembly IDs, Type fallback map, names, and non-asm diagnostic hint.

    Supports selecting:
      1. AssemblyInstance directly
      2. Any member element inside an Assembly (Element.AssemblyInstanceId)
      3. Nested Shared Family sub-component (SuperComponent chain -> AssemblyInstanceId)
      4. IndependentTag pointing to an Assembly member/instance (GetTaggedLocalElementIds)
      5. A Viewport whose View belongs to an Assembly (View.AssociatedAssemblyInstanceId)
    """
    result = {
        "asm_ids": set(),
        "asm_names": [],
        "asm_to_type_id": {},
        "non_asm_reason": u"",
        "sel_count": 0,
    }
    if doc is None or uidoc is None or getattr(doc, "IsFamilyDocument", False):
        return result

    invalid_int = get_id_val(DB.ElementId.InvalidElementId)
    try:
        sel_ids = uidoc.Selection.GetElementIds()
    except Exception:
        return result

    if not sel_ids:
        return result

    asm_ids = result["asm_ids"]
    asm_names = result["asm_names"]
    asm_to_type_id = result["asm_to_type_id"]
    seen_names = set()
    non_asm_labels = []
    has_link_ref = False
    tag_cls = getattr(DB, "IndependentTag", None)
    vp_cls = getattr(DB, "Viewport", None)
    rlink_cls = getattr(DB, "RevitLinkInstance", None)

    def _add_asm(aid_obj, asm_elem=None):
        if aid_obj is None:
            return False
        aid_int = get_id_val(aid_obj)
        if aid_int == invalid_int or aid_int <= 0:
            return False
        if aid_int not in asm_ids:
            asm_ids.add(aid_int)
            try:
                el_a = asm_elem or doc.GetElement(aid_obj)
                if el_a:
                    tid = el_a.GetTypeId()
                    if tid is not None:
                        ti = get_id_val(tid)
                        if ti != invalid_int and ti > 0:
                            asm_to_type_id[aid_int] = ti
                    nm = getattr(el_a, "Name", u"") or get_type_name(doc.GetElement(tid) if tid is not None else None)
                    if nm and nm not in seen_names:
                        seen_names.add(nm)
                        asm_names.append(nm)
            except Exception:
                pass
        return True

    def _resolve_element_chain(el):
        if el is None:
            return False
        if isinstance(el, DB.AssemblyInstance):
            return _add_asm(el.Id, asm_elem=el)

        # Direct AssemblyInstanceId or walk up SuperComponent chain for nested shared families
        cur = el
        seen_eids = set()
        for _ in range(6):
            if cur is None:
                break
            cid = get_id_val(cur.Id)
            if cid in seen_eids:
                break
            seen_eids.add(cid)

            aid = getattr(cur, "AssemblyInstanceId", None)
            if aid is not None:
                aid_int = get_id_val(aid)
                if aid_int != invalid_int and aid_int > 0:
                    return _add_asm(aid)
            cur = getattr(cur, "SuperComponent", None)
        return False

    cnt = 0
    for eid in sel_ids:
        cnt += 1
        try:
            el = doc.GetElement(eid)
            if el is None:
                continue

            if _resolve_element_chain(el):
                continue

            # IndependentTag: resolve tagged local element(s)
            if tag_cls is not None and isinstance(el, tag_cls):
                tagged_any = False
                local_ids = []
                if hasattr(el, "GetTaggedLocalElementIds"):
                    try:
                        local_ids = list(el.GetTaggedLocalElementIds())
                    except Exception:
                        local_ids = []
                if not local_ids:
                    single_tid = getattr(el, "TaggedLocalElementId", None)
                    if single_tid is not None and get_id_val(single_tid) != invalid_int:
                        local_ids = [single_tid]
                for tid in local_ids:
                    if _resolve_element_chain(doc.GetElement(tid)):
                        tagged_any = True
                if not tagged_any and hasattr(el, "GetTaggedReferences"):
                    try:
                        for rf in el.GetTaggedReferences():
                            lid = getattr(rf, "LinkedElementId", None)
                            if lid is not None and get_id_val(lid) != invalid_int:
                                has_link_ref = True
                    except Exception:
                        pass
                if tagged_any:
                    continue

            # Viewport on Sheet
            if vp_cls is not None and isinstance(el, vp_cls):
                v = doc.GetElement(el.ViewId)
                if v is not None:
                    vaid = getattr(v, "AssociatedAssemblyInstanceId", None)
                    if _add_asm(vaid):
                        continue

            if rlink_cls is not None and isinstance(el, rlink_cls):
                has_link_ref = True
            else:
                lbl = _describe_non_asm_element(doc, el)
                if lbl and lbl not in non_asm_labels:
                    non_asm_labels.append(lbl)
        except Exception:
            continue

    result["sel_count"] = cnt
    if len(asm_ids) == 0 and cnt > 0:
        if has_link_ref:
            result["non_asm_reason"] = u"Đang chọn đối tượng trong File Link Revit (chỉ lọc Assembly thuộc file hiện hành)"
        elif non_asm_labels:
            result["non_asm_reason"] = u"Chưa tạo Assembly cho: {}".format(non_asm_labels[0])
    return result


def filter_sheets(items, kind_filter, query, selection_asm_ids=None, asm_to_type_id=None):
    """Filter SheetItemVM list by kind ('all'|'normal'|'assembly'), selection Assembly/Type IDs, and search.

    Returns list of SheetItemVM (and marks fallback status accurately when caller queries via filter_sheets_detailed).
    """
    matched, _ = filter_sheets_detailed(
        items, kind_filter, query, selection_asm_ids=selection_asm_ids, asm_to_type_id=asm_to_type_id
    )
    return matched


def filter_sheets_detailed(items, kind_filter, query, selection_asm_ids=None, asm_to_type_id=None):
    """Like filter_sheets, returning (matched_items, used_type_fallback)."""
    q = (query or u"").strip().lower()
    tokens = [tok for tok in q.split() if tok]

    direct_matched_aids = set()
    unmatched_type_ids = set()
    if selection_asm_ids is not None:
        for it in items:
            if it.LinkedAssemblyIds & selection_asm_ids:
                direct_matched_aids.update(it.LinkedAssemblyIds & selection_asm_ids)
        if asm_to_type_id:
            for aid in selection_asm_ids:
                if aid not in direct_matched_aids:
                    tid = asm_to_type_id.get(aid, -1)
                    if tid and tid > 0:
                        unmatched_type_ids.add(tid)

    used_type_fallback = False
    out = []
    for it in items:
        if selection_asm_ids is not None:
            hit_direct = bool(it.LinkedAssemblyIds & selection_asm_ids)
            hit_type = (not hit_direct) and bool(unmatched_type_ids) and bool(it.LinkedAssemblyTypeIds & unmatched_type_ids)
            if not hit_direct and not hit_type:
                continue
            if hit_type:
                used_type_fallback = True
        else:
            if kind_filter == "normal" and it.IsAssembly:
                continue
            if kind_filter == "assembly" and not it.IsAssembly:
                continue
        if tokens:
            blob = it.SearchBlob
            if not all(tok in blob for tok in tokens):
                continue
        out.append(it)
    return out, used_type_fallback


class SheetActivateHandler(UI.IExternalEventHandler):
    """Safely switches active view to selected ViewSheet on Revit UI thread."""

    def __init__(self):
        self.target_sheet_id_int = None

    def GetName(self):
        return "HT Sheet Browser Activate Sheet"

    def Execute(self, uiapp):
        try:
            uidoc = uiapp.ActiveUIDocument
            sid_int = self.target_sheet_id_int
            if not uidoc or sid_int is None or sid_int < 0:
                return
            doc = uidoc.Document
            if not doc or getattr(doc, "IsFamilyDocument", False):
                return

            # Locate target ViewSheet robustly (cross-version ElementId)
            target_sheet = None
            for sh in DB.FilteredElementCollector(doc).OfClass(DB.ViewSheet).ToElements():
                if get_id_val(sh.Id) == sid_int:
                    target_sheet = sh
                    break

            if not target_sheet or getattr(target_sheet, "IsPlaceholder", False):
                return

            if hasattr(uidoc, "RequestViewChange"):
                uidoc.RequestViewChange(target_sheet)
            else:
                uidoc.ActiveView = target_sheet
        except Exception:
            pass


class SheetBrowserBinder(object):
    """Binds WPF UI controls + Revit background events + ExternalEvent uniformly for Panel or Window."""

    def __init__(self, ui_root, notice_text=None):
        self.ui = ui_root
        self._all_items = []
        self._filtered_items = []
        self._known_sheet_ids = set()
        self._known_asm_ids = set()
        self._selected_asm_ids = set()
        self._selected_asm_names = []
        self._asm_to_type_id = {}
        self._non_asm_reason = u""
        self._current_doc_key = None
        self._dirty = True
        self._reload_queued = False
        self._events_attached = False
        self._suppress_filter_events = False
        self._fixed_notice = notice_text

        self._activate_handler = SheetActivateHandler()
        self._activate_event = UI.ExternalEvent.Create(self._activate_handler)

        self._restore_auto_pref()
        self._wire_ui_events()
        self.attach_revit_events()
        self.refresh_from_active_uidoc()

    def _restore_auto_pref(self):
        try:
            cfg = script.get_config("ht_sheet_browser")
            auto_val = bool(cfg.get_option("auto_follow_selection", False))
            self._suppress_filter_events = True
            self.ui.chkAutoFollowSelection.IsChecked = auto_val
        except Exception:
            pass
        finally:
            self._suppress_filter_events = False

    def _save_auto_pref(self, val):
        try:
            cfg = script.get_config("ht_sheet_browser")
            cfg.set_option("auto_follow_selection", bool(val))
            script.save_config()
        except Exception:
            pass

    def _wire_ui_events(self):
        self.ui.txtSearch.TextChanged += self._on_filter_changed
        self.ui.btnClearSearch.Click += self._on_clear_search
        self.ui.btnRefresh.Click += self._on_refresh_click

        self.ui.radFilterAll.Checked += self._on_kind_radio_checked
        self.ui.radFilterNormal.Checked += self._on_kind_radio_checked
        self.ui.radFilterAssembly.Checked += self._on_kind_radio_checked

        self.ui.tbtnSelectionFilter.Checked += self._on_selection_toggle_changed
        self.ui.tbtnSelectionFilter.Unchecked += self._on_selection_toggle_changed
        self.ui.chkAutoFollowSelection.Checked += self._on_auto_follow_changed
        self.ui.chkAutoFollowSelection.Unchecked += self._on_auto_follow_changed

        self.ui.lstSheets.MouseDoubleClick += self._on_list_double_click
        self.ui.lstSheets.KeyDown += self._on_list_key_down
        self.ui.txtSearch.KeyDown += self._on_search_key_down

        self.ui.Loaded += RoutedEventHandler(self._on_ui_loaded)

    def _get_doc_key(self, doc):
        if doc is None:
            return None
        try:
            if doc.PathName:
                return doc.PathName
        except Exception:
            pass
        try:
            return u"{}:{}".format(doc.Title, doc.GetHashCode())
        except Exception:
            return None

    def attach_revit_events(self):
        if self._events_attached:
            return
        try:
            self._h_view_act = framework.EventHandler[UI.Events.ViewActivatedEventArgs](self._on_view_activated)
            self._h_doc_open = framework.EventHandler[DB.Events.DocumentOpenedEventArgs](self._on_doc_opened)
            self._h_doc_close = framework.EventHandler[DB.Events.DocumentClosingEventArgs](self._on_doc_closing)
            self._h_doc_changed = framework.EventHandler[DB.Events.DocumentChangedEventArgs](self._on_doc_changed)

            HOST_APP.uiapp.ViewActivated += self._h_view_act
            HOST_APP.app.DocumentOpened += self._h_doc_open
            HOST_APP.app.DocumentClosing += self._h_doc_close
            HOST_APP.app.DocumentChanged += self._h_doc_changed

            self._h_sel_changed = None
            try:
                if hasattr(HOST_APP.uiapp, "SelectionChanged"):
                    self._h_sel_changed = framework.EventHandler[UI.Events.SelectionChangedEventArgs](self._on_selection_changed)
                    HOST_APP.uiapp.SelectionChanged += self._h_sel_changed
            except Exception:
                self._h_sel_changed = None

            self._events_attached = True
        except Exception:
            pass

    def detach_revit_events(self):
        if not self._events_attached:
            return
        try:
            HOST_APP.uiapp.ViewActivated -= self._h_view_act
        except Exception:
            pass
        try:
            if getattr(self, "_h_sel_changed", None) is not None:
                HOST_APP.uiapp.SelectionChanged -= self._h_sel_changed
        except Exception:
            pass
        try:
            HOST_APP.app.DocumentOpened -= self._h_doc_open
        except Exception:
            pass
        try:
            HOST_APP.app.DocumentClosing -= self._h_doc_close
        except Exception:
            pass
        try:
            HOST_APP.app.DocumentChanged -= self._h_doc_changed
        except Exception:
            pass
        self._events_attached = False

    def _safe_dispatch(self, fn):
        try:
            self.ui.Dispatcher.BeginInvoke(
                DispatcherPriority.Background,
                System.Action(fn),
            )
        except Exception:
            pass

    def _schedule_full_reload(self):
        self._dirty = True
        if self._reload_queued:
            return
        self._reload_queued = True
        self._safe_dispatch(self._run_queued_reload)

    def _run_queued_reload(self):
        self._reload_queued = False
        self.refresh_from_active_uidoc()

    def _on_ui_loaded(self, sender, args):
        if self._dirty:
            self.refresh_from_active_uidoc()
        else:
            uidoc = HOST_APP.uiapp.ActiveUIDocument
            if uidoc and uidoc.Document:
                cur_key = self._get_doc_key(uidoc.Document)
                if cur_key != self._current_doc_key:
                    self.refresh_from_active_uidoc()

    def _on_view_activated(self, sender, args):
        try:
            cur_view = args.CurrentActiveView
            doc = cur_view.Document if cur_view else None
            if doc is None and HOST_APP.uiapp.ActiveUIDocument:
                doc = HOST_APP.uiapp.ActiveUIDocument.Document
            new_key = self._get_doc_key(doc)
            if new_key != self._current_doc_key or self._dirty:
                self._schedule_full_reload()
            else:
                active_id = get_id_val(cur_view.Id) if isinstance(cur_view, DB.ViewSheet) else -1
                self._safe_dispatch(lambda: self._update_active_highlight(active_id))
        except Exception:
            pass

    def _on_doc_opened(self, sender, args):
        self._schedule_full_reload()

    def _on_doc_closing(self, sender, args):
        self._schedule_full_reload()

    def _apply_sel_result(self, sel_res):
        self._selected_asm_ids = sel_res["asm_ids"]
        self._selected_asm_names = sel_res["asm_names"]
        self._asm_to_type_id = sel_res["asm_to_type_id"]
        self._non_asm_reason = sel_res["non_asm_reason"]

    def _on_selection_changed(self, sender, args):
        try:
            uidoc = HOST_APP.uiapp.ActiveUIDocument
            if not uidoc or not uidoc.Document:
                return
            doc = uidoc.Document
            if self._get_doc_key(doc) != self._current_doc_key:
                return
            sel_res = resolve_selected_assembly_ids(doc, uidoc)
            if (
                sel_res["asm_ids"] != self._selected_asm_ids
                or sel_res["non_asm_reason"] != self._non_asm_reason
            ):
                self._apply_sel_result(sel_res)
                self._safe_dispatch(self._apply_selection_update_on_ui)
        except Exception:
            pass

    def _apply_selection_update_on_ui(self):
        try:
            auto_on = bool(self.ui.chkAutoFollowSelection.IsChecked)
            if auto_on and len(self._selected_asm_ids) > 0:
                self._suppress_filter_events = True
                try:
                    if not self.ui.tbtnSelectionFilter.IsChecked:
                        self.ui.tbtnSelectionFilter.IsChecked = True
                    if self.ui.txtSearch.Text:
                        self.ui.txtSearch.Text = u""
                finally:
                    self._suppress_filter_events = False
            self._sync_selection_button_visual()
            if self.ui.tbtnSelectionFilter.IsChecked:
                self._apply_filter(select_first=True)
        except Exception:
            pass

    def _on_doc_changed(self, sender, args):
        try:
            doc = args.GetDocument()
            if doc is None:
                return
            if self._get_doc_key(doc) != self._current_doc_key:
                return

            # Ultra-fast ElementClassFilter checks: ignore walls/dims/tags edits (zero lag)
            sh_filter = DB.ElementClassFilter(DB.ViewSheet)
            if args.GetAddedElementIds(sh_filter).Count > 0 or args.GetModifiedElementIds(sh_filter).Count > 0:
                self._schedule_full_reload()
                return

            asm_filter = DB.ElementClassFilter(DB.AssemblyInstance)
            if args.GetModifiedElementIds(asm_filter).Count > 0 or args.GetAddedElementIds(asm_filter).Count > 0:
                self._schedule_full_reload()
                return

            vp_filter = DB.ElementClassFilter(DB.Viewport)
            if args.GetAddedElementIds(vp_filter).Count > 0:
                self._schedule_full_reload()
                return

            deleted = args.GetDeletedElementIds()
            if deleted.Count > 0:
                watched = self._known_sheet_ids | self._known_asm_ids
                for eid in deleted:
                    if get_id_val(eid) in watched:
                        self._schedule_full_reload()
                        return
        except Exception:
            pass

    def _update_active_highlight(self, active_sheet_id_int):
        changed = False
        for it in self._all_items:
            want = (it.SheetIdInt == active_sheet_id_int)
            if it.IsActive != want:
                it.set_active(want)
                changed = True
        if changed:
            try:
                self.ui.lstSheets.Items.Refresh()
            except Exception:
                pass

    def refresh_from_active_uidoc(self):
        uidoc = None
        doc = None
        active_view = None
        try:
            uidoc = HOST_APP.uiapp.ActiveUIDocument
            if uidoc:
                doc = uidoc.Document
                active_view = uidoc.ActiveView
        except Exception:
            pass

        snap = collect_sheets_snapshot(doc, active_view)
        self._all_items = snap["items"]
        self._known_sheet_ids = snap["known_sheet_ids"]
        self._known_asm_ids = snap["known_asm_ids"]
        self._current_doc_key = self._get_doc_key(doc)
        self._dirty = False

        sel_res = resolve_selected_assembly_ids(doc, uidoc)
        self._apply_sel_result(sel_res)

        self.ui.lblDocName.Text = snap["doc_title"]
        self.ui.radFilterAll.Content = u"Tất cả ({})".format(snap["total_count"])
        self.ui.radFilterNormal.Content = u"Thường ({})".format(snap["normal_count"])
        self.ui.radFilterAssembly.Content = u"Asm ({})".format(snap["assembly_count"])

        if snap["is_family"]:
            self.ui.lblNotice.Text = u"Đang mở Family Editor (tệp Family không chứa Sheet)."
            self.ui.bdrNotice.Visibility = Visibility.Visible
        elif self._fixed_notice:
            self.ui.lblNotice.Text = self._fixed_notice
            self.ui.bdrNotice.Visibility = Visibility.Visible
        else:
            self.ui.bdrNotice.Visibility = Visibility.Collapsed

        self._sync_selection_button_visual()
        self._apply_filter(select_first=bool(self.ui.tbtnSelectionFilter.IsChecked))

    def _sync_selection_button_visual(self):
        cnt = len(self._selected_asm_ids)
        names_preview = u", ".join(self._selected_asm_names[:2])
        if len(self._selected_asm_names) > 2:
            names_preview += u", +{}".format(len(self._selected_asm_names) - 2)
        if self.ui.tbtnSelectionFilter.IsChecked:
            if names_preview:
                self.ui.tbtnSelectionFilter.Content = u"🎯 Đang lọc: {} ({})".format(names_preview, cnt)
            else:
                self.ui.tbtnSelectionFilter.Content = u"🎯 Đang lọc đang chọn ({})".format(cnt)
            self.ui.tbtnSelectionFilter.Background = _BRUSH_SEL_ON_BG
            self.ui.tbtnSelectionFilter.Foreground = _BRUSH_SEL_ON_FG
            self.ui.tbtnSelectionFilter.BorderBrush = _BRUSH_SEL_ON_BD
        else:
            if names_preview:
                self.ui.tbtnSelectionFilter.Content = u"🎯 Theo đang chọn: {} ({})".format(names_preview, cnt)
            else:
                self.ui.tbtnSelectionFilter.Content = u"🎯 Theo đang chọn ({})".format(cnt)
            self.ui.tbtnSelectionFilter.Background = _BRUSH_SEL_OFF_BG
            self.ui.tbtnSelectionFilter.Foreground = _BRUSH_SEL_OFF_FG
            self.ui.tbtnSelectionFilter.BorderBrush = _BRUSH_SEL_OFF_BD

    def _get_kind_filter(self):
        if self.ui.radFilterNormal.IsChecked:
            return "normal"
        if self.ui.radFilterAssembly.IsChecked:
            return "assembly"
        return "all"

    def _apply_filter(self, select_first=False):
        q = self.ui.txtSearch.Text or u""
        has_text = len(q.strip()) > 0
        self.ui.lblSearchHint.Visibility = Visibility.Collapsed if len(q) > 0 else Visibility.Visible
        self.ui.btnClearSearch.Visibility = Visibility.Visible if has_text else Visibility.Collapsed

        sel_mode = bool(self.ui.tbtnSelectionFilter.IsChecked)
        sel_ids_arg = self._selected_asm_ids if sel_mode else None
        self._filtered_items, used_type_fallback = filter_sheets_detailed(
            self._all_items,
            self._get_kind_filter(),
            q,
            selection_asm_ids=sel_ids_arg,
            asm_to_type_id=self._asm_to_type_id,
        )
        self.ui.lstSheets.ItemsSource = self._filtered_items

        if select_first and len(self._filtered_items) > 0:
            try:
                self.ui.lstSheets.SelectedIndex = 0
                self.ui.lstSheets.ScrollIntoView(self._filtered_items[0])
            except Exception:
                pass

        if sel_mode and len(self._selected_asm_ids) == 0:
            if self._non_asm_reason:
                self.ui.lblStatus.Text = self._non_asm_reason
            else:
                self.ui.lblStatus.Text = u"Chưa chọn Assembly nào trong Revit (tắt 🎯 để xem hết)"
        elif sel_mode:
            if used_type_fallback:
                self.ui.lblStatus.Text = u"Khớp {} Sheet (gồm cùng AssemblyType) cho {} Assembly".format(
                    len(self._filtered_items), len(self._selected_asm_ids)
                )
            else:
                self.ui.lblStatus.Text = u"Khớp {} Sheet cho {} Assembly đang chọn (Double-click / Enter)".format(
                    len(self._filtered_items), len(self._selected_asm_ids)
                )
        else:
            self.ui.lblStatus.Text = u"Hiển thị {} / {} Sheets (Double-click để mở)".format(
                len(self._filtered_items), len(self._all_items)
            )

    def _on_kind_radio_checked(self, sender, args):
        if self._suppress_filter_events:
            return
        if self.ui.tbtnSelectionFilter.IsChecked:
            self._suppress_filter_events = True
            try:
                self.ui.tbtnSelectionFilter.IsChecked = False
            finally:
                self._suppress_filter_events = False
            self._sync_selection_button_visual()
        self._apply_filter()

    def _on_selection_toggle_changed(self, sender, args):
        if self._suppress_filter_events:
            return
        # Always pull fresh selection from Revit when toggled (handles Revit < 2023 too)
        try:
            uidoc = HOST_APP.uiapp.ActiveUIDocument
            doc = uidoc.Document if uidoc else None
            if doc is not None:
                self._apply_sel_result(resolve_selected_assembly_ids(doc, uidoc))
        except Exception:
            pass
        if self.ui.tbtnSelectionFilter.IsChecked and self.ui.txtSearch.Text:
            self._suppress_filter_events = True
            try:
                self.ui.txtSearch.Text = u""
            finally:
                self._suppress_filter_events = False
        self._sync_selection_button_visual()
        self._apply_filter(select_first=bool(self.ui.tbtnSelectionFilter.IsChecked))

    def _on_auto_follow_changed(self, sender, args):
        if self._suppress_filter_events:
            return
        val = bool(self.ui.chkAutoFollowSelection.IsChecked)
        self._save_auto_pref(val)
        if val:
            try:
                uidoc = HOST_APP.uiapp.ActiveUIDocument
                doc = uidoc.Document if uidoc else None
                if doc is not None:
                    sel_ids, sel_names = resolve_selected_assembly_ids(doc, uidoc)
                    self._selected_asm_ids = sel_ids
                    self._selected_asm_names = sel_names
            except Exception:
                pass
            if len(self._selected_asm_ids) > 0:
                self._suppress_filter_events = True
                try:
                    self.ui.tbtnSelectionFilter.IsChecked = True
                    if self.ui.txtSearch.Text:
                        self.ui.txtSearch.Text = u""
                finally:
                    self._suppress_filter_events = False
                self._sync_selection_button_visual()
                self._apply_filter(select_first=True)
            else:
                self._sync_selection_button_visual()

    def _on_filter_changed(self, sender, args):
        if self._suppress_filter_events:
            return
        self._apply_filter()

    def _on_clear_search(self, sender, args):
        self.ui.txtSearch.Text = u""
        self.ui.txtSearch.Focus()

    def _on_refresh_click(self, sender, args):
        self.refresh_from_active_uidoc()

    def _activate_item(self, item):
        if not item:
            return
        self._activate_handler.target_sheet_id_int = item.SheetIdInt
        self._activate_event.Raise()

    def _on_list_double_click(self, sender, args):
        item = getattr(self.ui.lstSheets, "SelectedItem", None)
        self._activate_item(item)

    def _on_list_key_down(self, sender, args):
        if args.Key == Key.Enter:
            item = getattr(self.ui.lstSheets, "SelectedItem", None)
            self._activate_item(item)

    def _on_search_key_down(self, sender, args):
        if args.Key == Key.Enter:
            if len(self._filtered_items) == 1:
                self._activate_item(self._filtered_items[0])
            elif getattr(self.ui.lstSheets, "SelectedItem", None):
                self._activate_item(self.ui.lstSheets.SelectedItem)
        elif args.Key == Key.Escape:
            self.ui.txtSearch.Text = u""


def _build_initial_dock_state():
    state = UI.DockablePaneState()
    state.DockPosition = UI.DockPosition.Tabbed
    state.TabBehind = UI.DockablePanes.BuiltInDockablePanes.ProjectBrowser
    return state


class _UIProxy(object):
    """Proxies x:Name element lookups after hot-reloading XAML content into live WPFPanel."""

    def __init__(self, root_element, owner_page):
        self._root = root_element
        self._page = owner_page

    def __getattr__(self, name):
        if name in ("Dispatcher", "Loaded", "IsLoaded"):
            return getattr(self._page, name)
        ctrl = self._root.FindName(name)
        if ctrl is None:
            raise AttributeError("UI element '{}' not found in sheet_browser.xaml".format(name))
        return ctrl


def _hot_swap_page_xaml(target_page, xaml_path):
    """Hot-swap XAML content + NameScope onto an existing live WPFPanel without duplicating logic."""
    clean_xml = load_xaml_clean(xaml_path)

    def _swap():
        parsed_page = XamlReader.Parse(clean_xml)
        ns = NameScope.GetNameScope(parsed_page)
        root_content = parsed_page.Content
        parsed_page.Content = None
        target_page.Content = root_content
        if ns is not None:
            NameScope.SetNameScope(target_page, ns)
            NameScope.SetNameScope(root_content, ns)
        target_page.binder = SheetBrowserBinder(_UIProxy(root_content, target_page))
        System.AppDomain.CurrentDomain.SetData(APPDOMAIN_CTRL_KEY, target_page.binder)

    if target_page.Dispatcher.CheckAccess():
        _swap()
    else:
        target_page.Dispatcher.BeginInvoke(DispatcherPriority.Background, System.Action(_swap))


class SheetBrowserPanel(forms.WPFPanel):
    """Dockable Pane docked directly as a tab behind Revit Project Browser."""

    panel_id = PANEL_UUID
    panel_source = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sheet_browser.xaml")
    panel_title = PANEL_TITLE
    initial_state = _build_initial_dock_state()
    resolve_theme = False

    def __init__(self):
        forms.WPFPanel.__init__(self)
        self.binder = SheetBrowserBinder(self)

    def load_xaml(self, xaml_source, literal_string=False):
        clean_xml = load_xaml_clean(xaml_source) if not literal_string else xaml_source
        forms.WPFPanel.load_xaml(self, clean_xml, literal_string=True)

    def hot_reload_ui(self, xaml_path):
        _hot_swap_page_xaml(self, xaml_path)


class SheetBrowserFloatingWindow(forms.WPFWindow):
    """Fallback Modeless Window when tool is Reloaded mid-session before Revit restarts."""

    def __init__(self, xaml_path):
        clean_page = load_xaml_clean(xaml_path)
        win_xml = clean_page.replace(
            "<Page ",
            '<Window Title="Sheet Browser (HT - Tạm trước khi Restart Revit)" Width="360" Height="640" MinWidth="280" MinHeight="420" WindowStartupLocation="CenterScreen" Topmost="True" ',
            1,
        )
        if win_xml.endswith("</Page>"):
            win_xml = win_xml[:-7] + "</Window>"
        forms.WPFWindow.__init__(self, win_xml, literal_string=True, handle_esc=False)

        self.binder = SheetBrowserBinder(
            self,
            notice_text=u"Chế độ cửa sổ tạm (hãy tắt & mở lại Revit 1 lần để gắn cố định vào tab Project Browser).",
        )
        self.Closed += self._on_closed

    def _on_closed(self, sender, args):
        try:
            self.binder.detach_revit_events()
        except Exception:
            pass


def register_or_refresh_dockable_pane():
    """Called from HT Tool.extension startup.py safely on Revit startup & pyRevit Reload."""
    patch_wpf_contrast_guards()

    # Clean up previous controller event handlers if pyRevit Reload runs mid-session
    old_ctrl = System.AppDomain.CurrentDomain.GetData(APPDOMAIN_CTRL_KEY)
    if old_ctrl is not None and hasattr(old_ctrl, "detach_revit_events"):
        try:
            old_ctrl.detach_revit_events()
        except Exception:
            pass

    if not forms.is_registered_dockable_panel(SheetBrowserPanel):
        try:
            live_panel = forms.register_dockable_panel(SheetBrowserPanel, default_visible=True)
        except Exception:
            # Fallback if TabBehind target is temporarily unavailable in host workspace
            fallback_state = UI.DockablePaneState()
            fallback_state.DockPosition = UI.DockPosition.Right
            SheetBrowserPanel.initial_state = fallback_state
            live_panel = forms.register_dockable_panel(SheetBrowserPanel, default_visible=True)
        System.AppDomain.CurrentDomain.SetData(APPDOMAIN_PANEL_KEY, live_panel)
        System.AppDomain.CurrentDomain.SetData(APPDOMAIN_CTRL_KEY, live_panel.binder)
    else:
        live_panel = System.AppDomain.CurrentDomain.GetData(APPDOMAIN_PANEL_KEY)
        if live_panel is not None:
            # Hot-reload XAML + controller directly into the live DockablePane without restarting Revit
            xaml_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sheet_browser.xaml")
            try:
                _hot_swap_page_xaml(live_panel, xaml_path)
            except Exception:
                try:
                    if hasattr(live_panel, "binder") and live_panel.binder is not None:
                        live_panel.binder.attach_revit_events()
                        live_panel.binder.refresh_from_active_uidoc()
                        System.AppDomain.CurrentDomain.SetData(APPDOMAIN_CTRL_KEY, live_panel.binder)
                except Exception:
                    pass


def toggle_or_open_sheet_browser():
    """Called by SettingView.Panel -> Sheet Browser.pushbutton."""
    patch_wpf_contrast_guards()

    if forms.is_registered_dockable_panel(SheetBrowserPanel):
        try:
            pane = forms.get_dockable_panel(SheetBrowserPanel)
            if pane is not None:
                if pane.IsShown():
                    pane.Hide()
                else:
                    pane.Show()
                    live_panel = System.AppDomain.CurrentDomain.GetData(APPDOMAIN_PANEL_KEY)
                    if live_panel is not None and hasattr(live_panel, "binder") and live_panel.binder is not None:
                        live_panel.binder.refresh_from_active_uidoc()
                return
        except Exception:
            # DockablePane ID was registered mid-session via pyRevit Reload; native Revit host pane
            # is only created on Revit startup, so fall back gracefully to Floating window right now.
            pass

    # If pyRevit was just reloaded mid-session (Revit hasn't restarted since install), open Floating Modeless
    floating_key = "HT_SHEET_BROWSER_FLOATING_V1"
    existing_win = System.AppDomain.CurrentDomain.GetData(floating_key)
    if existing_win is not None:
        try:
            if getattr(existing_win, "IsVisible", False):
                existing_win.Activate()
                existing_win.binder.refresh_from_active_uidoc()
                return
        except Exception:
            pass

    xaml_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sheet_browser.xaml")
    win = SheetBrowserFloatingWindow(xaml_path)
    def _clear_ref(s, e):
        try:
            System.AppDomain.CurrentDomain.SetData(floating_key, None)
        except Exception:
            pass
    win.Closed += _clear_ref
    System.AppDomain.CurrentDomain.SetData(floating_key, win)
    win.Show()
