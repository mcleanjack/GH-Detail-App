# -*- coding: utf-8 -*-
"""
Plumbing Fixture Dimensions from Slab Edge
------------------------------------------
Dynamo Python node (works on CPython3 / PythonNet3 and IronPython2).

Workflow when run (best from Dynamo Player):
  1. Pick a SLAB EDGE in the active plan view.
  2. For each fixture: hover it, press TAB until the reference plane you
     want is highlighted, then click. Click Finish (green tick) when done.
  3. One dimension is drawn from the slab edge to that reference plane,
     through the point you clicked. If Revit only returns the fixture,
     the family reference plane parallel to the edge that is nearest
     your click is used.
  4. Each fixture's Keynote is written to the dimension's "Below" text.

Inputs:
  IN[0]  Run                (bool)   toggle to force a re-run in Dynamo
  IN[1]  Dimension style    (string) default "Standard Dimension_Penetration"
  IN[2]  Text size (mm)     (number) default 2.5
  IN[3]  Baseline offset mm (number) default 7.0
  IN[4]  Ref plane name     (string) optional - named ref plane in the
                                     family to include as a candidate
"""

import clr
import uuid

clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")
clr.AddReference("RevitServices")

from Autodesk.Revit.DB import (
    BuiltInCategory, BuiltInParameter, DimensionType, DimensionStyleType,
    FamilyInstance, FamilyInstanceReferenceType, FilteredElementCollector,
    ElementType, LocationPoint, Line, ReferenceArray, StorageType,
    SubTransaction, ViewType, XYZ, Edge, Curve, ElementId
)
from Autodesk.Revit.UI.Selection import ObjectType, ISelectionFilter
from RevitServices.Persistence import DocumentManager
from RevitServices.Transactions import TransactionManager

doc = DocumentManager.Instance.CurrentDBDocument
uidoc = DocumentManager.Instance.CurrentUIApplication.ActiveUIDocument
view = doc.ActiveView

MM = 1.0 / 304.8  # mm -> Revit internal feet


def _in(i, default):
    try:
        v = IN[i]
        if v is None or (isinstance(v, str) and v.strip() == ""):
            return default
        return v
    except Exception:
        return default


STYLE_NAME = _in(1, "Standard Dimension_Penetration")
TEXT_SIZE_MM = float(_in(2, 2.5))
BASELINE_OFFSET_MM = float(_in(3, 7.0))
REF_PLANE_NAME = _in(4, "")

log = []


# ---------------------------------------------------------------- helpers
def flat(p, z=0.0):
    return XYZ(p.X, p.Y, z)


def is_cancel(ex):
    return "OperationCanceled" in type(ex).__name__ or \
           "OperationCanceled" in str(ex)


def set_param(elem, bip_name, ui_name, value):
    """Set a parameter by BuiltInParameter name, falling back to UI name."""
    p = None
    bip = getattr(BuiltInParameter, bip_name, None) if bip_name else None
    if bip is not None:
        p = elem.get_Parameter(bip)
    if p is None and ui_name:
        p = elem.LookupParameter(ui_name)
    if p is None or p.IsReadOnly:
        return False
    try:
        st = p.StorageType
        if st == StorageType.Integer:
            p.Set(int(value))
        elif st == StorageType.Double:
            p.Set(float(value))
        elif st == StorageType.String:
            p.Set(str(value))
        elif st == StorageType.ElementId:
            p.Set(value)
        return True
    except Exception:
        return False


def find_tick(name_parts):
    """Find an arrowhead / tick mark type, e.g. 'Diagonal 3mm'."""
    arrow_bip = getattr(BuiltInParameter, "ARROW_TYPE", None)
    types = list(FilteredElementCollector(doc).OfClass(ElementType))
    for part in name_parts:
        for t in types:
            try:
                is_arrow = t.FamilyName == "Arrowhead" or (
                    arrow_bip is not None and
                    t.get_Parameter(arrow_bip) is not None)
                n = t.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
                n = n.AsString() if n else ""
                if is_arrow and part.lower() in (n or "").lower():
                    return t.Id
            except Exception:
                continue
    return None


# ---------------------------------------------------- dimension style
def get_or_create_dim_type():
    linear = [d for d in FilteredElementCollector(doc).OfClass(DimensionType)
              if d.StyleType == DimensionStyleType.Linear]
    for d in linear:
        nm = d.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM).AsString()
        if nm == STYLE_NAME:
            log.append("Using existing dimension style '%s'" % STYLE_NAME)
            return d
    if not linear:
        raise Exception("No linear dimension type in project to duplicate.")

    # Prefer duplicating a 'Standard'-ish linear style
    base = linear[0]
    for d in linear:
        nm = d.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM).AsString()
        if "standard" in nm.lower() or "linear" in nm.lower():
            base = d
            break

    new_t = base.Duplicate(STYLE_NAME)

    blue = 0 + 0 * 256 + 255 * 65536  # Revit colour int = R + G*256 + B*65536
    set_param(new_t, "LINE_COLOR", "Color", blue)
    set_param(new_t, "TEXT_SIZE", "Text Size", TEXT_SIZE_MM * MM)
    set_param(new_t, "TEXT_FONT", "Text Font", "Arial")
    set_param(new_t, "DIM_TEXT_BACKGROUND", "Text Background", 1)  # transparent
    set_param(new_t, "TEXT_DIST_TO_LINE", "Text Offset", 1.0 * MM)
    set_param(new_t, "LINE_PEN", "Line Weight", 1)
    set_param(new_t, "WITNS_LINE_GAP_TO_ELT", "Witness Line Gap to Element", 0.0)
    set_param(new_t, "WITNS_LINE_EXTENSION", "Witness Line Extension", 1.5 * MM)
    set_param(new_t, None, "Dimension Line Extension", 1.5 * MM)
    tick = find_tick(["Diagonal 3mm", "Diagonal 2mm", "Diagonal"])
    if tick is not None:
        set_param(new_t, None, "Tick Mark", tick)
    log.append("Created dimension style '%s' from '%s'"
               % (STYLE_NAME,
                  base.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM).AsString()))
    return new_t


# ---------------------------------------------------- selection filters
NS = "PlumbDims_" + uuid.uuid4().hex  # unique per run (PythonNet needs it)


PLUMB_CAT = str(ElementId(BuiltInCategory.OST_PlumbingFixtures))


def is_plumbing(e):
    try:
        return e.Category is not None and str(e.Category.Id) == PLUMB_CAT
    except Exception:
        return False


class FixtureRefFilter(ISelectionFilter):
    """Allows picking points / references on plumbing fixtures (Tab cycles)."""
    __namespace__ = NS

    def AllowElement(self, e):
        return is_plumbing(e)

    def AllowReference(self, r, p):
        try:
            return is_plumbing(doc.GetElement(r))
        except Exception:
            return False


# ---------------------------------------------------- geometry helpers
def edge_line(edge_ref):
    """Return (p0, unit direction) of the picked edge, flattened to XY."""
    el = doc.GetElement(edge_ref)
    geo = el.GetGeometryObjectFromReference(edge_ref)
    crv = geo.AsCurve() if isinstance(geo, Edge) else geo
    if not isinstance(crv, Curve):
        raise Exception("Picked object is not an edge.")
    p0 = flat(crv.GetEndPoint(0))
    p1 = flat(crv.GetEndPoint(1))
    if p0.DistanceTo(p1) < 1e-6:
        raise Exception("Picked edge is vertical / zero length in plan.")
    if not isinstance(crv, Line):
        log.append("Warning: slab edge is curved - using its chord.")
    return p0, p1.Subtract(p0).Normalize()


def fixture_point(fi):
    loc = fi.Location
    if isinstance(loc, LocationPoint):
        return flat(loc.Point)
    bb = fi.get_BoundingBox(view) or fi.get_BoundingBox(None)
    return flat(bb.Min.Add(bb.Max).Multiply(0.5))


REF_TYPES = [
    ("CenterFrontBack", "Y"), ("CenterLeftRight", "X"),
    ("Front", "Y"), ("Back", "Y"), ("Left", "X"), ("Right", "X"),
    ("StrongReference", None), ("WeakReference", None),
]


def ref_key(r):
    try:
        return r.ConvertToStableRepresentation(doc)
    except Exception:
        return str(r)


def is_family_ref_plane(fi, r):
    """True if r is one of the family's reference planes / lines."""
    try:
        t = fi.GetReferenceType(r)
        return str(t) != "NotAReference"
    except Exception:
        return False


def candidate_refs(fi, edge_normal):
    """All family reference planes that could be parallel to the edge."""
    tf = fi.GetTransform()
    axes = {"X": flat(tf.BasisX).Normalize(), "Y": flat(tf.BasisY).Normalize()}
    out, keys = [], set()

    def add(r):
        k = ref_key(r)
        if k not in keys:
            keys.add(k)
            out.append(r)

    if REF_PLANE_NAME:
        try:
            r = fi.GetReferenceByName(REF_PLANE_NAME)
            if r is not None:
                add(r)
        except Exception:
            pass
    for tname, axis in REF_TYPES:
        rtype = getattr(FamilyInstanceReferenceType, tname, None)
        if rtype is None:
            continue
        if axis and abs(axes[axis].DotProduct(edge_normal)) < 0.999:
            continue  # plane is not parallel to the slab edge
        for r in fi.GetReferences(rtype):
            add(r)
    return out


def try_dim(edge_ref, fref, dim_line, dim_type, keep):
    """Create a dimension; keep it or roll back. Returns (dim, value)."""
    ra = ReferenceArray()
    ra.Append(edge_ref)
    ra.Append(fref)
    st = SubTransaction(doc)
    st.Start()
    try:
        dim = doc.Create.NewDimension(view, dim_line, ra, dim_type)
        doc.Regenerate()
        val = dim.Value if dim is not None else None
        if val is None:
            st.RollBack()
            return None, None
        if keep:
            st.Commit()
            return dim, val
        st.RollBack()
        return None, val
    except Exception:
        st.RollBack()
        return None, None


def keynote_of(fi):
    for e in (fi, doc.GetElement(fi.GetTypeId())):
        if e is None:
            continue
        p = e.get_Parameter(BuiltInParameter.KEYNOTE_PARAM)
        if p is not None and p.HasValue:
            s = p.AsString()
            if s:
                return s
    return ""


# ---------------------------------------------------------------- main
OUT = None
PROMPT = ("Hover a fixture, press TAB to highlight the reference plane, click. "
          "Repeat for each fixture, then click Finish (green tick)")
if view.ViewType not in (ViewType.FloorPlan, ViewType.CeilingPlan,
                         ViewType.EngineeringPlan, ViewType.AreaPlan):
    OUT = "Open a plan view (e.g. 14 - SLAB PLAN) before running."
else:
    try:
        edge_ref = uidoc.Selection.PickObject(
            ObjectType.Edge, "Pick the SLAB EDGE to dimension from")
        try:
            picks = uidoc.Selection.PickObjects(
                ObjectType.PointOnElement, FixtureRefFilter(), PROMPT)
        except Exception as ex:
            if is_cancel(ex):
                raise
            # selection filter unsupported by this Python engine - pick freely
            picks = uidoc.Selection.PickObjects(ObjectType.PointOnElement, PROMPT)

        p0, d = edge_line(edge_ref)
        n = XYZ(-d.Y, d.X, 0)  # slab edge normal in plan
        z = 0.0
        try:
            z = view.GenLevel.Elevation
        except Exception:
            pass

        TransactionManager.Instance.EnsureInTransaction(doc)
        dim_type = get_or_create_dim_type()
        created, done = [], set()

        for pick in picks:
            fi = doc.GetElement(pick)
            if not (isinstance(fi, FamilyInstance) and is_plumbing(fi)):
                continue
            name = "%s [%s]" % (fi.Name, fi.Id.ToString())

            # Where the user clicked (falls back to the fixture origin)
            try:
                C = flat(pick.GlobalPoint)
            except Exception:
                C = fixture_point(fi)
            Q = p0.Add(d.Multiply(C.Subtract(p0).DotProduct(d)))  # foot on edge
            click_dist = C.DistanceTo(Q)
            if click_dist < 1e-4:
                log.append("Skipped %s: picked point is on the slab edge" % name)
                continue
            dim_line = Line.CreateBound(flat(Q, z), flat(C, z))

            # 1. The reference plane highlighted with TAB, if Revit gave us one
            chosen = None
            if is_family_ref_plane(fi, pick):
                _, v = try_dim(edge_ref, pick, dim_line, dim_type, False)
                if v is not None:
                    chosen = pick
            # 2. Otherwise the family reference plane parallel to the slab
            #    edge that is closest to where you clicked
            if chosen is None:
                best = None
                for r in candidate_refs(fi, n):
                    _, v = try_dim(edge_ref, r, dim_line, dim_type, False)
                    if v is None:
                        continue
                    diff = abs(v - click_dist)
                    if best is None or diff < best[0]:
                        best = (diff, r)
                if best is not None:
                    chosen = best[1]

            if chosen is None:
                log.append("FAILED %s: no reference plane parallel to the "
                           "slab edge (set the family's planes to Is Reference: "
                           "Center (Front/Back) / Center (Left/Right))" % name)
                continue

            key = fi.Id.ToString() + "|" + ref_key(chosen)
            if key in done:
                log.append("Skipped %s: that reference plane is already "
                           "dimensioned" % name)
                continue

            dim, _ = try_dim(edge_ref, chosen, dim_line, dim_type, True)
            if dim is None:
                log.append("FAILED %s: Revit refused the dimension" % name)
                continue
            done.add(key)

            kn = keynote_of(fi)
            if kn:
                try:
                    dim.Below = kn
                except Exception:
                    set_param(dim, None, "Below", kn)
            else:
                log.append("Note: %s has no keynote" % name)

            set_param(dim, "DIM_LEADER", "Leader", 1)
            set_param(dim, None, "Baseline Offset", BASELINE_OFFSET_MM * MM)

            created.append(dim)
            log.append("Dimensioned %s = %.0f mm  keynote '%s'"
                       % (name, dim.Value * 304.8, kn))

        TransactionManager.Instance.TransactionTaskDone()
        log.insert(0, "%d of %d picks dimensioned" % (len(created), len(picks)))
        OUT = log

    except Exception as ex:
        try:
            TransactionManager.Instance.ForceCloseTransaction()
        except Exception:
            pass
        OUT = "Cancelled by user." if is_cancel(ex) else "Error: %s" % ex
