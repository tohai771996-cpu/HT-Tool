# -*- coding: utf-8 -*-
"""Clone Precast Shop Drawing (Template Sheet/View -> Target Assemblies/Sheets/Views).

Full A-to-Z Precast Shop Drawing Cloner:
- Mode 1 (By Assembly - No prior Views/Sheets needed!): Automatically creates new Sheet + Assembly Views
  matching the Template Sheet's exact structure, Titleblock, View Templates, Scales & Viewport positions,
  then clones all Dimensions, Dim Text, Spot Elevations, Tags & 2D Notes in one single click!
- Mode 2 (By Existing Sheet): Pairs views between Template Sheet & Target Sheets and clones all 2D content.
- Mode 3 (By Single View): Clones 2D content from a Sample View onto one or more Target Views.
"""

__title__ = "Clone Shop\nDrawing v3.0"
__author__ = "Hai To"

import os
import sys
import math
import codecs
import re
import clr

clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")
clr.AddReference("PresentationCore")
clr.AddReference("PresentationFramework")
clr.AddReference("WindowsBase")

from System.Collections.Generic import List
import System

from pyrevit import revit, DB, UI, forms, script

import datetime
import tempfile

# ---------------------------------------------------------------------------
# DIAGNOSTIC REAL-TIME LOGGER (Clone Shop Drawing v3.0)
# ---------------------------------------------------------------------------
def _get_v3_log_file():
    base_dir = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if not base_dir:
        base_dir = tempfile.gettempdir()
    log_dir = os.path.join(base_dir, "HPCE", "Logs")
    if not os.path.exists(log_dir):
        try:
            os.makedirs(log_dir)
        except Exception:
            log_dir = tempfile.gettempdir()
    return os.path.join(log_dir, "clone_v3_debug.log")

LOG_FILE = _get_v3_log_file()


def log(msg, level="INFO"):
    """Writes timestamped diagnostic message to log file with instant flush."""
    try:
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if not isinstance(msg, unicode):
            try:
                msg = unicode(str(msg), "utf-8", "replace")
            except Exception:
                msg = unicode(str(msg))
        line = u"[{}] [{}] {}\r\n".format(ts, level, msg)
        with codecs.open(LOG_FILE, "a", "utf-8") as f:
            f.write(line)
    except Exception:
        pass


def open_log_file():
    """Opens log file with default system application (Notepad)."""
    try:
        if not os.path.exists(LOG_FILE):
            log(u"=== KHỞI TẠO FILE LOG CHẨN ĐOÁN CHO CLONE SHOP DRAWING v3.0 ===")
        import System.Diagnostics
        System.Diagnostics.Process.Start(LOG_FILE)
    except Exception as ex:
        try:
            os.startfile(LOG_FILE)
        except Exception:
            UI.TaskDialog.Show("Lỗi Mở Log", "Không thể mở file log:\n{}\n\nĐường dẫn: {}".format(ex, LOG_FILE))



# --- Rule #10: Multi-workstation Self-Healing WPF Window Monkey-Patch ---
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


doc = revit.doc
uidoc = revit.uidoc
MM_TO_FEET = 1.0 / 304.8
FEET_TO_MM = 304.8


# ==============================================================================
# HELPER FUNCTIONS (Revit 2020-2025+ & IronPython Safe)
# ==============================================================================

def get_id_val(eid):
    if eid is None:
        return -1
    try:
        return int(eid.Value)
    except AttributeError:
        try:
            return int(eid.IntegerValue)
        except Exception:
            return -1


def safe_getattr(obj, attr, default=None):
    """IronPython-safe attribute getter that catches Revit InvalidOperationException as well as AttributeError."""
    if obj is None:
        return default
    try:
        val = getattr(obj, attr)
        return default if val is None else val
    except Exception:
        return default


def _get_dim_line_point(dim):
    """Safely returns a 3D point on the Dimension/SpotDimension line without triggering
    Revit's 'SpotDimension has more than one segments' InvalidOperationException on multi-segment dims.
    """
    if not dim:
        return None
    # 1. Try dim.Curve first (DB.Line.Origin works for both single & multi-segment dimensions)
    try:
        c = dim.Curve
        if c:
            try:
                if c.Origin:
                    return c.Origin
            except Exception:
                pass
            try:
                if c.IsBound:
                    return c.GetEndPoint(0)
            except Exception:
                pass
            try:
                return c.Evaluate(0.0, False)
            except Exception:
                pass
    except Exception:
        pass

    # 2. If multi-segment dimension, get first segment's Origin or TextPosition
    try:
        segs = dim.Segments
        if segs and segs.Size > 0:
            seg0 = segs.get_Item(0)
            if seg0:
                try:
                    if seg0.Origin:
                        return seg0.Origin
                except Exception:
                    pass
                try:
                    if seg0.TextPosition:
                        return seg0.TextPosition
                except Exception:
                    pass
    except Exception:
        pass

    # 3. Single-segment Dimension or SpotDimension .Origin
    try:
        return dim.Origin
    except Exception:
        pass

    # 4. Fallback to TextPosition
    try:
        return dim.TextPosition
    except Exception:
        return None


def get_type_name(elem):
    """Rule #14: Safe ElementType Name getter in IronPython."""
    if not elem:
        return ""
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
        p = elem.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
        if p and p.AsString():
            return p.AsString()
    except Exception:
        pass
    try:
        return elem.Name
    except Exception:
        return ""


def get_assembly_type_name(asm):
    if not asm:
        return "Assembly"
    try:
        t = doc.GetElement(asm.GetTypeId())
        if t:
            n = get_type_name(t)
            if n:
                return n
    except Exception:
        pass
    try:
        return getattr(asm, "AssemblyTypeName", "") or asm.Name
    except Exception:
        return "Assembly"


def get_family_name(instance):
    if not instance:
        return ""
    try:
        sym = getattr(instance, "Symbol", None)
        if sym:
            fn = getattr(sym, "FamilyName", "")
            if fn:
                return fn
            fam = getattr(sym, "Family", None)
            if fam:
                return get_type_name(fam)
    except Exception:
        pass
    return ""


def is_excluded_void_element(elem):
    """Rule #11: Exclude pure Void cutter families EXCEPT Void Tube / Grout Tube."""
    if not elem:
        return True
    fname = get_family_name(elem).lower()
    tname = get_type_name(getattr(elem, "Symbol", elem)).lower()
    ename = get_type_name(elem).lower()
    combined = "{} {} {}".format(fname, tname, ename)
    if "tube" in combined:
        return False
    if "void" in combined:
        return True
    return False


def get_extension_path():
    cur = os.path.abspath(__file__)
    while cur:
        if cur.endswith(".extension"):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return ""


class IgnoreDuplicateTypeNames(DB.IDuplicateTypeNamesHandler):
    def OnDuplicateTypeNamesFound(self, args):
        return DB.DuplicateTypeAction.UseDestinationTypes


# ==============================================================================
# PANEL GEOMETRY & CONTEXT EXTRACTOR IN A 2D VIEW
# ==============================================================================

def get_element_cg(elem, view=None):
    """Computes exact 3D solid centroid (Center of Gravity) of a Wall/Element, falling back to BoundingBox center."""
    try:
        opt = DB.Options()
        opt.DetailLevel = DB.ViewDetailLevel.Fine
        geom = elem.get_Geometry(opt)
        if geom:
            total_vol = 0.0
            weighted_pt = DB.XYZ(0.0, 0.0, 0.0)
            for obj in geom:
                if isinstance(obj, DB.Solid) and obj.Volume > 1e-6:
                    c = obj.ComputeCentroid()
                    if c:
                        total_vol += obj.Volume
                        weighted_pt = weighted_pt + c * obj.Volume
            if total_vol > 1e-6:
                return weighted_pt * (1.0 / total_vol)
    except Exception:
        pass
    bb = elem.get_BoundingBox(view) or elem.get_BoundingBox(None)
    if bb:
        return (bb.Min + bb.Max) * 0.5
    return DB.XYZ.Zero


def get_wall_boundary_edges(wall, view):
    """Extracts exact front-facing Left, Right, Top, Bottom edges, faces & stable representation map of a Wall in View."""
    view_dir = view.ViewDirection
    view_right = view.RightDirection
    view_up = view.UpDirection

    w_bb = wall.get_BoundingBox(view) or wall.get_BoundingBox(None)
    w_mid = (w_bb.Min + w_bb.Max) * 0.5 if w_bb else DB.XYZ.Zero

    vert_edges_all = []
    horiz_edges_all = []
    all_planar_faces = []
    u_faces = []
    v_faces = []
    rep_map = {}
    uid_prefix = wall.UniqueId + ":"

    # Pass 1: view-specific geometry (includes cut edges in section views)
    # Pass 2: model geometry (includes all uncapped/full surfaces & linear edges)
    for view_arg, inc_non_vis in [(view, False), (view, True), (None, True)]:
        try:
            opt = DB.Options()
            if view_arg is not None:
                opt.View = view_arg
            opt.ComputeReferences = True
            opt.IncludeNonVisibleObjects = inc_non_vis
            geom = wall.get_Geometry(opt)
        except Exception:
            geom = None
        if not geom:
            continue

        for obj in geom:
            if isinstance(obj, DB.Solid) and obj.Faces.Size > 0:
                for face in obj.Faces:
                    fref = getattr(face, "Reference", None)
                    if isinstance(face, DB.PlanarFace) and fref:
                        n = face.FaceNormal
                        origin = face.Origin
                        u_f = origin.DotProduct(view_right)
                        v_f = origin.DotProduct(view_up)
                        rep_str = ""
                        try:
                            rep_str = fref.ConvertToStableRepresentation(doc)
                        except Exception:
                            rep_str = ""
                        suf = rep_str.split(uid_prefix)[-1] if uid_prefix in rep_str else rep_str
                        if suf and suf not in rep_map:
                            rep_map[suf] = {"u": u_f, "v": v_f, "ref": fref, "kind": "FACE", "normal": n}
                            all_planar_faces.append((face, fref, n, origin))
                            # Strictly orthogonal faces only (dot >= 0.9999, i.e. < 0.8 deg tilt).
                            # Tilted bevel/chamfer faces (e.g. 15 deg recess with dot ~ 0.96) cannot be combined
                            # with orthogonal wall faces in Revit Linear Dimensions and would cause invalid ref errors.
                            if abs(abs(n.DotProduct(view_right)) - 1.0) < 1e-4:
                                u_faces.append((face, fref, u_f, origin, suf))
                            elif abs(abs(n.DotProduct(view_up)) - 1.0) < 1e-4:
                                v_faces.append((face, fref, v_f, origin, suf))

                for e in obj.Edges:
                    eref = getattr(e, "Reference", None)
                    if not eref:
                        continue
                    c = e.AsCurve()
                    if not c:
                        continue
                    p0, p1 = c.GetEndPoint(0), c.GetEndPoint(1)
                    if p0.DistanceTo(p1) < 1e-4:
                        continue
                    vec = (p1 - p0).Normalize()
                    mid_pt = (p0 + p1) * 0.5
                    u_e = mid_pt.DotProduct(view_right)
                    v_e = mid_pt.DotProduct(view_up)
                    dot_front = (mid_pt - w_mid).DotProduct(view_dir)

                    rep_str = ""
                    try:
                        rep_str = eref.ConvertToStableRepresentation(doc)
                    except Exception:
                        rep_str = ""
                    suf = rep_str.split(uid_prefix)[-1] if uid_prefix in rep_str else rep_str
                    if suf and suf not in rep_map:
                        rep_map[suf] = {"u": u_e, "v": v_e, "ref": eref, "kind": "EDGE", "vec": vec}

                    # Only collect primary view geometry edges on the first pass (view_arg == view, inc_non_vis == False)
                    # Exclude synthetic :CUT_EDGE references which have inverted/ambiguous direction vectors in Revit NewDimension
                    if view_arg is not None and not inc_non_vis and "CUT_EDGE" not in suf.upper():
                        # Edges parallel to view_up OR parallel to view_dir (corner lines in section views) measure U
                        if abs(abs(vec.DotProduct(view_up)) - 1.0) < 0.03 or abs(abs(vec.DotProduct(view_dir)) - 1.0) < 0.03:
                            vert_edges_all.append((c, eref, u_e, mid_pt, dot_front, suf))
                        # Edges parallel to view_right OR parallel to view_dir measure V
                        if abs(abs(vec.DotProduct(view_right)) - 1.0) < 0.03 or abs(abs(vec.DotProduct(view_dir)) - 1.0) < 0.03:
                            horiz_edges_all.append((c, eref, v_e, mid_pt, dot_front, suf))

    # Prefer front-facing edges when deduplicating at same coordinate, but keep all distinct coordinates (e.g. mitered corners)
    vert_edges_all.sort(key=lambda item: (round(item[2], 3), -item[4]))
    horiz_edges_all.sort(key=lambda item: (round(item[2], 3), -item[4]))

    front_vert_edges = [(c, eref, u_e, mid_pt) for (c, eref, u_e, mid_pt, _, _) in vert_edges_all]
    front_horiz_edges = [(c, eref, v_e, mid_pt) for (c, eref, v_e, mid_pt, _, _) in horiz_edges_all]

    if not front_vert_edges or not front_horiz_edges:
        if not u_faces or not v_faces:
            return None
        u_faces.sort(key=lambda x: x[2])
        v_faces.sort(key=lambda x: x[2])
        return {
            "left_ref": u_faces[0][1],
            "right_ref": u_faces[-1][1],
            "min_u": u_faces[0][2],
            "max_u": u_faces[-1][2],
            "bottom_ref": v_faces[0][1],
            "top_ref": v_faces[-1][1],
            "min_v": v_faces[0][2],
            "max_v": v_faces[-1][2],
            "front_pt": u_faces[0][3],
            "vert_edges": front_vert_edges,
            "horiz_edges": front_horiz_edges,
            "u_faces": u_faces,
            "v_faces": v_faces,
            "planar_faces": all_planar_faces,
            "rep_map": rep_map,
        }

    front_vert_edges.sort(key=lambda item: item[2])
    front_horiz_edges.sort(key=lambda item: item[2])
    u_faces.sort(key=lambda x: x[2])
    v_faces.sort(key=lambda x: x[2])

    min_u = front_vert_edges[0][2]
    max_u = front_vert_edges[-1][2]
    min_v = front_horiz_edges[0][2]
    max_v = front_horiz_edges[-1][2]

    # Prefer outer PlanarFace (:SURFACE) over view-specific cut edges (:CUT_EDGE) when a face aligns with outer boundary
    left_ref = u_faces[0][1] if (u_faces and abs(u_faces[0][2] - min_u) <= 0.02) else front_vert_edges[0][1]
    right_ref = u_faces[-1][1] if (u_faces and abs(u_faces[-1][2] - max_u) <= 0.02) else front_vert_edges[-1][1]
    bottom_ref = v_faces[0][1] if (v_faces and abs(v_faces[0][2] - min_v) <= 0.02) else front_horiz_edges[0][1]
    top_ref = v_faces[-1][1] if (v_faces and abs(v_faces[-1][2] - max_v) <= 0.02) else front_horiz_edges[-1][1]

    return {
        "left_ref": left_ref,
        "right_ref": right_ref,
        "min_u": min_u,
        "max_u": max_u,
        "bottom_ref": bottom_ref,
        "top_ref": top_ref,
        "min_v": min_v,
        "max_v": max_v,
        "front_pt": front_vert_edges[0][3],
        "vert_edges": front_vert_edges,
        "horiz_edges": front_horiz_edges,
        "u_faces": u_faces,
        "v_faces": v_faces,
        "planar_faces": all_planar_faces,
        "rep_map": rep_map,
    }


def get_element_2d_info(elem, view):
    """Returns 2D center (u, v) and bounds (u_min, u_max, v_min, v_max) of an element in view."""
    vr = view.RightDirection
    vu = view.UpDirection
    pt = None
    if hasattr(elem, "Location") and elem.Location:
        loc = elem.Location
        if hasattr(loc, "Point") and loc.Point:
            pt = loc.Point
        elif hasattr(loc, "Curve") and loc.Curve:
            pt = (loc.Curve.GetEndPoint(0) + loc.Curve.GetEndPoint(1)) * 0.5

    bb = elem.get_BoundingBox(view) or elem.get_BoundingBox(None)
    if bb:
        corners = [
            DB.XYZ(bb.Min.X, bb.Min.Y, bb.Min.Z),
            DB.XYZ(bb.Max.X, bb.Min.Y, bb.Min.Z),
            DB.XYZ(bb.Min.X, bb.Max.Y, bb.Min.Z),
            DB.XYZ(bb.Max.X, bb.Max.Y, bb.Min.Z),
            DB.XYZ(bb.Min.X, bb.Min.Y, bb.Max.Z),
            DB.XYZ(bb.Max.X, bb.Min.Y, bb.Max.Z),
            DB.XYZ(bb.Min.X, bb.Max.Y, bb.Max.Z),
            DB.XYZ(bb.Max.X, bb.Max.Y, bb.Max.Z),
        ]
        us = [c.DotProduct(vr) for c in corners]
        vs = [c.DotProduct(vu) for c in corners]
        u_min, u_max = min(us), max(us)
        v_min, v_max = min(vs), max(vs)
        if pt is None:
            pt = (bb.Min + bb.Max) * 0.5
    else:
        if pt is None:
            pt = DB.XYZ.Zero
        u_c = pt.DotProduct(vr)
        v_c = pt.DotProduct(vu)
        u_min, u_max = u_c - 0.1, u_c + 0.1
        v_min, v_max = v_c - 0.1, v_c + 0.1

    u_mid = pt.DotProduct(vr)
    v_mid = pt.DotProduct(vu)
    return {
        "elem": elem,
        "id": get_id_val(elem.Id),
        "family_name": get_family_name(elem),
        "type_name": get_type_name(getattr(elem, "Symbol", elem)),
        "pt3d": pt,
        "u": u_mid,
        "v": v_mid,
        "u_min": u_min,
        "u_max": u_max,
        "v_min": v_min,
        "v_max": v_max,
    }


def build_view_panel_context(doc, view):
    """
    Collects the Host Wall/Panel, all embedded FamilyInstances, and exact 2D bounding box
    for a given 2D View.
    """
    if not view or view.ViewType in (DB.ViewType.ThreeD, DB.ViewType.DrawingSheet, DB.ViewType.Schedule):
        return None

    assembly_inst = None
    member_id_set = None
    p_asm = view.get_Parameter(DB.BuiltInParameter.VIEW_ASSOCIATED_ASSEMBLY_INSTANCE_ID)
    if p_asm and p_asm.AsElementId() != DB.ElementId.InvalidElementId:
        assembly_inst = doc.GetElement(p_asm.AsElementId())
        if assembly_inst:
            member_id_set = set(get_id_val(mid) for mid in assembly_inst.GetMemberIds())

    walls_in_view = list(
        DB.FilteredElementCollector(doc, view.Id)
        .OfCategory(DB.BuiltInCategory.OST_Walls)
        .WhereElementIsNotElementType()
        .ToElements()
    )
    if member_id_set:
        asm_walls = [w for w in walls_in_view if get_id_val(w.Id) in member_id_set]
        if asm_walls:
            walls_in_view = asm_walls

    if not walls_in_view and assembly_inst:
        for mid in assembly_inst.GetMemberIds():
            el = doc.GetElement(mid)
            if isinstance(el, DB.Wall):
                walls_in_view.append(el)

    host_wall = walls_in_view[0] if walls_in_view else None

    fams_in_view = list(
        DB.FilteredElementCollector(doc, view.Id)
        .OfClass(DB.FamilyInstance)
        .ToElements()
    )
    valid_fams = []
    for fi in fams_in_view:
        if fi.OwnerViewId != DB.ElementId.InvalidElementId:
            if get_id_val(fi.OwnerViewId) == get_id_val(view.Id):
                valid_fams.append(fi)
            continue
        if member_id_set and get_id_val(fi.Id) not in member_id_set:
            continue
        if is_excluded_void_element(fi):
            continue
        valid_fams.append(fi)

    wall_bounds = None
    if host_wall:
        wall_bounds = get_wall_boundary_edges(host_wall, view)

    vr = view.RightDirection
    vu = view.UpDirection

    if wall_bounds:
        min_u = wall_bounds["min_u"]
        max_u = wall_bounds["max_u"]
        min_v = wall_bounds["min_v"]
        max_v = wall_bounds["max_v"]
        front_pt = wall_bounds["front_pt"]
    elif host_wall:
        bb = host_wall.get_BoundingBox(view) or host_wall.get_BoundingBox(None)
        if bb:
            corners = [
                DB.XYZ(bb.Min.X, bb.Min.Y, bb.Min.Z),
                DB.XYZ(bb.Max.X, bb.Max.Y, bb.Max.Z),
                DB.XYZ(bb.Min.X, bb.Max.Y, bb.Min.Z),
                DB.XYZ(bb.Max.X, bb.Min.Y, bb.Max.Z),
            ]
            us = [c.DotProduct(vr) for c in corners]
            vs = [c.DotProduct(vu) for c in corners]
            min_u, max_u = min(us), max(us)
            min_v, max_v = min(vs), max(vs)
            front_pt = (bb.Min + bb.Max) * 0.5
        else:
            return None
    else:
        return None

    span_u = max(0.1, max_u - min_u)
    span_v = max(0.1, max_v - min_v)

    fam_infos = []
    fam_by_id = {}
    fam_by_name = {}
    for fi in valid_fams:
        info = get_element_2d_info(fi, view)
        info["u_norm"] = (info["u"] - min_u) / span_u
        info["v_norm"] = (info["v"] - min_v) / span_v
        fam_infos.append(info)
        fam_by_id[info["id"]] = info
        fname = info["family_name"]
        if fname not in fam_by_name:
            fam_by_name[fname] = []
        fam_by_name[fname].append(info)

    for fname in fam_by_name:
        fam_by_name[fname].sort(key=lambda x: (round(x["u"], 2), round(x["v"], 2)))

    return {
        "view": view,
        "assembly": assembly_inst,
        "wall": host_wall,
        "wall_id": get_id_val(host_wall.Id) if host_wall else -1,
        "wall_bounds": wall_bounds,
        "min_u": min_u,
        "max_u": max_u,
        "min_v": min_v,
        "max_v": max_v,
        "span_u": span_u,
        "span_v": span_v,
        "front_pt": front_pt,
        "fam_infos": fam_infos,
        "fam_by_id": fam_by_id,
        "fam_by_name": fam_by_name,
    }


# ==============================================================================
# REFERENCE RESOLVER FOR TARGET FAMILY INSTANCES & WALLS
# ==============================================================================

def resolve_family_instance_ref(doc, instance, view, sub_role, stable_suffix, axis_mode, wall_min_v, wall_max_v):
    fname_low = get_family_name(instance).lower()

    if stable_suffix and "CUT_EDGE" not in stable_suffix.upper():
        inst_rep = "{}:0:INSTANCE:{}:{}".format(instance.UniqueId, instance.Symbol.UniqueId, stable_suffix)
        try:
            r = DB.Reference.ParseFromStableRepresentation(doc, inst_rep)
            if r is not None:
                return r
        except Exception:
            pass

    if axis_mode == "V" and ("grout tube" in fname_low or "void tube" in fname_low):
        prefer_top = ("grout" in fname_low) or (sub_role == "TOP")
        r = _get_instance_extreme_geom_ref(
            doc, instance, view, axis="V", prefer_max=prefer_top, is_grout=("grout" in fname_low), wall_min_v=wall_min_v
        )
        if r is not None:
            return r

    if sub_role in ("LEFT", "RIGHT") and axis_mode == "H":
        ref_type = DB.FamilyInstanceReferenceType.Left if sub_role == "LEFT" else DB.FamilyInstanceReferenceType.Right
        try:
            refs = instance.GetReferences(ref_type)
            if refs and len(refs) > 0:
                return refs[0]
        except Exception:
            pass
        r = _get_instance_extreme_geom_ref(doc, instance, view, axis="H", prefer_max=(sub_role == "RIGHT"))
        if r is not None:
            return r

    if sub_role in ("TOP", "BOTTOM") and axis_mode == "V":
        ref_type = DB.FamilyInstanceReferenceType.Top if sub_role == "TOP" else DB.FamilyInstanceReferenceType.Bottom
        try:
            refs = instance.GetReferences(ref_type)
            if refs and len(refs) > 0:
                return refs[0]
        except Exception:
            pass
        r = _get_instance_extreme_geom_ref(doc, instance, view, axis="V", prefer_max=(sub_role == "TOP"))
        if r is not None:
            return r

    if axis_mode == "H":
        pref_types = [
            DB.FamilyInstanceReferenceType.CenterLeftRight,
            DB.FamilyInstanceReferenceType.CenterFrontBack,
            DB.FamilyInstanceReferenceType.WeakReference,
            DB.FamilyInstanceReferenceType.StrongReference,
        ]
    else:
        pref_types = [
            DB.FamilyInstanceReferenceType.CenterElevation,
            DB.FamilyInstanceReferenceType.CenterFrontBack,
            DB.FamilyInstanceReferenceType.CenterLeftRight,
            DB.FamilyInstanceReferenceType.StrongReference,
        ]

    for rt in pref_types:
        try:
            refs = instance.GetReferences(rt)
            if refs and len(refs) > 0:
                return refs[0]
        except Exception:
            continue

    for idx_surf in (4, 1, 2, 3, 5, 6):
        try:
            rep_try = "{}:0:INSTANCE:{}:{}:SURFACE".format(instance.UniqueId, instance.Symbol.UniqueId, idx_surf)
            r = DB.Reference.ParseFromStableRepresentation(doc, rep_try)
            if r is not None:
                return r
        except Exception:
            pass

    return _get_instance_extreme_geom_ref(doc, instance, view, axis=axis_mode, prefer_max=None)


def _get_instance_extreme_geom_ref(doc, instance, view, axis="H", prefer_max=None, is_grout=False, wall_min_v=0.0):
    measure_vec = view.RightDirection if axis == "H" else view.UpDirection
    opt = DB.Options()
    opt.View = view
    opt.ComputeReferences = True
    opt.IncludeNonVisibleObjects = True

    geom = instance.get_Geometry(opt)
    if not geom:
        return None

    loc_pt = (
        instance.Location.Point
        if (hasattr(instance, "Location") and hasattr(instance.Location, "Point") and instance.Location.Point)
        else DB.XYZ.Zero
    )
    loc_coord = loc_pt.DotProduct(measure_vec)

    candidates = []
    for g in geom:
        if isinstance(g, DB.GeometryInstance):
            for obj in g.GetInstanceGeometry():
                if isinstance(obj, DB.Line) and getattr(obj, "Reference", None):
                    if abs(obj.Direction.DotProduct(measure_vec)) < 0.05:
                        c_val = obj.GetEndPoint(0).DotProduct(measure_vec)
                        candidates.append((c_val, obj.Reference, 0.0))
                elif isinstance(obj, DB.Solid) and obj.Faces.Size > 0:
                    for face in obj.Faces:
                        if isinstance(face, DB.PlanarFace) and getattr(face, "Reference", None):
                            if abs(abs(face.FaceNormal.DotProduct(measure_vec)) - 1.0) < 0.05:
                                c_val = face.Origin.DotProduct(measure_vec)
                                candidates.append((c_val, face.Reference, face.Area))

    if not candidates:
        return None

    candidates.sort(key=lambda x: x[0])

    if is_grout and len(candidates) >= 2:
        sleeve_cands = [c for c in candidates[:-1] if c[0] > wall_min_v + 0.25]
        if sleeve_cands:
            chosen = max(sleeve_cands, key=lambda x: x[2])[1]
        else:
            chosen = candidates[-1][1]
    elif prefer_max is True:
        chosen = candidates[-1][1]
    elif prefer_max is False:
        chosen = candidates[0][1]
    else:
        chosen = min(candidates, key=lambda x: abs(x[0] - loc_coord))[1]

    rep = chosen.ConvertToStableRepresentation(doc)
    if ":INSTANCE:" not in rep:
        inst_rep = "{}:0:INSTANCE:{}".format(instance.UniqueId, rep)
        try:
            return DB.Reference.ParseFromStableRepresentation(doc, inst_rep)
        except Exception:
            return chosen
    return chosen


def resolve_wall_ref(ctx_dst, role, norm_coord, axis_mode, stable_suffix=""):
    wb = ctx_dst.get("wall_bounds")
    if not wb:
        return None
    rep_map = wb.get("rep_map", {})

    if axis_mode in ("DIAG", "ANGULAR"):
        if stable_suffix and stable_suffix in rep_map:
            return rep_map[stable_suffix]["ref"]
        return None

    if axis_mode == "H":
        if role == "WALL_MIN":
            return wb.get("left_ref")
        elif role == "WALL_MAX":
            return wb.get("right_ref")
        else:
            target_u = ctx_dst["min_u"] + norm_coord * ctx_dst["span_u"]
            cands = []
            for f in wb.get("u_faces", []):
                if (ctx_dst["min_u"] + 0.005) < f[2] < (ctx_dst["max_u"] - 0.005):
                    cands.append((f[2], 0, f[1]))
            for e in wb.get("vert_edges", []):
                if (ctx_dst["min_u"] + 0.005) < e[2] < (ctx_dst["max_u"] - 0.005):
                    cands.append((e[2], 1, e[1]))
            if cands:
                best = min(cands, key=lambda x: (round(abs(x[0] - target_u), 2), x[1]))
                return best[2]
            return None
    else:
        if role == "WALL_MIN":
            return wb.get("bottom_ref")
        elif role == "WALL_MAX":
            return wb.get("top_ref")
        else:
            target_v = ctx_dst["min_v"] + norm_coord * ctx_dst["span_v"]
            cands = []
            for f in wb.get("v_faces", []):
                if (ctx_dst["min_v"] + 0.005) < f[2] < (ctx_dst["max_v"] - 0.005):
                    cands.append((f[2], 0, f[1]))
            for e in wb.get("horiz_edges", []):
                if (ctx_dst["min_v"] + 0.005) < e[2] < (ctx_dst["max_v"] - 0.005):
                    cands.append((e[2], 1, e[1]))
            if cands:
                best = min(cands, key=lambda x: (round(abs(x[0] - target_v), 2), x[1]))
                return best[2]
            return None


# ==============================================================================
# ENGINE 1: DIMENSION + DIM TEXT + POSITION BLUEPRINT EXTRACTOR & CLONER
# ==============================================================================

def _get_ref_1d_coordinate(doc, ref, elem, view, ctx, axis_mode):
    measure_vec = view.RightDirection if axis_mode == "H" else view.UpDirection
    try:
        gp = ref.GlobalPoint
        if gp:
            return gp.DotProduct(measure_vec), True
    except Exception:
        pass

    rep = ""
    try:
        rep = ref.ConvertToStableRepresentation(doc)
    except Exception:
        rep = ""

    if get_id_val(elem.Id) == ctx["wall_id"] and ctx.get("wall_bounds"):
        wb = ctx["wall_bounds"]
        rep_map = wb.get("rep_map", {})
        uid_prefix = ctx["wall"].UniqueId + ":" if ctx.get("wall") else ""
        suf = rep.split(uid_prefix)[-1] if (uid_prefix and uid_prefix in rep) else rep
        if suf in rep_map:
            entry = rep_map[suf]
            return (entry["u"] if axis_mode == "H" else entry["v"]), True

        edges = wb.get("vert_edges", []) if axis_mode == "H" else wb.get("horiz_edges", [])
        for c, eref, pos, _ in edges:
            try:
                if eref.ConvertToStableRepresentation(doc) == rep:
                    return pos, True
            except Exception:
                pass
        for face, fref, n, orig in wb.get("planar_faces", []):
            try:
                if fref.ConvertToStableRepresentation(doc) == rep:
                    return orig.DotProduct(measure_vec), True
            except Exception:
                pass
        # Wall reference not found directly in rep_map (e.g. CUT_EDGE) -> return None so segment solver can validate or discard it
        return None, False

    finfo = ctx["fam_by_id"].get(get_id_val(elem.Id))
    if finfo:
        return (finfo["u"] if axis_mode == "H" else finfo["v"]), True

    bb = elem.get_BoundingBox(view)
    if bb:
        mid = (bb.Min + bb.Max) * 0.5
        return mid.DotProduct(measure_vec), True
    return 0.0, False


def _get_invisible_line_style(doc):
    try:
        cat = doc.Settings.Categories.get_Item(DB.BuiltInCategory.OST_Lines)
        if cat:
            for sub in cat.SubCategories:
                if "invisible" in (sub.Name or "").lower():
                    return sub.GetGraphicsStyle(DB.GraphicsStyleType.Projection)
    except Exception:
        pass
    return None


def extract_dimensions_blueprint(doc, view_src, ctx_src):
    vr = view_src.RightDirection
    vu = view_src.UpDirection

    dims = (
        DB.FilteredElementCollector(doc, view_src.Id)
        .OfCategory(DB.BuiltInCategory.OST_Dimensions)
        .WhereElementIsNotElementType()
        .ToElements()
    )

    blueprints = []
    for dim in dims:
        try:
            if isinstance(dim, DB.SpotDimension) or not isinstance(dim, DB.Dimension):
                continue
            curve = safe_getattr(dim, "Curve", None)
            if not curve or not isinstance(curve, (DB.Line, DB.Arc)):
                continue
            refs = safe_getattr(dim, "References", None)
            if not refs or refs.Size < 2:
                continue

            is_angular = isinstance(curve, DB.Arc)
            arc_info = None
            if is_angular:
                axis_mode = "ANGULAR"
                du_raw, dv_raw, du, dv = 1.0, 0.0, 1.0, 0.0
                c_pt = curve.Center
                orig_pt = safe_getattr(dim, "Origin", None) or safe_getattr(dim, "TextPosition", None) or c_pt
                ang_mid = math.atan2((orig_pt - c_pt).DotProduct(vu), (orig_pt - c_pt).DotProduct(vr))
                arc_info = {
                    "u_center_norm": (c_pt.DotProduct(vr) - ctx_src["min_u"]) / ctx_src["span_u"],
                    "v_center_norm": (c_pt.DotProduct(vu) - ctx_src["min_v"]) / ctx_src["span_v"],
                    "radius": curve.Radius,
                    "ang_mid": ang_mid,
                }
            else:
                ldir = curve.Direction.Normalize()
                du_raw = ldir.DotProduct(vr)
                dv_raw = ldir.DotProduct(vu)
                du = abs(du_raw)
                dv = abs(dv_raw)

                if du >= 0.998:
                    axis_mode = "H"
                elif dv >= 0.998:
                    axis_mode = "V"
                else:
                    axis_mode = "DIAG"

            origin = _get_dim_line_point(dim)
            if not origin:
                continue
            u_line = origin.DotProduct(vr)
            v_line = origin.DotProduct(vu)

            if axis_mode == "H":
                if v_line >= ctx_src["max_v"] - 0.02:
                    zone = "TOP"
                    perp_offset = v_line - ctx_src["max_v"]
                    norm_perp = 1.0
                elif v_line <= ctx_src["min_v"] + 0.02:
                    zone = "BOTTOM"
                    perp_offset = v_line - ctx_src["min_v"]
                    norm_perp = 0.0
                else:
                    zone = "INTERNAL_H"
                    perp_offset = v_line - ctx_src["min_v"]
                    norm_perp = (v_line - ctx_src["min_v"]) / ctx_src["span_v"]
            elif axis_mode == "V":
                if u_line <= ctx_src["min_u"] + 0.02:
                    zone = "LEFT"
                    perp_offset = u_line - ctx_src["min_u"]
                    norm_perp = 0.0
                elif u_line >= ctx_src["max_u"] - 0.02:
                    zone = "RIGHT"
                    perp_offset = u_line - ctx_src["min_u"]
                    norm_perp = 1.0
                else:
                    zone = "INTERNAL_V"
                    perp_offset = u_line - ctx_src["min_u"]
                    norm_perp = (u_line - ctx_src["min_u"]) / ctx_src["span_u"]
                if zone == "RIGHT":
                    perp_offset = u_line - ctx_src["max_u"]
            else:
                zone = "DIAG"
                perp_offset = 0.0
                norm_perp = 0.5

            # 1. Inspect segments to identify valid 1D endpoints and filter out corrupted ghost segments (e.g. 36685mm or 0mm)
            measure_vec = vr if axis_mode == "H" else (vu if axis_mode == "V" else vr)
            min_c = ctx_src["min_u"] if axis_mode != "V" else ctx_src["min_v"]
            max_c = ctx_src["max_u"] if axis_mode != "V" else ctx_src["max_v"]
            span_c = max(0.1, max_c - min_c)
            tol_span = max(span_c * 0.5, 5.0)

            seg_count = 0
            try:
                seg_count = dim.Segments.Size if dim.Segments else 0
            except Exception:
                seg_count = 0

            valid_seg_pts = []
            seg_infos = []

            if seg_count == 0:
                d_val = safe_getattr(dim, "Value", None)
                d_orig = safe_getattr(dim, "Origin", None) or origin
                mid_1d = d_orig.DotProduct(measure_vec) if d_orig else (u_line if axis_mode == "H" else v_line)
                if d_val is not None and d_val > 0.003:
                    valid_seg_pts.extend([mid_1d - 0.5 * d_val, mid_1d + 0.5 * d_val])

                du_txt, dv_txt, has_shift = 0.0, 0.0, False
                try:
                    tpos = dim.TextPosition
                    if tpos and d_orig:
                        du_txt = tpos.DotProduct(vr) - d_orig.DotProduct(vr)
                        dv_txt = tpos.DotProduct(vu) - d_orig.DotProduct(vu)
                        if abs(du_txt) > 0.03 or abs(dv_txt) > 0.03:
                            has_shift = True
                except Exception:
                    pass

                seg_infos.append({
                    "mid_coord": mid_1d,
                    "prefix": safe_getattr(dim, "Prefix", "") or "",
                    "suffix": safe_getattr(dim, "Suffix", "") or "",
                    "above": safe_getattr(dim, "Above", "") or "",
                    "below": safe_getattr(dim, "Below", "") or "",
                    "override": safe_getattr(dim, "ValueOverride", "") or "",
                    "du_txt": du_txt,
                    "dv_txt": dv_txt,
                    "has_shift": has_shift,
                })
            else:
                for s_idx in range(seg_count):
                    seg = dim.Segments.get_Item(s_idx)
                    seg_orig = safe_getattr(seg, "Origin", None)
                    seg_val = safe_getattr(seg, "Value", None)
                    if seg_orig is None or seg_val is None:
                        continue
                    mid_c = seg_orig.DotProduct(measure_vec)
                    pt_a = mid_c - 0.5 * seg_val
                    pt_b = mid_c + 0.5 * seg_val

                    # Filter out ghost segments (< 1mm or reaching world origin far outside panel bounds)
                    if seg_val < 0.003:
                        continue
                    if axis_mode in ("H", "V"):
                        if pt_a < (min_c - tol_span) or pt_b > (max_c + tol_span):
                            continue

                    valid_seg_pts.extend([pt_a, pt_b])

                    du_txt, dv_txt, has_shift = 0.0, 0.0, False
                    try:
                        tpos = seg.TextPosition
                        if tpos and seg_orig:
                            du_txt = tpos.DotProduct(vr) - seg_orig.DotProduct(vr)
                            dv_txt = tpos.DotProduct(vu) - seg_orig.DotProduct(vu)
                            if abs(du_txt) > 0.03 or abs(dv_txt) > 0.03:
                                has_shift = True
                    except Exception:
                        pass

                    seg_infos.append({
                        "mid_coord": mid_c,
                        "prefix": safe_getattr(seg, "Prefix", "") or "",
                        "suffix": safe_getattr(seg, "Suffix", "") or "",
                        "above": safe_getattr(seg, "Above", "") or "",
                        "below": safe_getattr(seg, "Below", "") or "",
                        "override": safe_getattr(seg, "ValueOverride", "") or "",
                        "du_txt": du_txt,
                        "dv_txt": dv_txt,
                        "has_shift": has_shift,
                    })

            # Sort seg_infos by mid_coord ascending so left->right / bottom->top order is always canonical
            seg_infos.sort(key=lambda s: s["mid_coord"])

            # Deduplicate valid_seg_pts
            unique_seg_pts = []
            for p_val in sorted(valid_seg_pts):
                if not unique_seg_pts or abs(p_val - unique_seg_pts[-1]) > 0.01:
                    unique_seg_pts.append(p_val)

            # 2. Extract references (two-pass so unresolved wall CUT_EDGE refs can be matched against uncovered valid_seg_pts or discarded)
            raw_ref_items = []
            known_coords = []
            wall_uid_prefix = (ctx_src["wall"].UniqueId + ":") if ctx_src.get("wall") else ""

            for i in range(refs.Size):
                r = refs.get_Item(i)
                el = doc.GetElement(r.ElementId)
                if not el:
                    continue
                eid_val = get_id_val(el.Id)
                rep = ""
                try:
                    rep = r.ConvertToStableRepresentation(doc)
                except Exception:
                    rep = ""

                coord_1d, is_known = _get_ref_1d_coordinate(
                    doc, r, el, view_src, ctx_src, axis_mode if axis_mode != "DIAG" else "H"
                )
                if is_known and coord_1d is not None:
                    known_coords.append(coord_1d)
                raw_ref_items.append((r, el, eid_val, rep, coord_1d, is_known))

            ref_specs = []
            fam_specs_by_elem_id = {}
            diag_corner_pts = []

            for r, el, eid_val, rep, coord_1d, is_known in raw_ref_items:
                if isinstance(el, DB.DetailCurve):
                    # Used by Diagonal Dimensions (microscopic helper lines at panel corners)
                    # AND by H/V Dimensions snapping to 2D DetailCurve lines (e.g. LIGS TYPE B group lines in REO)
                    mid_dc = None
                    try:
                        gc = el.GeometryCurve
                        if gc and gc.IsBound:
                            mid_dc = (gc.GetEndPoint(0) + gc.GetEndPoint(1)) * 0.5
                    except Exception:
                        mid_dc = None
                    if mid_dc is None:
                        bb_dc = el.get_BoundingBox(view_src)
                        if bb_dc:
                            mid_dc = (bb_dc.Min + bb_dc.Max) * 0.5
                    if mid_dc is not None:
                        u_dc_abs = mid_dc.DotProduct(vr)
                        v_dc_abs = mid_dc.DotProduct(vu)
                        u_dc = (u_dc_abs - ctx_src["min_u"]) / ctx_src["span_u"]
                        v_dc = (v_dc_abs - ctx_src["min_v"]) / ctx_src["span_v"]
                        diag_corner_pts.append((u_dc, v_dc))
                        if axis_mode in ("H", "V"):
                            ref_specs.append({
                                "kind": "DETAIL_CURVE",
                                "u_norm": u_dc,
                                "v_norm": v_dc,
                                "coord_1d": coord_1d if (is_known and coord_1d is not None) else (
                                    u_dc_abs if axis_mode == "H" else v_dc_abs
                                ),
                            })
                    continue

                if eid_val == ctx_src["wall_id"] or isinstance(el, DB.Wall):
                    wall_suf = rep.split(wall_uid_prefix)[-1] if (wall_uid_prefix and wall_uid_prefix in rep) else rep
                    if not is_known or coord_1d is None:
                        # Unresolved Wall CUT_EDGE reference can ONLY be an uncovered outer wall boundary (min_c or max_c)
                        boundary_pts = [
                            b_pt for b_pt in (min_c, max_c)
                            if any(abs(b_pt - sp) <= 0.12 for sp in unique_seg_pts)
                            and all(abs(b_pt - kc) > 0.12 for kc in known_coords)
                        ]
                        if boundary_pts:
                            coord_1d = boundary_pts[0]
                            known_coords.append(coord_1d)
                        else:
                            # Ghost CUT_EDGE reference -> skip it
                            continue

                    if abs(coord_1d - min_c) <= 0.015:
                        role = "WALL_MIN"
                    elif abs(coord_1d - max_c) <= 0.015:
                        role = "WALL_MAX"
                    else:
                        role = "WALL_INTERNAL"

                    ref_specs.append({
                        "kind": "WALL",
                        "role": role,
                        "norm_coord": (coord_1d - min_c) / span_c,
                        "coord_1d": coord_1d,
                        "stable_suffix": wall_suf,
                    })

                elif isinstance(el, DB.FilledRegion):
                    # When a dimension reference in a section view snaps to a FilledRegion edge on the concrete step/rebate,
                    # match its witness line coordinate and resolve it to the underlying wall step/edge on the destination panel.
                    fr_coord = None
                    try:
                        measure_vec = vr if axis_mode == "H" else vu
                        fr_pts = []
                        for loop in el.GetBoundaries():
                            for bc in loop:
                                p0, p1 = bc.GetEndPoint(0), bc.GetEndPoint(1)
                                c0, c1 = p0.DotProduct(measure_vec), p1.DotProduct(measure_vec)
                                if abs(c0 - c1) < 0.005:
                                    fr_pts.append(0.5 * (c0 + c1))
                        if fr_pts and unique_seg_pts:
                            uncovered = [
                                sp for sp in unique_seg_pts
                                if all(abs(sp - kc) > 0.015 for kc in known_coords)
                            ]
                            search_pts = uncovered if uncovered else unique_seg_pts
                            best_fr = min(fr_pts, key=lambda fp: min(abs(fp - sp) for sp in search_pts))
                            fr_coord = best_fr
                            known_coords.append(fr_coord)
                    except Exception:
                        fr_coord = None

                    if fr_coord is not None and (min_c - 0.02) <= fr_coord <= (max_c + 0.02):
                        if abs(fr_coord - min_c) <= 0.015:
                            role = "WALL_MIN"
                        elif abs(fr_coord - max_c) <= 0.015:
                            role = "WALL_MAX"
                        else:
                            role = "WALL_INTERNAL"
                        ref_specs.append({
                            "kind": "WALL",
                            "role": role,
                            "norm_coord": (fr_coord - min_c) / span_c,
                            "coord_1d": fr_coord,
                            "stable_suffix": "",
                        })

                elif isinstance(el, DB.FamilyInstance):
                    finfo = ctx_src["fam_by_id"].get(eid_val) or get_element_2d_info(el, view_src)
                    fname = finfo["family_name"]

                    stable_suffix = ""
                    if ":INSTANCE:" in rep:
                        after_inst = rep.split(":INSTANCE:")[-1]
                        parts = after_inst.split(":")
                        if len(parts) >= 2:
                            stable_suffix = ":".join(parts[1:])

                    sub_role = "CENTER"
                    if axis_mode == "H":
                        w_el = finfo["u_max"] - finfo["u_min"]
                        if w_el > 0.08 and coord_1d is not None:
                            if abs(coord_1d - finfo["u_min"]) < w_el * 0.3:
                                sub_role = "LEFT"
                            elif abs(coord_1d - finfo["u_max"]) < w_el * 0.3:
                                sub_role = "RIGHT"
                    elif axis_mode == "V":
                        h_el = finfo["v_max"] - finfo["v_min"]
                        if h_el > 0.08 and coord_1d is not None:
                            if abs(coord_1d - finfo["v_min"]) < h_el * 0.3:
                                sub_role = "BOTTOM"
                            elif abs(coord_1d - finfo["v_max"]) < h_el * 0.3:
                                sub_role = "TOP"

                    if eid_val in fam_specs_by_elem_id:
                        existing_spec = fam_specs_by_elem_id[eid_val]
                        if (sub_role, stable_suffix) not in existing_spec["suffixes"]:
                            existing_spec["suffixes"].append((sub_role, stable_suffix))
                    else:
                        new_spec = {
                            "kind": "FAMILY",
                            "family_name": fname,
                            "elem_id": eid_val,
                            "u_norm": (finfo["u"] - ctx_src["min_u"]) / ctx_src["span_u"],
                            "v_norm": (finfo["v"] - ctx_src["min_v"]) / ctx_src["span_v"],
                            "sub_role": sub_role,
                            "stable_suffix": stable_suffix,
                            "suffixes": [(sub_role, stable_suffix)],
                            "coord_1d": coord_1d if coord_1d is not None else 0.0,
                        }
                        fam_specs_by_elem_id[eid_val] = new_spec
                        ref_specs.append(new_spec)

            # Determine distinct instance counts per family and whether a family row is a full-band expansion
            fam_counts_in_dim = {}
            for sp in fam_specs_by_elem_id.values():
                fn = sp["family_name"]
                fam_counts_in_dim[fn] = fam_counts_in_dim.get(fn, 0) + 1

            for sp in fam_specs_by_elem_id.values():
                fn = sp["family_name"]
                src_all_fams = ctx_src["fam_by_name"].get(fn, [])
                if axis_mode == "H":
                    src_band = [f for f in src_all_fams if abs(f["v_norm"] - sp["v_norm"]) <= 0.25]
                else:
                    src_band = [f for f in src_all_fams if abs(f["u_norm"] - sp["u_norm"]) <= 0.25]
                if not src_band:
                    src_band = src_all_fams
                cnt_in_dim = fam_counts_in_dim.get(fn, 1)
                # Only auto-expand to all band instances if the template dimension picked ALL instances in that band
                # and each instance only had 1 reference (not top+bottom plate thickness dim)
                sp["src_band_count"] = len(src_band)
                sp["expand_full_band"] = (
                    cnt_in_dim >= 2
                    and cnt_in_dim >= len(src_band)
                    and len(sp["suffixes"]) == 1
                )

            # Fallback for Corner-to-Corner Diagonal Dimensions snapped directly to Wall vertices/edges instead of DetailCurves
            if axis_mode == "DIAG" and len(diag_corner_pts) < 2 and len(raw_ref_items) == 2:
                if all(isinstance(it[1], DB.Wall) for it in raw_ref_items):
                    if (du_raw * dv_raw) >= 0.0:
                        diag_corner_pts = [(0.0, 0.0), (1.0, 1.0)]
                    else:
                        diag_corner_pts = [(0.0, 1.0), (1.0, 0.0)]

            blueprints.append({
                "dim_type": safe_getattr(dim, "DimensionType", None),
                "axis_mode": axis_mode,
                "zone": zone,
                "perp_offset": perp_offset,
                "norm_perp": norm_perp,
                "du_raw": du_raw,
                "dv_raw": dv_raw,
                "u_line_norm": (u_line - ctx_src["min_u"]) / ctx_src["span_u"],
                "v_line_norm": (v_line - ctx_src["min_v"]) / ctx_src["span_v"],
                "arc_info": arc_info,
                "diag_corner_pts": diag_corner_pts,
                "ref_specs": ref_specs,
                "fam_counts_in_dim": fam_counts_in_dim,
                "seg_infos": seg_infos,
            })
        except Exception:
            continue

    return blueprints


def _resolve_wall_corner_endpoint_ref(wall, view, u_target, v_target, tol=0.25):
    """Finds the 3D Wall Solid Edge EndPointReference (:LINEAR/0 or :LINEAR/1) closest to (u_target, v_target)
    in `view`'s (RightDirection, UpDirection) plane, preferring the front-most vertex along ViewDirection.
    """
    if not wall or not view:
        return None, u_target, v_target
    vr = view.RightDirection
    vu = view.UpDirection
    vd = view.ViewDirection
    candidates = []

    def _scan_geom(g_elem):
        if not g_elem:
            return
        for g in g_elem:
            if isinstance(g, DB.Solid) and g.Volume > 1e-6:
                for edge in g.Edges:
                    crv = edge.AsCurve()
                    if not crv:
                        continue
                    for idx in (0, 1):
                        try:
                            ep_ref = edge.GetEndPointReference(idx)
                            if ep_ref is not None:
                                pt = crv.GetEndPoint(idx)
                                u_pt = pt.DotProduct(vr)
                                v_pt = pt.DotProduct(vu)
                                dist_2d = math.hypot(u_pt - u_target, v_pt - v_target)
                                if dist_2d <= tol:
                                    d_pt = pt.DotProduct(vd)
                                    candidates.append((round(dist_2d, 4), -d_pt, ep_ref, u_pt, v_pt))
                        except Exception:
                            pass
            elif isinstance(g, DB.GeometryInstance):
                try:
                    _scan_geom(g.GetInstanceGeometry())
                except Exception:
                    pass

    for view_arg, inc_non_vis in [(view, False), (view, True), (None, False)]:
        try:
            opt = DB.Options()
            if view_arg is not None:
                opt.View = view_arg
            opt.ComputeReferences = True
            opt.IncludeNonVisibleObjects = inc_non_vis
            _scan_geom(wall.get_Geometry(opt))
        except Exception:
            pass
        if candidates:
            break

    if not candidates:
        return None, u_target, v_target
    candidates.sort(key=lambda x: (x[0], x[1]))
    best = candidates[0]
    return best[2], best[3], best[4]


def recreate_dimensions_from_blueprint(doc, view_dst, ctx_dst, dim_blueprints):
    vr = view_dst.RightDirection
    vu = view_dst.UpDirection
    vd = view_dst.ViewDirection
    front_pt = ctx_dst["front_pt"]
    base_u0 = front_pt.DotProduct(vr)
    base_v0 = front_pt.DotProduct(vu)
    inv_style = _get_invisible_line_style(doc)

    # Pre-collect 2D DetailCurves in view_dst (including members inside 2D Detail Groups) for DETAIL_CURVE dimension refs
    dst_detail_curves = []
    try:
        for ce in (
            DB.FilteredElementCollector(doc, view_dst.Id)
            .OfClass(DB.CurveElement)
            .WhereElementIsNotElementType()
            .ToElements()
        ):
            if not isinstance(ce, DB.DetailCurve):
                continue
            gc = ce.GeometryCurve
            if not gc or not gc.IsBound or gc.Length < 0.01:
                continue
            ref_dc = getattr(gc, "Reference", None)
            if not ref_dc:
                continue
            p0, p1_dc = gc.GetEndPoint(0), gc.GetEndPoint(1)
            mid_dc = (p0 + p1_dc) * 0.5
            c_dir = (p1_dc - p0).Normalize()
            dst_detail_curves.append({
                "elem": ce,
                "ref": ref_dc,
                "u_norm": (mid_dc.DotProduct(vr) - ctx_dst["min_u"]) / ctx_dst["span_u"],
                "v_norm": (mid_dc.DotProduct(vu) - ctx_dst["min_v"]) / ctx_dst["span_v"],
                "du": abs(c_dir.DotProduct(vr)),
                "dv": abs(c_dir.DotProduct(vu)),
            })
    except Exception:
        dst_detail_curves = []

    created_count = 0

    for bp in dim_blueprints:
        axis_mode = bp["axis_mode"]
        zone = bp["zone"]
        perp_offset = bp["perp_offset"]
        norm_perp = bp["norm_perp"]
        dim_type = bp["dim_type"]
        ref_specs = bp["ref_specs"]

        # Special Case 1: Corner-to-Corner Diagonal Dimension
        # Primary: Snap directly to 3D Wall Corner Edge EndPointReferences (:LINEAR/0 or :LINEAR/1) with view-plane projected line.
        # Fallback: Use 2 microscopic Invisible DetailCurves only if the wall corner has no 3D vertex (e.g. curved/void cutout).
        if axis_mode == "DIAG" and len(bp.get("diag_corner_pts", [])) >= 2:
            c_pts = bp["diag_corner_pts"]
            u1 = ctx_dst["min_u"] + c_pts[0][0] * ctx_dst["span_u"]
            v1 = ctx_dst["min_v"] + c_pts[0][1] * ctx_dst["span_v"]
            u2 = ctx_dst["min_u"] + c_pts[1][0] * ctx_dst["span_u"]
            v2 = ctx_dst["min_v"] + c_pts[1][1] * ctx_dst["span_v"]
            p1 = front_pt + vr * (u1 - base_u0) + vu * (v1 - base_v0)
            p2 = front_pt + vr * (u2 - base_u0) + vu * (v2 - base_v0)
            if p1.DistanceTo(p2) > 0.1:
                diag_created = False
                host_wall_dst = ctx_dst.get("wall")
                if host_wall_dst:
                    ep_ref1, u1_w, v1_w = _resolve_wall_corner_endpoint_ref(host_wall_dst, view_dst, u1, v1)
                    ep_ref2, u2_w, v2_w = _resolve_wall_corner_endpoint_ref(host_wall_dst, view_dst, u2, v2)
                    if ep_ref1 is not None and ep_ref2 is not None:
                        st_w = DB.SubTransaction(doc)
                        try:
                            st_w.Start()
                            d0_plane = view_dst.Origin.DotProduct(vd)
                            p1_plane = vr * u1_w + vu * v1_w + vd * d0_plane
                            p2_plane = vr * u2_w + vu * v2_w + vd * d0_plane
                            ra_wall_diag = DB.ReferenceArray()
                            ra_wall_diag.Append(ep_ref1)
                            ra_wall_diag.Append(ep_ref2)
                            d_line_wall = DB.Line.CreateBound(p1_plane, p2_plane)
                            new_dim_w = (
                                doc.Create.NewDimension(view_dst, d_line_wall, ra_wall_diag, dim_type)
                                if dim_type
                                else doc.Create.NewDimension(view_dst, d_line_wall, ra_wall_diag)
                            )
                            if new_dim_w:
                                doc.Regenerate()
                                if new_dim_w.IsValidObject and doc.GetElement(new_dim_w.Id) is not None:
                                    _apply_dim_texts_and_offsets(new_dim_w, bp["seg_infos"], vr, vu, d_line_wall.Direction)
                                    st_w.Commit()
                                    created_count += 1
                                    diag_created = True
                                else:
                                    st_w.RollBack()
                            else:
                                st_w.RollBack()
                        except Exception:
                            if st_w.HasStarted():
                                st_w.RollBack()

                if not diag_created:
                    st = DB.SubTransaction(doc)
                    try:
                        st.Start()
                        diag_dir = (p2 - p1).Normalize()
                        perp_dir = vd.CrossProduct(diag_dir).Normalize()
                        tiny_len = 0.004
                        dt1 = doc.Create.NewDetailCurve(view_dst, DB.Line.CreateBound(p1 - perp_dir * tiny_len, p1 + perp_dir * tiny_len))
                        dt2 = doc.Create.NewDetailCurve(view_dst, DB.Line.CreateBound(p2 - perp_dir * tiny_len, p2 + perp_dir * tiny_len))
                        if inv_style:
                            try:
                                dt1.LineStyle = inv_style
                                dt2.LineStyle = inv_style
                            except Exception:
                                pass
                        doc.Regenerate()
                        ra_diag = DB.ReferenceArray()
                        ra_diag.Append(dt1.GeometryCurve.GetEndPointReference(0))
                        ra_diag.Append(dt2.GeometryCurve.GetEndPointReference(0))
                        d_line = DB.Line.CreateBound(p1, p2)
                        new_dim = (
                            doc.Create.NewDimension(view_dst, d_line, ra_diag, dim_type)
                            if dim_type
                            else doc.Create.NewDimension(view_dst, d_line, ra_diag)
                        )
                        if new_dim:
                            _apply_dim_texts_and_offsets(new_dim, bp["seg_infos"], vr, vu, d_line.Direction)
                            st.Commit()
                            created_count += 1
                        else:
                            st.RollBack()
                    except Exception:
                        if st.HasStarted():
                            st.RollBack()
            continue

        ref_array = DB.ReferenceArray()
        added_keys = set()

        def _append_ref(r):
            if r is None:
                return
            try:
                k = r.ConvertToStableRepresentation(doc)
            except Exception:
                k = str(r.ElementId)
            if k not in added_keys:
                added_keys.add(k)
                ref_array.Append(r)

        expanded_families_done = set()
        had_family_specs = any(s.get("kind") == "FAMILY" for s in ref_specs)
        resolved_family_count = 0

        for spec in ref_specs:
            if spec["kind"] == "WALL":
                r_wall = resolve_wall_ref(
                    ctx_dst, spec["role"], spec["norm_coord"], axis_mode, spec.get("stable_suffix", "")
                )
                _append_ref(r_wall)

            elif spec["kind"] == "DETAIL_CURVE":
                if dst_detail_curves:
                    if axis_mode == "H":
                        cands_dc = [dc for dc in dst_detail_curves if dc["dv"] >= 0.85]
                        if cands_dc:
                            best_dc = min(
                                cands_dc,
                                key=lambda dc: abs(dc["u_norm"] - spec["u_norm"]) * 3.0 + abs(dc["v_norm"] - spec["v_norm"]),
                            )
                            _append_ref(best_dc["ref"])
                    elif axis_mode == "V":
                        cands_dc = [dc for dc in dst_detail_curves if dc["du"] >= 0.85]
                        if cands_dc:
                            best_dc = min(
                                cands_dc,
                                key=lambda dc: abs(dc["v_norm"] - spec["v_norm"]) * 3.0 + abs(dc["u_norm"] - spec["u_norm"]),
                            )
                            _append_ref(best_dc["ref"])

            elif spec["kind"] == "FAMILY":
                fname = spec["family_name"]
                suffixes = spec.get("suffixes") or [(spec["sub_role"], spec["stable_suffix"])]
                target_fams = ctx_dst["fam_by_name"].get(fname, [])
                if not target_fams:
                    # Fallback if a 2D line family (like HPCE_Chamfer 12x3) at wall boundary wasn't found
                    if axis_mode == "V" and (spec["v_norm"] >= 0.92 or spec["v_norm"] <= 0.08):
                        fallback_role = "WALL_MAX" if spec["v_norm"] >= 0.92 else "WALL_MIN"
                        r_fb = resolve_wall_ref(ctx_dst, fallback_role, spec["v_norm"], "V")
                        if r_fb is not None:
                            resolved_family_count += 1
                            _append_ref(r_fb)
                    continue

                if axis_mode == "H":
                    band_fams = [tf for tf in target_fams if abs(tf["v_norm"] - spec["v_norm"]) <= 0.25]
                elif axis_mode == "V":
                    band_fams = [tf for tf in target_fams if abs(tf["u_norm"] - spec["u_norm"]) <= 0.25]
                else:
                    band_fams = target_fams

                # Do NOT fall back to a perpendicular/distant band (e.g. top-edge lifters when dimensioning side lifters)
                if not band_fams:
                    continue

                # Only expand across band_fams if the template dimension expanded the full band AND target count differs
                should_expand = (
                    spec.get("expand_full_band", False)
                    and len(band_fams) != spec.get("src_band_count", len(band_fams))
                )

                if should_expand:
                    if fname in expanded_families_done:
                        continue
                    expanded_families_done.add(fname)
                    for tf in band_fams:
                        for sub_role_i, suffix_i in suffixes:
                            r_fam = resolve_family_instance_ref(
                                doc, tf["elem"], view_dst, sub_role_i, suffix_i,
                                axis_mode if axis_mode != "DIAG" else "H",
                                ctx_dst["min_v"], ctx_dst["max_v"]
                            )
                            if r_fam is not None:
                                resolved_family_count += 1
                                _append_ref(r_fam)
                else:
                    best_tf = min(
                        band_fams,
                        key=lambda tf: abs(tf["u_norm"] - spec["u_norm"]) + abs(tf["v_norm"] - spec["v_norm"]),
                    )
                    for sub_role_i, suffix_i in suffixes:
                        r_fam = resolve_family_instance_ref(
                            doc, best_tf["elem"], view_dst, sub_role_i, suffix_i,
                            axis_mode if axis_mode != "DIAG" else "H",
                            ctx_dst["min_v"], ctx_dst["max_v"]
                        )
                        if r_fam is not None:
                            resolved_family_count += 1
                            _append_ref(r_fam)

        if had_family_specs and resolved_family_count == 0:
            log(u"    ℹ️ Bỏ qua Dim [{}]: không tìm thấy phụ kiện tương ứng trên tấm đích".format(axis_mode), level="DEBUG")
            continue

        if ref_array.Size < 2:
            log(u"    ℹ️ Bỏ qua Dim [{}]: chỉ tìm thấy {}/{} tham chiếu".format(axis_mode, ref_array.Size, len(bp.get("ref_defs", []))), level="DEBUG")
            continue

        if axis_mode == "ANGULAR" and bp.get("arc_info"):
            ai = bp["arc_info"]
            u_c = ctx_dst["min_u"] + ai["u_center_norm"] * ctx_dst["span_u"]
            v_c = ctx_dst["min_v"] + ai["v_center_norm"] * ctx_dst["span_v"]
            center_3d = front_pt + vr * (u_c - base_u0) + vu * (v_c - base_v0)
            rad = max(0.1, ai.get("radius", 0.5))
            ang_mid = ai.get("ang_mid", 0.5)
            st = DB.SubTransaction(doc)
            try:
                st.Start()
                ref_list = List[DB.Reference]([ref_array.get_Item(i) for i in range(ref_array.Size)])
                bound_arc = DB.Arc.Create(center_3d, rad, ang_mid - 0.08, ang_mid + 0.08, vr, vu)
                new_ang = DB.AngularDimension.Create(doc, view_dst, bound_arc, ref_list, dim_type)
                if new_ang:
                    _apply_dim_texts_and_offsets(new_ang, bp["seg_infos"], vr, vu, vr)
                    st.Commit()
                    created_count += 1
                else:
                    st.RollBack()
            except Exception:
                if st.HasStarted():
                    st.RollBack()
            continue

        if axis_mode == "H":
            if zone == "TOP":
                target_v = ctx_dst["max_v"] + perp_offset
            elif zone == "BOTTOM":
                target_v = ctx_dst["min_v"] + perp_offset
            else:
                target_v = ctx_dst["min_v"] + norm_perp * ctx_dst["span_v"]

            p1 = front_pt + vr * (ctx_dst["min_u"] - base_u0 - 1.0) + vu * (target_v - base_v0)
            p2 = front_pt + vr * (ctx_dst["max_u"] - base_u0 + 1.0) + vu * (target_v - base_v0)
            dim_line = DB.Line.CreateBound(p1, p2)
            measure_vec = vr
        elif axis_mode == "V":
            if zone == "LEFT":
                target_u = ctx_dst["min_u"] + perp_offset
            elif zone == "RIGHT":
                target_u = ctx_dst["max_u"] + perp_offset
            else:
                target_u = ctx_dst["min_u"] + norm_perp * ctx_dst["span_u"]

            p1 = front_pt + vr * (target_u - base_u0) + vu * (ctx_dst["min_v"] - base_v0 - 1.0)
            p2 = front_pt + vr * (target_u - base_u0) + vu * (ctx_dst["max_v"] - base_v0 + 1.0)
            dim_line = DB.Line.CreateBound(p1, p2)
            measure_vec = vu
        else:
            # Angled dimension (e.g. SEC A 266mm chamfer/miter dimension)
            u_c = ctx_dst["min_u"] + bp.get("u_line_norm", 0.0) * ctx_dst["span_u"]
            v_c = ctx_dst["min_v"] + bp.get("v_line_norm", 0.5) * ctx_dst["span_v"]
            dir_3d = (vr * bp.get("du_raw", 1.0) + vu * bp.get("dv_raw", 0.0)).Normalize()
            pt_c = front_pt + vr * (u_c - base_u0) + vu * (v_c - base_v0)
            p1 = pt_c - dir_3d * 1.0
            p2 = pt_c + dir_3d * 1.0
            dim_line = DB.Line.CreateBound(p1, p2)
            measure_vec = dir_3d

        st = DB.SubTransaction(doc)
        try:
            st.Start()
            if dim_type:
                new_dim = doc.Create.NewDimension(view_dst, dim_line, ref_array, dim_type)
            else:
                new_dim = doc.Create.NewDimension(view_dst, dim_line, ref_array)
            if not new_dim:
                st.RollBack()
                continue

            # NOTE: doc.Create.NewDimension(view_dst, dim_line, ref_array) already places the dimension line
            # directly on `dim_line` (p1 -> p2). Do NOT call MoveElement using unregenerated _get_dim_line_point(new_dim)
            # because on newly synthesized views before regeneration, Curve.Origin can return local coordinates,
            # which would double-add the view origin and shift the dimension away from the wall!
            try:
                doc.Regenerate()
            except Exception:
                st.RollBack()
                continue

            if not new_dim.IsValidObject or doc.GetElement(new_dim.Id) is None:
                st.RollBack()
                continue

            _apply_dim_texts_and_offsets(new_dim, bp["seg_infos"], vr, vu, measure_vec)
            st.Commit()
            created_count += 1
        except Exception as ex_dim:
            if st.HasStarted():
                st.RollBack()
            log(u"    ❌ Lỗi NewDimension cho Dim [{}]: {}".format(axis_mode, ex_dim), level="WARN")

    return created_count


def _apply_dim_texts_and_offsets(new_dim, seg_infos, vr, vu, measure_vec=None):
    if not seg_infos:
        return
    if measure_vec is None:
        measure_vec = vr

    seg_size = 0
    try:
        seg_size = new_dim.Segments.Size if new_dim.Segments else 0
    except Exception:
        seg_size = 0

    if seg_size == 0:
        info = seg_infos[0]
        try:
            if info["prefix"]:
                new_dim.Prefix = info["prefix"]
            if info["suffix"]:
                new_dim.Suffix = info["suffix"]
            if info["above"]:
                new_dim.Above = info["above"]
            if info["below"]:
                new_dim.Below = info["below"]
            if info["override"]:
                new_dim.ValueOverride = info["override"]
            if info["has_shift"]:
                cur_tp = safe_getattr(new_dim, "TextPosition", None)
                if cur_tp:
                    new_dim.TextPosition = cur_tp + vr * info["du_txt"] + vu * info["dv_txt"]
        except Exception:
            pass
    else:
        # Sort destination segments by 1D coordinate along measure_vec so right-to-left vs left-to-right dims always match seg_infos order!
        dst_segs = []
        for i in range(seg_size):
            seg = new_dim.Segments.get_Item(i)
            s_orig = safe_getattr(seg, "Origin", None) or safe_getattr(seg, "TextPosition", None)
            m_c = s_orig.DotProduct(measure_vec) if s_orig else float(i)
            dst_segs.append((m_c, seg))
        dst_segs.sort(key=lambda x: x[0])

        n_dst = len(dst_segs)
        n_src = len(seg_infos)
        for i, (_, seg) in enumerate(dst_segs):
            if n_dst == n_src:
                info = seg_infos[i]
            elif i == 0:
                info = seg_infos[0]
            elif i == n_dst - 1:
                info = seg_infos[-1]
            else:
                info = seg_infos[min(i, n_src - 2)] if n_src > 2 else None

            if not info:
                continue
            try:
                if info["prefix"]:
                    seg.Prefix = info["prefix"]
                if info["suffix"]:
                    seg.Suffix = info["suffix"]
                if info["above"]:
                    seg.Above = info["above"]
                if info["below"]:
                    seg.Below = info["below"]
                if info["override"]:
                    seg.ValueOverride = info["override"]
                if info["has_shift"]:
                    seg_orig = safe_getattr(seg, "Origin", None) or safe_getattr(seg, "TextPosition", None)
                    if seg_orig:
                        seg.TextPosition = seg_orig + vr * info["du_txt"] + vu * info["dv_txt"]
            except Exception:
                pass


# ==============================================================================
# ENGINE 2: SPOT ELEVATION CLONER (TOP - SD / BOP - SD)
# ==============================================================================

def extract_spot_elevations_blueprint(doc, view_src, ctx_src):
    vr = view_src.RightDirection
    vu = view_src.UpDirection

    spots = (
        DB.FilteredElementCollector(doc, view_src.Id)
        .OfCategory(DB.BuiltInCategory.OST_SpotElevations)
        .WhereElementIsNotElementType()
        .ToElements()
    )

    spot_bps = []
    for sp in spots:
        try:
            if not isinstance(sp, DB.SpotDimension):
                continue
            orig = _get_dim_line_point(sp)
            if not orig:
                continue
            u_o = orig.DotProduct(vr)
            v_o = orig.DotProduct(vu)

            u_norm = max(0.0, min(1.0, (u_o - ctx_src["min_u"]) / ctx_src["span_u"]))
            v_norm = max(0.0, min(1.0, (v_o - ctx_src["min_v"]) / ctx_src["span_v"]))
            is_top = abs(v_o - ctx_src["max_v"]) <= abs(v_o - ctx_src["min_v"])
            is_left = abs(u_o - ctx_src["min_u"]) <= abs(u_o - ctx_src["max_u"])

            du_head, dv_head = -1.5, 0.0
            try:
                tp = sp.TextPosition
                if tp:
                    du_head = tp.DotProduct(vr) - u_o
                    dv_head = tp.DotProduct(vu) - v_o
            except Exception:
                pass

            du_end, dv_end = du_head, dv_head
            try:
                lp = getattr(sp, "LeaderEndPosition", None)
                if lp:
                    du_end = lp.DotProduct(vr) - u_o
                    dv_end = lp.DotProduct(vu) - v_o
            except Exception:
                pass

            du_bend, dv_bend = du_end * 0.6, dv_end
            try:
                shp = getattr(sp, "LeaderShoulderPosition", None)
                if shp:
                    du_bend = shp.DotProduct(vr) - u_o
                    dv_bend = shp.DotProduct(vu) - v_o
            except Exception:
                pass

            spot_bps.append({
                "spot_type": safe_getattr(sp, "SpotDimensionType", None),
                "u_norm": u_norm,
                "v_norm": v_norm,
                "v_off_top": v_o - ctx_src["max_v"],
                "v_off_bot": v_o - ctx_src["min_v"],
                "is_top": is_top,
                "is_left": is_left,
                "du_head": du_head,
                "dv_head": dv_head,
                "du_end": du_end,
                "dv_end": dv_end,
                "du_bend": du_bend,
                "dv_bend": dv_bend,
                "has_leader": safe_getattr(sp, "HasLeader", True),
                "prefix": safe_getattr(sp, "Prefix", None),
                "suffix": safe_getattr(sp, "Suffix", None),
                "above": safe_getattr(sp, "Above", None),
                "below": safe_getattr(sp, "Below", None),
            })
        except Exception:
            continue
    return spot_bps


def recreate_spot_elevations(doc, view_dst, ctx_dst, spot_bps):
    wb = ctx_dst.get("wall_bounds")
    if not wb or not spot_bps:
        return 0

    vr = view_dst.RightDirection
    vu = view_dst.UpDirection
    front_pt = ctx_dst["front_pt"]
    base_u0 = front_pt.DotProduct(vr)
    base_v0 = front_pt.DotProduct(vu)

    count = 0
    for sbp in spot_bps:
        u_norm = sbp.get("u_norm", 0.0 if sbp["is_left"] else 1.0)
        target_u = ctx_dst["min_u"] + u_norm * ctx_dst["span_u"]
        if sbp["is_top"] and "v_off_top" in sbp:
            target_v = ctx_dst["max_v"] + sbp["v_off_top"]
        elif not sbp["is_top"] and "v_off_bot" in sbp:
            target_v = ctx_dst["min_v"] + sbp["v_off_bot"]
        else:
            v_norm = sbp.get("v_norm", 1.0 if sbp["is_top"] else 0.0)
            target_v = ctx_dst["min_v"] + v_norm * ctx_dst["span_v"]

        cands = []
        for f in wb.get("v_faces", []):
            cands.append((abs(f[2] - target_v), 0, 0.0, f[2], f[1]))
        for e in wb.get("horiz_edges", []):
            u_dist = 0.0
            try:
                c_e = e[0]
                u0_e = c_e.GetEndPoint(0).DotProduct(vr)
                u1_e = c_e.GetEndPoint(1).DotProduct(vr)
                umin_e, umax_e = min(u0_e, u1_e), max(u0_e, u1_e)
                if target_u < umin_e:
                    u_dist = umin_e - target_u
                elif target_u > umax_e:
                    u_dist = target_u - umax_e
            except Exception:
                u_dist = 0.0
            cands.append((abs(e[2] - target_v), 1, u_dist, e[2], e[1]))
        fallback_ref = wb["top_ref"] if sbp["is_top"] else wb["bottom_ref"]
        fallback_v = ctx_dst["max_v"] if sbp["is_top"] else ctx_dst["min_v"]
        if fallback_ref:
            cands.append((abs(fallback_v - target_v) + 0.001, 2, 0.0, fallback_v, fallback_ref))
        cands.sort(key=lambda x: (round(x[0], 3), x[1], round(x[2], 3)))

        u_tries = [
            target_u,
            ctx_dst["min_u"] if sbp["is_left"] else ctx_dst["max_u"],
            ctx_dst["min_u"] + 0.02 if sbp["is_left"] else ctx_dst["max_u"] - 0.02,
            0.5 * (ctx_dst["min_u"] + ctx_dst["max_u"]),
        ]

        created = False
        for _, _, _, v_c, ref in cands[:8]:
            if not ref:
                continue
            for u_try in u_tries:
                origin_pt = front_pt + vr * (u_try - base_u0) + vu * (v_c - base_v0)
                du_b = sbp.get("du_bend", sbp["du_head"] * 0.6)
                dv_b = sbp.get("dv_bend", sbp["dv_head"])
                du_e = sbp.get("du_end", sbp["du_head"])
                dv_e = sbp.get("dv_end", sbp["dv_head"])
                bend_pt = origin_pt + vr * du_b + vu * dv_b
                end_pt = origin_pt + vr * du_e + vu * dv_e

                st = DB.SubTransaction(doc)
                try:
                    st.Start()
                    sp_new = doc.Create.NewSpotElevation(
                        view_dst, ref, origin_pt, bend_pt, end_pt, origin_pt, sbp["has_leader"]
                    )
                    if sp_new:
                        if sbp["spot_type"]:
                            try:
                                sp_new.SpotDimensionType = sbp["spot_type"]
                            except Exception:
                                pass
                        for attr, key in (("Prefix", "prefix"), ("Suffix", "suffix"), ("Above", "above"), ("Below", "below")):
                            val = sbp.get(key)
                            if val:
                                try:
                                    setattr(sp_new, attr, val)
                                except Exception:
                                    pass
                        st.Commit()
                        count += 1
                        created = True
                        break
                    else:
                        st.RollBack()
                except Exception:
                    if st.HasStarted():
                        st.RollBack()
            if created:
                break
    return count


# ==============================================================================
# ENGINE 3: INDEPENDENT TAG CLONER (TAGS + LEADERS + ELBOWS)
# ==============================================================================

def _get_tagged_element(doc, tag):
    try:
        ids = tag.GetTaggedLocalElementIds()
        if ids and len(ids) > 0:
            for eid in ids:
                el = doc.GetElement(eid)
                if el:
                    return el
    except Exception:
        pass
    try:
        el = tag.GetTaggedLocalElement()
        if el:
            return el
    except Exception:
        pass
    return None


def extract_tags_blueprint(doc, view_src, ctx_src):
    vr = view_src.RightDirection
    vu = view_src.UpDirection

    tags = (
        DB.FilteredElementCollector(doc, view_src.Id)
        .OfClass(DB.IndependentTag)
        .WhereElementIsNotElementType()
        .ToElements()
    )

    tag_bps = []
    for tag in tags:
        el = _get_tagged_element(doc, tag)
        if not el:
            continue

        eid_val = get_id_val(el.Id)
        is_wall = (eid_val == ctx_src["wall_id"]) or isinstance(el, DB.Wall)
        finfo = ctx_src["fam_by_id"].get(eid_val)
        if not is_wall and not finfo:
            if isinstance(el, DB.FamilyInstance):
                finfo = get_element_2d_info(el, view_src)
                finfo["u_norm"] = (finfo["u"] - ctx_src["min_u"]) / ctx_src["span_u"]
                finfo["v_norm"] = (finfo["v"] - ctx_src["min_v"]) / ctx_src["span_v"]
            else:
                continue

        el_u = (ctx_src["min_u"] + ctx_src["max_u"]) * 0.5 if is_wall else finfo["u"]
        el_v = (ctx_src["min_v"] + ctx_src["max_v"]) * 0.5 if is_wall else finfo["v"]

        try:
            head_pt = tag.TagHeadPosition
            head_u = head_pt.DotProduct(vr)
            head_v = head_pt.DotProduct(vu)
        except Exception:
            continue

        du_from_el = head_u - el_u
        dv_from_el = head_v - el_v

        margin_zone_u = "IN"
        margin_off_u = 0.0
        if head_u < ctx_src["min_u"]:
            margin_zone_u = "LEFT"
            margin_off_u = head_u - ctx_src["min_u"]
        elif head_u > ctx_src["max_u"]:
            margin_zone_u = "RIGHT"
            margin_off_u = head_u - ctx_src["max_u"]

        margin_zone_v = "IN"
        margin_off_v = 0.0
        if head_v > ctx_src["max_v"]:
            margin_zone_v = "TOP"
            margin_off_v = head_v - ctx_src["max_v"]
        elif head_v < ctx_src["min_v"]:
            margin_zone_v = "BOTTOM"
            margin_off_v = head_v - ctx_src["min_v"]

        has_leader = safe_getattr(tag, "HasLeader", False)
        end_cond = safe_getattr(tag, "LeaderEndCondition", DB.LeaderEndCondition.Attached)
        orient = safe_getattr(tag, "TagOrientation", DB.TagOrientation.Horizontal)

        du_elbow, dv_elbow, has_elbow = 0.0, 0.0, False
        if has_leader:
            try:
                if hasattr(tag, "LeaderElbow"):
                    eb = tag.LeaderElbow
                    if eb:
                        du_elbow = eb.DotProduct(vr) - el_u
                        dv_elbow = eb.DotProduct(vu) - el_v
                        has_elbow = True
                elif hasattr(tag, "GetTaggedReferences"):
                    trefs = tag.GetTaggedReferences()
                    if trefs and len(trefs) > 0 and tag.HasLeaderElbow(trefs[0]):
                        eb = tag.GetLeaderElbow(trefs[0])
                        if eb:
                            du_elbow = eb.DotProduct(vr) - el_u
                            dv_elbow = eb.DotProduct(vu) - el_v
                            has_elbow = True
            except Exception:
                pass

        tag_bps.append({
            "tag_type_id": tag.GetTypeId(),
            "is_wall": is_wall,
            "family_name": "" if is_wall else finfo["family_name"],
            "type_name": "" if is_wall else finfo["type_name"],
            "u_norm": 0.5 if is_wall else finfo["u_norm"],
            "v_norm": 0.5 if is_wall else finfo["v_norm"],
            "du_from_el": du_from_el,
            "dv_from_el": dv_from_el,
            "margin_zone_u": margin_zone_u,
            "margin_off_u": margin_off_u,
            "margin_zone_v": margin_zone_v,
            "margin_off_v": margin_off_v,
            "has_leader": has_leader,
            "end_cond": end_cond,
            "orient": orient,
            "has_elbow": has_elbow,
            "du_elbow": du_elbow,
            "dv_elbow": dv_elbow,
        })

    return tag_bps


def recreate_tags_from_blueprint(doc, view_dst, ctx_dst, tag_bps):
    if not tag_bps:
        return 0

    vr = view_dst.RightDirection
    vu = view_dst.UpDirection
    front_pt = ctx_dst["front_pt"]
    base_u0 = front_pt.DotProduct(vr)
    base_v0 = front_pt.DotProduct(vu)

    count = 0
    for tbp in tag_bps:
        if tbp["is_wall"]:
            target_el = ctx_dst["wall"]
            if not target_el:
                continue
            el_u = (ctx_dst["min_u"] + ctx_dst["max_u"]) * 0.5
            el_v = (ctx_dst["min_v"] + ctx_dst["max_v"]) * 0.5
        else:
            cands = ctx_dst["fam_by_name"].get(tbp["family_name"], [])
            if not cands:
                continue
            best_f = min(
                cands,
                key=lambda f: abs(f["u_norm"] - tbp["u_norm"]) + abs(f["v_norm"] - tbp["v_norm"]),
            )
            target_el = best_f["elem"]
            el_u = best_f["u"]
            el_v = best_f["v"]

        if tbp["margin_zone_u"] == "LEFT":
            head_u = ctx_dst["min_u"] + tbp["margin_off_u"]
        elif tbp["margin_zone_u"] == "RIGHT":
            head_u = ctx_dst["max_u"] + tbp["margin_off_u"]
        else:
            head_u = el_u + tbp["du_from_el"]

        if tbp["margin_zone_v"] == "TOP":
            head_v = ctx_dst["max_v"] + tbp["margin_off_v"]
        elif tbp["margin_zone_v"] == "BOTTOM":
            head_v = ctx_dst["min_v"] + tbp["margin_off_v"]
        else:
            head_v = el_v + tbp["dv_from_el"]

        head_pt = front_pt + vr * (head_u - base_u0) + vu * (head_v - base_v0)
        ref_target = DB.Reference(target_el)

        st = DB.SubTransaction(doc)
        try:
            st.Start()
            try:
                new_tag = DB.IndependentTag.Create(
                    doc,
                    tbp["tag_type_id"],
                    view_dst.Id,
                    ref_target,
                    tbp["has_leader"],
                    tbp["orient"],
                    head_pt,
                )
            except Exception:
                new_tag = DB.IndependentTag.Create(
                    doc,
                    view_dst.Id,
                    ref_target,
                    tbp["has_leader"],
                    DB.TagMode.TM_ADDBY_CATEGORY,
                    tbp["orient"],
                    head_pt,
                )
                if new_tag and tbp["tag_type_id"] != DB.ElementId.InvalidElementId:
                    new_tag.ChangeTypeId(tbp["tag_type_id"])

            if new_tag:
                try:
                    if tbp["has_leader"]:
                        new_tag.LeaderEndCondition = tbp["end_cond"]
                except Exception:
                    pass
                try:
                    new_tag.TagHeadPosition = head_pt
                except Exception:
                    pass
                if tbp["has_leader"] and tbp["has_elbow"]:
                    elbow_pt = front_pt + vr * (el_u + tbp["du_elbow"] - base_u0) + vu * (el_v + tbp["dv_elbow"] - base_v0)
                    try:
                        if hasattr(new_tag, "LeaderElbow"):
                            new_tag.LeaderElbow = elbow_pt
                        elif hasattr(new_tag, "GetTaggedReferences"):
                            trefs = new_tag.GetTaggedReferences()
                            if trefs and len(trefs) > 0:
                                new_tag.SetLeaderElbow(trefs[0], elbow_pt)
                    except Exception:
                        pass

            st.Commit()
            count += 1
        except Exception:
            if st.HasStarted():
                st.RollBack()

    return count


# ==============================================================================
# ENGINE 4: 2D NOTES, SYMBOLS & LINES CLONER WITH 9-ZONE BOUNDING BOX ANCHOR
# ==============================================================================

def _collect_geom_pts_2d(geom_elem, pts_list):
    if not geom_elem:
        return
    for g in geom_elem:
        if isinstance(g, DB.GeometryInstance):
            try:
                _collect_geom_pts_2d(g.GetInstanceGeometry(), pts_list)
            except Exception:
                pass
        elif isinstance(g, DB.Curve):
            try:
                pts_list.extend(list(g.Tessellate()))
            except Exception:
                pass
        elif isinstance(g, DB.PolyLine):
            try:
                pts_list.extend(list(g.GetCoordinates()))
            except Exception:
                pass
        elif isinstance(g, DB.Solid):
            try:
                for e in g.Edges:
                    c = e.AsCurve()
                    if c:
                        pts_list.extend(list(c.Tessellate()))
            except Exception:
                pass
        elif isinstance(g, DB.Point):
            try:
                pts_list.append(g.Coord)
            except Exception:
                pass


def _get_2d_element_uv_bounds(doc, el, view, vr, vu):
    """Computes exact rotation-invariant 2D (u0, u1, v0, v1) bounds in (vr, vu) coordinates
    for a 2D element or Detail Group without World-AABB diagonal bloat on angled panels.
    """
    if not el:
        return None
    if isinstance(el, DB.Group):
        us, vs = [], []
        try:
            for mid in el.GetMemberIds():
                m = doc.GetElement(mid)
                mb = _get_2d_element_uv_bounds(doc, m, view, vr, vu)
                if mb:
                    us.extend([mb[0], mb[1]])
                    vs.extend([mb[2], mb[3]])
        except Exception:
            pass
        if us and vs:
            return (min(us), max(us), min(vs), max(vs))

    if isinstance(el, DB.DetailCurve):
        try:
            gc = el.GeometryCurve
            if gc:
                pts = list(gc.Tessellate())
                if pts:
                    us = [p.DotProduct(vr) for p in pts]
                    vs = [p.DotProduct(vu) for p in pts]
                    return (min(us), max(us), min(vs), max(vs))
        except Exception:
            pass

    if isinstance(el, DB.FilledRegion):
        pts = []
        try:
            for loop in el.GetBoundaries():
                for bc in loop:
                    pts.extend(list(bc.Tessellate()))
        except Exception:
            pass
        if pts:
            us = [p.DotProduct(vr) for p in pts]
            vs = [p.DotProduct(vu) for p in pts]
            return (min(us), max(us), min(vs), max(vs))

    if isinstance(el, DB.TextNote):
        try:
            pt = getattr(el, "Coord", None)
            if pt:
                u = pt.DotProduct(vr)
                v = pt.DotProduct(vu)
                return (u, u, v, v)
        except Exception:
            pass

    if isinstance(el, DB.FamilyInstance):
        pts = []
        try:
            loc = getattr(el, "Location", None)
            if isinstance(loc, DB.LocationPoint) and loc.Point:
                pts.append(loc.Point)
            elif isinstance(loc, DB.LocationCurve) and loc.Curve:
                pts.extend(list(loc.Curve.Tessellate()))
            opt = DB.Options()
            opt.View = view
            opt.IncludeNonVisibleObjects = False
            _collect_geom_pts_2d(el.get_Geometry(opt), pts)
        except Exception:
            pass
        if pts:
            us = [p.DotProduct(vr) for p in pts]
            vs = [p.DotProduct(vu) for p in pts]
            return (min(us), max(us), min(vs), max(vs))

    try:
        bb = el.get_BoundingBox(view)
        if bb:
            corners = [
                DB.XYZ(bb.Min.X, bb.Min.Y, bb.Min.Z),
                DB.XYZ(bb.Max.X, bb.Max.Y, bb.Max.Z),
                DB.XYZ(bb.Min.X, bb.Max.Y, bb.Min.Z),
                DB.XYZ(bb.Max.X, bb.Min.Y, bb.Max.Z),
                DB.XYZ(bb.Min.X, bb.Min.Y, bb.Max.Z),
                DB.XYZ(bb.Max.X, bb.Max.Y, bb.Min.Z),
                DB.XYZ(bb.Min.X, bb.Max.Y, bb.Max.Z),
                DB.XYZ(bb.Max.X, bb.Min.Y, bb.Min.Z),
            ]
            us = [c.DotProduct(vr) for c in corners]
            vs = [c.DotProduct(vu) for c in corners]
            return (min(us), max(us), min(vs), max(vs))
    except Exception:
        pass
    return None


def _extract_first_line_angle(doc, el, vr, vu):
    """Finds an in-plane orientation angle in (vr, vu) for a 2D element (`DetailCurve`, `Group`, `FamilyInstance`, or `FilledRegion`)
    and returns `(member_idx, angle_rad)` where:
      - `member_idx == -1`: standalone `DetailCurve`
      - `member_idx >= 0`: `DetailCurve` member inside `DB.Group`
      - `member_idx == -2`: `DB.FamilyInstance` (`LocationCurve` or `HandOrientation`)
      - `member_idx == -3`: `DB.FilledRegion` (first boundary segment)
    """
    if isinstance(el, DB.DetailCurve):
        try:
            gc = el.GeometryCurve
            if isinstance(gc, DB.Line) and gc.Length >= 0.02:
                d = (gc.GetEndPoint(1) - gc.GetEndPoint(0)).Normalize()
                return (-1, math.atan2(d.DotProduct(vu), d.DotProduct(vr)))
        except Exception:
            pass
    elif isinstance(el, DB.Group):
        try:
            mids = list(el.GetMemberIds())
            for m_idx, mid in enumerate(mids):
                m = doc.GetElement(mid)
                if isinstance(m, DB.DetailCurve):
                    gc = m.GeometryCurve
                    if isinstance(gc, DB.Line) and gc.Length >= 0.02:
                        d = (gc.GetEndPoint(1) - gc.GetEndPoint(0)).Normalize()
                        return (m_idx, math.atan2(d.DotProduct(vu), d.DotProduct(vr)))
        except Exception:
            pass
    elif isinstance(el, DB.FamilyInstance):
        try:
            loc = getattr(el, "Location", None)
            if isinstance(loc, DB.LocationCurve) and isinstance(loc.Curve, DB.Line) and loc.Curve.Length >= 0.02:
                d = (loc.Curve.GetEndPoint(1) - loc.Curve.GetEndPoint(0)).Normalize()
                return (-2, math.atan2(d.DotProduct(vu), d.DotProduct(vr)))
            hand = getattr(el, "HandOrientation", None)
            if hand is not None and (abs(hand.DotProduct(vr)) + abs(hand.DotProduct(vu))) > 0.1:
                return (-2, math.atan2(hand.DotProduct(vu), hand.DotProduct(vr)))
        except Exception:
            pass
    elif isinstance(el, DB.FilledRegion):
        try:
            for loop in el.GetBoundaries():
                for bc in loop:
                    p0, p1 = bc.GetEndPoint(0), bc.GetEndPoint(1)
                    if p0.DistanceTo(p1) >= 0.01:
                        d = (p1 - p0).Normalize()
                        return (-3, math.atan2(d.DotProduct(vu), d.DotProduct(vr)))
        except Exception:
            pass
    return (None, None)


def clone_2d_elements_with_9zone_anchor(doc, view_src, ctx_src, view_dst, ctx_dst):
    if get_id_val(view_src.Id) == get_id_val(view_dst.Id):
        return 0

    src_vid_val = get_id_val(view_src.Id)
    # Identify any 2D helper DetailCurves referenced by a Diagonal Dimension in view_src so they are not copied as 2D clutter
    diag_helper_dc_ids = set()
    try:
        vr_s, vu_s = view_src.RightDirection, view_src.UpDirection
        for d_el in DB.FilteredElementCollector(doc, view_src.Id).OfCategory(DB.BuiltInCategory.OST_Dimensions).WhereElementIsNotElementType():
            if isinstance(d_el, (DB.SpotDimension, DB.AngularDimension)):
                continue
            crv_d = safe_getattr(d_el, "Curve", None)
            d_vec = safe_getattr(crv_d, "Direction", None) if crv_d else None
            if d_vec:
                du_d = abs(d_vec.DotProduct(vr_s))
                dv_d = abs(d_vec.DotProduct(vu_s))
                if du_d < 0.998 and dv_d < 0.998:
                    r_arr = safe_getattr(d_el, "References", None)
                    if r_arr:
                        for r_i in range(r_arr.Size):
                            ref_item = r_arr.get_Item(r_i)
                            ref_el = doc.GetElement(ref_item.ElementId)
                            if isinstance(ref_el, DB.DetailCurve):
                                diag_helper_dc_ids.add(get_id_val(ref_el.Id))
    except Exception:
        pass

    collector = DB.FilteredElementCollector(doc, view_src.Id).WhereElementIsNotElementType()
    ids_to_copy = []

    for el in collector:
        if isinstance(el, (DB.Dimension, DB.SpotDimension, DB.IndependentTag)):
            continue
        # Preserve 2D Detail Groups intact as a single Group element
        if isinstance(el, DB.Group):
            if get_id_val(el.OwnerViewId) == src_vid_val or getattr(el, "ViewSpecific", False):
                ids_to_copy.append(el.Id)
            continue
        # Skip individual members that belong to a Group so they are not duplicated or ungrouped
        try:
            gid = getattr(el, "GroupId", None)
            if gid and gid != DB.ElementId.InvalidElementId and get_id_val(gid) > 0:
                continue
        except Exception:
            pass

        if isinstance(el, DB.DetailCurve):
            # Skip microscopic helper lines (< 15mm) or corner helper lines referenced by diagonal dimensions
            if get_id_val(el.Id) in diag_helper_dc_ids:
                continue
            try:
                c = el.GeometryCurve
                if c and c.Length < 0.05:
                    continue
            except Exception:
                pass
            ids_to_copy.append(el.Id)
            continue
        if isinstance(el, (DB.TextNote, DB.FilledRegion)):
            ids_to_copy.append(el.Id)
            continue
        if isinstance(el, DB.FamilyInstance) and get_id_val(el.OwnerViewId) == src_vid_val:
            cat = el.Category
            if cat and get_id_val(cat.Id) in (
                int(DB.BuiltInCategory.OST_DetailComponents),
                int(DB.BuiltInCategory.OST_GenericAnnotation),
            ):
                ids_to_copy.append(el.Id)

    if not ids_to_copy:
        return 0

    vr_s = view_src.RightDirection
    vu_s = view_src.UpDirection
    vr_d = view_dst.RightDirection
    vu_d = view_dst.UpDirection
    vd_d = view_dst.ViewDirection

    src_bounds = []
    ref_line_idx = -1
    ref_member_idx = -1
    ref_ang_s = 0.0

    for idx, eid in enumerate(ids_to_copy):
        el = doc.GetElement(eid)
        if ref_line_idx < 0 and el is not None:
            m_idx, ang_s = _extract_first_line_angle(doc, el, vr_s, vu_s)
            if ang_s is not None:
                ref_line_idx = idx
                ref_member_idx = m_idx
                ref_ang_s = ang_s

        uv_b = _get_2d_element_uv_bounds(doc, el, view_src, vr_s, vu_s)
        if uv_b:
            u0, u1, v0, v1 = uv_b
        else:
            u0 = u1 = (ctx_src["min_u"] + ctx_src["max_u"]) * 0.5
            v0 = v1 = (ctx_src["min_v"] + ctx_src["max_v"]) * 0.5

        is_cg_symbol = False
        if isinstance(el, DB.FamilyInstance):
            fn_low = "{} {}".format(get_family_name(el), get_type_name(getattr(el, "Symbol", el))).lower()
            if "g central" in fn_low or "central panel" in fn_low:
                is_cg_symbol = True

        src_bounds.append({
            "u0": u0,
            "u1": u1,
            "v0": v0,
            "v1": v1,
            "u_mid": 0.5 * (u0 + u1),
            "v_mid": 0.5 * (v0 + v1),
            "is_cg": is_cg_symbol,
            "is_fam": isinstance(el, DB.FamilyInstance),
            "is_group": isinstance(el, DB.Group),
            "is_fill": isinstance(el, DB.FilledRegion),
            "is_text": isinstance(el, DB.TextNote),
        })

    src_center_u = (ctx_src["min_u"] + ctx_src["max_u"]) * 0.5
    src_center_v = (ctx_src["min_v"] + ctx_src["max_v"]) * 0.5
    dst_center_u = (ctx_dst["min_u"] + ctx_dst["max_u"]) * 0.5
    dst_center_v = (ctx_dst["min_v"] + ctx_dst["max_v"]) * 0.5

    # Build internal wall step/corbel face anchors (e.g. column corbel faces 38:SURFACE, 33:SURFACE)
    v_step_anchors = [(ctx_src["min_v"], ctx_dst["min_v"]), (ctx_src["max_v"], ctx_dst["max_v"])]
    wb_s = ctx_src.get("wall_bounds")
    wb_d = ctx_dst.get("wall_bounds")
    if wb_s and wb_d and wb_s.get("v_faces") and wb_d.get("v_faces"):
        d_v_by_suf = {f[4]: f[2] for f in wb_d["v_faces"] if len(f) >= 5 and f[4]}
        for f_s in wb_s["v_faces"]:
            if len(f_s) >= 5 and f_s[4] in d_v_by_suf:
                vs_val = f_s[2]
                vd_val = d_v_by_suf[f_s[4]]
                if (ctx_src["min_v"] + 0.05) < vs_val < (ctx_src["max_v"] - 0.05):
                    v_step_anchors.append((vs_val, vd_val))

    st = DB.SubTransaction(doc)
    try:
        st.Start()
        id_list = List[DB.ElementId](ids_to_copy)
        opts = DB.CopyPasteOptions()
        opts.SetDuplicateTypeNamesHandler(IgnoreDuplicateTypeNames())

        pasted_ids = DB.ElementTransformUtils.CopyElements(
            view_src, id_list, view_dst, DB.Transform.Identity, opts
        )
        if not pasted_ids or len(pasted_ids) == 0:
            st.RollBack()
            return 0

        pasted_list = list(pasted_ids)
        if len(pasted_list) != len(ids_to_copy):
            # Guard P0-4: Element count mismatch from CopyElements
            pass

        # Upgrade 2: 1-to-1 mapping (CopyElements guarantees exact index alignment when counts match)
        if len(pasted_list) == len(ids_to_copy):
            matched_src = {i: i for i in range(len(pasted_list))}
            src_to_dst = {i: i for i in range(len(pasted_list))}
        else:
            # Fallback for rare cases where CopyElements created different count of elements:
            src_sigs = []
            for s_idx, s_eid in enumerate(ids_to_copy):
                s_el = doc.GetElement(s_eid)
                s_cls = type(s_el).__name__ if s_el else ""
                s_tid = get_id_val(s_el.GetTypeId()) if s_el and hasattr(s_el, "GetTypeId") else -1
                s_cid = get_id_val(s_el.Category.Id) if s_el and s_el.Category else -1
                s_b = src_bounds[s_idx]
                s_txt = getattr(s_el, "Text", "").strip() if isinstance(s_el, DB.TextNote) else ""
                src_sigs.append({
                    "idx": s_idx, "eid": s_eid, "el": s_el,
                    "cls": s_cls, "type_id": s_tid, "cat_id": s_cid,
                    "text": s_txt,
                    "u_mid": s_b["u_mid"], "v_mid": s_b["v_mid"],
                    "span_u": s_b["u1"] - s_b["u0"], "span_v": s_b["v1"] - s_b["v0"]
                })

            matched_src = {}
            unmatched_src = set(range(len(ids_to_copy)))
            for d_idx, d_eid in enumerate(pasted_list):
                d_el = doc.GetElement(d_eid)
                d_cls = type(d_el).__name__ if d_el else ""
                d_tid = get_id_val(d_el.GetTypeId()) if d_el and hasattr(d_el, "GetTypeId") else -1
                d_cid = get_id_val(d_el.Category.Id) if d_el and d_el.Category else -1
                d_txt = getattr(d_el, "Text", "").strip() if isinstance(d_el, DB.TextNote) else ""

                cands = []
                if isinstance(d_el, DB.TextNote) and d_txt:
                    cands = [src_sigs[i] for i in unmatched_src if src_sigs[i]["text"] == d_txt]
                if not cands:
                    cands = [src_sigs[i] for i in unmatched_src if src_sigs[i]["cls"] == d_cls]
                if not cands:
                    cands = [src_sigs[i] for i in unmatched_src]

                if cands:
                    def _score(s):
                        sc = 0.0
                        if s["type_id"] == d_tid and d_tid != -1:
                            sc -= 30.0
                        if s["cat_id"] == d_cid and d_cid != -1:
                            sc -= 15.0
                        if s["text"] and s["text"] == d_txt:
                            sc -= 100.0
                        sc += abs(s["idx"] - d_idx) * 0.05
                        return sc
                    best = min(cands, key=_score)
                    matched_src[d_idx] = best["idx"]
                    unmatched_src.remove(best["idx"])
                else:
                    matched_src[d_idx] = d_idx if d_idx < len(ids_to_copy) else 0

            src_to_dst = {s_idx: d_idx for d_idx, s_idx in matched_src.items()}

        # 1. Detect and correct any in-plane rotation introduced by CopyElements (standalone curves, Groups, FamilyInstances, FilledRegions)
        delta_ang = 0.0
        if ref_line_idx >= 0:
            target_d_idx = src_to_dst.get(ref_line_idx, -1)
            if target_d_idx >= 0 and target_d_idx < len(pasted_list):
                try:
                    el_d = doc.GetElement(pasted_list[target_d_idx])
                    if ref_member_idx >= 0 and isinstance(el_d, DB.Group):
                        mids_d = list(el_d.GetMemberIds())
                        if ref_member_idx < len(mids_d):
                            el_d = doc.GetElement(mids_d[ref_member_idx])
                        gc_d = el_d.GeometryCurve if el_d else None
                        if isinstance(gc_d, DB.Line):
                            d_d = (gc_d.GetEndPoint(1) - gc_d.GetEndPoint(0)).Normalize()
                            ref_ang_d = math.atan2(d_d.DotProduct(vu_d), d_d.DotProduct(vr_d))
                            delta_ang = ref_ang_s - ref_ang_d
                    else:
                        _, ref_ang_d = _extract_first_line_angle(doc, el_d, vr_d, vu_d)
                        if ref_ang_d is not None:
                            delta_ang = ref_ang_s - ref_ang_d
                except Exception:
                    delta_ang = 0.0

        if abs(delta_ang) > 1e-4:
            try:
                rot_axis = DB.Line.CreateUnbound(view_dst.Origin, vd_d)
                DB.ElementTransformUtils.RotateElements(doc, pasted_ids, rot_axis, delta_ang)
            except Exception:
                pass

        # 2. Pre-read all destination 2D bounding boxes BEFORE moving any element (prevents endpoint-drag distortion)
        dst_coords = []
        for d_idx, new_eid in enumerate(pasted_list):
            new_el = doc.GetElement(new_eid)
            uv_d = _get_2d_element_uv_bounds(doc, new_el, view_dst, vr_d, vu_d)
            if uv_d:
                dst_coords.append(uv_d)
            else:
                dst_coords.append(None)

        # 3. Group touching/connected 2D elements into clusters so joined leader lines/rectangles move rigidly together
        n_items = len(pasted_list)
        visited = [False] * n_items
        clusters = []
        touch_tol = 0.15

        def _is_solo_anchor(d_idx):
            s_idx = matched_src.get(d_idx, d_idx)
            b = src_bounds[s_idx]
            return b["is_cg"] or b["is_fam"] or b["is_group"] or b["is_fill"] or b.get("is_text", False)

        for i in range(n_items):
            if visited[i]:
                continue
            visited[i] = True
            comp = [i]
            if not _is_solo_anchor(i):
                queue = [i]
                while queue:
                    cur = queue.pop(0)
                    s_cur = matched_src.get(cur, cur)
                    b_cur = src_bounds[s_cur]
                    for j in range(n_items):
                        if visited[j] or _is_solo_anchor(j):
                            continue
                        s_j = matched_src.get(j, j)
                        b_j = src_bounds[s_j]
                        if (
                            b_j["u0"] <= b_cur["u1"] + touch_tol
                            and b_j["u1"] >= b_cur["u0"] - touch_tol
                            and b_j["v0"] <= b_cur["v1"] + touch_tol
                            and b_j["v1"] >= b_cur["v0"] - touch_tol
                        ):
                            visited[j] = True
                            comp.append(j)
                            queue.append(j)
            clusters.append(comp)

        cg_3d_dst = None
        for comp in clusters:
            valid_comp = [i for i in comp if dst_coords[i] is not None]
            if not valid_comp:
                continue

            u_s = 0.5 * (min(src_bounds[matched_src.get(i, i)]["u0"] for i in valid_comp) + max(src_bounds[matched_src.get(i, i)]["u1"] for i in valid_comp))
            v_s = 0.5 * (min(src_bounds[matched_src.get(i, i)]["v0"] for i in valid_comp) + max(src_bounds[matched_src.get(i, i)]["v1"] for i in valid_comp))

            cur_u = 0.5 * (min(dst_coords[i][0] for i in valid_comp) + max(dst_coords[i][1] for i in valid_comp))
            cur_v = 0.5 * (min(dst_coords[i][2] for i in valid_comp) + max(dst_coords[i][3] for i in valid_comp))

            s_idx_0 = matched_src.get(valid_comp[0], valid_comp[0])
            if len(valid_comp) == 1 and src_bounds[s_idx_0]["is_cg"] and ctx_dst.get("wall"):
                if cg_3d_dst is None:
                    cg_3d_dst = get_element_cg(ctx_dst["wall"], view_dst)
                target_u = cg_3d_dst.DotProduct(vr_d)
                target_v = cg_3d_dst.DotProduct(vu_d)
            else:
                if u_s <= ctx_src["min_u"] + ctx_src["span_u"] * 0.25:
                    target_u = ctx_dst["min_u"] + (u_s - ctx_src["min_u"])
                elif u_s >= ctx_src["max_u"] - ctx_src["span_u"] * 0.25:
                    target_u = ctx_dst["max_u"] + (u_s - ctx_src["max_u"])
                else:
                    target_u = dst_center_u + (u_s - src_center_u)

                if len(v_step_anchors) > 2:
                    best_vs, best_vd = min(v_step_anchors, key=lambda pair: abs(v_s - pair[0]))
                    target_v = best_vd + (v_s - best_vs)
                elif v_s >= ctx_src["max_v"] - ctx_src["span_v"] * 0.25:
                    target_v = ctx_dst["max_v"] + (v_s - ctx_src["max_v"])
                elif v_s <= ctx_src["min_v"] + ctx_src["span_v"] * 0.25:
                    target_v = ctx_dst["min_v"] + (v_s - ctx_src["min_v"])
                else:
                    target_v = dst_center_v + (v_s - src_center_v)

            move_vec = vr_d * (target_u - cur_u) + vu_d * (target_v - cur_v)
            if move_vec.GetLength() > 0.005:
                try:
                    comp_ids = List[DB.ElementId]([pasted_list[i] for i in valid_comp])
                    DB.ElementTransformUtils.MoveElements(doc, comp_ids, move_vec)
                except Exception:
                    pass

        st.Commit()
        return len(pasted_list)
    except Exception as ex_2d:
        if st.HasStarted():
            st.RollBack()
        log(u"    ❌ Lỗi trong clone_2d_elements_with_9zone_anchor: {}".format(ex_2d), level="ERROR")
        raise


# ==============================================================================
# ENGINE 5: AUTO SHEET & VIEW GENERATOR FOR ASSEMBLIES WITHOUT VIEWS
# ==============================================================================

def _get_wall_curve_length(w):
    try:
        loc = w.Location
        if isinstance(loc, DB.LocationCurve) and loc.Curve:
            return loc.Curve.Length
    except Exception:
        pass
    return 0.0


def _flip_single_view_180(doc, v_d, wall_hint=None):
    """Rotates a ViewSection `v_d` by 180 degrees around the vertical Z axis passing through the host wall's center."""
    if not v_d:
        return False
    viewer_el = _find_viewer_element_for_view(doc, v_d)
    if not viewer_el:
        return False
    w_center = None
    try:
        w = wall_hint
        if w is None:
            ctx_tmp = build_view_panel_context(doc, v_d)
            if ctx_tmp:
                w = ctx_tmp.get("wall")
        if w is not None:
            bb_w = w.get_BoundingBox(None)
            if bb_w:
                w_center = 0.5 * (bb_w.Min + bb_w.Max)
    except Exception:
        w_center = None
    if w_center is None:
        w_center = getattr(v_d, "Origin", DB.XYZ.Zero)

    try:
        DB.ElementTransformUtils.RotateElement(
            doc, viewer_el.Id, DB.Line.CreateUnbound(w_center, DB.XYZ.BasisZ), math.pi
        )
        doc.Regenerate()
        return True
    except Exception:
        return False


def get_asm_wall_and_frame(doc, asm, flip_orientation=False):
    """Extracts the primary Wall of `asm` and constructs its 3D orthonormal Wall Frame (wx, wy, wz)
    along with all 3D solid boundary vertices of the wall.
    Uses Smart AS-CAST Face Detection on the Assembly's embedded accessories (Cast-in Plates CP1,
    Bracing Props, Strongbacks, Recesses, Dowel Tubes, Ferrules) so `wy` always points outward from
    the true AS-CAST face even if `wall.Orientation` was flipped during modeling.
    When `flip_orientation=True`, explicitly inverts `wy` and `wx` by 180 degrees.
    """
    if not asm:
        return None
    walls = []
    members = []
    try:
        for mid in asm.GetMemberIds():
            el = doc.GetElement(mid)
            if isinstance(el, DB.Wall):
                walls.append(el)
            elif isinstance(el, DB.FamilyInstance):
                members.append(el)
    except Exception:
        pass
    if not walls:
        return None

    wall = max(walls, key=_get_wall_curve_length)

    try:
        n0 = wall.Orientation.Normalize()
    except Exception:
        n0 = DB.XYZ(0.0, 1.0, 0.0)
    wz = DB.XYZ.BasisZ

    pts = []
    try:
        opt = DB.Options()
        geom = wall.get_Geometry(opt)
        if geom:
            for obj in geom:
                if isinstance(obj, DB.Solid) and obj.Edges.Size > 0:
                    for e in obj.Edges:
                        c = e.AsCurve()
                        if c:
                            pts.append(c.GetEndPoint(0))
                            pts.append(c.GetEndPoint(1))
    except Exception:
        pass
    if not pts:
        bb = wall.get_BoundingBox(None)
        pts = [bb.Min, bb.Max] if bb else [DB.XYZ.Zero]

    # Smart AS-CAST Face Detection: score which side (+n0 vs -n0) holds the surface accessories
    wy = (-n0).Normalize()
    try:
        ds = [p.DotProduct(n0) for p in pts]
        w_mid_d = 0.5 * (min(ds) + max(ds))
        w_half_t = max(0.5 * (max(ds) - min(ds)), 0.1)

        score_n = 0.0
        tier1_keys = ("bracing", "prop", "strongback", "cast in plate", "cp1", "cip", "recess")
        tier2_keys = ("dowel", "ferrule")

        for m in members:
            c_pt = None
            try:
                loc = getattr(m, "Location", None)
                if isinstance(loc, DB.LocationPoint) and loc.Point:
                    c_pt = loc.Point
            except Exception:
                c_pt = None
            if c_pt is None:
                bb_m = m.get_BoundingBox(None)
                if bb_m:
                    c_pt = 0.5 * (bb_m.Min + bb_m.Max)
            if c_pt is None:
                continue

            rel_d = (c_pt.DotProduct(n0) - w_mid_d) / w_half_t
            tz_dot = 0.0
            try:
                tz = m.GetTransform().BasisZ
                if tz and tz.GetLength() > 1e-6:
                    tz_dot = tz.Normalize().DotProduct(n0)
            except Exception:
                tz_dot = 0.0

            if abs(rel_d) < 0.08 and abs(tz_dot) < 0.85:
                continue

            fn_raw = "{} {}".format(get_family_name(m), get_type_name(getattr(m, "Symbol", m))).lower()
            sgn = (1.0 if rel_d > 0 else -1.0) if abs(rel_d) >= 0.08 else (1.0 if tz_dot > 0 else -1.0)
            weight_mag = max(abs(rel_d), abs(tz_dot))
            if any(k in fn_raw for k in tier1_keys):
                score_n += 5.0 * min(weight_mag, 5.0) * sgn
            elif any(k in fn_raw for k in tier2_keys):
                score_n += 1.0 * sgn

        if abs(score_n) > 0:
            wy = n0 if score_n > 0 else (-n0)
    except Exception:
        wy = (-n0).Normalize()

    if flip_orientation:
        wy = (-wy).Normalize()

    wx = wz.CrossProduct(wy)
    if wx.GetLength() < 1e-6:
        wx = DB.XYZ.BasisX
    else:
        wx = wx.Normalize()

    return {"wall": wall, "wx": wx, "wy": wy, "wz": wz, "pts": pts}


def _get_wall_bounds_in_basis(pts, r, u, v):
    us = [p.DotProduct(r) for p in pts]
    vs = [p.DotProduct(u) for p in pts]
    ds = [p.DotProduct(v) for p in pts]
    return {
        "min_u": min(us), "max_u": max(us), "span_u": max(us) - min(us),
        "min_v": min(vs), "max_v": max(vs), "span_v": max(vs) - min(vs),
        "min_d": min(ds), "max_d": max(ds), "span_d": max(ds) - min(ds),
    }


def _map_1d_interval(c0_s, c1_s, min_s, max_s, min_d, max_d):
    """Maps a 1D crop interval [c0_s, c1_s] from source panel bounds [min_s, max_s] to target [min_d, max_d].
    - Full-span views (W >= 70% of span): preserves exact left/bottom and right/top margins outside the panel.
    - Partial/zoomed detail views (W < 70% of span, e.g. 1:10 Section B): preserves exact crop width W
      and anchors to the corresponding panel edge (min, max, or center).
    """
    span_s = max(max_s - min_s, 1e-6)
    span_d = max(max_d - min_d, 1e-6)
    w_s = c1_s - c0_s
    mid_s = 0.5 * (c0_s + c1_s)
    if w_s >= 0.70 * span_s:
        return min_d + (c0_s - min_s), max_d + (c1_s - max_s)
    if mid_s <= min_s + 0.30 * span_s:
        mid_d = min_d + (mid_s - min_s)
    elif mid_s >= max_s - 0.30 * span_s:
        mid_d = max_d + (mid_s - max_s)
    else:
        mid_d = min_d + ((mid_s - min_s) / span_s) * span_d
    return mid_d - 0.5 * w_s, mid_d + 0.5 * w_s


def _map_1d_point(val_s, min_s, max_s, min_d, max_d):
    span_s = max(max_s - min_s, 1e-6)
    span_d = max(max_d - min_d, 1e-6)
    if val_s <= min_s + 0.30 * span_s:
        return min_d + (val_s - min_s)
    elif val_s >= max_s - 0.30 * span_s:
        return max_d + (val_s - max_s)
    return min_d + ((val_s - min_s) / span_s) * span_d


def _find_viewer_element_for_view(doc, view):
    if not view:
        return None
    cand = doc.GetElement(DB.ElementId(get_id_val(view.Id) - 1))
    if cand and cand.Category and get_id_val(cand.Category.Id) == int(DB.BuiltInCategory.OST_Viewers):
        return cand
    vname = view.Name or ""
    for el in DB.FilteredElementCollector(doc).OfCategory(DB.BuiltInCategory.OST_Viewers).WhereElementIsNotElementType().ToElements():
        if (el.Name or "") == vname:
            return el
    return None


def _align_assembly_view_to_template_wall_frame(doc, v_s, f_src, v_d, f_dst):
    """Aligns `v_d`'s 3D orientation (RightDirection, UpDirection, ViewDirection), cut plane Origin,
    FarClipOffset, and 2D CropBox to match `v_s` relative to each Assembly's 3D Wall Frame.
    """
    if not v_s or not v_d or not f_src or not f_dst:
        return

    vr_s, vu_s, vd_s = v_s.RightDirection, v_s.UpDirection, v_s.ViewDirection
    rx, ry, rz = vr_s.DotProduct(f_src["wx"]), vr_s.DotProduct(f_src["wy"]), vr_s.DotProduct(f_src["wz"])
    ux, uy, uz = vu_s.DotProduct(f_src["wx"]), vu_s.DotProduct(f_src["wy"]), vu_s.DotProduct(f_src["wz"])
    vx, vy, vz = vd_s.DotProduct(f_src["wx"]), vd_s.DotProduct(f_src["wy"]), vd_s.DotProduct(f_src["wz"])

    vr_d_target = (f_dst["wx"] * rx + f_dst["wy"] * ry + f_dst["wz"] * rz).Normalize()
    vu_d_target = (f_dst["wx"] * ux + f_dst["wy"] * uy + f_dst["wz"] * uz).Normalize()
    vd_d_target = (f_dst["wx"] * vx + f_dst["wy"] * vy + f_dst["wz"] * vz).Normalize()

    if v_s.GetTypeId() != DB.ElementId.InvalidElementId and v_d.GetTypeId() != v_s.GetTypeId():
        try:
            v_d.ChangeTypeId(v_s.GetTypeId())
        except Exception:
            pass

    viewer_el = _find_viewer_element_for_view(doc, v_d)
    if viewer_el:
        try:
            if abs(vd_d_target.Z) > 0.85:
                cur_r = v_d.RightDirection
                ang = math.atan2(vr_d_target.Y, vr_d_target.X) - math.atan2(cur_r.Y, cur_r.X)
            else:
                cur_v = v_d.ViewDirection
                ang = math.atan2(vd_d_target.Y, vd_d_target.X) - math.atan2(cur_v.Y, cur_v.X)
            if abs(ang) > 1e-5:
                DB.ElementTransformUtils.RotateElement(
                    doc, viewer_el.Id, DB.Line.CreateUnbound(v_d.Origin, DB.XYZ.BasisZ), ang
                )
                doc.Regenerate()
        except Exception:
            pass

    vr_d, vu_d, vd_d = v_d.RightDirection, v_d.UpDirection, v_d.ViewDirection
    wb_s = _get_wall_bounds_in_basis(f_src["pts"], vr_s, vu_s, vd_s)
    wb_d = _get_wall_bounds_in_basis(f_dst["pts"], vr_d, vu_d, vd_d)

    cb_s = v_s.CropBox
    tr_s = cb_s.Transform
    u0_s = tr_s.Origin.DotProduct(vr_s)
    v0_s = tr_s.Origin.DotProduct(vu_s)
    d0_s = v_s.Origin.DotProduct(vd_s)

    crop_u0_s, crop_u1_s = u0_s + cb_s.Min.X, u0_s + cb_s.Max.X
    crop_v0_s, crop_v1_s = v0_s + cb_s.Min.Y, v0_s + cb_s.Max.Y

    crop_u0_d, crop_u1_d = _map_1d_interval(
        crop_u0_s, crop_u1_s, wb_s["min_u"], wb_s["max_u"], wb_d["min_u"], wb_d["max_u"]
    )
    crop_v0_d, crop_v1_d = _map_1d_interval(
        crop_v0_s, crop_v1_s, wb_s["min_v"], wb_s["max_v"], wb_d["min_v"], wb_d["max_v"]
    )
    d0_d_target = _map_1d_point(d0_s, wb_s["min_d"], wb_s["max_d"], wb_d["min_d"], wb_d["max_d"])
    u0_d_target = _map_1d_point(u0_s, wb_s["min_u"], wb_s["max_u"], wb_d["min_u"], wb_d["max_u"])
    v0_d_target = _map_1d_point(v0_s, wb_s["min_v"], wb_s["max_v"], wb_d["min_v"], wb_d["max_v"])

    if viewer_el:
        try:
            cur_u0 = v_d.Origin.DotProduct(vr_d)
            cur_v0 = v_d.Origin.DotProduct(vu_d)
            cur_d0 = v_d.Origin.DotProduct(vd_d)
            shift = (
                vr_d * (u0_d_target - cur_u0)
                + vu_d * (v0_d_target - cur_v0)
                + vd_d * (d0_d_target - cur_d0)
            )
            if shift.GetLength() > 1e-4:
                DB.ElementTransformUtils.MoveElement(doc, viewer_el.Id, shift)
                doc.Regenerate()
        except Exception:
            pass

    for bip in (DB.BuiltInParameter.VIEWER_BOUND_FAR_CLIPPING, DB.BuiltInParameter.VIEWER_BOUND_OFFSET_FAR):
        try:
            ps = v_s.get_Parameter(bip)
            pd = v_d.get_Parameter(bip)
            if ps and pd and not pd.IsReadOnly:
                if ps.StorageType == DB.StorageType.Integer:
                    pd.Set(ps.AsInteger())
                elif ps.StorageType == DB.StorageType.Double:
                    pd.Set(ps.AsDouble())
        except Exception:
            pass

    try:
        cb_d = v_d.CropBox
        tr_d = cb_d.Transform
        u0_d = tr_d.Origin.DotProduct(vr_d)
        v0_d = tr_d.Origin.DotProduct(vu_d)
        if (crop_u1_d - crop_u0_d) > 0.1 and (crop_v1_d - crop_v0_d) > 0.1:
            new_cb = DB.BoundingBoxXYZ()
            new_cb.Transform = tr_d
            new_cb.Min = DB.XYZ(crop_u0_d - u0_d, crop_v0_d - v0_d, cb_s.Min.Z)
            new_cb.Max = DB.XYZ(crop_u1_d - u0_d, crop_v1_d - v0_d, cb_s.Max.Z)
            v_d.CropBox = new_cb
        v_d.CropBoxActive = v_s.CropBoxActive
        v_d.CropBoxVisible = v_s.CropBoxVisible
    except Exception:
        pass


def synthesize_assembly_detail_view(doc, v_s, f_src, asm_dst, f_dst, src_asm_name, dst_asm_name):
    """Creates a brand-new Assembly ViewSection for `asm_dst` and transforms its 3D Wall Frame,
    cut plane Origin, FarClipOffset, CropBox, and View Name to match `v_s` 100%.
    """
    vr_s, vu_s, vd_s = v_s.RightDirection, v_s.UpDirection, v_s.ViewDirection
    if f_src and f_dst:
        vx = vd_s.DotProduct(f_src["wx"])
        vy = vd_s.DotProduct(f_src["wy"])
        vz = vd_s.DotProduct(f_src["wz"])
        vd_d_target = (f_dst["wx"] * vx + f_dst["wy"] * vy + f_dst["wz"] * vz).Normalize()
    else:
        vd_d_target = vd_s

    if abs(vd_d_target.Z) > 0.85:
        orient = (
            DB.AssemblyDetailViewOrientation.ElevationBottom
            if vd_d_target.Z < 0
            else DB.AssemblyDetailViewOrientation.HorizontalDetail
        )
    else:
        orient = DB.AssemblyDetailViewOrientation.ElevationFront

    v_d = DB.AssemblyViewUtils.CreateDetailSection(doc, asm_dst.Id, orient)
    doc.Regenerate()

    _align_assembly_view_to_template_wall_frame(doc, v_s, f_src, v_d, f_dst)
    doc.Regenerate()

    src_vname = v_s.Name or ""
    if src_asm_name and src_asm_name in src_vname:
        target_vname = src_vname.replace(src_asm_name, dst_asm_name)
    elif " - " in src_vname:
        target_vname = "{} - {}".format(src_vname.split(" - ")[0].strip(), dst_asm_name)
    else:
        target_vname = "{} - {}".format(src_vname, dst_asm_name)

    for suf in ["", "_1", "_2", "_3", "_4"]:
        try:
            v_d.Name = target_vname + suf
            break
        except Exception:
            pass

    return v_d


def _sync_view_and_viewport_properties(doc, v_src, vp_src, v_dst, vp_dst, f_src=None, f_dst=None, src_asm_name="", dst_asm_name=""):
    """Syncs View Template, Scale, Section Coarser Scale (so section markers appear on Plan),
    Title on Sheet, 3D Wall-Frame Alignment & 2D CropBox margins, Viewport Type, Label & BoxCenter.
    """
    if not v_src or not v_dst:
        return

    is_same_view = (get_id_val(v_src.Id) == get_id_val(v_dst.Id))

    if not is_same_view:
        # 1. View Template & Scale
        try:
            if v_src.ViewTemplateId != DB.ElementId.InvalidElementId:
                v_dst.ViewTemplateId = v_src.ViewTemplateId
            else:
                v_dst.Scale = v_src.Scale
        except Exception:
            pass

        # 2. Hide at scales coarser than (SECTION_COARSER_SCALE_PULLDOWN_METRIC)
        try:
            p_cs_src = v_src.get_Parameter(DB.BuiltInParameter.SECTION_COARSER_SCALE_PULLDOWN_METRIC)
            p_cs_dst = v_dst.get_Parameter(DB.BuiltInParameter.SECTION_COARSER_SCALE_PULLDOWN_METRIC)
            if p_cs_src and p_cs_dst and not p_cs_dst.IsReadOnly:
                target_scale_val = max(p_cs_src.AsInteger(), 50)
                p_cs_dst.Set(target_scale_val)
        except Exception:
            pass

        # 3. Title on Sheet (VIEW_DESCRIPTION) - P0-5a: replace source panel code with target panel code
        try:
            p_desc_s = v_src.get_Parameter(DB.BuiltInParameter.VIEW_DESCRIPTION)
            p_desc_d = v_dst.get_Parameter(DB.BuiltInParameter.VIEW_DESCRIPTION)
            if p_desc_s and p_desc_d and not p_desc_d.IsReadOnly:
                desc_val = p_desc_s.AsString()
                if desc_val:
                    if src_asm_name and dst_asm_name and src_asm_name in desc_val:
                        desc_val = desc_val.replace(src_asm_name, dst_asm_name)
                    p_desc_d.Set(desc_val)
        except Exception:
            pass

        # 4. Sync 3D Wall-Frame Orientation, Cut Plane & 2D CropBox
        if v_src.ViewType not in (DB.ViewType.ThreeD, DB.ViewType.Schedule, DB.ViewType.DrawingSheet, DB.ViewType.Legend):
            if f_src and f_dst:
                _align_assembly_view_to_template_wall_frame(doc, v_src, f_src, v_dst, f_dst)
            else:
                try:
                    v_dst.CropBoxActive = v_src.CropBoxActive
                    v_dst.CropBoxVisible = v_src.CropBoxVisible
                    ctx_s = build_view_panel_context(doc, v_src)
                    ctx_d = build_view_panel_context(doc, v_dst)
                    if ctx_s and ctx_d:
                        cb_s = v_src.CropBox
                        cb_d = v_dst.CropBox
                        tr_s = cb_s.Transform
                        tr_d = cb_d.Transform
                        vr_s, vu_s = v_src.RightDirection, v_src.UpDirection
                        vr_d, vu_d = v_dst.RightDirection, v_dst.UpDirection

                        u0_s = tr_s.Origin.DotProduct(vr_s)
                        v0_s = tr_s.Origin.DotProduct(vu_s)
                        u0_d = tr_d.Origin.DotProduct(vr_d)
                        v0_d = tr_d.Origin.DotProduct(vu_d)

                        crop_u0_d, crop_u1_d = _map_1d_interval(
                            u0_s + cb_s.Min.X, u0_s + cb_s.Max.X,
                            ctx_s["min_u"], ctx_s["max_u"], ctx_d["min_u"], ctx_d["max_u"]
                        )
                        crop_v0_d, crop_v1_d = _map_1d_interval(
                            v0_s + cb_s.Min.Y, v0_s + cb_s.Max.Y,
                            ctx_s["min_v"], ctx_s["max_v"], ctx_d["min_v"], ctx_d["max_v"]
                        )

                        if (crop_u1_d - crop_u0_d) > 0.1 and (crop_v1_d - crop_v0_d) > 0.1:
                            new_cb = DB.BoundingBoxXYZ()
                            new_cb.Transform = tr_d
                            new_cb.Min = DB.XYZ(crop_u0_d - u0_d, crop_v0_d - v0_d, cb_s.Min.Z)
                            new_cb.Max = DB.XYZ(crop_u1_d - u0_d, crop_v1_d - v0_d, cb_s.Max.Z)
                            v_dst.CropBox = new_cb
                except Exception:
                    pass

    # 5. Sync Viewport Type, BoxCenter & Label Offset/Length
    if vp_src and vp_dst:
        try:
            if vp_dst.GetTypeId() != vp_src.GetTypeId():
                vp_dst.ChangeTypeId(vp_src.GetTypeId())
        except Exception:
            pass
        try:
            doc.Regenerate()
            vp_dst.SetBoxCenter(vp_src.GetBoxCenter())
        except Exception:
            pass
        try:
            if hasattr(vp_src, "LabelOffset") and hasattr(vp_dst, "LabelOffset"):
                vp_dst.LabelOffset = vp_src.LabelOffset
            if hasattr(vp_src, "LabelLineLength") and hasattr(vp_dst, "LabelLineLength"):
                vp_dst.LabelLineLength = vp_src.LabelLineLength
        except Exception:
            pass


def _sync_sheet_titleblocks(doc, sheet_src, sheet_dst):
    """Copies non-readonly TitleBlock instance flags/parameters (e.g. FOR APPROVAL, 15 MPa, ALL FACE VISIBLE)
    from `sheet_src` to `sheet_dst`, preserving `sheet_dst`'s own Sheet Number and Sheet Name.
    """
    try:
        tb_src = (
            DB.FilteredElementCollector(doc, sheet_src.Id)
            .OfCategory(DB.BuiltInCategory.OST_TitleBlocks)
            .WhereElementIsNotElementType()
            .FirstElement()
        )
        tb_dst = (
            DB.FilteredElementCollector(doc, sheet_dst.Id)
            .OfCategory(DB.BuiltInCategory.OST_TitleBlocks)
            .WhereElementIsNotElementType()
            .FirstElement()
        )
        if not tb_src or not tb_dst:
            return
        skip_names = {"sheet number", "sheet name", "assembly name", "mark"}
        for p_s in tb_src.Parameters:
            try:
                if p_s.IsReadOnly:
                    continue
                pname = p_s.Definition.Name
                if pname.strip().lower() in skip_names:
                    continue
                p_d = tb_dst.LookupParameter(pname)
                if not p_d or p_d.IsReadOnly or p_d.StorageType != p_s.StorageType:
                    continue
                if p_s.StorageType == DB.StorageType.Integer:
                    p_d.Set(p_s.AsInteger())
                elif p_s.StorageType == DB.StorageType.Double:
                    p_d.Set(p_s.AsDouble())
                elif p_s.StorageType == DB.StorageType.String:
                    val = p_s.AsString()
                    if val is not None:
                        p_d.Set(val)
            except Exception:
                pass
    except Exception:
        pass


def _sync_sheet_schedules(doc, sheet_src, sheet_dst, target_asm):
    """Creates or syncs all ScheduleSheetInstances (Part List, Wall Schedule, etc.) from `sheet_src` onto `sheet_dst`,
    including Schedule ViewName (Name), Header Title, View Templates, Column Widths, and exact Sheet Coordinates.
    """
    if not sheet_src or not sheet_dst:
        return

    asm_src = _get_sheet_assembly(doc, sheet_src)
    asm_dst = target_asm or _get_sheet_assembly(doc, sheet_dst)
    src_asm_name = get_assembly_type_name(asm_src) if asm_src else (sheet_src.SheetNumber or "").strip()
    dst_asm_name = get_assembly_type_name(asm_dst) if asm_dst else (sheet_dst.SheetNumber or "").strip()
    asm_dst_id_val = get_id_val(asm_dst.Id) if asm_dst else -1

    existing_ssi_dst = [
        ssi for ssi in DB.FilteredElementCollector(doc, sheet_dst.Id).OfClass(DB.ScheduleSheetInstance).ToElements()
        if not getattr(ssi, "IsTitleblockRevisionSchedule", False)
    ]
    existing_sched_by_cat = {}
    placed_sched_ids = set()
    for ssi_d in existing_ssi_dst:
        sch_d = doc.GetElement(ssi_d.ScheduleId)
        if sch_d and isinstance(sch_d, DB.ViewSchedule):
            cid = get_id_val(sch_d.Definition.CategoryId) if sch_d.Definition else -1
            existing_sched_by_cat[cid] = (ssi_d, sch_d)
            placed_sched_ids.add(get_id_val(sch_d.Id))

    unplaced_asm_scheds_by_cat = {}
    all_asm_dst_scheds = []
    if asm_dst_id_val > 0:
        for sch in DB.FilteredElementCollector(doc).OfClass(DB.ViewSchedule).WhereElementIsNotElementType().ToElements():
            if getattr(sch, "IsTitleblockRevisionSchedule", False) or getattr(sch, "IsInternalKeynoteSchedule", False):
                continue
            p_asm = sch.get_Parameter(DB.BuiltInParameter.VIEW_ASSOCIATED_ASSEMBLY_INSTANCE_ID)
            if p_asm and get_id_val(p_asm.AsElementId()) == asm_dst_id_val:
                all_asm_dst_scheds.append(sch)
                if get_id_val(sch.Id) not in placed_sched_ids:
                    cid = get_id_val(sch.Definition.CategoryId) if sch.Definition else -1
                    if cid not in unplaced_asm_scheds_by_cat:
                        unplaced_asm_scheds_by_cat[cid] = sch

    ssi_list_src = [
        ssi for ssi in DB.FilteredElementCollector(doc, sheet_src.Id).OfClass(DB.ScheduleSheetInstance).ToElements()
        if not getattr(ssi, "IsTitleblockRevisionSchedule", False)
    ]

    for ssi_src in ssi_list_src:
        sched_src = doc.GetElement(ssi_src.ScheduleId)
        if not sched_src or not isinstance(sched_src, DB.ViewSchedule):
            continue

        cat_id = sched_src.Definition.CategoryId if sched_src.Definition else DB.ElementId.InvalidElementId
        cid_val = get_id_val(cat_id)
        p_asm_s = sched_src.get_Parameter(DB.BuiltInParameter.VIEW_ASSOCIATED_ASSEMBLY_INSTANCE_ID)
        is_asm_sched = p_asm_s and p_asm_s.AsElementId() != DB.ElementId.InvalidElementId

        ssi_dst = None
        sched_dst = None
        if cid_val in existing_sched_by_cat:
            ssi_dst, sched_dst = existing_sched_by_cat[cid_val]
            try:
                ssi_dst.Point = ssi_src.Point
            except Exception:
                pass
        elif is_asm_sched and cid_val in unplaced_asm_scheds_by_cat:
            sched_dst = unplaced_asm_scheds_by_cat.pop(cid_val)
            try:
                ssi_dst = DB.ScheduleSheetInstance.Create(doc, sheet_dst.Id, sched_dst.Id, ssi_src.Point)
            except Exception:
                ssi_dst = None
        elif asm_dst:
            try:
                if is_asm_sched:
                    sname_low = (sched_src.Name or "").lower()
                    if "material" in sname_low or "takeoff" in sname_low:
                        sched_dst = DB.AssemblyViewUtils.CreateMaterialTakeoff(doc, asm_dst.Id)
                    elif cat_id == DB.ElementId.InvalidElementId or "part list" in sname_low:
                        sched_dst = DB.AssemblyViewUtils.CreatePartList(doc, asm_dst.Id)
                    else:
                        sched_dst = DB.AssemblyViewUtils.CreateSingleCategorySchedule(doc, asm_dst.Id, cat_id)
                else:
                    sched_dst = sched_src

                if sched_dst:
                    ssi_dst = DB.ScheduleSheetInstance.Create(doc, sheet_dst.Id, sched_dst.Id, ssi_src.Point)
            except Exception:
                sched_dst = None

        if sched_dst and get_id_val(sched_dst.Id) != get_id_val(sched_src.Id):
            # 1. Sync View Template
            if sched_src.ViewTemplateId != DB.ElementId.InvalidElementId:
                try:
                    sched_dst.ViewTemplateId = sched_src.ViewTemplateId
                except Exception:
                    pass

            # 2. Sync Schedule ViewName (sched_dst.Name)
            raw_sname = (sched_src.Name or "").strip()
            if raw_sname:
                if src_asm_name and dst_asm_name and src_asm_name.lower() in raw_sname.lower():
                    target_sname = re.sub(re.escape(src_asm_name), dst_asm_name, raw_sname, flags=re.IGNORECASE)
                else:
                    target_sname = raw_sname

                if (sched_dst.Name or "").strip() != target_sname:
                    # Free up target_sname if another unplaced schedule of the same assembly is squatting on it
                    for other_sch in all_asm_dst_scheds:
                        if get_id_val(other_sch.Id) != get_id_val(sched_dst.Id):
                            if (other_sch.Name or "").strip().lower() == target_sname.lower():
                                try:
                                    other_sch.Name = "{}_unused_{}".format(target_sname, get_id_val(other_sch.Id))
                                except Exception:
                                    pass

                    renamed = False
                    try:
                        sched_dst.Name = target_sname
                        renamed = True
                    except Exception:
                        pass

                    if not renamed and dst_asm_name and dst_asm_name.lower() not in target_sname.lower():
                        try:
                            sched_dst.Name = "{} - {}".format(target_sname, dst_asm_name)
                            renamed = True
                        except Exception:
                            pass

                    if not renamed:
                        for suf in range(1, 50):
                            try:
                                sched_dst.Name = "{}_{}".format(target_sname, suf)
                                break
                            except Exception:
                                pass

            # 3. Sync Title on Sheet (VIEW_DESCRIPTION)
            try:
                p_desc_s = sched_src.get_Parameter(DB.BuiltInParameter.VIEW_DESCRIPTION)
                p_desc_d = sched_dst.get_Parameter(DB.BuiltInParameter.VIEW_DESCRIPTION)
                if p_desc_s and p_desc_d and not p_desc_d.IsReadOnly:
                    desc_val = p_desc_s.AsString()
                    if desc_val is not None:
                        if src_asm_name and dst_asm_name and src_asm_name.lower() in desc_val.lower():
                            desc_val = re.sub(re.escape(src_asm_name), dst_asm_name, desc_val, flags=re.IGNORECASE)
                        p_desc_d.Set(desc_val)
            except Exception:
                pass

            # 4. Sync Header Text & Column Widths
            try:
                doc.Regenerate()
                td_s = sched_src.GetTableData()
                td_d = sched_dst.GetTableData()
                if td_s and td_d:
                    hd_s = td_s.GetSectionData(DB.SectionType.Header)
                    hd_d = td_d.GetSectionData(DB.SectionType.Header)
                    if hd_s and hd_d and hd_s.NumberOfRows > 0 and hd_s.NumberOfColumns > 0 and hd_d.NumberOfRows > 0 and hd_d.NumberOfColumns > 0:
                        ht_s = sched_src.GetCellText(DB.SectionType.Header, 0, 0)
                        if ht_s:
                            if src_asm_name and dst_asm_name and src_asm_name.lower() in ht_s.lower():
                                target_ht = re.sub(re.escape(src_asm_name), dst_asm_name, ht_s, flags=re.IGNORECASE)
                            else:
                                target_ht = ht_s
                            if sched_dst.GetCellText(DB.SectionType.Header, 0, 0) != target_ht:
                                try:
                                    hd_d.SetCellText(0, 0, target_ht)
                                except Exception:
                                    pass

                    bsd_s = td_s.GetSectionData(DB.SectionType.Body)
                    bsd_d = td_d.GetSectionData(DB.SectionType.Body)
                    if bsd_s and bsd_d:
                        n_cols = min(bsd_s.NumberOfColumns, bsd_d.NumberOfColumns)
                        for c in range(n_cols):
                            bsd_d.SetColumnWidth(c, bsd_s.GetColumnWidth(c))
            except Exception:
                pass


def find_existing_sheet_for_assembly(doc, asm):
    """Finds an existing ViewSheet strictly belonging to this specific Assembly Instance `asm` (P0-3 safe)."""
    asm_id_val = get_id_val(asm.Id)
    asm_name = get_assembly_type_name(asm).strip().upper()
    all_sheets = (
        DB.FilteredElementCollector(doc)
        .OfClass(DB.ViewSheet)
        .WhereElementIsNotElementType()
        .ToElements()
    )
    fallback_sh = None
    for sh in all_sheets:
        if sh.IsPlaceholder:
            continue
        p_asm = sh.get_Parameter(DB.BuiltInParameter.VIEW_ASSOCIATED_ASSEMBLY_INSTANCE_ID)
        sh_asm_id = get_id_val(p_asm.AsElementId()) if p_asm else -1
        if sh_asm_id == asm_id_val:
            return sh

        has_other_asm = (sh_asm_id > 0 and sh_asm_id != asm_id_val)
        for vpid in sh.GetAllViewports():
            vp = doc.GetElement(vpid)
            v = doc.GetElement(vp.ViewId) if vp else None
            if v:
                pv = v.get_Parameter(DB.BuiltInParameter.VIEW_ASSOCIATED_ASSEMBLY_INSTANCE_ID)
                v_asm_id = get_id_val(pv.AsElementId()) if pv else -1
                if v_asm_id == asm_id_val:
                    return sh
                elif v_asm_id > 0 and v_asm_id != asm_id_val:
                    has_other_asm = True

        # P0-3 fix: Only accept SheetNumber matching if the sheet does NOT already belong to another assembly instance
        if not has_other_asm and (sh.SheetNumber or "").strip().upper() == asm_name:
            if fallback_sh is None:
                fallback_sh = sh
    return fallback_sh


def _get_sheet_assembly(doc, sheet):
    if not sheet:
        return None
    p_asm = sheet.get_Parameter(DB.BuiltInParameter.VIEW_ASSOCIATED_ASSEMBLY_INSTANCE_ID)
    if p_asm and p_asm.AsElementId() != DB.ElementId.InvalidElementId:
        return doc.GetElement(p_asm.AsElementId())
    for vpid in sheet.GetAllViewports():
        vp = doc.GetElement(vpid)
        v = doc.GetElement(vp.ViewId) if vp else None
        if v:
            pv = v.get_Parameter(DB.BuiltInParameter.VIEW_ASSOCIATED_ASSEMBLY_INSTANCE_ID)
            if pv and pv.AsElementId() != DB.ElementId.InvalidElementId:
                return doc.GetElement(pv.AsElementId())
    return None


def _get_sheet_titleblock_type_id(doc, sheet_src):
    """Finds the TitleBlock FamilySymbol Id used on sheet_src."""
    tbs = (
        DB.FilteredElementCollector(doc, sheet_src.Id)
        .OfCategory(DB.BuiltInCategory.OST_TitleBlocks)
        .WhereElementIsNotElementType()
        .ToElements()
    )
    for tb in tbs:
        tid = tb.GetTypeId()
        if tid and tid != DB.ElementId.InvalidElementId:
            return tid

    all_tb_types = (
        DB.FilteredElementCollector(doc)
        .OfCategory(DB.BuiltInCategory.OST_TitleBlocks)
        .WhereElementIsElementType()
        .ToElements()
    )
    for tbt in all_tb_types:
        return tbt.Id
    return DB.ElementId.InvalidElementId


def create_or_sync_assembly_sheet_from_template(doc, sheet_src, target_asm, sync_viewports=True, clone_detail_number=True, flip_view_dir=False):
    """
    If `target_asm` already has a Sheet, pairs and syncs its views with `sheet_src` (including synthesizing
    any missing views/legends/schedules and aligning 3D Wall-Frame orientations).
    If `target_asm` has NO Sheet/Views yet, automatically creates the Sheet, synthesizes all Assembly Views
    with exact 3D Wall-Frame orientation, cut planes & crop boxes, places Legends & Schedules, and returns
    the list of (view_src, view_dst) pairs for 2D cloning!
    """
    existing_sheet = find_existing_sheet_for_assembly(doc, target_asm)
    if existing_sheet and len(existing_sheet.GetAllViewports()) > 0:
        return pair_and_sync_sheet_views(
            doc, sheet_src, existing_sheet, sync_viewports=sync_viewports, target_asm=target_asm,
            clone_detail_number=clone_detail_number, flip_view_dir=flip_view_dir
        ), False

    if not target_asm.AllowsAssemblyViewCreation():
        return [], False

    tb_type_id = _get_sheet_titleblock_type_id(doc, sheet_src)
    if tb_type_id == DB.ElementId.InvalidElementId:
        return [], False

    asm_src = _get_sheet_assembly(doc, sheet_src)
    f_src = get_asm_wall_and_frame(doc, asm_src, flip_orientation=False)
    f_dst = get_asm_wall_and_frame(doc, target_asm, flip_orientation=flip_view_dir)
    src_asm_name = get_assembly_type_name(asm_src) if asm_src else ""
    dst_asm_name = get_assembly_type_name(target_asm)

    # P0-2 fix: Preserve any existing unplaced views created by user (do NOT doc.Delete)

    # Create Sheet for target_asm
    sheet_dst = existing_sheet
    if not sheet_dst:
        sheet_dst = DB.AssemblyViewUtils.CreateSheet(doc, target_asm.Id, tb_type_id)
        try:
            sheet_dst.SheetNumber = dst_asm_name
        except Exception:
            for suf in range(1, 100):
                try:
                    sheet_dst.SheetNumber = "{}_{}".format(dst_asm_name, suf)
                    break
                except Exception:
                    pass
        try:
            sheet_dst.Name = sheet_src.Name
        except Exception:
            pass

    _sync_sheet_titleblocks(doc, sheet_src, sheet_dst)

    paired_views = []
    paired_vp_records = []

    # 1. Synthesize & Place Viewports matching sheet_src
    for vpid in sheet_src.GetAllViewports():
        vp_src = doc.GetElement(vpid)
        if not vp_src:
            continue
        v_src = doc.GetElement(vp_src.ViewId)
        if not v_src:
            continue

        v_dst = None
        try:
            if v_src.ViewType == DB.ViewType.Legend:
                v_dst = v_src
            elif isinstance(v_src, DB.View3D):
                v_dst = DB.AssemblyViewUtils.Create3DOrthographic(doc, target_asm.Id)
            else:
                v_dst = synthesize_assembly_detail_view(
                    doc, v_src, f_src, target_asm, f_dst, src_asm_name, dst_asm_name
                )
        except Exception:
            v_dst = None

        if not v_dst:
            continue

        vp_dst = None
        try:
            if DB.Viewport.CanAddViewToSheet(doc, sheet_dst.Id, v_dst.Id):
                vp_dst = DB.Viewport.Create(doc, sheet_dst.Id, v_dst.Id, vp_src.GetBoxCenter())
        except Exception:
            vp_dst = None

        paired_vp_records.append((v_src, vp_src, v_dst, vp_dst))
        if v_src.ViewType not in (DB.ViewType.ThreeD, DB.ViewType.Schedule, DB.ViewType.Legend):
            paired_views.append((v_src, v_dst))

    # 2. Sync View Templates, Scales, Detail Numbers, Viewport Types & BoxCenters
    orig_dns_asm = {}
    if clone_detail_number:
        for v_src, _, _, vp_dst in paired_vp_records:
            if vp_dst and v_src and v_src.ViewType != DB.ViewType.Legend:
                p_dn = vp_dst.get_Parameter(DB.BuiltInParameter.VIEWPORT_DETAIL_NUMBER)
                if p_dn:
                    orig_dns_asm[vp_dst.Id] = p_dn.AsString() or ""
        for idx, (v_src, _, _, vp_dst) in enumerate(paired_vp_records):
            if vp_dst and v_src and v_src.ViewType != DB.ViewType.Legend:
                try:
                    p_dn = vp_dst.get_Parameter(DB.BuiltInParameter.VIEWPORT_DETAIL_NUMBER)
                    if p_dn and not p_dn.IsReadOnly:
                        p_dn.Set("_TMP_{}".format(idx + 1))
                except Exception:
                    pass

    for v_src, vp_src, v_dst, vp_dst in paired_vp_records:
        _sync_view_and_viewport_properties(doc, v_src, vp_src, v_dst, vp_dst, f_src=f_src, f_dst=f_dst, src_asm_name=src_asm_name, dst_asm_name=dst_asm_name)
        if clone_detail_number and vp_src and vp_dst and v_src and v_src.ViewType != DB.ViewType.Legend:
            try:
                p_dn_s = vp_src.get_Parameter(DB.BuiltInParameter.VIEWPORT_DETAIL_NUMBER)
                p_dn_d = vp_dst.get_Parameter(DB.BuiltInParameter.VIEWPORT_DETAIL_NUMBER)
                if p_dn_s and p_dn_d and not p_dn_d.IsReadOnly:
                    dn_val = p_dn_s.AsString()
                    if dn_val:
                        p_dn_d.Set(dn_val)
            except Exception:
                pass

    if clone_detail_number:
        for _, _, _, vp_dst in paired_vp_records:
            if vp_dst:
                p_dn = vp_dst.get_Parameter(DB.BuiltInParameter.VIEWPORT_DETAIL_NUMBER)
                if p_dn:
                    val = p_dn.AsString() or ""
                    if val.startswith("_TMP_"):
                        orig_val = orig_dns_asm.get(vp_dst.Id, "")
                        if orig_val:
                            try:
                                p_dn.Set(orig_val)
                                log(u"  ⚠️ Khôi phục Detail Number cũ [{}] cho Viewport do trùng số".format(orig_val), level="WARN")
                            except Exception:
                                pass

    # 3. Create & Place Schedules matching sheet_src
    _sync_sheet_schedules(doc, sheet_src, sheet_dst, target_asm)

    # Regenerate so newly created views have valid 3D geometry & bounding boxes before 2D cloning!
    doc.Regenerate()

    # Re-align viewport BoxCenters after regeneration
    for _, vp_src, _, vp_dst in paired_vp_records:
        if vp_src and vp_dst:
            try:
                vp_dst.SetBoxCenter(vp_src.GetBoxCenter())
            except Exception:
                pass

    return paired_views, True


# ==============================================================================
# ENGINE 6: CLEAN TARGET VIEW & SHEET VIEWPORT PAIRER / SYNCHRONIZER
# ==============================================================================

def clean_target_view_annotations(doc, view_dst, clean_dims=True, clean_spots=True, clean_tags=True, clean_2d=True):
    ids_to_del = []
    vid_val = get_id_val(view_dst.Id)

    if clean_dims or clean_spots:
        dims = (
            DB.FilteredElementCollector(doc, view_dst.Id)
            .OfCategory(DB.BuiltInCategory.OST_Dimensions)
            .WhereElementIsNotElementType()
            .ToElements()
        )
        for d in dims:
            if isinstance(d, DB.SpotDimension):
                if clean_spots:
                    ids_to_del.append(d.Id)
            elif clean_dims:
                ids_to_del.append(d.Id)

    if clean_spots:
        spots = (
            DB.FilteredElementCollector(doc, view_dst.Id)
            .OfCategory(DB.BuiltInCategory.OST_SpotElevations)
            .WhereElementIsNotElementType()
            .ToElements()
        )
        for sp in spots:
            if sp.Id not in ids_to_del:
                ids_to_del.append(sp.Id)

    if clean_tags:
        tags = (
            DB.FilteredElementCollector(doc, view_dst.Id)
            .OfClass(DB.IndependentTag)
            .WhereElementIsNotElementType()
            .ToElements()
        )
        for t in tags:
            ids_to_del.append(t.Id)

    if clean_2d:
        collector = DB.FilteredElementCollector(doc, view_dst.Id).WhereElementIsNotElementType()
        for el in collector:
            if isinstance(el, DB.Group):
                if get_id_val(el.OwnerViewId) == vid_val or getattr(el, "ViewSpecific", False):
                    if el.Id not in ids_to_del:
                        ids_to_del.append(el.Id)
                continue
            try:
                gid = getattr(el, "GroupId", None)
                if gid and gid != DB.ElementId.InvalidElementId and get_id_val(gid) > 0:
                    continue
            except Exception:
                pass
            if isinstance(el, (DB.TextNote, DB.DetailCurve, DB.FilledRegion)):
                if el.Id not in ids_to_del:
                    ids_to_del.append(el.Id)
            elif isinstance(el, DB.FamilyInstance) and get_id_val(el.OwnerViewId) == vid_val:
                cat = el.Category
                if cat and get_id_val(cat.Id) in (
                    int(DB.BuiltInCategory.OST_DetailComponents),
                    int(DB.BuiltInCategory.OST_GenericAnnotation),
                ):
                    if el.Id not in ids_to_del:
                        ids_to_del.append(el.Id)

    if ids_to_del:
        st = DB.SubTransaction(doc)
        try:
            st.Start()
            doc.Delete(List[DB.ElementId](ids_to_del))
            st.Commit()
        except Exception:
            if st.HasStarted():
                st.RollBack()


def classify_view_role_for_sheet_pairing(doc, view):
    if not view:
        return "UNKNOWN"
    vtype = view.ViewType
    vname_up = (view.Name or "").upper()

    if vtype == DB.ViewType.ThreeD:
        return "3D"
    if vtype == DB.ViewType.Legend:
        return "LEGEND"
    if vtype in (DB.ViewType.FloorPlan, DB.ViewType.EngineeringPlan, DB.ViewType.CeilingPlan):
        return "PLAN"

    vdir = getattr(view, "ViewDirection", None)
    if vdir:
        if abs(vdir.Z) > 0.85:
            return "TOP_OR_BOTTOM_SECTION"

        ctx = build_view_panel_context(doc, view)
        if ctx and ctx.get("wall"):
            try:
                w_orient = ctx["wall"].Orientation
                dot_n = abs(vdir.DotProduct(w_orient))
                if dot_n > 0.75:
                    return "MAIN_ELEVATION"
                else:
                    return "SIDE_SECTION"
            except Exception:
                pass

    if "ELEV" in vname_up or "FRONT" in vname_up or "BACK" in vname_up:
        return "MAIN_ELEVATION"
    if "TOP" in vname_up or "PLAN" in vname_up:
        return "TOP_OR_BOTTOM_SECTION"
    if "SEC" in vname_up or "SIDE" in vname_up or "DETAIL" in vname_up:
        return "SIDE_SECTION"

    return str(vtype)


def _get_view_prefix_token(view):
    name = (view.Name or "").strip().upper()
    if " - " in name:
        return name.split(" - ")[0].strip()
    return name


def pair_and_sync_sheet_views(doc, sheet_src, sheet_dst, sync_viewports=True, target_asm=None, clone_detail_number=True, flip_view_dir=False):
    vps_src = [doc.GetElement(vid) for vid in sheet_src.GetAllViewports()]
    vps_dst = [doc.GetElement(vid) for vid in sheet_dst.GetAllViewports()]

    asm_src = _get_sheet_assembly(doc, sheet_src)
    asm_dst = target_asm or _get_sheet_assembly(doc, sheet_dst)
    f_src = get_asm_wall_and_frame(doc, asm_src, flip_orientation=False)
    f_dst = get_asm_wall_and_frame(doc, asm_dst, flip_orientation=flip_view_dir)
    src_asm_name = get_assembly_type_name(asm_src) if asm_src else ""
    dst_asm_name = get_assembly_type_name(asm_dst) if asm_dst else (sheet_dst.SheetNumber or "ASM")

    src_items = []
    for vp in vps_src:
        v = doc.GetElement(vp.ViewId) if vp else None
        if v:
            role = classify_view_role_for_sheet_pairing(doc, v)
            center = vp.GetBoxCenter()
            src_items.append({
                "vp": vp,
                "view": v,
                "role": role,
                "center": center,
                "prefix": _get_view_prefix_token(v),
            })

    dst_items = []
    for vp in vps_dst:
        v = doc.GetElement(vp.ViewId) if vp else None
        if v:
            role = classify_view_role_for_sheet_pairing(doc, v)
            center = vp.GetBoxCenter()
            dst_items.append({
                "vp": vp,
                "view": v,
                "role": role,
                "center": center,
                "prefix": _get_view_prefix_token(v),
                "matched": False,
            })

    paired_views = []
    paired_vp_records = []
    unmatched_src_items = []

    for s_it in src_items:
        s_role = s_it["role"]
        s_center = s_it["center"]
        s_prefix = s_it["prefix"]
        if s_role == "LEGEND":
            same_legend = [
                d for d in dst_items
                if not d["matched"] and get_id_val(d["view"].Id) == get_id_val(s_it["view"].Id)
            ]
            if same_legend:
                best_d = same_legend[0]
                best_d["matched"] = True
                paired_vp_records.append((s_it["view"], s_it["vp"], best_d["view"], best_d["vp"]))
            else:
                unmatched_src_items.append(s_it)
            continue

        same_role = [d for d in dst_items if not d["matched"] and d["role"] == s_role]
        if not same_role:
            same_role = [
                d for d in dst_items
                if not d["matched"] and d["view"].ViewType == s_it["view"].ViewType
            ]
        if not same_role:
            unmatched_src_items.append(s_it)
            continue

        # Prefer exact prefix match (e.g. "PLAN" -> "PLAN", "REO" -> "REO", "A" -> "A", "B" -> "B"), then closest BoxCenter
        prefix_matches = [d for d in same_role if s_prefix and d["prefix"] == s_prefix]
        pool = prefix_matches if prefix_matches else same_role
        best_d = min(pool, key=lambda d: d["center"].DistanceTo(s_center))
        best_d["matched"] = True

        v_src = s_it["view"]
        v_dst = best_d["view"]
        vp_src = s_it["vp"]
        vp_dst = best_d["vp"]
        paired_vp_records.append((v_src, vp_src, v_dst, vp_dst))

        if v_src.ViewType not in (DB.ViewType.ThreeD, DB.ViewType.Schedule, DB.ViewType.Legend):
            paired_views.append((v_src, v_dst))

    if sync_viewports:
        st = DB.SubTransaction(doc)
        try:
            st.Start()
            # Synthesize/place any missing viewports (e.g. Legends or missing Assembly sections) onto sheet_dst
            for s_it in unmatched_src_items:
                v_src = s_it["view"]
                vp_src = s_it["vp"]
                v_dst = None
                try:
                    if v_src.ViewType == DB.ViewType.Legend:
                        v_dst = v_src
                    elif asm_dst and asm_dst.AllowsAssemblyViewCreation():
                        if isinstance(v_src, DB.View3D):
                            v_dst = DB.AssemblyViewUtils.Create3DOrthographic(doc, asm_dst.Id)
                        else:
                            v_dst = synthesize_assembly_detail_view(
                                doc, v_src, f_src, asm_dst, f_dst, src_asm_name, dst_asm_name
                            )
                except Exception:
                    v_dst = None

                if v_dst:
                    vp_dst = None
                    try:
                        if DB.Viewport.CanAddViewToSheet(doc, sheet_dst.Id, v_dst.Id):
                            vp_dst = DB.Viewport.Create(doc, sheet_dst.Id, v_dst.Id, vp_src.GetBoxCenter())
                    except Exception:
                        vp_dst = None
                    if vp_dst:
                        paired_vp_records.append((v_src, vp_src, v_dst, vp_dst))
                        if v_src.ViewType not in (DB.ViewType.ThreeD, DB.ViewType.Schedule, DB.ViewType.Legend):
                            paired_views.append((v_src, v_dst))

            orig_dns_sh = {}
            if clone_detail_number:
                for v_src, _, _, vp_dst in paired_vp_records:
                    if vp_dst and v_src and v_src.ViewType != DB.ViewType.Legend:
                        p_dn = vp_dst.get_Parameter(DB.BuiltInParameter.VIEWPORT_DETAIL_NUMBER)
                        if p_dn:
                            orig_dns_sh[vp_dst.Id] = p_dn.AsString() or ""
                for idx, (v_src, _, _, vp_dst) in enumerate(paired_vp_records):
                    if vp_dst and v_src and v_src.ViewType != DB.ViewType.Legend:
                        try:
                            p_dn = vp_dst.get_Parameter(DB.BuiltInParameter.VIEWPORT_DETAIL_NUMBER)
                            if p_dn and not p_dn.IsReadOnly:
                                p_dn.Set("_TMP_{}".format(idx + 1))
                        except Exception:
                            pass

            for v_src, vp_src, v_dst, vp_dst in paired_vp_records:
                _sync_view_and_viewport_properties(doc, v_src, vp_src, v_dst, vp_dst, f_src=f_src, f_dst=f_dst, src_asm_name=src_asm_name, dst_asm_name=dst_asm_name)
                if clone_detail_number and vp_src and vp_dst and v_src and v_src.ViewType != DB.ViewType.Legend:
                    try:
                        p_dn_s = vp_src.get_Parameter(DB.BuiltInParameter.VIEWPORT_DETAIL_NUMBER)
                        p_dn_d = vp_dst.get_Parameter(DB.BuiltInParameter.VIEWPORT_DETAIL_NUMBER)
                        if p_dn_s and p_dn_d and not p_dn_d.IsReadOnly:
                            dn_val = p_dn_s.AsString()
                            if dn_val:
                                p_dn_d.Set(dn_val)
                    except Exception:
                        pass

            if clone_detail_number:
                for _, _, _, vp_dst in paired_vp_records:
                    if vp_dst:
                        p_dn = vp_dst.get_Parameter(DB.BuiltInParameter.VIEWPORT_DETAIL_NUMBER)
                        if p_dn:
                            val = p_dn.AsString() or ""
                            if val.startswith("_TMP_"):
                                orig_val = orig_dns_sh.get(vp_dst.Id, "")
                                if orig_val:
                                    try:
                                        p_dn.Set(orig_val)
                                        log(u"  ⚠️ Khôi phục Detail Number cũ [{}] cho Viewport do trùng số".format(orig_val), level="WARN")
                                    except Exception:
                                        pass

            _sync_sheet_titleblocks(doc, sheet_src, sheet_dst)
            _sync_sheet_schedules(doc, sheet_src, sheet_dst, asm_dst)

            st.Commit()
        except Exception:
            if st.HasStarted():
                st.RollBack()
    elif flip_view_dir:
        st_flip = DB.SubTransaction(doc)
        try:
            st_flip.Start()
            for v_src, _, v_dst, _ in paired_vp_records:
                if v_src and v_dst and v_src.ViewType not in (DB.ViewType.ThreeD, DB.ViewType.Schedule, DB.ViewType.DrawingSheet, DB.ViewType.Legend):
                    if f_src and f_dst:
                        _align_assembly_view_to_template_wall_frame(doc, v_src, f_src, v_dst, f_dst)
                    else:
                        _flip_single_view_180(doc, v_dst)
            st_flip.Commit()
        except Exception:
            if st_flip.HasStarted():
                st_flip.RollBack()

    return paired_views


def resync_sheet_viewport_positions(doc, sheet_src, sheet_dst, view_pairs=None):
    """Re-syncs Viewport BoxCenter, LabelOffset & LabelLineLength on `sheet_dst` AFTER all 2D annotations
    (Dimensions, Tags, Spot Elevations, 2D Details) have been cloned into the views, ensuring annotation
    bounding box changes never shift the Viewport or its Title on the Sheet.
    """
    if not sheet_src or not sheet_dst:
        return
    try:
        doc.Regenerate()
    except Exception:
        pass

    vp_by_vid_src = {}
    for vpid in sheet_src.GetAllViewports():
        vp = doc.GetElement(vpid)
        if vp:
            vp_by_vid_src[get_id_val(vp.ViewId)] = vp

    vp_by_vid_dst = {}
    for vpid in sheet_dst.GetAllViewports():
        vp = doc.GetElement(vpid)
        if vp:
            vp_by_vid_dst[get_id_val(vp.ViewId)] = vp

    pairs_to_sync = []
    if view_pairs:
        for v_s, v_d in view_pairs:
            vp_s = vp_by_vid_src.get(get_id_val(v_s.Id))
            vp_d = vp_by_vid_dst.get(get_id_val(v_d.Id))
            if vp_s and vp_d:
                pairs_to_sync.append((vp_s, vp_d))

    # Also include Legend viewports shared between sheet_src and sheet_dst
    for vid_val, vp_s in vp_by_vid_src.items():
        if vid_val in vp_by_vid_dst:
            vp_d = vp_by_vid_dst[vid_val]
            if (vp_s, vp_d) not in pairs_to_sync:
                pairs_to_sync.append((vp_s, vp_d))

    st = DB.SubTransaction(doc)
    try:
        st.Start()
        for vp_s, vp_d in pairs_to_sync:
            try:
                vp_d.SetBoxCenter(vp_s.GetBoxCenter())
            except Exception:
                pass
            try:
                if hasattr(vp_s, "LabelOffset") and hasattr(vp_d, "LabelOffset"):
                    vp_d.LabelOffset = vp_s.LabelOffset
                if hasattr(vp_s, "LabelLineLength") and hasattr(vp_d, "LabelLineLength"):
                    vp_d.LabelLineLength = vp_s.LabelLineLength
            except Exception:
                pass
        st.Commit()
    except Exception:
        if st.HasStarted():
            st.RollBack()


def clone_single_view_pair(doc, view_src, view_dst, options):
    """Clones annotations from `view_src` to `view_dst` inside a dedicated SubTransaction per view (P0-1 safe).
    If any error occurs when `clean_existing` is active, the entire view is rolled back so no prior annotations are lost.
    """
    stats = {"dims": 0, "spots": 0, "tags": 0, "details_2d": 0, "status": "ok", "error": None}
    if get_id_val(view_src.Id) == get_id_val(view_dst.Id):
        return stats

    ctx_src = build_view_panel_context(doc, view_src)
    ctx_dst = build_view_panel_context(doc, view_dst)
    if not ctx_src or not ctx_dst:
        stats["status"] = "skipped"
        stats["error"] = "Không thể phân tích panel context (thiếu host wall hoặc view rỗng)"
        return stats

    st_view = DB.SubTransaction(doc)
    try:
        st_view.Start()

        if options.get("flip_view_dir", False) and not options.get("_sheet_aligned", False):
            _flip_single_view_180(doc, view_dst, wall_hint=ctx_dst.get("wall"))
            ctx_dst = build_view_panel_context(doc, view_dst) or ctx_dst

        if options.get("clean_existing", False):
            clean_target_view_annotations(
                doc,
                view_dst,
                clean_dims=options.get("clone_dims", True),
                clean_spots=options.get("clone_spots", True),
                clean_tags=options.get("clone_tags", True),
                clean_2d=options.get("clone_2d", True),
            )

        # IMPORTANT: Clone 2D elements FIRST so view-specific 2D families (e.g. 'G central panel', 'HPCE_Chamfer 12x3')
        # exist in view_dst before dimensions and tags snap to them!
        if options.get("clone_2d", True):
            stats["details_2d"] = clone_2d_elements_with_9zone_anchor(doc, view_src, ctx_src, view_dst, ctx_dst)
            doc.Regenerate()
            ctx_dst = build_view_panel_context(doc, view_dst) or ctx_dst

        if options.get("clone_dims", True):
            dim_bps = extract_dimensions_blueprint(doc, view_src, ctx_src)
            stats["dims"] = recreate_dimensions_from_blueprint(doc, view_dst, ctx_dst, dim_bps)

        if options.get("clone_spots", True):
            spot_bps = extract_spot_elevations_blueprint(doc, view_src, ctx_src)
            stats["spots"] = recreate_spot_elevations(doc, view_dst, ctx_dst, spot_bps)

        if options.get("clone_tags", True):
            tag_bps = extract_tags_blueprint(doc, view_src, ctx_src)
            stats["tags"] = recreate_tags_from_blueprint(doc, view_dst, ctx_dst, tag_bps)

        total_created = stats["dims"] + stats["spots"] + stats["tags"] + stats["details_2d"]
        if options.get("clean_existing", False) and total_created == 0:
            src_dim_cnt = len(dim_bps) if options.get("clone_dims", True) else 0
            if src_dim_cnt > 0:
                raise Exception("Không tạo được phần tử nào trên view đích; đã tự động Rollback để bảo toàn chú thích cũ")

        st_view.Commit()
    except Exception as ex:
        if st_view.HasStarted():
            st_view.RollBack()
        stats["status"] = "failed"
        stats["error"] = str(ex)

    return stats


# ==============================================================================
# WPF VIEW MODELS & MAIN CONTROLLER WINDOW
# ==============================================================================

class SelectableItem(object):
    def __init__(self, elem, display_name, is_checked=False, asm_id=-1):
        self.Element = elem
        self.Id = get_id_val(elem.Id)
        self.AssemblyId = asm_id
        self.DisplayName = display_name
        self.IsChecked = is_checked


class CloneShopDrawingWindow(forms.WPFWindow):
    def __init__(self, xaml_str):
        forms.WPFWindow.__init__(self, xaml_str, literal_string=True)

        self.all_assemblies = []
        self.all_sheets = []
        self.all_views = []
        self.filtered_sources = []
        self.filtered_targets = []

        self._collect_project_data()
        self._wire_events()

        # Default to Assembly Mode (no prior views required!)
        self.rbAssemblyMode.IsChecked = True
        self._refresh_mode_lists()
        self._select_active_as_source()

    def _collect_project_data(self):
        # Pre-selected element IDs in viewport
        sel_ids = set(get_id_val(eid) for eid in uidoc.Selection.GetElementIds())

        # 1. Collect all Sheets
        sheets = (
            DB.FilteredElementCollector(doc)
            .OfClass(DB.ViewSheet)
            .WhereElementIsNotElementType()
            .ToElements()
        )
        sheet_list = []
        asm_ids_with_sheet = set()

        for sh in sheets:
            if sh.IsPlaceholder:
                continue
            asm_id = -1
            p_asm = sh.get_Parameter(DB.BuiltInParameter.VIEW_ASSOCIATED_ASSEMBLY_INSTANCE_ID)
            if p_asm and p_asm.AsElementId() != DB.ElementId.InvalidElementId:
                asm_id = get_id_val(p_asm.AsElementId())
                asm_ids_with_sheet.add(asm_id)
            else:
                for vpid in sh.GetAllViewports():
                    vp = doc.GetElement(vpid)
                    v = doc.GetElement(vp.ViewId) if vp else None
                    if v:
                        pv = v.get_Parameter(DB.BuiltInParameter.VIEW_ASSOCIATED_ASSEMBLY_INSTANCE_ID)
                        if pv and pv.AsElementId() != DB.ElementId.InvalidElementId:
                            asm_id = get_id_val(pv.AsElementId())
                            asm_ids_with_sheet.add(asm_id)
                            break

            disp = "{} - {}".format(sh.SheetNumber, sh.Name)
            sheet_list.append(SelectableItem(sh, disp, is_checked=(get_id_val(sh.Id) in sel_ids), asm_id=asm_id))

        sheet_list.sort(key=lambda x: x.DisplayName.lower())
        self.all_sheets = sheet_list

        # 2. Collect unique Assembly types (1 representative instance per AssemblyType)
        asms = (
            DB.FilteredElementCollector(doc)
            .OfClass(DB.AssemblyInstance)
            .WhereElementIsNotElementType()
            .ToElements()
        )
        seen_type_ids = set()
        asm_list = []
        for a in asms:
            tid = get_id_val(a.GetTypeId())
            aid = get_id_val(a.Id)
            # Check if any member of this assembly was selected in Revit
            is_preselected = (aid in sel_ids)
            if not is_preselected:
                try:
                    for mid in a.GetMemberIds():
                        if get_id_val(mid) in sel_ids:
                            is_preselected = True
                            break
                except Exception:
                    pass

            if tid in seen_type_ids and not is_preselected:
                continue
            seen_type_ids.add(tid)

            tname = get_assembly_type_name(a)
            has_sh = (aid in asm_ids_with_sheet) or (find_existing_sheet_for_assembly(doc, a) is not None)
            status_tag = "Đã có Sheet (Sẽ cập nhật)" if has_sh else "Chưa có View/Sheet ➔ Tự động Tạo Mới + Clone"
            disp = "{}   [{}]".format(tname, status_tag)
            asm_list.append(SelectableItem(a, disp, is_checked=is_preselected, asm_id=aid))

        asm_list.sort(key=lambda x: x.DisplayName.lower())
        self.all_assemblies = asm_list

        # 3. Collect 2D Views
        views = (
            DB.FilteredElementCollector(doc)
            .OfClass(DB.View)
            .WhereElementIsNotElementType()
            .ToElements()
        )
        view_list = []
        allowed_vtypes = (
            DB.ViewType.Elevation,
            DB.ViewType.Section,
            DB.ViewType.Detail,
            DB.ViewType.FloorPlan,
            DB.ViewType.EngineeringPlan,
        )
        for v in views:
            if v.IsTemplate or v.ViewType not in allowed_vtypes:
                continue
            asm_prefix = ""
            asm_id = -1
            p_asm = v.get_Parameter(DB.BuiltInParameter.VIEW_ASSOCIATED_ASSEMBLY_INSTANCE_ID)
            if p_asm and p_asm.AsElementId() != DB.ElementId.InvalidElementId:
                asm_id = get_id_val(p_asm.AsElementId())
                asm = doc.GetElement(p_asm.AsElementId())
                if asm:
                    asm_prefix = "[{}] ".format(get_assembly_type_name(asm))
            disp = "{}{} ({})".format(asm_prefix, v.Name, v.ViewType)
            view_list.append(SelectableItem(v, disp, asm_id=asm_id))
        view_list.sort(key=lambda x: x.DisplayName.lower())
        self.all_views = view_list

    def _wire_events(self):
        self.rbAssemblyMode.Checked += self._on_mode_changed
        self.rbSheetMode.Checked += self._on_mode_changed
        self.rbViewMode.Checked += self._on_mode_changed
        self.txtSearchSource.TextChanged += self._on_search_source_changed
        self.txtSearchTarget.TextChanged += self._on_search_target_changed
        self.cboSource.SelectionChanged += self._on_source_selection_changed
        self.btnUseActive.Click += self._on_use_active_clicked
        self.btnSelectAll.Click += self._on_select_all_clicked
        self.btnSelectNone.Click += self._on_select_none_clicked
        self.btnCancel.Click += self._on_cancel_clicked
        if hasattr(self, "btnOpenLog") and self.btnOpenLog:
            self.btnOpenLog.Click += self._on_open_log_clicked
        self.btnRun.Click += self._on_run_clicked

    def _get_mode(self):
        if self.rbAssemblyMode.IsChecked:
            return "ASSEMBLY"
        if self.rbSheetMode.IsChecked:
            return "SHEET"
        return "VIEW"

    def _on_mode_changed(self, sender, e):
        self._refresh_mode_lists()

    def _refresh_mode_lists(self):
        mode = self._get_mode()
        self.chkSyncViewports.IsEnabled = (mode in ("ASSEMBLY", "SHEET"))

        if mode in ("ASSEMBLY", "SHEET"):
            source_pool = self.all_sheets
        else:
            source_pool = self.all_views

        src_kw = (self.txtSearchSource.Text or "").strip().lower()
        self.filtered_sources = [
            it for it in source_pool if not src_kw or src_kw in it.DisplayName.lower()
        ]
        self.cboSource.ItemsSource = self.filtered_sources
        if self.filtered_sources and self.cboSource.SelectedIndex < 0:
            self.cboSource.SelectedIndex = 0

        self._refresh_target_list()
        self._update_source_summary()

    def _refresh_target_list(self):
        mode = self._get_mode()
        src_item = self.cboSource.SelectedItem
        src_id = src_item.Id if src_item else -1
        src_asm_id = src_item.AssemblyId if src_item else -1

        if mode == "ASSEMBLY":
            self.lblTargetHeader.Text = "3. Chọn Assembly Đích (Chưa có View/Sheet sẽ tự tạo mới):"
            target_pool = [it for it in self.all_assemblies if it.Id != src_asm_id]
        elif mode == "SHEET":
            self.lblTargetHeader.Text = "3. Chọn Sheet Đích đã có sẵn:"
            target_pool = [it for it in self.all_sheets if it.Id != src_id]
        else:
            self.lblTargetHeader.Text = "3. Chọn View Đích lẻ:"
            target_pool = [it for it in self.all_views if it.Id != src_id]

        tgt_kw = (self.txtSearchTarget.Text or "").strip().lower()
        self.filtered_targets = [
            it for it in target_pool if not tgt_kw or tgt_kw in it.DisplayName.lower()
        ]
        self.lstTargets.ItemsSource = self.filtered_targets
        self._update_target_count()

    def _get_target_pool(self):
        src_item = self.cboSource.SelectedItem
        src_id = src_item.Id if src_item else -1
        src_asm_id = src_item.AssemblyId if src_item else -1
        mode = self._get_mode()
        if mode == "ASSEMBLY":
            return [it for it in self.all_assemblies if it.Id != src_asm_id]
        elif mode == "SHEET":
            return [it for it in self.all_sheets if it.Id != src_id]
        else:
            return [it for it in self.all_views if it.Id != src_id]

    def _update_target_count(self):
        target_pool = self._get_target_pool()
        checked_cnt = sum(1 for it in target_pool if it.IsChecked)
        self.lblTargetCount.Text = "Đã chọn: {}".format(checked_cnt)

    def _update_source_summary(self):
        src_item = self.cboSource.SelectedItem
        if not src_item:
            self.lblSourceSummary.Text = "⚠️ Chưa chọn bản vẽ mẫu."
            return

        el = src_item.Element
        if isinstance(el, DB.ViewSheet):
            vp_ids = el.GetAllViewports()
            dims_cnt = 0
            tags_cnt = 0
            for vid in vp_ids:
                vp = doc.GetElement(vid)
                v = doc.GetElement(vp.ViewId) if vp else None
                if v and v.ViewType not in (DB.ViewType.ThreeD, DB.ViewType.Schedule):
                    dims_cnt += (
                        DB.FilteredElementCollector(doc, v.Id)
                        .OfCategory(DB.BuiltInCategory.OST_Dimensions)
                        .WhereElementIsNotElementType()
                        .GetElementCount()
                    )
                    tags_cnt += (
                        DB.FilteredElementCollector(doc, v.Id)
                        .OfClass(DB.IndependentTag)
                        .WhereElementIsNotElementType()
                        .GetElementCount()
                    )
            self.lblSourceSummary.Text = (
                "🧬 Mẫu Sheet [{}]: {} Viewports | Tổng {} Đường Dim | {} Nhãn Tag sẵn sàng sao chép."
                .format(src_item.DisplayName, len(vp_ids), dims_cnt, tags_cnt)
            )
        else:
            dims_cnt = (
                DB.FilteredElementCollector(doc, el.Id)
                .OfCategory(DB.BuiltInCategory.OST_Dimensions)
                .WhereElementIsNotElementType()
                .GetElementCount()
            )
            tags_cnt = (
                DB.FilteredElementCollector(doc, el.Id)
                .OfClass(DB.IndependentTag)
                .WhereElementIsNotElementType()
                .GetElementCount()
            )
            self.lblSourceSummary.Text = (
                "🧬 Mẫu View [{}]: {} Đường Dim | {} Nhãn Tag sẵn sàng sao chép."
                .format(src_item.DisplayName, dims_cnt, tags_cnt)
            )

    def _select_active_as_source(self):
        active_v = doc.ActiveView
        if not active_v:
            return
        act_id = get_id_val(active_v.Id)
        for idx, it in enumerate(self.filtered_sources):
            if it.Id == act_id:
                self.cboSource.SelectedIndex = idx
                return

    def _on_use_active_clicked(self, sender, e):
        active_v = doc.ActiveView
        if isinstance(active_v, DB.ViewSheet):
            if self._get_mode() == "VIEW":
                self.rbAssemblyMode.IsChecked = True
        else:
            self.rbViewMode.IsChecked = True
        self.txtSearchSource.Text = ""
        self._refresh_mode_lists()
        self._select_active_as_source()

    def _on_search_source_changed(self, sender, e):
        self._refresh_mode_lists()

    def _on_search_target_changed(self, sender, e):
        self._refresh_target_list()

    def _on_source_selection_changed(self, sender, e):
        self._refresh_target_list()
        self._update_source_summary()

    def _on_select_all_clicked(self, sender, e):
        for it in self.filtered_targets:
            it.IsChecked = True
        self.lstTargets.Items.Refresh()
        self._update_target_count()

    def _on_select_none_clicked(self, sender, e):
        for it in self.filtered_targets:
            it.IsChecked = False
        self.lstTargets.Items.Refresh()
        self._update_target_count()

    def _on_open_log_clicked(self, sender, e):
        open_log_file()

    def _on_cancel_clicked(self, sender, e):
        self.Close()

    def _on_run_clicked(self, sender, e):
        start_time = datetime.datetime.now()
        src_item = self.cboSource.SelectedItem
        if not src_item:
            UI.TaskDialog.Show("Thiếu Bản vẽ Mẫu", "Vui lòng chọn 1 Bản vẽ Mẫu (Source Reference) trước.")
            return

        # P0-5b: Collect checked targets from full pool (not limited to filtered keyword list)
        target_pool = self._get_target_pool()
        targets = [it.Element for it in target_pool if it.IsChecked]
        if not targets:
            UI.TaskDialog.Show("Thiếu Đích Áp Dụng", "Vui lòng tích chọn ít nhất 1 Assembly / Bản vẽ Mới trong danh sách.")
            return

        options = {
            "clone_dims": bool(self.chkCloneDims.IsChecked),
            "clone_spots": bool(self.chkCloneSpots.IsChecked),
            "clone_tags": bool(self.chkCloneTags.IsChecked),
            "clone_2d": bool(self.chkClone2D.IsChecked),
            "sync_viewports": bool(self.chkSyncViewports.IsChecked),
            "clone_detail_number": bool(self.chkCloneDetailNumber.IsChecked) if hasattr(self, "chkCloneDetailNumber") else True,
            "clean_existing": bool(self.chkCleanExisting.IsChecked),
            "flip_view_dir": bool(self.chkFlipViewDir.IsChecked) if hasattr(self, "chkFlipViewDir") else False,
        }

        # P0-1: 2-tier confirmation dialog if Clean Existing is checked
        if options["clean_existing"]:
            td_confirm = UI.TaskDialog("Xác nhận Xóa Chú thích Cũ")
            td_confirm.MainInstruction = "CẢNH BÁO: Tùy chọn Xóa Chú thích Cũ (Clean Existing) đang BẬT!"
            td_confirm.MainContent = (
                "Tool sẽ xóa toàn bộ Dim, Tag, TextNote, Spot Elevation trên các View đích trước khi tạo mới.\n\n"
                "Bạn có chắc chắn muốn xóa chú thích cũ và tái tạo lại toàn bộ không?"
            )
            td_confirm.CommonButtons = UI.TaskDialogCommonButtons.Yes | UI.TaskDialogCommonButtons.No
            td_confirm.DefaultButton = UI.TaskDialogResult.No
            if td_confirm.Show() != UI.TaskDialogResult.Yes:
                return

        mode = self._get_mode()
        created_sheets = 0
        log(u"================================================================================")
        log(u"BẮT ĐẦU PHIÊN CHẠY CLONE SHOP DRAWING v2.0")
        log(u"Dự án: {} | File: {}".format(doc.Title, getattr(doc, "PathName", "")))
        log(u"Chế độ: {} | Bản vẽ Mẫu: {}".format(mode, src_item.DisplayName))
        log(u"Số lượng đích đã chọn: {}".format(len(targets)))
        log(u"Tùy chọn: " + unicode(str(options)))
        log(u"--------------------------------------------------------------------------------")
        total_dims = 0
        total_spots = 0
        total_tags = 0
        total_2d = 0
        processed_views = 0
        failed_views = []

        class SilentFailuresPreprocessor(DB.IFailuresPreprocessor):
            def PreprocessFailures(self, failuresAccessor):
                try:
                    for f in failuresAccessor.GetFailureMessages():
                        sev = f.GetSeverity()
                        if sev == DB.FailureSeverity.Warning:
                            failuresAccessor.DeleteWarning(f)
                        elif sev == DB.FailureSeverity.Error:
                            try:
                                fail_ids = f.GetFailingElementIds()
                                if fail_ids and fail_ids.Count > 0:
                                    failuresAccessor.DeleteElements(fail_ids)
                                    continue
                            except Exception:
                                pass
                            try:
                                if f.HasResolutions():
                                    failuresAccessor.ResolveFailure(f)
                            except Exception:
                                pass
                    return DB.FailureProcessingResult.Continue
                except Exception:
                    return DB.FailureProcessingResult.Continue

        t = DB.Transaction(doc, "HPCE - Clone Precast Shop Drawing A-Z")
        try:
            t.Start()
            try:
                fho = t.GetFailureHandlingOptions()
                fho.SetFailuresPreprocessor(SilentFailuresPreprocessor())
                fho.SetClearAfterRollback(True)
                t.SetFailureHandlingOptions(fho)
            except Exception:
                pass

            if mode == "ASSEMBLY":
                options["_sheet_aligned"] = True
                sheet_src = src_item.Element
                for target_asm in targets:
                    asm_name = target_asm.Name
                    log(u"[ASSEMBLY] Bắt đầu xử lý Target Assembly: {} (Id: {}) | FlipViewDir={}".format(
                        asm_name, target_asm.Id.IntegerValue, options.get("flip_view_dir", False)
                    ))
                    view_pairs, was_created = create_or_sync_assembly_sheet_from_template(
                        doc, sheet_src, target_asm, sync_viewports=options["sync_viewports"],
                        clone_detail_number=options["clone_detail_number"],
                        flip_view_dir=options.get("flip_view_dir", False)
                    )
                    if was_created:
                        created_sheets += 1
                        log(u"  + Tạo mới Sheet thành công cho [{}]".format(asm_name))
                    log(u"  + Đồng bộ được {} cặp View".format(len(view_pairs)))
                    for v_src, v_dst in view_pairs:
                        log(u"  -> Bắt đầu clone View [{}] -> [{}]".format(v_src.Name, v_dst.Name))
                        st = clone_single_view_pair(doc, v_src, v_dst, options)
                        if st.get("status") == "failed":
                            err_msg = st.get("error") or "Lỗi không xác định"
                            failed_views.append((v_dst.Name, err_msg))
                            log(u"    ❌ LỖI VÀ ĐÃ ROLLBACK VIEW [{}]: {}".format(v_dst.Name, err_msg), level="ERROR")
                        else:
                            log(u"    ✓ Hoàn tất View [{}]: {} Dims, {} Spots, {} Tags, {} 2D Elements"
                                .format(v_dst.Name, st["dims"], st["spots"], st["tags"], st["details_2d"]))
                        total_dims += st["dims"]
                        total_spots += st["spots"]
                        total_tags += st["tags"]
                        total_2d += st["details_2d"]
                        processed_views += 1
                    if options["sync_viewports"]:
                        sh_dst = find_existing_sheet_for_assembly(doc, target_asm)
                        if sh_dst:
                            resync_sheet_viewport_positions(doc, sheet_src, sh_dst, view_pairs)
                            log(u"  + Hoàn tất đồng bộ tọa độ Viewports trên Sheet của [{}]".format(asm_name))

            elif mode == "SHEET":
                options["_sheet_aligned"] = True
                sheet_src = src_item.Element
                for sheet_dst in targets:
                    log(u"[SHEET] Bắt đầu xử lý Target Sheet: {} - {} | FlipViewDir={}".format(
                        sheet_dst.SheetNumber, sheet_dst.Name, options.get("flip_view_dir", False)
                    ))
                    view_pairs = pair_and_sync_sheet_views(
                        doc, sheet_src, sheet_dst, sync_viewports=options["sync_viewports"],
                        clone_detail_number=options["clone_detail_number"],
                        flip_view_dir=options.get("flip_view_dir", False)
                    )
                    for v_src, v_dst in view_pairs:
                        log(u"  -> Bắt đầu clone View [{}] -> [{}]".format(v_src.Name, v_dst.Name))
                        st = clone_single_view_pair(doc, v_src, v_dst, options)
                        if st.get("status") == "failed":
                            err_msg = st.get("error") or "Lỗi không xác định"
                            failed_views.append((v_dst.Name, err_msg))
                            log(u"    ❌ LỖI VÀ ĐÃ ROLLBACK VIEW [{}]: {}".format(v_dst.Name, err_msg), level="ERROR")
                        else:
                            log(u"    ✓ Hoàn tất View [{}]: {} Dims, {} Spots, {} Tags, {} 2D Elements"
                                .format(v_dst.Name, st["dims"], st["spots"], st["tags"], st["details_2d"]))
                        total_dims += st["dims"]
                        total_spots += st["spots"]
                        total_tags += st["tags"]
                        total_2d += st["details_2d"]
                        processed_views += 1
                    if options["sync_viewports"]:
                        resync_sheet_viewport_positions(doc, sheet_src, sheet_dst, view_pairs)

            else:
                view_src = src_item.Element
                for view_dst in targets:
                    log(u"[VIEW] Bắt đầu xử lý Target View: [{}]".format(view_dst.Name))
                    st = clone_single_view_pair(doc, view_src, view_dst, options)
                    if st.get("status") == "failed":
                        err_msg = st.get("error") or "Lỗi không xác định"
                        failed_views.append((view_dst.Name, err_msg))
                        log(u"    ❌ LỖI VÀ ĐÃ ROLLBACK VIEW [{}]: {}".format(view_dst.Name, err_msg), level="ERROR")
                    else:
                        log(u"    ✓ Hoàn tất View [{}]: {} Dims, {} Spots, {} Tags, {} 2D Elements"
                            .format(view_dst.Name, st["dims"], st["spots"], st["tags"], st["details_2d"]))
                    total_dims += st["dims"]
                    total_spots += st["spots"]
                    total_tags += st["tags"]
                    total_2d += st["details_2d"]
                    processed_views += 1

            # Rule #7: Regenerate before Commit & RefreshActiveView after Commit
            doc.Regenerate()
            t.Commit()
            try:
                uidoc.RefreshActiveView()
            except Exception:
                pass

            fail_summary = ""
            if failed_views:
                fail_summary = "\n\n⚠️ CÁC VIEW THẤT BẠI (ĐÃ TỰ ĐỘNG ROLLBACK BẢO TOÀN DỮ LIỆU CŨ):\n"
                for vname, err in failed_views[:5]:
                    fail_summary += "  - {}: {}\n".format(vname, err)
                if len(failed_views) > 5:
                    fail_summary += "  ... và {} view khác\n".format(len(failed_views) - 5)

            elapsed = (datetime.datetime.now() - start_time).total_seconds()
            log(u"--------------------------------------------------------------------------------")
            log(u"KẾT THÚC PHIÊN CHẠY TRONG {:.2f}s | Thành công: {} Views | Rollback: {} Views"
                .format(elapsed, processed_views - len(failed_views), len(failed_views)))
            log(u"Tổng phần tử tạo được: {} Dims, {} Spots, {} Tags, {} 2D Elements, {} Sheets"
                .format(total_dims, total_spots, total_tags, total_2d, created_sheets))
            log(u"================================================================================\n")

            status_title = "Clone Shop Drawing v3.0 - Hoàn tất" if not failed_views else "Clone Shop Drawing v3.0 - Hoàn tất có Cảnh báo"
            msg = (
                "Đã hoàn tất Clone Shop Drawing từ mẫu [{}] sang {} đích ({} Views) trong {:.1f}s!\n\n"
                "• Thành công: {} Views | Thất bại (Rollback): {} Views\n"
                "• Sheet & Bộ View tạo mới tự động : {}\n"
                "• Chuỗi Dim & Dim Text đã tạo     : {}\n"
                "• Spot Elevations (TOP/BOP)       : {}\n"
                "• Nhãn Tag phụ kiện & Leader      : {}\n"
                "• Đối tượng 2D (Text/Symbol)      : {}{}"
            ).format(
                src_item.DisplayName,
                len(targets),
                processed_views,
                elapsed,
                processed_views - len(failed_views),
                len(failed_views),
                created_sheets,
                total_dims,
                total_spots,
                total_tags,
                total_2d,
                fail_summary
            )

            td_res = UI.TaskDialog(status_title)
            td_res.MainInstruction = "Clone Shop Drawing v3.0 Hoàn tất!" if not failed_views else "Hoàn tất có Cảnh báo!"
            td_res.MainContent = msg
            td_res.AddCommandLink(UI.TaskDialogCommandLinkId.CommandLink1, "📄 Mở File Log Chi Tiết", "Xem đầy đủ báo cáo chẩn đoán từng View & Đường Dim")
            td_res.AddCommandLink(UI.TaskDialogCommandLinkId.CommandLink2, "Đóng Hộp Thoại")
            user_choice = td_res.Show()
            if user_choice == UI.TaskDialogResult.CommandLink1:
                open_log_file()
            self.Close()

        except Exception as ex:
            if t.HasStarted():
                t.RollBack()
            UI.TaskDialog.Show("Lỗi Thực Thi", "Đã xảy ra lỗi khi Clone bản vẽ:\n{}".format(str(ex)))


# ==============================================================================
# ENTRY POINT (Rule #12: UTF-8-SIG No BOM Safe XAML Loader)
# ==============================================================================

def main():
    ui_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui.xaml")
    ext_path = get_extension_path()
    with codecs.open(ui_path, "r", "utf-8-sig") as f:
        xaml_str = f.read()
    xaml_str = xaml_str.replace("%EXTENSION_PATH%", ext_path).strip()
    if xaml_str.startswith(u"\ufeff"):
        xaml_str = xaml_str[1:]

    win = CloneShopDrawingWindow(xaml_str)
    win.ShowDialog()


if __name__ == "__main__":
    main()
