# -*- coding: utf-8 -*-
"""
Plumbing Fixture Dimensions from Slab Edge
------------------------------------------
Dynamo Python node (works on CPython3 / PythonNet3 and IronPython2).

Workflow when run (best from Dynamo Player):
  1. Pick a SLAB EDGE in the active plan view.
  2. For each fixture: hover it, press TAB until the reference plane you
     want is highlighted, then click. Click Finish (green tick) when done.
  3. ONE baseline dimension is drawn from the slab edge to all the picked
     reference planes (strings stacked by the Baseline Offset), placed at
     your first click. If Revit only returns the fixture, the family
     reference plane parallel to the edge nearest your click is used.
  4. Each fixture's Keynote is written to its string's "Below" text.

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
    ViewType, XYZ, Edge, Curve, ElementId, Transaction, TransactionGroup,
    TransactionStatus, IFailuresPreprocessor, FailureSeverity,
    FailureProcessingResult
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


# ------------------------------------------------ always re-run next time
# Dynamo only re-runs a node when an input changes. When this run
# finishes, mark this node as changed so pressing Run again (Dynamo or
# Dynamo Player) picks a new slab edge and fixtures without re-wiring.
NODE_NAME = "Dimension Plumbing Fixtures from Slab Edge"


def _schedule_rerun():
    try:
        clr.AddReference("DynamoRevitDS")
        from Dynamo.Applications import DynamoRevit
        try:
            model = DynamoRevit.RevitDynamoModel
        except Exception:
            model = DynamoRevit().RevitDynamoModel
        if model is None:
            return

        def _on_done(sender, args):
            try:
                model.EvaluationCompleted -= _on_done
            except Exception:
                pass
            try:
                for nd in model.CurrentWorkspace.Nodes:
                    if nd.Name == NODE_NAME or \
                            "PythonNode" in nd.GetType().Name:
                        nd.MarkNodeAsModified(True)
            except Exception:
                pass

        model.EvaluationCompleted += _on_done
    except Exception:
        pass  # not critical - the Run toggle still forces a re-run


_schedule_rerun()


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
def string_type_param(dim_type):
    """Find the 'Dimension String Type' parameter on a dimension style."""
    for bip_name in ("LINEAR_DIM_TYPE", "DIM_STYLE_DIM_STRING_TYPE",
                     "DIM_STRING_TYPE"):
        bip = getattr(BuiltInParameter, bip_name, None)
        if bip is not None:
            p = dim_type.get_Parameter(bip)
            if p is not None:
                return p
    p = dim_type.LookupParameter("Dimension String Type")
    if p is not None:
        return p
    for p in dim_type.Parameters:  # any parameter whose name mentions it
        try:
            if "string type" in p.Definition.Name.lower():
                return p
        except Exception:
            pass
    return None


def make_baseline(dim_type):
    """Set 'Dimension String Type' to Baseline and check it took."""
    p = string_type_param(dim_type)
    if p is None or p.IsReadOnly:
        log.append("Warning: 'Dimension String Type' not found or read-only - "
                   "set it to Baseline in Edit Type.")
        return False

    def reads_baseline():
        try:
            return (p.AsValueString() or "").strip().lower() == "baseline"
        except Exception:
            return False

    if reads_baseline():
        return True
    original = p.AsInteger()
    for v in (1, 0, 2, 3):  # try each value until it reads "Baseline"
        try:
            p.Set(v)
            doc.Regenerate()
            if reads_baseline():
                log.append("Set '%s' Dimension String Type = Baseline" % STYLE_NAME)
                return True
        except Exception:
            pass
    try:
        p.Set(original)
    except Exception:
        pass
    log.append("Warning: could not set Dimension String Type to Baseline "
               "(currently '%s'). Set it in Edit Type." % p.AsValueString())
    return False


def get_or_create_dim_type():
    linear = [d for d in FilteredElementCollector(doc).OfClass(DimensionType)
              if d.StyleType == DimensionStyleType.Linear]
    for d in linear:
        nm = d.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM).AsString()
        if nm == STYLE_NAME:
            log.append("Using existing dimension style '%s'" % STYLE_NAME)
            make_baseline(d)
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
    make_baseline(new_t)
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


def ref_name(fi, r):
    try:
        return fi.GetReferenceName(r) or ""
    except Exception:
        return ""


def candidate_refs(fi, edge_normal):
    """The family's own reference planes that could be parallel to the edge.
    These are clean references (no picked point) so they stay valid."""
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


def matches_pick(fi, cand, pick):
    """Is this family reference the plane that was Tab-highlighted?"""
    ck, pk = ref_key(cand), ref_key(pick)
    if ck == pk or pk.startswith(ck + ":") or ck.startswith(pk + ":"):
        return True
    cn, pn = ref_name(fi, cand), ref_name(fi, pick)
    return bool(cn) and cn == pn


# ------------------------------------------- failure-safe transactions
ERRORS = []


class FailCatcher(IFailuresPreprocessor):
    """Swallows warnings; on errors rolls back silently (no Revit dialog)."""
    __namespace__ = NS

    def PreprocessFailures(self, fa):
        bad = False
        for f in fa.GetFailureMessages():
            if f.GetSeverity() == FailureSeverity.Warning:
                fa.DeleteWarning(f)
            else:
                bad = True
                try:
                    ERRORS.append(f.GetDescriptionText())
                except Exception:
                    ERRORS.append("Revit error")
        if bad:
            return FailureProcessingResult.ProceedWithRollBack
        return FailureProcessingResult.Continue


def safe_dim(edge_ref, frefs, line, dim_type, name):
    """Create a dimension in its own transaction. Returns (dim, value) or
    (None, None) if Revit rejects it - without showing an error dialog."""
    del ERRORS[:]
    t = Transaction(doc, name)
    fho = t.GetFailureHandlingOptions()
    fho.SetFailuresPreprocessor(FailCatcher())
    fho.SetClearAfterRollback(True)
    t.SetFailureHandlingOptions(fho)
    t.Start()
    try:
        ra = ReferenceArray()
        ra.Append(edge_ref)
        for r in frefs:
            ra.Append(r)
        dim = doc.Create.NewDimension(view, line, ra, dim_type)
        doc.Regenerate()
        val = dim.Value if dim is not None else None
        if dim is None:
            t.RollBack()
            return None, None
        if t.Commit() != TransactionStatus.Committed or ERRORS:
            return None, None
        if val is None:  # multi-segment: report total
            try:
                val = max([sg.Value for sg in dim.Segments])
            except Exception:
                val = 0.0
        return dim, val
    except Exception as ex:
        ERRORS.append(str(ex))
        if t.HasStarted() and not t.HasEnded():
            t.RollBack()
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
            picks = uidoc.Selection.PickObjects(ObjectType.PointOnElement, PROMPT)

        p0, d = edge_line(edge_ref)
        n = XYZ(-d.Y, d.X, 0)  # slab edge normal in plan
        z = 0.0
        try:
            z = view.GenLevel.Elevation
        except Exception:
            pass

        # Dynamo's own transaction is closed; we manage ours so a bad
        # reference is rolled back quietly instead of raising a dialog.
        TransactionManager.Instance.ForceCloseTransaction()

        t = Transaction(doc, "Dimension style")
        t.Start()
        dim_type = get_or_create_dim_type()
        t.Commit()

        # ---- test each pick (all test dimensions are thrown away)
        items = []   # [signed distance, reference, keynote, label]
        first_foot = None
        edge_ok = False
        tg = TransactionGroup(doc, "Test references")
        tg.Start()
        for pick in picks:
            fi = doc.GetElement(pick)
            if not (isinstance(fi, FamilyInstance) and is_plumbing(fi)):
                continue
            name = "%s [%s]" % (fi.Name, fi.Id.ToString())
            try:
                C = flat(pick.GlobalPoint)
            except Exception:
                C = fixture_point(fi)
            Q = p0.Add(d.Multiply(C.Subtract(p0).DotProduct(d)))  # foot on edge
            signed = C.Subtract(p0).DotProduct(n)
            if abs(signed) < 1e-4:
                log.append("Skipped %s: picked point is on the slab edge" % name)
                continue
            if first_foot is None:
                first_foot = Q
            test_line = Line.CreateBound(flat(Q, z), flat(C, z))

            tested = []  # (is Tab-picked plane, |diff to click|, ref, value)
            for r in candidate_refs(fi, n):
                _, v = safe_dim(edge_ref, [r], test_line, dim_type, "test")
                if v is None:
                    continue
                edge_ok = True
                tested.append((not matches_pick(fi, r, pick),
                               abs(v - abs(signed)), r, v))
            if not tested:
                log.append("FAILED %s: no valid reference plane parallel to the "
                           "slab edge (set the family's planes to Is Reference: "
                           "Center (Front/Back) / Center (Left/Right))" % name)
                continue
            tested.sort(key=lambda x: (x[0], x[1]))  # Tab-picked first, else nearest
            _, _, chosen, val = tested[0]

            sd = val if signed > 0 else -val
            kn = keynote_of(fi)
            if not kn:
                log.append("Note: %s has no keynote" % name)
            dup = None
            for it in items:
                if abs(it[0] - sd) < 0.5 * MM:
                    dup = it
                    break
            if dup is not None:
                if kn and kn not in dup[2].split(" / "):
                    dup[2] = (dup[2] + " / " + kn) if dup[2] else kn
                log.append("Note: %s is at the same distance as %s - keynotes "
                           "combined" % (name, dup[3]))
                continue
            items.append([sd, chosen, kn, name])
        tg.RollBack()

        if not items:
            if picks and not edge_ok:
                log.append("The slab edge could not be dimensioned to. Pick the "
                           "top edge of a floor in this model (not a linked one).")
            OUT = log + ["Nothing to dimension."]
        else:
            # ---- one baseline dimension, ordered outward from the edge
            items.sort(key=lambda it: abs(it[0]))
            lo = min([0.0] + [it[0] for it in items])
            hi = max([0.0] + [it[0] for it in items])
            a = first_foot.Add(n.Multiply(lo))
            b = first_foot.Add(n.Multiply(hi))
            dim_line = Line.CreateBound(flat(a, z), flat(b, z))

            dim, _ = safe_dim(edge_ref, [it[1] for it in items], dim_line,
                              dim_type, "Plumbing fixture dimensions")
            if dim is None and len(items) > 1:
                # Find which reference Revit rejects when combined: add them
                # one at a time and keep only those that work together.
                first_err = "; ".join(ERRORS)
                good = []
                tg = TransactionGroup(doc, "Test combined")
                tg.Start()
                for it in items:
                    trial = [g[1] for g in good] + [it[1]]
                    d2, _ = safe_dim(edge_ref, trial, dim_line, dim_type, "test")
                    if d2 is not None:
                        good.append(it)
                    else:
                        log.append("Left out %s: Revit rejected its reference "
                                   "(%s)" % (it[3], first_err or "invalid"))
                tg.RollBack()
                items = good
                if items:
                    dim, _ = safe_dim(edge_ref, [it[1] for it in items],
                                      dim_line, dim_type,
                                      "Plumbing fixture dimensions")
            if dim is None:
                OUT = log + ["FAILED to create the dimension: %s"
                             % "; ".join(ERRORS or ["unknown error"])]
            else:
                t = Transaction(doc, "Dimension keynotes")
                t.Start()
                if dim.NumberOfSegments == 0:
                    if items[0][2]:
                        dim.Below = items[0][2]
                else:
                    segs = sorted(list(dim.Segments),
                                  key=lambda sg: sg.Value if sg.Value else 0.0)
                    rest = list(items)
                    for sg in segs:
                        if not rest:
                            break
                        sv = sg.Value or 0.0
                        match = min(rest, key=lambda it: abs(abs(it[0]) - sv))
                        if abs(abs(match[0]) - sv) > 1 * MM:
                            match = rest[0]  # continuous style: use order
                        rest.remove(match)
                        if match[2]:
                            try:
                                sg.Below = match[2]
                            except Exception:
                                pass
                set_param(dim, "DIM_LEADER", "Leader", 1)
                set_param(dim, None, "Baseline Offset", BASELINE_OFFSET_MM * MM)
                t.Commit()

                for it in items:
                    log.append("%s = %.0f mm  keynote '%s'"
                               % (it[3], abs(it[0]) * 304.8, it[2]))
                log.insert(0, "1 dimension with %d strings created" % len(items))
                OUT = log

    except Exception as ex:
        OUT = "Cancelled by user." if is_cancel(ex) else "Error: %s" % ex
