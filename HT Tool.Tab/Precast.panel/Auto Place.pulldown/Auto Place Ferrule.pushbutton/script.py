# -*- coding: utf-8 -*-
"""
Auto Place Ferrule â€“ tá»± Ä‘á»™ng Ä‘áº·t Ferrule lÃªn máº·t tÆ°á»ng Precast
theo Recess Void.
"""
import os
import math
import clr

clr.AddReference('RevitAPI')
clr.AddReference('RevitAPIUI')

from Autodesk.Revit.DB import (
    FilteredElementCollector, FamilySymbol, BuiltInParameter, Wall,
    Transaction, TransactionGroup, HostObjectUtils, ShellLayerType,
    XYZ, Options, Solid, PlanarFace,
)
from Autodesk.Revit.UI.Selection import ObjectType, ISelectionFilter
from Autodesk.Revit.Exceptions import OperationCanceledException

from pyrevit import revit, forms, script
from pyrevit.forms import WPFWindow

doc = revit.doc
uidoc = revit.uidoc


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

def mm_to_ft(mm):
    """Chuyá»ƒn milimet sang feet (Ä‘Æ¡n vá»‹ ná»™i bá»™ Revit)."""
    return mm / 304.8


def round_up_to_multiple(value_mm, multiple=100):
    """LÃ m trÃ²n lÃªn Ä‘áº¿n bá»™i sá»‘ cá»§a multiple (mm) gáº§n nháº¥t.
    VÃ­ dá»¥ (multiple=100): 875 â†’ 900, 1600 â†’ 1600, 1601 â†’ 1700
    VÃ­ dá»¥ (multiple=10):  875 â†’ 880, 1680 â†’ 1680
    """
    return int(math.ceil(value_mm / float(multiple))) * multiple


def _is_valid_positive_number(text):
    """Tráº£ vá» (True, float) náº¿u text lÃ  sá»‘ khÃ´ng Ã¢m, ngÆ°á»£c láº¡i (False, None)."""
    try:
        val = float(text)
        if val < 0:
            return False, None
        return True, val
    except (ValueError, TypeError):
        return False, None


# ---------------------------------------------------------------------------
# Selection Filters
# ---------------------------------------------------------------------------

class WallSelectionFilter(ISelectionFilter):
    def AllowElement(self, elem):
        return isinstance(elem, Wall)

    def AllowReference(self, ref, pos):
        return False


class GenericSelectionFilter(ISelectionFilter):
    def AllowElement(self, elem):
        return True

    def AllowReference(self, ref, pos):
        return False


# ---------------------------------------------------------------------------
# ComboBox item wrapper
# ---------------------------------------------------------------------------

class SymbolItem(object):
    def __init__(self, fs):
        self.fs = fs

    @property
    def Name(self):
        try:
            fname = self.fs.FamilyName
            sname = self.fs.Name
            if fname and sname:
                return u"[{}] - {}".format(fname, sname)
        except Exception:
            pass
        param = self.fs.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
        return param.AsString() if param else u"Unknown"


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------

def get_recess_data_from_bbox(recess_elem, direction):
    """
    Láº¥y toÃ n bá»™ thÃ´ng tin cáº§n thiáº¿t cá»§a Recess tá»« BoundingBox:
      - min_t, max_t : pháº¡m vi dá»c theo hÆ°á»›ng tÆ°á»ng (feet)
      - start_pt     : Ä‘iá»ƒm gá»‘c tÃ­nh toÃ¡n (gÃ³c Min cá»§a bbox)
      - z_center     : Z tÃ¢m recess (feet)

    DÃ¹ng BoundingBox thay vÃ¬ parse geometry vertex Ä‘á»ƒ:
      1. ChÃ­nh xÃ¡c vá»›i chiá»u dÃ i RECESS, khÃ´ng pháº£i chiá»u dÃ i tÆ°á»ng.
      2. Hoáº¡t Ä‘á»™ng vá»›i má»i loáº¡i family (Void, Generic Model, v.v.)
      3. KhÃ´ng phá»¥ thuá»™c IncludeNonVisibleObjects.
    """
    bbox = recess_elem.get_BoundingBox(None)
    if not bbox:
        return None, None, None, None

    mn = bbox.Min
    mx = bbox.Max

    # 8 gÃ³c cá»§a há»™p bounding box
    corners = [
        XYZ(mn.X, mn.Y, mn.Z), XYZ(mx.X, mn.Y, mn.Z),
        XYZ(mn.X, mx.Y, mn.Z), XYZ(mx.X, mx.Y, mn.Z),
        XYZ(mn.X, mn.Y, mx.Z), XYZ(mx.X, mn.Y, mx.Z),
        XYZ(mn.X, mx.Y, mx.Z), XYZ(mx.X, mx.Y, mx.Z),
    ]

    # Gá»‘c tham chiáº¿u: gÃ³c Min (XY nhá» nháº¥t)
    origin = corners[0]

    # Chiáº¿u 8 gÃ³c lÃªn hÆ°á»›ng dá»c tÆ°á»ng â†’ láº¥y min/max
    projections = [(c - origin).DotProduct(direction) for c in corners]
    min_t = min(projections)
    max_t = max(projections)

    # Z tÃ¢m recess
    z_center = (mn.Z + mx.Z) / 2.0

    return min_t, max_t, origin, z_center


def compute_ferrule_positions(min_t, max_t, start_pt, direction,
                               start_offset_ft, end_offset_ft, spacing_ft):
    """
    TÃ­nh danh sÃ¡ch Ä‘iá»ƒm Ä‘áº·t Ferrule dá»c theo direction trong pháº¡m vi Recess.
    - start_offset_ft : khoáº£ng cÃ¡ch tá»« mÃ©p Ä‘áº§u recess Ä‘áº¿n ferrule Ä‘áº§u tiÃªn
    - end_offset_ft   : khoáº£ng cÃ¡ch tá»« mÃ©p cuá»‘i recess Ä‘áº¿n ferrule cuá»‘i cÃ¹ng
    - spacing_ft      : bÆ°á»›c khoáº£ng cÃ¡ch giá»¯a cÃ¡c ferrule
    Tráº£ vá» list[XYZ] (XY dá»c recess, Z chÆ°a gÃ¡n).
    """
    start_val = min_t + start_offset_ft
    end_val   = max_t - end_offset_ft

    if end_val < start_val:
        return []

    pts_t = []
    curr = start_val
    while curr <= end_val - 1e-6:
        pts_t.append(curr)
        curr += spacing_ft

    # ThÃªm Ä‘iá»ƒm cuá»‘i náº¿u chÆ°a gáº§n Ä‘iá»ƒm cuá»‘i cÃ¹ng (trÃ¡nh trÃ¹ng láº¯p < 10mm)
    if not pts_t or (end_val - pts_t[-1]) > mm_to_ft(10):
        pts_t.append(end_val)

    return [start_pt + direction * t for t in pts_t]




# ---------------------------------------------------------------------------
# Main WPF Window
# ---------------------------------------------------------------------------

class AutoPlaceFerruleWindow(WPFWindow):
    def __init__(self, xaml_source, literal_string=False):
        try:
            WPFWindow.__init__(self, xaml_source, literal_string=literal_string)
            self.config = script.get_config()
            self._load_symbols()
            self._load_config()          # load config sau Ä‘á»ƒ TxtBracingFilter cÃ³ giÃ¡ trá»‹
            self._load_bracing_symbols() # pháº£i gá»i SAU _load_config
        except Exception as ex:
            forms.alert(u"Lá»—i khá»Ÿi táº¡o cá»­a sá»•: {}".format(ex))
            self.Close()

    # ------------------------------------------------------------------
    # Config persistence
    # ------------------------------------------------------------------

    def _load_config(self):
        try:
            self.TxtOffsetFerrule.Text = str(self.config.get_option('offset_ferrule', '0'))
            self.TxtFerruleStart.Text = str(self.config.get_option('ferrule_start', '150'))
            self.TxtFerruleEnd.Text = str(self.config.get_option('ferrule_end', '150'))
            self.TxtFerruleSpacing.Text = str(self.config.get_option('ferrule_spacing', '600'))
            self.TxtFamilyFilter.Text = str(self.config.get_option('family_filter', 'ferrule'))
            self.TxtBracingFilter.Text = str(self.config.get_option('bracing_filter', 'bracing'))
            self.TxtPropParam.Text = str(self.config.get_option('prop_param', 'Prop Height'))
        except Exception:
            pass

    def _save_config(self):
        try:
            self.config.offset_ferrule = self.TxtOffsetFerrule.Text
            self.config.ferrule_start = self.TxtFerruleStart.Text
            self.config.ferrule_end = self.TxtFerruleEnd.Text
            self.config.ferrule_spacing = self.TxtFerruleSpacing.Text
            self.config.family_filter = self.TxtFamilyFilter.Text
            self.config.bracing_filter = self.TxtBracingFilter.Text
            self.config.prop_param = self.TxtPropParam.Text
            script.save_config()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Family loading
    # ------------------------------------------------------------------

    def _load_symbols(self):
        keyword = u"ferrule"
        try:
            keyword = self.TxtFamilyFilter.Text.strip().lower()
        except Exception:
            pass

        symbols = []
        collector = FilteredElementCollector(doc).OfClass(FamilySymbol).ToElements()
        for s in collector:
            try:
                fname = s.FamilyName.lower()
                if keyword and keyword in fname:
                    symbols.append(SymbolItem(s))
            except Exception:
                pass

        symbols.sort(key=lambda x: x.Name)
        self.CmbFerrule.ItemsSource = symbols
        if symbols:
            self.CmbFerrule.SelectedIndex = 0

    def btn_filter_click(self, sender, e):
        """Reload danh sÃ¡ch Ferrule family theo keyword má»›i."""
        self._load_symbols()
        self.log_status(u"ÄÃ£ táº£i láº¡i danh sÃ¡ch Ferrule family.")

    def _load_bracing_symbols(self):
        keyword = u"bracing"
        try:
            keyword = self.TxtBracingFilter.Text.strip().lower()
        except Exception:
            pass

        symbols = []
        collector = FilteredElementCollector(doc).OfClass(FamilySymbol).ToElements()
        for s in collector:
            try:
                fname = s.FamilyName.lower()
                if keyword and keyword in fname:
                    symbols.append(SymbolItem(s))
            except Exception:
                pass

        symbols.sort(key=lambda x: x.Name)
        self.CmbBracing.ItemsSource = symbols
        if symbols:
            self.CmbBracing.SelectedIndex = 0

    def btn_bracing_filter_click(self, sender, e):
        """Reload danh sÃ¡ch Bracing family theo keyword má»›i."""
        self._load_bracing_symbols()
        self.log_status(u"ÄÃ£ táº£i láº¡i danh sÃ¡ch Bracing family.")

    # ------------------------------------------------------------------
    # Status
    # ------------------------------------------------------------------

    def log_status(self, msg):
        self.StatusText.Text = msg

    # ------------------------------------------------------------------
    # Bracing placement
    # ------------------------------------------------------------------

    def _place_bracings_on_wall(self, wall, fs_bracing, prop_param_name=u"Prop Height"):
        """
        Äáº·t 2 Bracing lÃªn máº·t Interior cá»§a tÆ°á»ng.
        Quy táº¯c:
          - Z  = Base + round_up_to_10mm(H Ã— 3/5)   [H = Unconnected Height]
          - X1 = Wall_start + round_up_to_10mm(L/4)
          - X2 = Wall_end   - round_up_to_10mm(L/4)
        Tráº£ vá» (count, debug_msg). Pháº£i gá»i trong Transaction Ä‘ang má»Ÿ.
        """
        debug = []

        # 1. KÃ­ch hoáº¡t FamilySymbol
        if not fs_bracing.IsActive:
            fs_bracing.Activate()
            doc.Regenerate()

        # 2. Máº·t Interior
        int_refs = HostObjectUtils.GetSideFaces(wall, ShellLayerType.Interior)
        if not int_refs:
            return 0, u"KhÃ´ng tÃ¬m tháº¥y máº·t Interior cá»§a tÆ°á»ng"

        face_ref  = int_refs[0]
        wall_face = wall.GetGeometryObjectFromReference(face_ref)
        if not isinstance(wall_face, PlanarFace):
            return 0, u"Máº·t Interior khÃ´ng pháº£i PlanarFace"

        face_normal = wall_face.FaceNormal
        face_origin = wall_face.Origin

        # 3. HÆ°á»›ng vÃ  chiá»u dÃ i tÆ°á»ng
        loc_curve  = wall.Location.Curve
        wall_start = loc_curve.GetEndPoint(0)
        wall_end   = loc_curve.GetEndPoint(1)
        direction  = (wall_end - wall_start).Normalize()
        L_ft       = (wall_end - wall_start).GetLength()
        L_mm       = L_ft * 304.8

        # referenceDirection = XYZ(0,0,1): hÆ°á»›ng tháº³ng Ä‘á»©ng
        # â†’ Bracing Ä‘á»©ng tháº³ng, vuÃ´ng gÃ³c máº·t Ä‘áº¥t, trÃªn máº·t Ä‘á»©ng cá»§a tÆ°á»ng
        # KHÃ”NG dÃ¹ng direction (ngang) vÃ¬ sáº½ lÃ m bracing náº±m ngang
        ref_dir = XYZ(0, 0, 1)

        # 4. Chiá»u cao H tá»« tham sá»‘ Unconnected Height
        h_param = wall.get_Parameter(BuiltInParameter.WALL_USER_HEIGHT_PARAM)
        if not h_param:
            return 0, u"KhÃ´ng Ä‘á»c Ä‘Æ°á»£c WALL_USER_HEIGHT_PARAM"
        H_ft = h_param.AsDouble()
        H_mm = H_ft * 304.8

        # 5. TÃ­nh Z: base_z + round_up_100(H Ã— 3/5)
        #    DÃ¹ng BoundingBox.Min.Z lÃ m base thay vÃ¬ wall_start.Z
        #    wall_start.Z = cao Ä‘á»™ Ä‘Æ°á»ng tÃ¢m locationcurve â†’ cÃ³ thá»ƒ sai náº¿u wall cÃ³ base offset
        #    BoundingBox.Min.Z = cao Ä‘á»™ máº·t Ä‘Ã¡y thá»±c táº¿ cá»§a tÆ°á»ng trong project
        wall_bbox = wall.get_BoundingBox(None)
        base_z = wall_bbox.Min.Z if wall_bbox else wall_start.Z

        bracing_z_mm = round_up_to_multiple(H_mm * 3.0 / 5.0, 100)
        bracing_z_ft = base_z + mm_to_ft(bracing_z_mm)

        # 6. TÃ­nh offset ngang: round_up_100(L/4)
        offset_mm = round_up_to_multiple(L_mm / 4.0, 100)
        offset_ft = mm_to_ft(offset_mm)

        debug.append(u"base_Z={:.2f}mm | H={:.0f}mm â†’ Z={}mm | L={:.0f}mm â†’ offset={}mm".format(
            base_z * 304.8, H_mm, bracing_z_mm, L_mm, offset_mm))

        # 7. Hai vá»‹ trÃ­: L/4 tá»« Ä‘áº§u vÃ  L/4 tá»« cuá»‘i
        t_positions = [offset_ft, L_ft - offset_ft]

        if t_positions[1] <= t_positions[0]:
            return 0, u"TÆ°á»ng quÃ¡ ngáº¯n: 2Ã—offset ({}mm) >= L ({:.0f}mm)".format(
                2 * offset_mm, L_mm)

        count = 0
        param_set_ok = 0
        prop_height_ft = mm_to_ft(bracing_z_mm)   # giÃ¡ trá»‹ cáº§n gÃ¡n (feet)

        for t in t_positions:
            raw_pt    = wall_start + direction.Multiply(t)
            pt_with_z = XYZ(raw_pt.X, raw_pt.Y, bracing_z_ft)

            # Project lÃªn face plane
            dist     = (pt_with_z - face_origin).DotProduct(face_normal)
            place_pt = pt_with_z - face_normal.Multiply(dist)

            inst = doc.Create.NewFamilyInstance(face_ref, place_pt, ref_dir, fs_bracing)
            count += 1

            # GÃ¡n tham sá»‘ Prop Height = bracing_z_mm
            if inst and prop_param_name:
                param = inst.LookupParameter(prop_param_name)
                if param and not param.IsReadOnly:
                    param.Set(prop_height_ft)
                    param_set_ok += 1

        param_note = u"Prop Height={}mm ({}/{})".format(
            bracing_z_mm, param_set_ok, count)
        return count, u"OK: {} bracing | {} | ".format(count, param_note) + u" | ".join(debug)


    # ------------------------------------------------------------------
    # Validate inputs â†’ tráº£ vá» dict params hoáº·c None
    # ------------------------------------------------------------------

    def _validate_inputs(self):
        errors = []

        ok, offset_z = _is_valid_positive_number(self.TxtOffsetFerrule.Text)
        if not ok:
            errors.append(u"Offset Z pháº£i lÃ  sá»‘ khÃ´ng Ã¢m.")

        ok, ferrule_start = _is_valid_positive_number(self.TxtFerruleStart.Text)
        if not ok:
            errors.append(u"Start Offset pháº£i lÃ  sá»‘ khÃ´ng Ã¢m.")

        ok, ferrule_end = _is_valid_positive_number(self.TxtFerruleEnd.Text)
        if not ok:
            errors.append(u"End Offset pháº£i lÃ  sá»‘ khÃ´ng Ã¢m.")

        ok, ferrule_spacing = _is_valid_positive_number(self.TxtFerruleSpacing.Text)
        if not ok or ferrule_spacing == 0:
            errors.append(u"Spacing pháº£i lÃ  sá»‘ dÆ°Æ¡ng (> 0).")

        if errors:
            forms.alert(u"Dá»¯ liá»‡u nháº­p khÃ´ng há»£p lá»‡:\n" + u"\n".join(errors))
            return None

        return {
            'offset_z_ft':    mm_to_ft(offset_z),
            'start_ft':       mm_to_ft(ferrule_start),
            'end_ft':         mm_to_ft(ferrule_end),
            'spacing_ft':     mm_to_ft(ferrule_spacing),
        }

    # ------------------------------------------------------------------
    # Core placement logic
    # ------------------------------------------------------------------

    def _place_ferrules_on_pair(self, wall, recess_elem, fs, params):
        """
        Äáº·t Ferrule lÃªn cáº·p (wall, recess_elem). Tráº£ vá» (count, debug_msg).
        Pháº£i Ä‘Æ°á»£c gá»i bÃªn trong Transaction Ä‘ang má»Ÿ.
        """
        debug = []

        # 1. KÃ­ch hoáº¡t FamilySymbol náº¿u chÆ°a active
        if not fs.IsActive:
            fs.Activate()
            doc.Regenerate()

        # 2. Láº¥y máº·t trong (Interior) cá»§a Wall
        ext_side_refs = HostObjectUtils.GetSideFaces(wall, ShellLayerType.Interior)
        if not ext_side_refs:
            return 0, u"KhÃ´ng tÃ¬m tháº¥y máº·t ngoÃ i tÆ°á»ng (ext_side_refs rá»—ng)"

        front_face_ref = ext_side_refs[0]
        wall_face = wall.GetGeometryObjectFromReference(front_face_ref)
        if not isinstance(wall_face, PlanarFace):
            return 0, u"Máº·t ngoÃ i tÆ°á»ng khÃ´ng pháº£i PlanarFace"

        face_normal = wall_face.FaceNormal   # vector vuÃ´ng gÃ³c máº·t (hÆ°á»›ng ra ngoÃ i)
        face_origin = wall_face.Origin       # má»™t Ä‘iá»ƒm náº±m trÃªn máº·t pháº³ng Ä‘Ã³

        # 3. HÆ°á»›ng dá»c theo Wall (trong máº·t pháº³ng face, náº±m ngang)
        loc_curve = wall.Location.Curve
        direction = (loc_curve.GetEndPoint(1) - loc_curve.GetEndPoint(0)).Normalize()

        # referenceDirection há»£p lá»‡ pháº£i náº±m TRÃŠN Máº¶T PHáº²NG face
        # Vá»›i face tÆ°á»ng tháº³ng Ä‘á»©ng: direction dá»c tÆ°á»ng lÃ  há»£p lá»‡
        ref_dir = direction

        # 4a. Pháº¡m vi Ä‘áº·t ferrule = chiá»u dÃ i TÆ¯á»œNG
        #     start_pt = Ä‘iá»ƒm Ä‘áº§u tÆ°á»ng, min_t = 0, max_t = chiá»u dÃ i tÆ°á»ng
        wall_start = loc_curve.GetEndPoint(0)
        wall_end   = loc_curve.GetEndPoint(1)
        wall_vec   = wall_end - wall_start
        min_t   = 0.0
        max_t   = wall_vec.GetLength()   # chiá»u dÃ i tÆ°á»ng (feet)
        start_pt = wall_start

        wall_length_mm = int(max_t * 304.8)
        debug.append(u"TÆ°á»ng dÃ i: {} mm".format(wall_length_mm))

        # 4b. Z tÃ¢m Recess â†’ dÃ¹ng Ä‘á»ƒ Ä‘áº·t ferrule Ä‘Ãºng cao Ä‘á»™
        _, _, _, recess_z = get_recess_data_from_bbox(recess_elem, direction)
        if recess_z is None:
            return 0, u"KhÃ´ng Ä‘á»c Ä‘Æ°á»£c BoundingBox cá»§a Recess (ID: {}).".format(recess_elem.Id)

        debug.append(u"Recess Z center: {:.4f} ft".format(recess_z))

        # 6. TÃ­nh danh sÃ¡ch Ä‘iá»ƒm Ä‘áº·t dá»c recess
        raw_pts = compute_ferrule_positions(
            min_t, max_t, start_pt, direction,
            params['start_ft'], params['end_ft'], params['spacing_ft']
        )
        if not raw_pts:
            return 0, (
                u"KhÃ´ng cÃ³ vá»‹ trÃ­ Ä‘áº·t Ferrule. "
                u"Kiá»ƒm tra Start+End Offset ({} + {} mm) khÃ´ng vÆ°á»£t quÃ¡ chiá»u dÃ i recess."
            ).format(
                int(params['start_ft'] * 304.8),
                int(params['end_ft'] * 304.8)
            )

        debug.append(u"Sá»‘ Ä‘iá»ƒm sáº½ Ä‘áº·t: {}".format(len(raw_pts)))

        # 7. Äáº·t Ferrule lÃªn máº·t tÆ°á»ng
        #    Má»—i raw_pt lÃ  Ä‘iá»ƒm dá»c recess (XY tá»« geometry, Z chÆ°a Ä‘Ãºng).
        #    Ta cáº§n:
        #      a) GÃ¡n Z = recess_z + offset_z
        #      b) PROJECT Ä‘iá»ƒm lÃªn plane máº·t tÆ°á»ng (dÃ¹ng face_normal & face_origin)
        #         â†’ Ä‘áº£m báº£o Ä‘iá»ƒm náº±m Ä‘Ãºng trÃªn face Ä‘á»ƒ NewFamilyInstance khÃ´ng lá»—i
        count = 0
        for raw_pt in raw_pts:
            # a) GÃ¡n Z mong muá»‘n
            pt_with_z = XYZ(raw_pt.X, raw_pt.Y, recess_z + params['offset_z_ft'])

            # b) Project lÃªn face plane:
            #    dist = (pt - O) Â· N  (khoáº£ng cÃ¡ch cÃ³ dáº¥u tá»« point Ä‘áº¿n plane)
            #    projected = pt - dist * N
            dist = (pt_with_z - face_origin).DotProduct(face_normal)
            place_pt = pt_with_z - face_normal.Multiply(dist)

            doc.Create.NewFamilyInstance(front_face_ref, place_pt, ref_dir, fs)
            count += 1

        return count, u"OK: {} ferrule | ".format(count) + u" | ".join(debug)


    # ------------------------------------------------------------------
    # Button handlers
    # ------------------------------------------------------------------

    def btn_run_click(self, sender, e):
        self.Hide()

        # --- Validate Ferrule ---
        ferrule_item = self.CmbFerrule.SelectedItem
        if not ferrule_item:
            forms.alert(u"Vui lÃ²ng chá»n Family Ferrule!")
            self.Show()
            return

        params = self._validate_inputs()
        if params is None:
            self.Show()
            return

        # --- Bracing (tÃ¹y chá»n) ---
        bracing_item  = self.CmbBracing.SelectedItem
        place_bracing = bool(self.ChkBracing.IsChecked) and (bracing_item is not None)
        if bool(self.ChkBracing.IsChecked) and not bracing_item:
            forms.alert(u"ÄÃ£ báº­t Bracing nhÆ°ng chÆ°a chá»n Family Bracing!\n"
                        u"HÃ£y chá»n family hoáº·c bá» check Bracing.")
            self.Show()
            return

        fs_ferrule    = ferrule_item.fs
        fs_bracing    = bracing_item.fs if place_bracing else None
        prop_param_name = self.TxtPropParam.Text.strip() if place_bracing else u""
        count_ferrule = 0
        count_bracing = 0

        import traceback as tb
        tg = TransactionGroup(doc, u"Auto Place Ferrule & Bracing")
        tg.Start()
        try:
            while True:
                # Pick Wall
                try:
                    r_wall = uidoc.Selection.PickObject(
                        ObjectType.Element,
                        WallSelectionFilter(),
                        u"Chá»n tÆ°á»ng (Nháº¥n ESC Ä‘á»ƒ káº¿t thÃºc)"
                    )
                except OperationCanceledException:
                    break

                wall = doc.GetElement(r_wall.ElementId)

                # Pick Recess
                try:
                    r_recess = uidoc.Selection.PickObject(
                        ObjectType.Element,
                        GenericSelectionFilter(),
                        u"Chá»n khá»‘i Recess Void (ESC Ä‘á»ƒ bá» qua tÆ°á»ng nÃ y)"
                    )
                except OperationCanceledException:
                    continue

                recess_elem = doc.GetElement(r_recess.ElementId)

                # --- Transaction: Ferrule + Bracing ---
                t = Transaction(doc, u"Place Ferrule+Bracing - Wall {}".format(wall.Id))
                t.Start()
                try:
                    f_placed, f_msg = self._place_ferrules_on_pair(
                        wall, recess_elem, fs_ferrule, params)
                    count_ferrule += f_placed

                    b_placed, b_msg = 0, u"(Bracing táº¯t)"
                    if place_bracing:
                        b_placed, b_msg = self._place_bracings_on_wall(
                            wall, fs_bracing, prop_param_name)
                        count_bracing += b_placed

                    t.Commit()

                    if f_placed == 0:
                        forms.alert(u"âš  KhÃ´ng Ä‘áº·t Ä‘Æ°á»£c Ferrule!\nLÃ½ do: {}".format(f_msg),
                                    title=u"Debug Ferrule")
                    self.log_status(u"Ferrule: {} | Bracing: {} | {}".format(
                        f_placed, b_placed, b_msg))

                except Exception as ex:
                    t.RollBack()
                    forms.alert(u"Lá»—i:\n{}\n\n{}".format(ex, tb.format_exc()))

        except Exception as ex:
            tg.RollBack()
            forms.alert(u"Lá»—i khÃ´ng mong Ä‘á»£i: {}".format(ex))
            self.ShowDialog()
            return

        tg.Assimilate()
        self.log_status(u"âœ” HoÃ n thÃ nh! Ferrule: {} | Bracing: {}".format(
            count_ferrule, count_bracing))

    def btn_close_click(self, sender, e):
        self._save_config()
        self.Close()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    ui_path = os.path.join(os.path.dirname(__file__), 'ui.xaml')

    # TÃ¬m thÆ° má»¥c .extension Ä‘á»ƒ resolve %EXTENSION_PATH%
    current_dir = os.path.dirname(__file__)
    while current_dir and not current_dir.lower().endswith('.extension'):
        parent_dir = os.path.dirname(current_dir)
        if parent_dir == current_dir:
            break
        current_dir = parent_dir

    import codecs
    with codecs.open(ui_path, 'r', 'utf-8') as f:
        xaml_str = f.read()

    xaml_str = xaml_str.replace('%EXTENSION_PATH%', current_dir)

    try:
        win = AutoPlaceFerruleWindow(xaml_str, literal_string=True)
        if hasattr(win, 'config'):
            win.ShowDialog()
    except Exception as ex:
        import traceback
        forms.alert(u"Lá»—i Main: {}\n{}".format(ex, traceback.format_exc()))
