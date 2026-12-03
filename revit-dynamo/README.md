# Plumbing Fixture Dimensions (Dynamo for Revit)

`PlumbingFixtureDims.dyn` dimensions plumbing fixtures from a slab edge.
`PlumbingFixtureDims.py` is the same code as the graph's Python node, kept here for reference.

## Use
1. Open a plan view (for example *14 - SLAB PLAN*).
2. Run the graph from **Dynamo Player** (or from Dynamo with Run set to Manual).
3. Pick the **slab edge**.
4. Pick each plumbing fixture, then click **Finish** (the green tick on the Options Bar).

## What it does
- Creates the **Standard Dimension_Penetration** linear style the first time it runs, by
  duplicating an existing linear style and setting a blue colour, 2.5 mm Arial text, a
  transparent background and a diagonal tick. If the style already exists, it is used as it is.
- Draws one dimension for each fixture, from the slab edge to the fixture's reference plane
  that runs parallel to the edge. It tries *Center (Front/Back)* or *Center (Left/Right)*
  first, then Front/Back/Left/Right, then strong/weak references. Rotated and mirrored
  fixtures are handled.
- Writes each fixture's **Keynote** (instance keynote first, otherwise type keynote) to the
  dimension's **Below** text.
- Turns **Leader** on and sets **Baseline Offset** to 7 mm.
- Shows a report in the Watch node: what was dimensioned, what was skipped, and why.

## Inputs
| Input | Default |
|---|---|
| Run (toggle to re-run in Dynamo) | true |
| Dimension Style Name | Standard Dimension_Penetration |
| Text Size (mm) | 2.5 |
| Baseline Offset (mm) | 7 |
| Fixture Ref Plane Name (optional) | blank (choose automatically) |

## Notes
- The fixture families need their centre reference planes set to *Center (Front/Back)* /
  *Center (Left/Right)* (Is Reference), or a named plane typed into the last input.
- The Python engine is CPython3. On Dynamo 3.x, if CPython3 isn't available, pick
  PythonNet3 from the node's engine dropdown. The code runs unchanged on IronPython2 as well.
- Slab edges in linked models aren't supported. Pick an edge of a floor in the host model.
