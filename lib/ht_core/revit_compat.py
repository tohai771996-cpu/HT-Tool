# -*- coding: utf-8 -*-
"""Revit API compatibility & safety helpers (IronPython 2.7 + Revit 2022-2026+)."""

try:
    from Autodesk.Revit import DB
except ImportError:
    DB = None

try:
    basestring  # noqa: F821
except NameError:
    basestring = str

try:
    _INT_TYPES = (int, long)  # noqa: F821
except NameError:
    _INT_TYPES = (int,)


def safe_getattr(obj, attr, default=None):
    """Catch Exception (including Revit InvalidOperationException), not just AttributeError."""
    if obj is None:
        return default
    try:
        return getattr(obj, attr)
    except Exception:
        return default


def get_id_val(elem_or_id):
    """Return integer ElementId value compatible with Revit 2022-2026+ (.Value / .IntegerValue)."""
    if elem_or_id is None:
        return None
    if isinstance(elem_or_id, _INT_TYPES):
        return int(elem_or_id)

    target = elem_or_id
    eid = safe_getattr(target, "Id", None)
    if eid is not None:
        target = eid

    val = safe_getattr(target, "Value", None)
    if val is not None:
        try:
            return int(val)
        except Exception:
            pass

    ival = safe_getattr(target, "IntegerValue", None)
    if ival is not None:
        try:
            return int(ival)
        except Exception:
            pass
    return None


def get_type_name(elem):
    """Safe ElementType/Element Name getter for IronPython (avoids ElementType.Name write-only bug)."""
    if elem is None:
        return u""
    if DB is not None:
        try:
            val = DB.Element.Name.__get__(elem)
            if val:
                return val
        except Exception:
            pass
        for bip_name in ("ALL_MODEL_TYPE_NAME", "SYMBOL_NAME_PARAM"):
            try:
                bip = getattr(DB.BuiltInParameter, bip_name, None)
                if bip is not None:
                    p = elem.get_Parameter(bip)
                    if p:
                        s = p.AsString()
                        if s:
                            return s
            except Exception:
                pass
    try:
        val = elem.Name
        return val if val else u""
    except Exception:
        return u""


def set_element_name(elem, new_name):
    """Safe Element/ElementType Name setter for IronPython."""
    if elem is None:
        return False
    if DB is not None:
        try:
            DB.Element.Name.__set__(elem, new_name)
            return True
        except Exception:
            pass
    try:
        elem.Name = new_name
        return True
    except Exception:
        return False


def get_param_by_names(elem, candidate_names):
    """Case-insensitive, whitespace-stripped parameter lookup with fallback list."""
    if elem is None or not candidate_names:
        return None
    normalized = [n.strip().lower() for n in candidate_names if n]
    if not normalized:
        return None
    try:
        params = elem.Parameters
    except Exception:
        return None

    lookup = {}
    for p in params:
        try:
            pname = p.Definition.Name
            if pname:
                key = pname.strip().lower()
                if key not in lookup:
                    lookup[key] = p
        except Exception:
            continue

    for key in normalized:
        if key in lookup:
            return lookup[key]
    return None


class transaction(object):
    """Safe Revit Transaction context manager with Regenerate + RefreshActiveView."""

    def __init__(self, doc, name, uidoc=None, regenerate=True, refresh_view=True):
        self.doc = doc
        self.name = name
        self.uidoc = uidoc
        self.regenerate = regenerate
        self.refresh_view = refresh_view
        self._tx = None

    def __enter__(self):
        if DB is None or self.doc is None:
            raise RuntimeError("Revit Document/DB is not available for Transaction.")
        self._tx = DB.Transaction(self.doc, self.name)
        self._tx.Start()
        return self._tx

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._tx is None:
            return False
        if exc_type is not None:
            try:
                if self._tx.HasStarted() and not self._tx.HasEnded():
                    self._tx.RollBack()
            except Exception:
                pass
            return False
        try:
            if self.regenerate:
                self.doc.Regenerate()
            self._tx.Commit()
            if self.refresh_view and self.uidoc is not None:
                try:
                    self.uidoc.RefreshActiveView()
                except Exception:
                    pass
        except Exception:
            try:
                if self._tx.HasStarted() and not self._tx.HasEnded():
                    self._tx.RollBack()
            except Exception:
                pass
            raise
        return False
