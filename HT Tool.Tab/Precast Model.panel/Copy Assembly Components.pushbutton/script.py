# -*- coding: utf-8 -*-
"""HPCE - Copy Assembly Components (3D Precast Cloner)
Sao chep thong minh cac cau kien phu kien 3D (Cast-in Plate, Lifter, Ferrule,
Void Tube, Grout Tube, Bracing Prop...) tu mot Precast Assembly sang mot hoac
nhieu Assembly / Tuong dich theo he truc dia phuong 3D tu dong.
"""

import os
import math
import codecs
import datetime
import traceback

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
import System
from System.Collections.Generic import List
from System.ComponentModel import INotifyPropertyChanged, PropertyChangedEventArgs

from pyrevit import revit, DB, UI, forms

# ==============================================================================
# 0. SELF-HEALING WPF WINDOW MONKEY-PATCH (GEMINI.md Lesson 10)
# ==============================================================================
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


# ==============================================================================
# 1. HELPER FUNCTIONS (GEMINI.md Lessons 11, 13, 14)
# ==============================================================================
FT_TO_MM = 304.8
DUP_RADIUS_FT = 25.0 / FT_TO_MM  # 25 mm tolerance


def get_type_name(elem):
    """Safe ElementType/Element Name getter for IronPython (Lesson 14)."""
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


def set_type_name(elem, new_name):
    """Safe ElementType Name setter for IronPython (Lesson 14)."""
    if not elem or not new_name:
        return False
    try:
        DB.Element.Name.__set__(elem, new_name)
        return True
    except Exception:
        try:
            elem.Name = new_name
            return True
        except Exception:
            return False


def get_family_and_type_names(fi):
    """Return (family_name, type_name) safely for a FamilyInstance."""
    if not fi or not isinstance(fi, DB.FamilyInstance):
        return ("", "")
    sym = getattr(fi, "Symbol", None)
    if not sym:
        return ("", "")
    fam_name = ""
    try:
        fam_name = sym.FamilyName
    except Exception:
        try:
            fam_name = get_type_name(sym.Family)
        except Exception:
            fam_name = ""
    type_name = get_type_name(sym)
    return (fam_name or "", type_name or "")


def is_void_or_ignored_component(el):
    """Filter out VOID cutting families while keeping 'tube' accessories (Lesson 11),
    and exclude main structural hosts (Walls, Structural Columns, Rebar).
    """
    if not el or not isinstance(el, DB.FamilyInstance):
        return True
    cat = el.Category
    if not cat:
        return True
    cat_id = cat.Id.IntegerValue
    # Exclude primary structural concrete hosts & rebar
    if cat_id in (
        int(DB.BuiltInCategory.OST_Walls),
        int(DB.BuiltInCategory.OST_StructuralColumns),
        int(DB.BuiltInCategory.OST_Rebar),
        int(DB.BuiltInCategory.OST_AreaRein),
        int(DB.BuiltInCategory.OST_PathRein),
    ):
        return True
    fam_name, type_name = get_family_and_type_names(el)
    el_name = get_type_name(el)
    combined = ("{} {} {}".format(fam_name, type_name, el_name)).lower()
    if "void" in combined and "tube" not in combined:
        return True
    return False


def get_assembly_mark_or_name(doc, asm):
    """Return display name of AssemblyInstance (Type Name or Instance Mark)."""
    if not asm:
        return ""
    t_name = ""
    try:
        tid = asm.GetTypeId()
        if tid and tid != DB.ElementId.InvalidElementId:
            t_elem = doc.GetElement(tid)
            t_name = get_type_name(t_elem)
    except Exception:
        pass
    if not t_name:
        t_name = get_type_name(asm)
    p_mark = asm.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
    mark_val = p_mark.AsString() if (p_mark and p_mark.HasValue) else ""
    if mark_val and mark_val != t_name:
        return "{} [Mark: {}]".format(t_name, mark_val)
    return t_name or ("Assembly_" + str(asm.Id.IntegerValue))


# ==============================================================================
# 2. 3D WALL / COLUMN COORDINATE FRAME & HYBRID CLONING ENGINE
# ==============================================================================
def extract_solid_points_and_faces(host_elem):
    """Extract 3D solid boundary points and PlanarFaces with valid Reference."""
    pts = []
    planar_faces = []
    if not host_elem:
        return pts, planar_faces
    opt = DB.Options()
    opt.ComputeReferences = True
    geom = host_elem.get_Geometry(opt)
    if not geom:
        return pts, planar_faces

    for obj in geom:
        if isinstance(obj, DB.Solid) and obj.Edges.Size > 0:
            for edge in obj.Edges:
                for p in edge.Tessellate():
                    pts.append(p)
            for f in obj.Faces:
                if isinstance(f, DB.PlanarFace) and f.Reference is not None:
                    planar_faces.append(f)
        elif isinstance(obj, DB.GeometryInstance):
            inst_geom = obj.GetInstanceGeometry()
            if inst_geom:
                for sobj in inst_geom:
                    if isinstance(sobj, DB.Solid) and sobj.Edges.Size > 0:
                        for edge in sobj.Edges:
                            for p in edge.Tessellate():
                                pts.append(p)
            sym_geom = obj.GetSymbolGeometry()
            if sym_geom:
                for sobj in sym_geom:
                    if isinstance(sobj, DB.Solid) and sobj.Edges.Size > 0:
                        for f in sobj.Faces:
                            if isinstance(f, DB.PlanarFace) and f.Reference is not None:
                                planar_faces.append(f)
    return pts, planar_faces


def get_host_and_frame(doc, asm_or_host, ref_wy=None):
    """Compute 3D local coordinate frame (wx, wy, wz) and bounding spans for an
    AssemblyInstance or standalone Wall / Structural Column.
    """
    host = None
    components = []
    asm = None

    if isinstance(asm_or_host, DB.AssemblyInstance):
        asm = asm_or_host
        walls = []
        cols = []
        for mid in asm.GetMemberIds():
            el = doc.GetElement(mid)
            if not el:
                continue
            if isinstance(el, DB.Wall):
                walls.append(el)
            elif el.Category and el.Category.Id.IntegerValue == int(DB.BuiltInCategory.OST_StructuralColumns):
                cols.append(el)
            elif isinstance(el, DB.FamilyInstance) and not is_void_or_ignored_component(el):
                components.append(el)
        if walls:
            # Choose largest wall by volume/bounding box
            host = walls[0]
        elif cols:
            host = cols[0]
    elif isinstance(asm_or_host, DB.Wall) or isinstance(asm_or_host, DB.FamilyInstance):
        host = asm_or_host
        if host.AssemblyInstanceId and host.AssemblyInstanceId != DB.ElementId.InvalidElementId:
            asm = doc.GetElement(host.AssemblyInstanceId)
            if isinstance(asm, DB.AssemblyInstance):
                for mid in asm.GetMemberIds():
                    el = doc.GetElement(mid)
                    if isinstance(el, DB.FamilyInstance) and not is_void_or_ignored_component(el):
                        components.append(el)

    if not host:
        return None

    wz = DB.XYZ.BasisZ
    if isinstance(host, DB.Wall):
        n0 = host.Orientation.Normalize()
    elif hasattr(host, "FacingOrientation") and host.FacingOrientation:
        n0 = host.FacingOrientation.Normalize()
    else:
        n0 = DB.XYZ.BasisY

    # Ensure n0 is horizontal in XY plane
    n0_xy = DB.XYZ(n0.X, n0.Y, 0.0)
    if n0_xy.GetLength() > 1e-6:
        n0 = n0_xy.Normalize()
    else:
        n0 = DB.XYZ.BasisY

    pts, planar_faces = extract_solid_points_and_faces(host)
    if not pts:
        bb = host.get_BoundingBox(None)
        if bb:
            pts = [bb.Min, bb.Max]

    # Smart AS-CAST face orientation detection
    wy = n0
    if pts and components:
        y_projs = [p.DotProduct(n0) for p in pts]
        mid_y = 0.5 * (min(y_projs) + max(y_projs))
        vote = 0.0
        for m in components:
            loc = m.Location
            mp = loc.Point if isinstance(loc, DB.LocationPoint) else None
            if mp:
                dy = mp.DotProduct(n0) - mid_y
                fn, tn = get_family_and_type_names(m)
                fn_low = (fn + " " + tn).lower()
                if "cp1" in fn_low or "plate" in fn_low or "ferrule" in fn_low:
                    if abs(dy) > 0.02:
                        vote += (1.0 if dy > 0 else -1.0)
        if vote < -0.5:
            wy = -n0

    wx = wy.CrossProduct(wz).Normalize()
    us = [p.DotProduct(wx) for p in pts]
    vs = [p.DotProduct(wy) for p in pts]
    ws = [p.DotProduct(wz) for p in pts]

    return {
        "asm": asm,
        "host": host,
        "components": components,
        "wx": wx,
        "wy": wy,
        "wz": wz,
        "min_u": min(us),
        "max_u": max(us),
        "span_u": max(us) - min(us),
        "min_v": min(vs),
        "max_v": max(vs),
        "span_v": max(vs) - min(vs),
        "min_w": min(ws),
        "max_w": max(ws),
        "span_w": max(ws) - min(ws),
        "faces": planar_faces,
    }


def map_coordinate_1d(val_s, min_s, max_s, min_d, max_d, mode="9zone", clamp=True):
    """Map 1D coordinate from source span [min_s, max_s] to target span [min_d, max_d]."""
    span_s = max_s - min_s
    span_d = max_d - min_d
    mid_s = 0.5 * (min_s + max_s)
    mid_d = 0.5 * (min_d + max_d)

    if abs(span_s - span_d) < (2.0 / FT_TO_MM):
        # Identical panel dimension: direct exact 1:1 offset
        return min_d + (val_s - min_s)

    if mode == "origin":
        val_d = min_d + (val_s - min_s)
    elif mode == "center":
        val_d = mid_d + (val_s - mid_s)
    else:
        # Smart 9-Zone (25% Left/Bottom edge, 25% Right/Top edge, 50% Center)
        rel = (val_s - min_s) / span_s if span_s > 1e-6 else 0.5
        if rel <= 0.25:
            val_d = min_d + (val_s - min_s)
        elif rel >= 0.75:
            val_d = max_d - (max_s - val_s)
        else:
            val_d = mid_d + (val_s - mid_s)

    if clamp and span_d > 0.02:
        # Keep components inside panel bounds if source was inside bounds
        if min_s - 0.01 <= val_s <= max_s + 0.01:
            margin = min(max(val_s - min_s, 0.0), max(max_s - val_s, 0.0), span_d * 0.45)
            val_d = max(min_d + margin, min(max_d - margin, val_d))
    return val_d


def copy_instance_parameters(src_el, dst_el):
    """Copy all writable instance parameters from src_el to dst_el."""
    skip_bips = set([
        int(DB.BuiltInParameter.INSTANCE_FREE_HOST_OFFSET_PARAM),
        int(DB.BuiltInParameter.INSTANCE_ELEVATION_PARAM),
        int(DB.BuiltInParameter.FAMILY_LEVEL_PARAM),
        int(DB.BuiltInParameter.INSTANCE_SCHEDULE_ONLY_LEVEL_PARAM),
        int(DB.BuiltInParameter.ELEM_FAMILY_AND_TYPE_PARAM),
        int(DB.BuiltInParameter.ELEM_FAMILY_PARAM),
        int(DB.BuiltInParameter.ELEM_TYPE_PARAM),
    ])
    copied_count = 0
    for p_s in src_el.Parameters:
        try:
            if p_s.IsReadOnly or not p_s.HasValue or p_s.Definition is None:
                continue
            bip_id = p_s.Id.IntegerValue
            if bip_id in skip_bips:
                continue
            p_d = dst_el.LookupParameter(p_s.Definition.Name)
            if p_d and not p_d.IsReadOnly:
                st_type = p_s.StorageType
                if st_type == DB.StorageType.Double:
                    p_d.Set(p_s.AsDouble())
                    copied_count += 1
                elif st_type == DB.StorageType.Integer:
                    p_d.Set(p_s.AsInteger())
                    copied_count += 1
                elif st_type == DB.StorageType.String:
                    val_s = p_s.AsString()
                    if val_s is not None:
                        p_d.Set(val_s)
                        copied_count += 1
                elif st_type == DB.StorageType.ElementId:
                    p_d.Set(p_s.AsElementId())
                    copied_count += 1
        except Exception:
            pass
    return copied_count


def place_single_component_3d(doc, el_src, f_src, f_dst, mode="9zone", copy_params=True):
    """Compute target 3D point & orientation and place a single component on f_dst."""
    loc = el_src.Location
    if not isinstance(loc, DB.LocationPoint):
        return None, None, "No LocationPoint"

    pt_s = loc.Point
    u_s = pt_s.DotProduct(f_src["wx"])
    v_s = pt_s.DotProduct(f_src["wy"])
    w_s = pt_s.DotProduct(f_src["wz"])

    u_d = map_coordinate_1d(u_s, f_src["min_u"], f_src["max_u"], f_dst["min_u"], f_dst["max_u"], mode=mode, clamp=True)
    v_d = map_coordinate_1d(v_s, f_src["min_v"], f_src["max_v"], f_dst["min_v"], f_dst["max_v"], mode="9zone", clamp=False)
    w_d = map_coordinate_1d(w_s, f_src["min_w"], f_src["max_w"], f_dst["min_w"], f_dst["max_w"], mode=mode, clamp=True)

    pt_d = f_dst["wx"] * u_d + f_dst["wy"] * v_d + f_dst["wz"] * w_d

    # Transform HandOrientation and WorkPlane Normal (BasisZ of GetTransform)
    h_s = el_src.HandOrientation
    hand_d = (
        f_dst["wx"] * h_s.DotProduct(f_src["wx"]) +
        f_dst["wy"] * h_s.DotProduct(f_src["wy"]) +
        f_dst["wz"] * h_s.DotProduct(f_src["wz"])
    ).Normalize()

    n_s = el_src.GetTransform().BasisZ.Normalize()
    n_d_target = (
        f_dst["wx"] * n_s.DotProduct(f_src["wx"]) +
        f_dst["wy"] * n_s.DotProduct(f_src["wy"]) +
        f_dst["wz"] * n_s.DotProduct(f_src["wz"])
    ).Normalize()

    sym = el_src.Symbol
    if not sym.IsActive:
        sym.Activate()

    new_el = None
    face_dist = 0.0
    method_used = ""

    # 1. Primary Method: Match PlanarFace on target host and project perpendicularly (Lesson 1)
    cands = [f for f in f_dst["faces"] if f.FaceNormal.DotProduct(n_d_target) > 0.95]
    if cands:
        best_face = min(cands, key=lambda f: abs((pt_d - f.Origin).DotProduct(f.FaceNormal)))
        n_f = best_face.FaceNormal
        face_dist = (pt_d - best_face.Origin).DotProduct(n_f)
        pt_proj = pt_d - n_f * face_dist
        try:
            new_el = doc.Create.NewFamilyInstance(best_face.Reference, pt_proj, hand_d, sym)
            method_used = "FaceHosted"
        except Exception:
            new_el = None

    # 2. Secondary Method: Create 3D SketchPlane with exact normal n_d_target at pt_d
    if new_el is None:
        try:
            plane = DB.Plane.CreateByNormalAndOrigin(n_d_target, pt_d)
            sp = DB.SketchPlane.Create(doc, plane)
            new_el = doc.Create.NewFamilyInstance(sp.GetPlaneReference(), pt_d, hand_d, sym)
            face_dist = 0.0
            method_used = "SketchPlane"
        except Exception:
            new_el = None

    # 3. Tertiary Fallback: CopyElements + 3D Rotate & Translate
    if new_el is None:
        copied_ids = DB.ElementTransformUtils.CopyElements(doc, List[DB.ElementId]([el_src.Id]), DB.XYZ.Zero)
        new_id = list(copied_ids)[0]
        new_el = doc.GetElement(new_id)
        ang_s = math.atan2(f_src["wx"].Y, f_src["wx"].X)
        ang_d = math.atan2(f_dst["wx"].Y, f_dst["wx"].X)
        d_ang = ang_d - ang_s
        if abs(d_ang) > 1e-5:
            axis = DB.Line.CreateUnbound(pt_s, DB.XYZ.BasisZ)
            DB.ElementTransformUtils.RotateElement(doc, new_id, axis, d_ang)
        cur_pt = new_el.Location.Point
        DB.ElementTransformUtils.MoveElement(doc, new_id, pt_d - cur_pt)
        method_used = "CopyTransform"

    if new_el is not None:
        if copy_params:
            copy_instance_parameters(el_src, new_el)
        if method_used == "FaceHosted":
            p_off = new_el.get_Parameter(DB.BuiltInParameter.INSTANCE_FREE_HOST_OFFSET_PARAM)
            if p_off and not p_off.IsReadOnly:
                p_off.Set(face_dist if abs(face_dist) >= 0.001 else 0.0)

    return new_el, pt_d, method_used


def copy_components_to_targets(
    doc,
    src_frame,
    selected_components,
    target_frames,
    mode="9zone",
    add_to_asm=True,
    copy_params=True,
    skip_dup=True,
    overwrite_dup=False,
    log_fn=None,
):
    """Execute batch 3D component copying from src_frame to multiple target_frames."""
    def _log(msg):
        if log_fn:
            log_fn(msg)

    summary = {
        "targets_processed": 0,
        "created_total": 0,
        "skipped_total": 0,
        "overwritten_total": 0,
        "errors": [],
        "details": [],
    }

    if not selected_components or not target_frames:
        return summary

    # Snapshot existing AssemblyType IDs & names for Lesson 13 protection
    existing_asm_types = {}
    for at in DB.FilteredElementCollector(doc).OfClass(DB.AssemblyType):
        existing_asm_types[at.Id.IntegerValue] = get_type_name(at)

    # Pre-record original AssemblyType names of target assemblies
    target_orig_names = {}
    for tf in target_frames:
        asm_d = tf.get("asm")
        if asm_d:
            tid = asm_d.GetTypeId()
            t_elem = doc.GetElement(tid) if tid else None
            target_orig_names[asm_d.Id.IntegerValue] = get_type_name(t_elem) or get_type_name(asm_d)

    # Compute desired destination points first so we can check duplicates cleanly
    for tf in target_frames:
        asm_d = tf.get("asm")
        host_d = tf.get("host")
        t_label = get_assembly_mark_or_name(doc, asm_d) if asm_d else ("Wall_" + str(host_d.Id.IntegerValue))
        _log("--- Dang xu ly Dich: {} (Host ID: {}) ---".format(t_label, host_d.Id.IntegerValue))

        existing_comps = list(tf.get("components", []))
        created_ids = []
        skipped_cnt = 0
        overwritten_cnt = 0

        for el_src in selected_components:
            loc_s = el_src.Location
            if not isinstance(loc_s, DB.LocationPoint):
                continue
            pt_s = loc_s.Point
            u_s = pt_s.DotProduct(src_frame["wx"])
            v_s = pt_s.DotProduct(src_frame["wy"])
            w_s = pt_s.DotProduct(src_frame["wz"])

            u_d = map_coordinate_1d(u_s, src_frame["min_u"], src_frame["max_u"], tf["min_u"], tf["max_u"], mode=mode, clamp=True)
            v_d = map_coordinate_1d(v_s, src_frame["min_v"], src_frame["max_v"], tf["min_v"], tf["max_v"], mode="9zone", clamp=False)
            w_d = map_coordinate_1d(w_s, src_frame["min_w"], src_frame["max_w"], tf["min_w"], tf["max_w"], mode=mode, clamp=True)
            pt_d_est = tf["wx"] * u_d + tf["wy"] * v_d + tf["wz"] * w_d

            # Check duplicate within 25 mm on same FamilySymbol
            src_sym_id = el_src.Symbol.Id.IntegerValue
            dup_el = None
            for ex_el in existing_comps:
                if not ex_el or not ex_el.IsValidObject:
                    continue
                if ex_el.Symbol and ex_el.Symbol.Id.IntegerValue == src_sym_id:
                    ex_loc = ex_el.Location
                    if isinstance(ex_loc, DB.LocationPoint) and ex_loc.Point.DistanceTo(pt_d_est) <= DUP_RADIUS_FT:
                        dup_el = ex_el
                        break

            if dup_el is not None:
                if overwrite_dup:
                    try:
                        existing_comps.remove(dup_el)
                        doc.Delete(dup_el.Id)
                        overwritten_cnt += 1
                    except Exception:
                        pass
                elif skip_dup:
                    skipped_cnt += 1
                    continue

            try:
                new_el, pt_d, method_used = place_single_component_3d(
                    doc, el_src, src_frame, tf, mode=mode, copy_params=copy_params
                )
                if new_el is not None:
                    created_ids.append(new_el.Id)
                    existing_comps.append(new_el)
            except Exception as ex_place:
                err_msg = "Loi dat component ID {} tren {}: {}".format(el_src.Id.IntegerValue, t_label, str(ex_place))
                summary["errors"].append(err_msg)
                _log("  [!] " + err_msg)

        doc.Regenerate()

        if add_to_asm and asm_d is not None and created_ids:
            try:
                asm_d.AddMemberIds(List[DB.ElementId](created_ids))
                doc.Regenerate()
            except Exception as ex_add:
                err_msg = "Loi AddMemberIds tren {}: {}".format(t_label, str(ex_add))
                summary["errors"].append(err_msg)
                _log("  [!] " + err_msg)

        summary["targets_processed"] += 1
        summary["created_total"] += len(created_ids)
        summary["skipped_total"] += skipped_cnt
        summary["overwritten_total"] += overwritten_cnt
        summary["details"].append({
            "target": t_label,
            "created": len(created_ids),
            "skipped": skipped_cnt,
            "overwritten": overwritten_cnt,
        })
        _log("  -> Hoan tat {}: Tao moi = {}, Bo qua trung = {}, Ghi de = {}".format(
            t_label, len(created_ids), skipped_cnt, overwritten_cnt
        ))

    return summary, existing_asm_types, target_orig_names


def protect_assembly_type_names_post_commit(doc, target_frames, existing_asm_types, target_orig_names, log_fn=None):
    """Lesson 13: Verify AssemblyType names after Transaction.Commit().
    If Revit auto-generated a new AssemblyType name (e.g. 'Walls 1'), rename it back
    to original. If Revit merged it into an existing AssemblyType, preserve the shared
    type name and store the panel's original name in ALL_MODEL_MARK.
    """
    def _log(msg):
        if log_fn:
            log_fn(msg)

    for tf in target_frames:
        asm_d = tf.get("asm")
        if not asm_d or not asm_d.IsValidObject:
            continue
        orig_name = target_orig_names.get(asm_d.Id.IntegerValue, "")
        if not orig_name:
            continue
        new_tid = asm_d.GetTypeId()
        if not new_tid or new_tid == DB.ElementId.InvalidElementId:
            continue
        new_type_elem = doc.GetElement(new_tid)
        cur_type_name = get_type_name(new_type_elem)

        if cur_type_name != orig_name:
            if new_tid.IntegerValue not in existing_asm_types:
                # Newly spun-off AssemblyType: safe to rename back to orig_name
                if set_type_name(new_type_elem, orig_name):
                    existing_asm_types[new_tid.IntegerValue] = orig_name
                    _log("  [Info] Khoi phuc ten AssemblyType '{}' sau khi cap nhat cấu kiện.".format(orig_name))
            else:
                # Merged with an identical existing AssemblyType (Lesson 13)
                p_mark = asm_d.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
                if p_mark and not p_mark.IsReadOnly:
                    p_mark.Set(orig_name)
                _log("  [Lesson 13] Assembly '{}' trung hinh hoc voi Type '{}' -> Da gan Mark = '{}'.".format(
                    orig_name, cur_type_name, orig_name
                ))


# ==============================================================================
# 3. WPF VIEW MODELS (INotifyPropertyChanged)
# ==============================================================================
class BindableItem(INotifyPropertyChanged):
    def __init__(self):
        self._handlers = []

    def add_PropertyChanged(self, handler):
        if handler not in self._handlers:
            self._handlers.append(handler)

    def remove_PropertyChanged(self, handler):
        if handler in self._handlers:
            self._handlers.remove(handler)

    def notify(self, prop_name):
        args = PropertyChangedEventArgs(prop_name)
        for h in list(self._handlers):
            try:
                h(self, args)
            except Exception:
                pass


class AssemblyItem(BindableItem):
    def __init__(self, doc, asm, frame):
        BindableItem.__init__(self)
        self.asm = asm
        self.frame = frame
        self.asm_id = asm.Id.IntegerValue
        self.name = get_assembly_mark_or_name(doc, asm)
        host = frame["host"]
        l_mm = int(round(frame["span_u"] * FT_TO_MM))
        h_mm = int(round(frame["span_w"] * FT_TO_MM))
        t_mm = int(round(frame["span_v"] * FT_TO_MM))
        comp_cnt = len(frame["components"])
        self._display_name = "{}  [Host: {} | {}x{}x{} mm | {} comps]".format(
            self.name, host.Id.IntegerValue, l_mm, h_mm, t_mm, comp_cnt
        )
        self._is_selected = False
        self.on_selection_changed = None

    @property
    def DisplayName(self):
        return self._display_name

    @property
    def IsSelected(self):
        return self._is_selected

    @IsSelected.setter
    def IsSelected(self, val):
        bval = bool(val)
        if self._is_selected != bval:
            self._is_selected = bval
            self.notify("IsSelected")
            if self.on_selection_changed:
                self.on_selection_changed()


class ComponentGroupItem(BindableItem):
    def __init__(self, fam_name, type_name, elements):
        BindableItem.__init__(self)
        self.fam_name = fam_name
        self.type_name = type_name
        self.key = (fam_name, type_name)
        self.elements = list(elements)
        self._display_name = "{} : {}   ({} cái)".format(fam_name, type_name, len(self.elements))
        self._is_selected = True

    @property
    def DisplayName(self):
        return self._display_name

    @property
    def IsSelected(self):
        return self._is_selected

    @IsSelected.setter
    def IsSelected(self, val):
        bval = bool(val)
        if self._is_selected != bval:
            self._is_selected = bval
            self.notify("IsSelected")


# ==============================================================================
# 4. SELECTION FILTER & WPF WINDOW CONTROLLER
# ==============================================================================
class AssemblyOrHostFilter(UI.Selection.ISelectionFilter):
    def AllowElement(self, elem):
        if not elem:
            return False
        if isinstance(elem, DB.AssemblyInstance) or isinstance(elem, DB.Wall):
            return True
        if isinstance(elem, DB.FamilyInstance):
            if elem.AssemblyInstanceId and elem.AssemblyInstanceId != DB.ElementId.InvalidElementId:
                return True
            if elem.Category and elem.Category.Id.IntegerValue == int(DB.BuiltInCategory.OST_StructuralColumns):
                return True
        return False

    def AllowReference(self, ref, pt):
        return False


def resolve_picked_to_assembly_id(doc, elem):
    """Resolve a picked Wall, FamilyInstance, or AssemblyInstance to its AssemblyInstance ID."""
    if not elem:
        return None
    if isinstance(elem, DB.AssemblyInstance):
        return elem.Id.IntegerValue
    if elem.AssemblyInstanceId and elem.AssemblyInstanceId != DB.ElementId.InvalidElementId:
        return elem.AssemblyInstanceId.IntegerValue
    return None


class CopyAssemblyComponentsWindow(forms.WPFWindow):
    def __init__(self, xaml_str, doc, uidoc, all_asm_items, state):
        forms.WPFWindow.__init__(self, xaml_str, literal_string=True)
        self.doc = doc
        self.uidoc = uidoc
        self.all_asm_items = all_asm_items
        self.state = state
        self.pending_action = None
        self.comp_group_items = []
        self.visible_targets = []
        self.log_path = os.path.join(os.path.dirname(__file__), "copy_components_last.log")

        for item in self.all_asm_items:
            item.on_selection_changed = self._update_dst_count_label

        self._bind_events()
        self._restore_state()

    def _bind_events(self):
        self.txt_search_src.TextChanged += self.on_search_src_changed
        self.cmb_source.SelectionChanged += self.on_source_changed
        self.btn_pick_source.Click += self.on_pick_source_click
        self.btn_comp_all.Click += self.on_comp_all_click
        self.btn_comp_none.Click += self.on_comp_none_click

        self.txt_search_dst.TextChanged += self.on_search_dst_changed
        self.btn_pick_targets.Click += self.on_pick_targets_click
        self.btn_dst_all.Click += self.on_dst_all_click
        self.btn_dst_none.Click += self.on_dst_none_click

        self.chk_skip_dup.Checked += self.on_skip_dup_checked
        self.chk_overwrite_dup.Checked += self.on_overwrite_dup_checked

        self.btn_open_log.Click += self.on_open_log_click
        self.btn_close.Click += self.on_close_click
        self.btn_run.Click += self.on_run_click

    def append_log(self, msg):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        line = "[{}] {}\r\n".format(ts, msg)
        self.state["log_text"] = self.state.get("log_text", "") + line
        self.txt_log.Text = self.state["log_text"]
        self.txt_log.ScrollToEnd()
        try:
            with codecs.open(self.log_path, "a", "utf-8") as f:
                f.write(line)
        except Exception:
            pass

    def _restore_state(self):
        self.txt_log.Text = self.state.get("log_text", "")
        self.txt_search_src.Text = self.state.get("search_src", "")
        self.txt_search_dst.Text = self.state.get("search_dst", "")

        mode = self.state.get("mode", "9zone")
        self.rb_mode_9zone.IsChecked = (mode == "9zone")
        self.rb_mode_center.IsChecked = (mode == "center")
        self.rb_mode_origin.IsChecked = (mode == "origin")

        self.chk_add_to_asm.IsChecked = self.state.get("add_to_asm", True)
        self.chk_copy_params.IsChecked = self.state.get("copy_params", True)
        self.chk_skip_dup.IsChecked = self.state.get("skip_dup", True)
        self.chk_overwrite_dup.IsChecked = self.state.get("overwrite_dup", False)

        # Restore target selection flags
        sel_target_ids = self.state.get("selected_target_ids", set())
        for item in self.all_asm_items:
            item.IsSelected = (item.asm_id in sel_target_ids)

        self._refresh_source_combo()
        self._refresh_target_list()

    def _save_state(self):
        self.state["search_src"] = self.txt_search_src.Text or ""
        self.state["search_dst"] = self.txt_search_dst.Text or ""
        if self.cmb_source.SelectedItem:
            self.state["source_asm_id"] = self.cmb_source.SelectedItem.asm_id
        if self.rb_mode_center.IsChecked:
            self.state["mode"] = "center"
        elif self.rb_mode_origin.IsChecked:
            self.state["mode"] = "origin"
        else:
            self.state["mode"] = "9zone"
        self.state["add_to_asm"] = bool(self.chk_add_to_asm.IsChecked)
        self.state["copy_params"] = bool(self.chk_copy_params.IsChecked)
        self.state["skip_dup"] = bool(self.chk_skip_dup.IsChecked)
        self.state["overwrite_dup"] = bool(self.chk_overwrite_dup.IsChecked)
        self.state["selected_target_ids"] = set(it.asm_id for it in self.all_asm_items if it.IsSelected)
        self.state["unselected_comp_keys"] = set(cg.key for cg in self.comp_group_items if not cg.IsSelected)

    def _refresh_source_combo(self):
        q = (self.txt_search_src.Text or "").strip().lower()
        filtered = [it for it in self.all_asm_items if not q or q in it.DisplayName.lower()]
        self.cmb_source.ItemsSource = filtered
        target_src_id = self.state.get("source_asm_id")
        chosen = None
        if target_src_id:
            for it in filtered:
                if it.asm_id == target_src_id:
                    chosen = it
                    break
        if not chosen and filtered:
            chosen = filtered[0]
        if chosen:
            self.cmb_source.SelectedItem = chosen

    def _refresh_target_list(self):
        q = (self.txt_search_dst.Text or "").strip().lower()
        src_id = self.cmb_source.SelectedItem.asm_id if self.cmb_source.SelectedItem else -1
        self.visible_targets = [
            it for it in self.all_asm_items
            if it.asm_id != src_id and (not q or q in it.DisplayName.lower())
        ]
        self.lst_targets.ItemsSource = self.visible_targets
        self._update_dst_count_label()

    def _update_dst_count_label(self):
        src_id = self.cmb_source.SelectedItem.asm_id if self.cmb_source.SelectedItem else -1
        cnt = sum(1 for it in self.all_asm_items if it.IsSelected and it.asm_id != src_id)
        self.txt_dst_count.Text = "Đã chọn: {} Assembly đích".format(cnt)

    def on_search_src_changed(self, sender, args):
        self._refresh_source_combo()

    def on_source_changed(self, sender, args):
        src_item = self.cmb_source.SelectedItem
        if not src_item:
            self.txt_source_info.Text = "Chưa chọn Assembly nguồn."
            self.lst_components.ItemsSource = []
            return

        self.state["source_asm_id"] = src_item.asm_id
        fr = src_item.frame
        l_mm = int(round(fr["span_u"] * FT_TO_MM))
        h_mm = int(round(fr["span_w"] * FT_TO_MM))
        t_mm = int(round(fr["span_v"] * FT_TO_MM))
        self.txt_source_info.Text = (
            "Nguồn: {} | Host ID: {} | Kích thước: {} x {} x {} mm | Trục AS-CAST: ({:.2f}, {:.2f}) | Tổng: {} phụ kiện".format(
                src_item.name, fr["host"].Id.IntegerValue, l_mm, h_mm, t_mm,
                fr["wy"].X, fr["wy"].Y, len(fr["components"])
            )
        )

        # Group components by (FamilyName, TypeName)
        groups = {}
        for comp in fr["components"]:
            fn, tn = get_family_and_type_names(comp)
            key = (fn, tn)
            groups.setdefault(key, []).append(comp)

        unselected_keys = self.state.get("unselected_comp_keys", set())
        self.comp_group_items = []
        for (fn, tn), elems in sorted(groups.items(), key=lambda x: (x[0][0], x[0][1])):
            cgi = ComponentGroupItem(fn, tn, elems)
            if (fn, tn) in unselected_keys:
                cgi.IsSelected = False
            self.comp_group_items.append(cgi)

        self.lst_components.ItemsSource = self.comp_group_items
        self._refresh_target_list()

    def on_comp_all_click(self, sender, args):
        for cg in self.comp_group_items:
            cg.IsSelected = True

    def on_comp_none_click(self, sender, args):
        for cg in self.comp_group_items:
            cg.IsSelected = False

    def on_search_dst_changed(self, sender, args):
        self._refresh_target_list()

    def on_dst_all_click(self, sender, args):
        for it in self.visible_targets:
            it.IsSelected = True
        self._update_dst_count_label()

    def on_dst_none_click(self, sender, args):
        for it in self.all_asm_items:
            it.IsSelected = False
        self._update_dst_count_label()

    def on_skip_dup_checked(self, sender, args):
        if self.chk_skip_dup.IsChecked:
            self.chk_overwrite_dup.IsChecked = False

    def on_overwrite_dup_checked(self, sender, args):
        if self.chk_overwrite_dup.IsChecked:
            self.chk_skip_dup.IsChecked = False

    def on_pick_source_click(self, sender, args):
        self._save_state()
        self.pending_action = "pick_source"
        self.Close()

    def on_pick_targets_click(self, sender, args):
        self._save_state()
        self.pending_action = "pick_targets"
        self.Close()

    def on_open_log_click(self, sender, args):
        if os.path.exists(self.log_path):
            os.startfile(self.log_path)
        else:
            UI.TaskDialog.Show("HPCE Log", "Chưa có file log nào được tạo.")

    def on_close_click(self, sender, args):
        self.pending_action = None
        self.Close()

    def on_run_click(self, sender, args):
        self._save_state()
        src_item = self.cmb_source.SelectedItem
        if not src_item:
            UI.TaskDialog.Show("Cảnh báo", "Vui lòng chọn một Assembly nguồn (Source Assembly).")
            return

        selected_comps = []
        for cg in self.comp_group_items:
            if cg.IsSelected:
                selected_comps.extend(cg.elements)

        if not selected_comps:
            UI.TaskDialog.Show("Cảnh báo", "Vui lòng tích chọn ít nhất 1 loại Component để sao chép.")
            return

        target_items = [
            it for it in self.all_asm_items
            if it.IsSelected and it.asm_id != src_item.asm_id
        ]
        if not target_items:
            UI.TaskDialog.Show("Cảnh báo", "Vui lòng tích chọn ít nhất 1 Assembly đích (Target Assembly).")
            return

        mode = self.state.get("mode", "9zone")
        add_to_asm = self.state.get("add_to_asm", True)
        copy_params = self.state.get("copy_params", True)
        skip_dup = self.state.get("skip_dup", True)
        overwrite_dup = self.state.get("overwrite_dup", False)

        self.append_log("==========================================================")
        self.append_log("BẮT ĐẦU COPY {} COMPONENTS TỪ '{}' SANG {} ASSEMBLY ĐÍCH (Mode={})".format(
            len(selected_comps), src_item.name, len(target_items), mode
        ))

        target_frames = [it.frame for it in target_items]

        t1 = DB.Transaction(self.doc, "HPCE - Copy Assembly Components")
        t1.Start()
        try:
            summary, existing_asm_types, target_orig_names = copy_components_to_targets(
                self.doc,
                src_item.frame,
                selected_comps,
                target_frames,
                mode=mode,
                add_to_asm=add_to_asm,
                copy_params=copy_params,
                skip_dup=skip_dup,
                overwrite_dup=overwrite_dup,
                log_fn=self.append_log,
            )
            self.doc.Regenerate()
            t1.Commit()
        except Exception as ex_run:
            if t1.HasStarted():
                t1.RollBack()
            self.append_log("[LỖI NGHIÊM TRỌNG] Transaction RollBack: " + str(ex_run))
            UI.TaskDialog.Show("Lỗi thực thi", str(ex_run))
            return

        # Post-commit Lesson 13 AssemblyType name protection
        if add_to_asm:
            t2 = DB.Transaction(self.doc, "HPCE - Restore Assembly Type Names")
            t2.Start()
            try:
                protect_assembly_type_names_post_commit(
                    self.doc, target_frames, existing_asm_types, target_orig_names, log_fn=self.append_log
                )
                self.doc.Regenerate()
                t2.Commit()
            except Exception:
                if t2.HasStarted():
                    t2.RollBack()

        try:
            self.uidoc.RefreshActiveView()
        except Exception:
            pass

        # Refresh frame component counts in UI items
        for it in target_items:
            updated_frame = get_host_and_frame(self.doc, it.asm)
            if updated_frame:
                it.frame = updated_frame

        msg_done = (
            "HOÀN TẤT SAO CHÉP COMPONENT 3D!\n\n"
            "- Assembly nguồn: {}\n"
            "- Số Assembly đích đã xử lý: {}\n"
            "- Tổng Component tạo mới: {}\n"
            "- Bỏ qua do trùng vị trí (< 25mm): {}\n"
            "- Ghi đè (Xóa cũ): {}".format(
                src_item.name,
                summary["targets_processed"],
                summary["created_total"],
                summary["skipped_total"],
                summary["overwritten_total"],
            )
        )
        self.append_log("HOÀN TẤT: Tạo mới = {}, Bỏ qua = {}, Ghi đè = {}.".format(
            summary["created_total"], summary["skipped_total"], summary["overwritten_total"]
        ))
        UI.TaskDialog.Show("HPCE - Copy Assembly Components", msg_done)


# ==============================================================================
# 5. MAIN ENTRY POINT WITH PICK LOOP (GEMINI.md Lessons 3, 6, 12)
# ==============================================================================
def collect_all_assembly_items(doc):
    items = []
    asms = DB.FilteredElementCollector(doc).OfClass(DB.AssemblyInstance).WhereElementIsNotElementType().ToElements()
    for asm in asms:
        try:
            fr = get_host_and_frame(doc, asm)
            if fr and fr.get("host") is not None:
                items.append(AssemblyItem(doc, asm, fr))
        except Exception:
            pass
    items.sort(key=lambda x: x.name)
    return items


def main():
    doc = revit.doc
    uidoc = revit.uidoc

    ui_path = os.path.join(os.path.dirname(__file__), "ui.xaml")
    with codecs.open(ui_path, "r", "utf-8-sig") as f:
        xaml_str = f.read().strip()
    if xaml_str.startswith(u"\ufeff"):
        xaml_str = xaml_str[1:]

    all_asm_items = collect_all_assembly_items(doc)
    if not all_asm_items:
        UI.TaskDialog.Show(
            "HPCE - Copy Assembly Components",
            "Không tìm thấy Precast Assembly nào hợp lệ (có chứa Wall hoặc Column) trong mô hình hiện tại.",
        )
        return

    # Pre-detect if user already selected an Assembly/Wall before launching tool
    initial_src_id = None
    try:
        sel_ids = uidoc.Selection.GetElementIds()
        for sid in sel_ids:
            el = doc.GetElement(sid)
            aid = resolve_picked_to_assembly_id(doc, el)
            if aid:
                initial_src_id = aid
                break
    except Exception:
        pass

    # Default to first assembly that actually has components if nothing pre-selected
    if not initial_src_id:
        for it in all_asm_items:
            if len(it.frame["components"]) > 0:
                initial_src_id = it.asm_id
                break

    state = {
        "source_asm_id": initial_src_id,
        "selected_target_ids": set(),
        "unselected_comp_keys": set(),
        "search_src": "",
        "search_dst": "",
        "mode": "9zone",
        "add_to_asm": True,
        "copy_params": True,
        "skip_dup": True,
        "overwrite_dup": False,
        "log_text": "Sẵn sàng. Đã tải {} Precast Assemblies từ mô hình.\r\n".format(len(all_asm_items)),
    }

    # GEMINI.md Lesson 3: Interactive Pick Loop outside ShowDialog()
    while True:
        win = CopyAssemblyComponentsWindow(xaml_str, doc, uidoc, all_asm_items, state)
        win.ShowDialog()

        if win.pending_action == "pick_source":
            try:
                ref = uidoc.Selection.PickObject(
                    UI.Selection.ObjectType.Element,
                    AssemblyOrHostFilter(),
                    "Click chọn Assembly hoặc Tường/Cột nguồn (Source Assembly)...",
                )
                if ref:
                    el = doc.GetElement(ref.ElementId)
                    aid = resolve_picked_to_assembly_id(doc, el)
                    if aid:
                        state["source_asm_id"] = aid
                        state["unselected_comp_keys"] = set()
                    else:
                        UI.TaskDialog.Show("Thông báo", "Đối tượng vừa chọn chưa thuộc về một Assembly nào.")
            except Exception:
                pass
            continue

        elif win.pending_action == "pick_targets":
            try:
                refs = uidoc.Selection.PickObjects(
                    UI.Selection.ObjectType.Element,
                    AssemblyOrHostFilter(),
                    "Quét/Click chọn một hoặc nhiều Assembly/Tường đích rồi nhấn Finish trên thanh Options Bar...",
                )
                if refs:
                    picked_ids = set()
                    for r in refs:
                        el = doc.GetElement(r.ElementId)
                        aid = resolve_picked_to_assembly_id(doc, el)
                        if aid:
                            picked_ids.add(aid)
                    if picked_ids:
                        state["selected_target_ids"].update(picked_ids)
            except Exception:
                pass
            continue

        else:
            break


if __name__ == "__main__":
    try:
        main()
    except Exception:
        UI.TaskDialog.Show("HPCE - Unhandled Error", traceback.format_exc())
