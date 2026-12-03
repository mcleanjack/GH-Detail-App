# -*- coding: utf-8 -*-
"""
Plumbing Fixture Dimensions from Slab Edge
------------------------------------------
Dynamo Python node (works on CPython3 / PythonNet3 and IronPython2).

Workflow when run (best from Dynamo Player):
  1. Pick a SLAB EDGE in the active plan view.
  2. Pick plumbing fixtures one by one, then click Finish (green tick)
     on the Options Bar.
  3. One dimension is drawn from the slab edge to each fixture's
     reference plane that runs parallel to the slab edge
     (Center Front/Back or Center Left/Right in the family).
  4. Each fixture's Keynote is written to the dimension's "Below" text.

Inputs:
  IN[0]  Run                (bool)   toggle to force a re-run in Dynamo
  IN[1]  Dimension style    (string) default "Standard Dimension_Penetration"
  IN[2]  Text size (mm)     (number) default 2.5
  IN[3]  Baseline offset mm (number) default 7.0
  IN[4]  Ref plane name     (string) optional - named ref plane in the
                                     family to try first (blank = auto)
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


class FixtureFilter(ISelectionFilter):
    __namespace__ = NS

    def AllowElement(self, e):
        return is_plumbing(e)

    def AllowReference(self, r, p):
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


def fixture_refs(fi, edge_normal):
    """Ordered candidate references whose plane is parallel to the slab edge."""
    tf = fi.GetTransform()
    bx, by = flat(tf.BasisX).Normalize(), flat(tf.BasisY).Normalize()
    # Plane normal for each reference type (family local axes)
    #   Front/Back planes are normal to family Y,
    #   Left/Right planes are normal to family X.
    groups = [
        (FamilyInstanceReferenceType.CenterFrontBack, by),
        (FamilyInstanceReferenceType.CenterLeftRight, bx),
        (FamilyInstanceReferenceType.Front, by),
        (FamilyInstanceReferenceType.Back, by),
        (FamilyInstanceReferenceType.Left, bx),
        (FamilyInstanceReferenceType.Right, bx),
    ]
    out = []
    # 1. A named reference plane, if the user supplied one
    if REF_PLANE_NAME:
        try:
            r = fi.GetReferenceByName(REF_PLANE_NAME)
            if r is not None:
                out.append(r)
        except Exception:
            pass
    # 2. Standard reference types that are parallel to the edge
    for rtype, normal in groups:
        if abs(normal.DotProduct(edge_normal)) > 0.999:
            for r in fi.GetReferences(rtype):
                out.append(r)
    # 3. Last resort: strong / weak references (orientation unknown,
    #    tried inside a sub-transaction)
    for rtype in (FamilyInstanceReferenceType.StrongReference,
                  FamilyInstanceReferenceType.WeakReference):
        for r in fi.GetReferences(rtype):
            out.append(r)
    return out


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
if view.ViewType not in (ViewType.FloorPlan, ViewType.CeilingPlan,
                         ViewType.EngineeringPlan, ViewType.AreaPlan):
    OUT = "Open a plan view (e.g. 14 - SLAB PLAN) before running."
else:
    try:
        edge_ref = uidoc.Selection.PickObject(
            ObjectType.Edge, "Pick the SLAB EDGE to dimension from")
        try:
            refs = uidoc.Selection.PickObjects(
                ObjectType.Element, FixtureFilter(),
                "Pick plumbing fixtures, then click Finish (green tick)")
        except Exception as ex:
            if is_cancel(ex):
                raise
            # selection filter unsupported by this Python engine - pick freely
            refs = uidoc.Selection.PickObjects(
                ObjectType.Element,
                "Pick plumbing fixtures, then click Finish (green tick)")

        fixtures = []
        seen = set()
        for r in refs:
            e = doc.GetElement(r)
            if isinstance(e, FamilyInstance) and is_plumbing(e) \
                    and e.Id.ToString() not in seen:
                seen.add(e.Id.ToString())
                fixtures.append(e)

        p0, d = edge_line(edge_ref)
        n = XYZ(-d.Y, d.X, 0)  # slab edge normal in plan
        z = 0.0
        try:
            z = view.GenLevel.Elevation
        except Exception:
            pass

        TransactionManager.Instance.EnsureInTransaction(doc)
        dim_type = get_or_create_dim_type()
        created = []

        for fi in fixtures:
            name = "%s [%s]" % (fi.Name, fi.Id.ToString())
            P = fixture_point(fi)
            Q = p0.Add(d.Multiply(P.Subtract(p0).DotProduct(d)))  # foot of perpendicular
            if P.DistanceTo(Q) < 1e-4:
                log.append("Skipped %s: sits on the slab edge" % name)
                continue
            dim_line = Line.CreateBound(flat(Q, z), flat(P, z))

            dim = None
            for fref in fixture_refs(fi, n):
                ra = ReferenceArray()
                ra.Append(edge_ref)
                ra.Append(fref)
                st = SubTransaction(doc)
                st.Start()
                try:
                    dim = doc.Create.NewDimension(view, dim_line, ra, dim_type)
                    doc.Regenerate()
                    if dim is not None and dim.Value is not None:
                        st.Commit()
                        break
                    st.RollBack()
                    dim = None
                except Exception:
                    st.RollBack()
                    dim = None

            if dim is None:
                log.append("FAILED %s: no reference plane parallel to the "
                           "slab edge (check family has Center (Front/Back) "
                           "and Center (Left/Right) set as references)" % name)
                continue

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
        log.insert(0, "%d of %d fixtures dimensioned" %
                   (len(created), len(fixtures)))
        OUT = log

    except Exception as ex:
        try:
            TransactionManager.Instance.ForceCloseTransaction()
        except Exception:
            pass
        OUT = "Cancelled by user." if is_cancel(ex) else "Error: %s" % ex
