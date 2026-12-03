# Plumbing Fixture Dimensions (Dynamo for Revit)

`PlumbingFixtureDims.dyn` dimensions plumbing fixtures from a slab edge.
`PlumbingFixtureDims.py` is the same code as the graph's Python node, kept here for reference.

## Use
1. Open a plan view (for example *14 - SLAB PLAN*).
2. Run the graph from **Dynamo Player** (or from Dynamo with Run set to Manual).
3. Pick the **slab edge**.
4. For each fixture, hover over it and press **Tab** until the reference plane you want is
   highlighted, then click. Click **Finish** (the green tick on the Options Bar) when done.
   The dimension line passes through the point you click.

## What it does
- Creates the **Standard Dimension_Penetration** linear style the first time it runs, by
  duplicating an existing linear style and setting Dimension String Type = Baseline, a blue colour, 2.5 mm Arial text, a
  transparent background and a diagonal tick. If the style already exists, it is used as it is, except that Dimension String Type is set to Baseline.
- Draws **one baseline dimension** from the slab edge to every reference plane you
  picked (the strings stack using the Baseline Offset). It is placed where you first
  click. Each string goes to the reference plane you highlighted with Tab. If Revit hands back only the fixture rather than the plane, the
  script uses the family reference plane that is parallel to the edge and nearest to
  where you clicked. Rotated and mirrored fixtures are handled.
- Writes each fixture's **Keynote** (instance keynote first, otherwise type keynote) to the
  **Below** text of that fixture's string.
- Turns **Leader** on and sets **Baseline Offset** to 7 mm.
- Tests every reference in a hidden transaction first. A reference Revit rejects is left
  out and listed in the report, so no "references are invalid" error dialog appears.
- Marks itself to run again after each run, so pressing Run repeatedly works without re-wiring.
- Shows a report in the Watch node: what was dimensioned, what was skipped, and why.

## Inputs
| Input | Default |
|---|---|
| Run (spare toggle: flip it to force a re-run if Run ever does nothing) | true |
| Dimension Style Name | Standard Dimension_Penetration |
| Text Size (mm) | 2.5 |
| Baseline Offset (mm) | 7 |
| Fixture Ref Plane Name (optional) | blank (a named plane to add to the planes considered) |

## Notes
- The fixture families need their centre reference planes set to *Center (Front/Back)* /
  *Center (Left/Right)* (Is Reference), or a named plane typed into the last input.
- The Python engine is CPython3. On Dynamo 3.x, if CPython3 isn't available, pick
  PythonNet3 from the node's engine dropdown. The code runs unchanged on IronPython2 as well.
- Slab edges in linked models aren't supported. Pick an edge of a floor in the host model.
