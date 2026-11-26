# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Is

A **FreeCAD Workbench addon** (Python) for parametric linear infrastructure design — alignments (axes), cross-sections, and coordinated engineering views. There is no build step; the workbench runs directly inside FreeCAD.

## CRITICAL: Encoding Rules
- **Trap when writing files with tools:** a `"к"` escape typed into a Write/Edit call can arrive in the file as the real Cyrillic character, silently breaking this rule. After writing code that needs Cyrillic key matching, verify with `grep -nP '[^\x00-\x7F]'` and, if needed, build the escape with `chr(92)` in a small script. Existing code matches layout-dependent keys this way (`'в'` etc.) or by native virtual key.
- NO Cyrillic characters in string literals, docstrings, f-strings, or variable names
- Only ASCII in all executable code
- Cyrillic allowed ONLY in # comments
- Every `.py` file starts with `# -*- coding: utf-8 -*-`
- Reason: FreeCAD on Windows reads .py files as cp1251, UTF-8 Cyrillic bytes cause UnicodeDecodeError
- Migration: old documents with `AlignmentType="Route"` are auto-upgraded to `"Alignment"` on first `execute()` via `_migrate_alignment_type()`

## Testing

There is **no pytest** — FreeCAD has its own isolated Python environment, so tests are plain scripts that build a document and assert on the recomputed result. Most validation is still manual: run FreeCAD and exercise the feature. Ad-hoc scripts are run in the FreeCAD Python Console via `exec(open(r"path\to\script.py").read())`.

Three scripted regression tests live in `tests/`; each takes a couple of seconds, prints `ALL CHECKS PASSED` or a list of failures, and exits non-zero on failure:
- `smoke_profile.py` — alignment → profile geometry path (element table, arc sampling step, profile station range, `ProfileElements` maths). Run after touching alignment or profile geometry. It deliberately imports nothing from `Views/`; the GUI layer is checked structurally via AST in its section 6, because a function accidentally defined at column 0 inside a class body silently truncates the class.
- `smoke_style.py` — alignment display style: properties and defaults, **save + reopen of the document keeps the style**, upgrade of objects that lack the properties, `station_positions` / `format_station` maths.
- `smoke_construction.py` — `AlignmentConstruction` geometry checked through the real `build_elements_with_curves`: tangent arc ends exactly on the clicked point, tangent continuity (arc→arc, arc→line), 3-point arc, fixed radius, radius-handle direction.
- `smoke_spiral.py` — clothoids: `SpiralGeometry` against the textbook formulas (`Ts = (R+p)tan(Δ/2)+k`), closure and tangent continuity of line–clothoid–arc–clothoid–line, left/right mirror symmetry, fitting to the room, the drag solvers, `ClothoidElement` (projection, sign, serialisation), the real alignment object + `CoordinateManager` round trip through clothoids, and transitions reaching over collinear vertices.
- `smoke_offset.py` — pure geometry of derived (offset) alignments: whole / after / before / ranges offset, perpendicular cuts, arc radius `R +- d`, clothoid -> chords, miter at kinks, detach (frozen parts survive a source edit, links close gaps), elements -> PI points round trip.
- `smoke_transform.py` — negative station labels (`PK -0+50.00`), reversing an alignment (points, curves, spirals, sections, profile PVI), extending at the start keeps all old stations.
- `smoke_vprofile.py` — profile geometry as a planar chain (`ProfileGeometry`): Function / Polyline kinds, vertical jump, parabola, arc and transition curves, `z_at` / `grade_at`, serialisation, and the `ProfileEdit` ops (curve keys follow their PVI on insert / delete).
- `smoke_solids.py` — `InfraSolids`: extrusion along a profile (volume, position, offsets, station range, jump splits the solid, section from a shape), arrays along an alignment and a profile, BIM properties, save + reopen.
- `smoke_assembly.py` — parametric section engine (`Assembly.py`): safe expressions, loops, conditions, overrides, sweep / checks, and a `ProfileSolid` built from an assembly.
- `smoke_gaps.py` — deleted figures: gap index bookkeeping, dropping the straights on a gap, deleting a straight / an arc / a parabola, splitting into parts, closing a gap, sections following a split, gaps and reversing, profile gaps.
- `smoke_space.py` — development space (`ProfileSpace`): created with the alignment, follows the axis, profiles link to it, intersections, save / reopen.
- `smoke_table.py` — table view data (`LayoutTable`): rows <-> model, validation, computed columns (PI station, deflection, tangent, built radius, shrink warnings), element rows, appending a straight by bearing / a curve by radius, chain continuity.
- `smoke_ptable.py` — profile table data (`ProfileTable`): rows <-> model, validation (order, jump, duplicates), grades / A / K / tangent / curve stations, element rows, appending a grade, build warnings.
- `smoke_pstyle.py` — profile display style (`ProfileStyle`): detail records, rotation, text formats, properties, save / reopen, upgrade of old profiles.
- `smoke_units.py` — `InfraUnits`: the document's `UnitSystem` (metric vs imperial words), feet factor, `fmt_length`, station unit, nice grid steps.
- `smoke_derived.py` — the FreeCAD object side: derived alignment follows its source on recompute, zones / frozen parts / link survive save + reopen, partial detach, "detach whole" gives an editable independent alignment.
```bash
"/c/Program Files/FreeCAD 1.0/bin/freecadcmd.exe" C:/FreeCAD_Mod/infrastructure/tests/smoke_profile.py
```
**Use forward slashes in the script path from bash** — `C:\FreeCAD_Mod\...` loses its backslashes and fails with "Unknown file". A test that calls `sys.exit(1)` must `sys.stdout.flush()` first, otherwise `freecadcmd` drops the buffered output and a failing run looks silent (only the exit code 1 shows it).

Console helpers for inspecting state:
```python
InfraModel.InfraModel.get_or_create(App.ActiveDocument).print_summary()
InfraModel.InfraModel.get_or_create(App.ActiveDocument).validate_and_report()
from Views.ViewSyncBus import get_bus; get_bus().debug_subscribers()
```

A cheap correctness check without launching FreeCAD — the pure-geometry modules (`AlignmentElements.py`, `ProfileElements.py`) import nothing from FreeCAD except `Vector`, and every file can at least be parse-checked:
```bash
python -c "import ast,io,glob; [ast.parse(io.open(f,encoding='utf-8').read()) for f in glob.glob('**/*.py',recursive=True)]"
```

**Headless runs with `freecadcmd`** — the real geometry path (`execute()`, element building, `CoordinateManager`, profile sampling) can be exercised without the GUI, which is much faster than clicking through FreeCAD:
```bash
"/c/Program Files/FreeCAD 1.0/bin/freecadcmd.exe" C:\path\to\script.py
```
The `Feature` modules (`InfraAlignmentFeature`, `ProfileFeature`) import only `FreeCAD`/`Part`, so they work headless. `Views/` needs PySide2, which system Python lacks but `freecadcmd` ships — so GUI code **can** be exercised headless by running with `QT_QPA_PLATFORM=offscreen` and creating a `QApplication` in the script:
```bash
QT_QPA_PLATFORM=offscreen "/c/Program Files/FreeCAD 1.0/bin/freecadcmd.exe" C:/path/to/script.py
```
That is enough to instantiate `PlanView`, call `builder.handle_click(x, y)` / `handle_key(QKeyEvent)` and the edit-mode drag methods, and assert on `Points` / `CurveParams` / `Elements`. It checks logic, not looks or real mouse input, so such scripts are scratch checks, not part of the smoke suite. Traps:
- **The script path must be pure ASCII.** `freecadcmd` fails with a bare "Unknown exception while processing file" on a path containing Cyrillic — the same cp1251 issue as the source-encoding rule above. Keep scratch scripts outside `C:\Users\<Cyrillic name>\`.
- Errors inside the script surface as `Exception while processing file: ... [message]` on the *first* line of output, before FreeCAD's banner, and the partial stdout is printed twice. Read the top of the output, not the bottom.

`sys.path.insert(0, r"C:\FreeCAD_Mod\infrastructure")` at the top of the script is enough to import the workbench packages; `Mod/infrastructure_loader/` does the same thing for the GUI (see Development Setup).

There is no way to run one check in isolation — `smoke_profile.py` is a single linear script with numbered sections `[1]`–`[6]` sharing one document. To iterate on one area, copy the file to the scratchpad and delete the sections you don't need; keep sections 1–2 (they build the axis and the `CoordinateManager` that later sections use).

`.claude/worktrees/` holds a stale snapshot of the repo from an earlier session (no `InfraProfile/`, no `AlignmentElements.py`). It is gitignored and ripgrep skips it, so Grep/Glob results are clean — but `find`, `dir /s`, and `os.walk` will surface it. Never edit or cite files from there.

## Git workflow
- Branch per feature: `git checkout -b feature/name`
- Commit after each working feature
- main branch must always load without errors in FreeCAD

## Development Setup

**Installation on this machine — a loader shim, not a copy.** The repo lives at `C:\FreeCAD_Mod\infrastructure` and is *not* copied into FreeCAD's `Mod/`. Instead `%APPDATA%\FreeCAD\Mod\infrastructure_loader\` holds two tiny files that point back here:
- `Init.py` — inserts `C:\FreeCAD_Mod\infrastructure` into `sys.path`
- `InitGui.py` — same, then `exec(open(...\InitGui.py).read())` on the repo's own `InitGui.py`

So **edits to the working tree are live** — restart FreeCAD and they take effect. Never "install" by copying the folder into `Mod/`; that creates a second, stale copy that shadows this one. (`README.md` still describes the copy-and-Addon-Manager route, which does not apply here.)

**Requirements:** FreeCAD 1.0+, Python 3.8+

**IDE:** The project includes `infrastructure.sln` / `infrastructure.pyproj` for Visual Studio with Python Tools. Type stubs in `stubs/` provide FreeCAD/FreeCADGui autocomplete.

**Backlog:** `задачи.txt` at the repo root is the informal task list (Russian). `README.md` is partly aspirational — it documents a `package.xml` and Addon Manager listing that do not exist yet, and still uses the old `Route` type name.

**Reloading during development** (in FreeCAD Python console):
```python
import importlib, InfraAlignment.InfraAlignmentFeature as m; importlib.reload(m)
```
Only the explicitly reloaded module is refreshed — deep imports are not re-executed. For changes to `InitGui.py` or entry-point wiring, restart FreeCAD.

## Architecture

### Entry Points

- `Init.py` — module load, sets `INFRASTRUCTURE_PATH` and version
- `InitGui.py` — `InfrastructureWorkbench` class:
  - `Initialize()` — registers commands/menus/toolbars
  - `Activated()` — attaches `InfraDocumentObserver` and `ViewSyncBus._DocumentObserver`
  - `Deactivated()` — detaches both observers (mirrors `Activated()`)
  - `setupContextMenu()` — builds the Infrastructure submenu via `ContextMenu/InfraContextMenu.py`
- Icons are SVG files in `Icons/`; commands reference them in `GetResources()` as `"Pixmap": os.path.join(icons_dir, "name.svg")`

### Core Modules

**`InfraModel/`** — singleton document registry. `InfraModel.get_or_create(doc)` is the entry point for all object lookups. Tracks alignment and section objects; all queries go through here. InfraModel is **not** a FreeCAD FeaturePython object — it reads from `doc.Objects` on every call (no internal cache), so it's always in sync with the document and needs no separate save.

Key query methods: `get_alignments()`, `get_sections()`, `nearest_section(alignment, station)`, `get_structures_on_alignment(alignment_obj)`, `validate()` (returns list of error strings). `print_summary()` and `validate_and_report()` write to the FreeCAD console. Internal helpers `_is_alignment`, `_is_section`, `_is_profile` identify object types via `PROXY_TYPE`.

**`InfraAlignment/`** — the primary geometric object (a `FeaturePython` storing a `Part.Wire` in world coordinates). Two subtypes: `Alignment` (main road axis) and `Structure` (linked to a parent Alignment via `ParentAlignment`). Factory: `make_infra_alignment(name, alignment_type)`. After creation, call `attach_view_provider(obj)` from `InfraAlignmentViewProvider` to wire up the 3D view representation.

Key properties: `Points` (VectorList, PI points — primary user input), `CurveParams` (JSON string, arcs at PIs), `Elements` (JSON string, computed element table — read-only), `TotalLength` (read-only), `AlignmentType` ("Alignment"/"Structure"), `StartStation` (Alignment), `ParentAlignment`/`StationStart`/`StationEnd`/`Offset` (Structure), plus the `Style` group below.

**`InfraAlignment/AlignmentStyle.py`** — display style stored as `App::Property*` properties in group `Style` on the alignment, so it is saved with the document and independent of any open view (this is why closing/reopening Plan views loses nothing). Properties: `LineColor`, `LineWidth`, `LineStyle` (Solid/Dash/Dot/DashDot), `ShowMajorTicks`/`MajorStep`/`MajorTickLength`, `ShowMinorTicks`/`MinorStep`/`MinorTickLength`, `ShowLabels`, `LabelFormat` (`str.format` template with `{pk}`, `{rest}`, `{s}`; default `"PK {pk}+{rest:05.2f}"`), `ShowEndMarks` + `StartText` / `EndText` (templates with `{name}`, `{pk}`, `{rest}`, `{s}`; a long tick and the text at the start and the end of the alignment, drawn by `PlanScene._draw_end_marks`; an empty text draws nothing). **Detailed look (`StyleDetail`).** One JSON property with a record per kind of mark - `major`, `minor`, `start`, `end` (`DETAIL_DEFAULTS`, `parse_detail` fills defaults and repairs bad values, `detail_to_json` stores only differences): tick `tick_color` / `tick_width` / `tick_type` / `tick_side` (Both / Left / Right) / `tick_length`, text `show_text` / `text_format` (None = from the basic style), `font`, `font_size`, `bold` / `italic` / `underline`, `text_color`, `angle` (counter-clockwise) with `angle_ref` (**Sheet** = against the screen, **Alignment** = against the axis direction, `text_rotation` keeps text readable), `text_offset` (m, None = auto), `text_side`, `text_every` (label every N-th major tick). Drawn by `PlanScene._add_tick` / `_add_text` (labels keep `ItemIgnoresTransformations`; `setRotation` still applies). The dialog `Views/StyleDialog.py` ("Display settings..." in the panel or the alignment's right-click menu) edits it and writes the basic properties where they exist (`MajorTickLength`, `ShowLabels`, `LabelFormat`, `StartText` ...), so panel and dialog agree. `ensure_style_properties(obj)` is idempotent — called from `__init__` and from `execute()`, which is how documents saved before the style existed are upgraded. `read_style(obj)` returns a plain dict with defaults for anything missing and never raises; views read style only through it. `station_positions(start, total, major, minor, ...)` places ticks on multiples of the step in **absolute** station (so `StartStation=50` still puts major ticks on PK 1+00), and `format_station` falls back to the default template on a broken user template. Style property names are in `STYLE_PROP_NAMES`; `ViewSyncBus._DocumentObserver` turns a change of any of them into `alignment_changed`, which redraws the plan. The module imports nothing from FreeCAD.

**`InfraAlignment/AlignmentConstruction.py`** — pure 2D geometry for interactive construction (no FreeCAD, no Qt; tested by `smoke_construction.py`). Everything returns an "arc info" dict (`start`, `end`, `pi`, `radius`, `delta`, `tl`, `direction`, `t_in`, `t_out`): `tangent_arc(p0, t, p1)`, `tangent_arc_fixed_radius(p0, t, R, cursor)`, `three_point_arc(a, m, b)`; plus `arc_polyline`, `arc_midpoint`, `project_on_ray`, `radius_from_handle`, `last_segment_direction`. `append_arc(points, curves, info)` turns an arc into the stored form: **PI and end point are appended to `Points` and the PI index gets `{"type": "Arc", "radius": R}`** — an arc is never stored as a separate object, so the existing PI handles and `AlignmentGeometryEditor` keep working. One PI vertex cannot represent a deflection of 170° or more, so such arcs are rejected (`MAX_DELTA`).

**`InfraAlignment/SpiralGeometry.py`** — pure 2D geometry of "spiral – arc – spiral" at a PI (no FreeCAD, no Qt; tested by `smoke_spiral.py`). Model: the PI, the two tangent directions and the arc radius stay fixed; an entry clothoid `L1` and/or exit clothoid `L2` are inserted, so the curve starts and ends further from the PI (`TS → SC → CS → ST`, TS/ST on the tangents). `spiral_arc_spiral(pi, t_in, t_out, R, L1, L2)` integrates the displacements numerically and solves `TS→ST = ts1·t_in + ts2·t_out` as a 2×2 system, so it is correct for **unequal and one-sided** transitions (and gives `R·tan(Δ/2)` for none). `fit_spirals` shrinks the transitions (both together, to at most 90 % of the deflection, then to the room in the neighbouring straights), and as a last resort reduces the radius — the same rule the arc-only builder always had. `max_spiral_length`, `solve_spiral_length` (length that puts a dragged clothoid end under the cursor; the metric is monotone, so it bisects) and `radius_for_midpoint` (radius handle when transitions exist) serve the plan handles; `sample_curve` gives a polyline for previews. `default_spiral_length(R)` is `max(5, R/4)`. A clothoid turns by `L/(2R)`; left turn = CCW = `sigma +1`.

**`InfraAlignment/OffsetGeometry.py` + `DerivedAlignment.py`** — derived (offset) alignments. `OffsetGeometry` is pure (no FreeCAD document, no Qt; tested by `smoke_offset.py`) and works in LOCAL stations of the source element table. The offset is piecewise constant: `BaseOffset` + zones `{"from","to","offset"}` (None = open end, + = right of travel); where it changes the axis jumps along the **normal** at that station (a perpendicular cut, a `LineElement` link). Line -> Line, Arc -> concentric Arc (`R+d` for a left turn with a right offset, `R-d` for a right turn), Clothoid -> short chords (its offset is not a clothoid); kinks between two offset straights are mitered (`_miter`, limited, else a bevel link). `compose()` returns segments (`live` / `frozen` / `link`); `detach_ranges()` freezes the current shape of ranges as world-coordinate element dicts; `elements_to_points_curves()` turns an element chain back into PI points + `CurveParams` (arcs of 150 deg or more are split). `DerivedAlignment` owns the properties (group `Derived`, added by `ensure_derived_properties`, called from `__init__` and `execute()` so old documents upgrade): `SourceAlignment` (link — also gives the recompute dependency), `BaseOffset`, `OffsetZones` JSON, `DetachedParts` JSON. **Stations in these properties are ABSOLUTE** (StartStation included, what the user sees); they are converted to local only while building. `InfraAlignmentFeature.execute()` branches to `_execute_derived` when `SourceAlignment` is set; `Points` of a derived alignment are display-only vertices of the element chain, so every plan routine that reads `Points` keeps working — **but the edit handles are disabled for it** (`AlignmentEditMode._is_derived`). `make_offset_alignment`, `detach(obj, mode, s1, ranges)`, `make_independent` (cuts the link and writes editable `Points`/`CurveParams`), `dependents_of`. Limitation: a partly detached alignment cannot be edited with handles — only a full detach gives editable PI points.

**`InfraAlignment/AlignmentElements.py`** — geometry element classes that compose an alignment, mirroring Civil 3D / Topomatic Robur segment-based architecture:
- `LineElement(station_start, start_pt, end_pt)` — straight segment, full implementation
- `ArcElement(station_start, start_pt, bearing_start_deg, radius, length, direction)` — circular arc, full implementation
- `ClothoidElement(station_start, start_pt, bearing_start_deg, radius_start, radius_end, length, direction)` — Euler spiral (use `float("inf")` for the straight end). Position is integrated numerically (Simpson, once, into a 48-node table) and interpolated with cubic Hermite segments; `project_point` is a node search + golden section, so `CoordinateManager.world_to_station` works through clothoids (it calls `project_point` on **every** element — a stub that raises would break the status bar and sections). `sample(n)` returns points for drawing/wire building.
- `build_elements_from_points(points)` — builds LineElements from PI point list (straight lines only)
- `build_elements_with_curves(points, curve_params)` — builds elements with arc insertion at PIs. `curve_params` is a **dict keyed by PI index as a string**: `{"1": {"type": "Arc", "radius": 100.0, "spiral_in": 40.0, "spiral_out": 40.0}}`. `spiral_in` / `spiral_out` (metres, optional, either or both) are the lengths of the entry / exit clothoid; anything that rewrites `CurveParams` must carry them along (`AlignmentGeometryEditor` copies them for rows it keeps). Endpoints (index 0 and N-1) cannot carry a curve. This is the parsed form of the `CurveParams` JSON property; back-to-back arcs work via an `effective_start` pointer. **With transitions the straight is the whole run of collinear vertices without a curve**, not only the segment next to the PI: the builder pops the preceding collinear `Line` elements to reach back, looks ahead over collinear vertices, and skips the ones the curve end has passed (`_collinear`, `_spiral_curve_elements`). This matters because the construction tools always leave a collinear vertex at the start of a tangent arc; without it a transition would be scaled to zero. The tangent length is clamped to `min(len_in, len_out)` — an arc may use the **whole** adjacent segment (it used to be `0.95×`, which made a tangent arc miss its clicked end point)
- `serialize_elements(elements)` / `deserialize_elements(json_str)` — JSON storage

Each element implements: `point_at(s_local)`, `tangent_at(s_local)`, `normal_at(s_local)`, `bearing_at(s_local)`, `project_point(point)`, `to_dict()`. `tangent_at` is the **direction of travel** (an arc heading east at its start returns east). It pointed backwards until the construction work, which made `bearing_at` 180° off on arcs and flipped normals and the sign of `n` in `world_to_station`; `bearing_at(length)` of an arc now equals the stored `bearing_end`.

The `Elements` JSON property stores the computed element table (written by `execute()`, read by `CoordinateManager`). Adding a new element type requires only a new subclass — `CoordinateManager` calls the element's own methods without knowing the type.

**The `Elements` JSON is a cross-module contract, not a private cache.** Several modules parse it directly with `json.loads(axis.Elements)` instead of going through `CoordinateManager` — notably `InfraProfile/ProfileCommands._seed_pvi_from_axis` and `ProfileFeature._collect_stations`, which read `type`, `station_start`, `length`, and (for arcs) `radius` to place PVI at element boundaries and to sample arcs at a fixed angular step. Changing a `to_dict()` key breaks those consumers silently. Current keys:
- all: `type` (`"Line"`/`"Arc"`/`"Clothoid"`), `station_start`, `length`
- `Line`: `start`, `end` (as `[x, y, z]`)
- `Arc`: `radius`, `direction`, `bearing_start`, `bearing_end`, `start`, `center`
- `Clothoid`: `radius` (the finite radius — same key as an arc, so consumers that sample by radius work unchanged), `radius_start` / `radius_end` (`null` = straight), `param_A`, `direction`, `bearing_start`, `start`
- `Arc` and `Clothoid` cut out of a PI vertex also carry `pi_index`; the plan edit handles use it to find the curve's vertex (older saved tables lack it and fall back to geometric matching until the next recompute)

Stations must always come from this table rather than from `Shape.Edges` cumulative length — the shape is tessellated, so edge lengths disagree with `TotalLength` on curved axes.

Interactive point creation has two modes:
- **Plan View** (primary): `plan_view.start_add_points(obj)` hands input to `Views/AlignmentBuilder` (figure-aware: line / arc, see Views below). RMB or Esc Esc = finish. Used by `Cmd_CreateAlignment_Interactive`.
- **3D View** (fallback): `AlignmentInteractiveHandler(obj).start()` — same LMB/RMB protocol on `SoMouseButtonEvent`.

**`InfraProfile/`** — longitudinal profile geometry that lives in the `(s, z)` space of a parent horizontal axis (`InfraAlignment`). A profile stores PVI points as `(s, z, 0)` vectors (x = station, y = elevation, z ignored) and rebuilds its 3D polyline by mapping each PVI through the parent axis `CoordinateManager`. Unlike `InfraAlignment` (hidden in 3D), a profile is visible in the 3D viewport as a red polyline. Factory: `make_profile(parent_axis, name)`, then `attach_view_provider(obj)`.

Key properties: `PVIPoints` (VectorList, `(s, z, 0)` — primary user input), `ParentAxis` (link to InfraAlignment), `Baked` (Bool), `BakedPoints` (VectorList, read-only), `Length3D` (read-only). **Baking**: `ProfileFeature.bake(obj)` freezes world XYZ into `BakedPoints`, sets `Baked=True`, and clears `ParentAxis`, leaving the profile self-contained with its last shape. It is idempotent (a baked profile is left untouched).

**Baking is implemented but not wired up.** Nothing calls `bake()` — there is no `onDelete` anywhere in the codebase. Deleting an alignment today leaves its profiles with a dangling `ParentAxis` instead of freezing them. Wiring it means adding `onDelete` to `InfraAlignmentViewProvider` that bakes every profile whose `ParentAxis` is this object, *before* returning True to allow the deletion — the axis geometry must still be valid when `bake()` runs.

**`InfraProfile/ProfileGeometry.py` (the current profile model).** A profile is a PLANAR CHAIN in the development plane (x = station s, y = elevation z) made of the SAME elements as a plan alignment (`LineElement`, `ArcElement`, `ClothoidElement`, built by `build_elements_with_curves`, so the construction rules and transition curves are shared) plus `ParabolaElement` (registered in `AlignmentElement.from_dict`). Input: `PVIPoints` (s, z) and `PVICurves` JSON keyed by PVI index: `{"type": "Parabola", "length": L}` (horizontal extent centred on the PVI, clamped to the neighbours) or the plan `CurveParams` form (`Arc` + `radius`, `spiral_in` / `spiral_out`). `ProfileKind`: **Function** (sorted by s; two points at one station = a vertical jump = a vertical `Line`; `z_at(chain, s, side)` with side below / above / first / last at a jump; `grade_at`, `jumps`, `check_function`) or **Polyline** (user order, may loop or overlap). A curve next to a jump is ignored. Chain stations are PATH lengths, not s. `ProfileFeature` adds the properties (`ensure_profile_properties`, also called from `execute` for old documents), writes the chain to `Elements`, and `dense_path(obj, step, extra_step)` returns `(CoordinateManager, [(s, z)])` sampled finely and along curved parts of the axis - the 3D wire, the solids and the arrays all use it. `ProfileElements.py` (grades only) stays for old consumers. `ProfileEdit.py` = pure PVI / curve table operations.

**Profile View editing.** The toolbar has `Edit profiles` (handles + tools hidden otherwise), `New profile` (asks the kind, then add-points), `Add points`, a kind combo, `Parabola` / `Arc` / `Transition` / `No curve` for the selected PVI (right-click a PVI for a menu with a length / radius dialog). `ProfileEditMode` is wired to `ProfileGraphicsView` (press / move / release / keys); all redraws go through `ProfileView._rebuild_scene`, which removes and restores the handles. In add-points mode (`begin_add`, state `INSERT_PVI` + `_persistent`) every click adds a PVI; RMB / Esc finishes. Not done: dragging curve parameters with handles, and tangent-arc construction by clicks like in the plan.

**`InfraSolids/`** - 3D operations on alignments and profiles. `PathFrames` gives frames (origin, forward, right, up) along a profile (`profile_pieces`, split at vertical jumps), at stations (`profile_frames_at`), by profile length (Polyline kind) and on an alignment (`alignment_frame`, plan only). Orientation `Vertical` (default: section in a vertical plane, dz measured vertically) or `Normal`. Local axes of an array copy: X forward, Y left, Z up. `SolidFeatures`: **ProfileSolidFeature** (section polygon `SectionPoints` (n, dz), n + is to the RIGHT = -y when the axis runs east; every frame gets the section, ruled loft; `Step`, `LimitRange` / `FromStation` / `ToStation` ABSOLUTE stations, `OffsetN` / `OffsetZ`; `section_from_shape` reads the section from a closed planar shape placed at a station) and **PathArrayFeature** (`Source`, `Path` = alignment (plan only) or profile (elevation + pitch), `Spacing`, stations, `Rotate`, `Level` at a jump). Both carry `BIMProperties` JSON. Commands `Infra_ExtrudeAlongProfile`, `Infra_ArrayAlongPath` (toolbar Solids, profile context menu). **`Assembly.py`** is the engine of the parametric section (Civil-3D-assembly-like): JSON `params` + `steps` (`point` with `from` / `dn` / `dz` / `slope` / `at`, `shape` with `fill` and `properties`, `repeat` loops, `if` conditions, `{expr}` in names), a safe expression evaluator, `evaluate(assembly, context, overrides)`, `sweep` (behaviour check over stations), `check_result`. `ProfileSolid.AssemblyData` / `AssemblyOverrides` use it: one solid per shape per run of frames with the same vertex count (a changing topology starts a new solid); `ShapeInfo` lists name, fill, properties, volume. **The designer window (draw the section with primitives, dependencies, build / behaviour-check switched by Tab) is NOT built yet** - the engine and data format are what it will edit.

**Deleting figures (gaps).** `InfraAlignment/Gaps.py` (pure) + `AlignmentGaps.py` (document). A GAP is the index `b` of a segment (between PI / PVI `b` and `b+1`) whose straight is deleted; it lives in `Alignment.Gaps` / `Profile.PVIGaps` (JSON). The element chain is built from the WHOLE point list and then `drop_gap_lines` removes the `LineElement`s lying on a gap segment, so curves next to a gap keep their geometry; `chain_pieces` groups a chain into connected runs (wires, drawing and frames are per piece). Deleting a CURVE (`delete_figure`) replaces its vertex by two points (where the curve began and ended) with a gap between them. `prune_orphans` then removes every point no remaining figure uses, so a deleted figure takes its points with it: deleting an end figure just shortens the alignment (no gap), deleting everything leaves 0 points. In Edit mode an emptied alignment / profile restarts drawing by itself (`PlanView.restart_drawing`, `ProfileEditMode.begin_add`) and the panel button `Delete all geometry` does the same on request (`AlignmentGaps.clear`, `clear_profile`); `StartStation` is kept, stations are rebuilt from the new geometry. `gaps_after_delete(gaps, idx, n_before)` needs `n_before` to treat end points. Point insert / delete must shift gaps (`gaps_after_insert` / `gaps_after_delete`; `AG.shift_for_*` in the plan edit mode, `ProfileEditMode` for profiles); `reverse_data` maps them. **Plan:** delete tool (panel, click a figure) leaves the alignment in parts, drawn as red dashed gap lines in Edit mode; right-click a gap = close it with a line; `PlanView._gap_guard` runs when Edit mode ends, the active alignment changes or the view closes: if gaps remain the user is asked (`_ask_split`) and `AG.split_at_gaps` makes one alignment per part (first part stays, others `Label (k)`, style copied, `StartStation` 0, sections re-homed by position; profiles stay with the first part). **Profile:** the same tool just leaves a break (no confirmation). Derived alignments do not honour gaps of their source.

**Table view (`Views/AlignmentTable.py` + `InfraAlignment/LayoutTable.py`).** "Table view..." in the panel's Alignment group and in the alignment's right-click menu (`PlanView.open_table_dialog`, one non-modal window per alignment). Tab **Vertices (PI)**: editable X, Y, radius, spiral in / out (end points take no curve); computed PK of the PI, deflection (L / R, DMS), tangent length and the radius really built (a curve that does not fit is shrunk by the builder - the cell turns orange and the status line says so); Add / Insert / Delete / Up / Down, **Straight by bearing...** (azimuth + length) and **Curve by radius...** (radius, arc length or deflection, side, transitions) append at the end and apply at once (with transitions a short exit straight is added: a curve ending exactly at the last point has no room for them); an empty alignment is started from the table. Tab **Elements**: Line / Curve / Spiral in / Spiral out with stations, length, radius, end points, bearings, delta, tangent, A, turn (read only). Nothing is written until Apply / OK; closing asks; the plan selects the vertex of the selected row; read only for derived alignments and alignments in parts. Curves live per ROW (radius, spirals), so row operations never have to shift `CurveParams`.

**Tangents to the vertices.** For every curve (arc + its transitions, found by `pi_index`) the plan draws the straights continued to the PI: curve start -> PI and PI -> curve end, dashed, translucent (alpha 120), cosmetic, in the scene's own `_layer_construction` group (items carry `setData(3, "noprint")` - scaffolding for any future print / export to skip), in both modes, for every alignment; toolbar `Tangents` toggles the layer. Derived alignments have no `pi_index` on their elements, so they draw none.

**Profile View: the 'Axis Z' line.** The old flat line at z = 0 was the Z coordinate of the alignment's own vertices (`_draw_grade_line`), not a profile; it is drawn only when some vertex has Z != 0 or when the toolbar `Axis Z` is on.

**Profile curve handles and curves by a click.** `ProfileEditMode` puts a blue diamond at the middle of every vertical curve (`_rebuild_curve_handles`); dragging it (state `DRAG_CURVE`) changes the parabola LENGTH or the arc / transition RADIUS from the vertical distance of the handle to the PVI (`ProfileEdit.curve_param_from_cursor`: parabola `L = 8e / |g2 - g1|`, arc `R = e / (sec(delta/2) - 1)`, clamped to the room), with a dashed preview and a readout (K for a parabola); release writes `PVICurves`, Esc cancels. With the Parabola / Arc / Transition tool a click on empty space DRAWS a curve from the last PVI, tangent to the last grade, ending at the click (`ProfileEdit.construct_curve`: arc by `tangent_arc` in the (s, z) plane; parabola with the PVI at mid-span so it passes through the click; transition = arc + spirals + a short exit straight); the hover preview shows it, a click on a PVI with a curve tool still opens the length / radius dialog. Parabola length may use the whole segment unless the neighbour PVI has a curve of its own (`build_profile_chain`).

**Profile table (`Views/ProfileTable.py` + `InfraProfile/ProfileTable.py`).** `Table view...` in the profile panel. Tab PVI: station (ABSOLUTE) / elevation / curve (None, Parabola, Arc, Transition combo) / length / radius / spiral editable; grade in / out (per mille), A (%), K = L / |A|, tangent, curve start / end computed. Tab Elements: Tangent / Parabola / Curve / Spiral / Jump with stations, elevations, length, grades, radius, K. Add / Insert / Delete / Sort / Up / Down (Polyline only), `Grade by length...`, kind combo; read only when the profile has breaks; nothing is written until Apply / OK.

**Profile style (`InfraProfile/ProfileStyle.py`, `Views/ProfileStyleDialog.py`).** Properties in group `Style` of the profile (`ensure_style_properties`, called from `ensure_profile_properties`): `LineColor` / `LineWidth` / `LineStyle`, `ShowPVI` / `PVISize`, and for the four texts `ShowElevations` + `ElevationFormat`, `ShowGrades` + `GradeFormat` (default per mille sign built with `chr(8240)`), `ShowStations` + `StationFormat`, `ShowCurveData` + `CurveFormat`, plus the JSON `StyleDetail` (per kind elevation / grade / station / curve: font, size, bold / italic / underline, colour, angle with reference Sheet or Profile line, offset in pixels, side Above / Below). Drawn by `ProfileScene._draw_one_profile` / `_label` (texts keep their size at any zoom; rotation and offset go through the item's own transform). The 3D line colour is not driven by the style yet.

**Units (`InfraUnits.py`).** Model values are plain numbers that MEAN METRES (always have); the document's unit system (FreeCAD 1.0 `doc.UnitSystem`, else the user schema) decides how they are SHOWN and typed: metric = m, PK = 100 m; imperial (words imperial / US customary / Building US) = ft, PK = 100 ft. Helpers: `system`, `length_factor`, `length_unit`, `fmt_length`, `to_display` / `from_display`, `station_unit`, `pick_step`; `force_system()` overrides for tests. Applied to: `format_station` / `CoordinateManager.station_label` (stations in feet, `PK 3+28.08`), `CoordSystems.describe_point` and the status bars of the views, the rulers of the profile, **`Widgets.LengthSpin`** (a spin box that talks metres to the program and shows the document unit - use it for EVERY length input; `valueChanged` carries the displayed number, read `value()`), both table views (headers `[ft]`, cells converted, typed values converted back), the new style defaults (imperial documents get 100 ft / 20 ft steps). NOT converted: stored property values (they stay metres), the `Quantity` display of FreeCAD's own property panel, solids' property values.

**View scale (`Views/ViewScale.py`).** The DRAWING scale, like the annotation scale in CAD: `ScaleOverlay` puts the fields in the LOWER LEFT corner of every view - plan `Scale 1:` (default **1:1000**), profile and section `Horizontal scale 1:` above `Vertical scale 1:` (default **1:100 / 1:100**). The declared values are typed by the user, SAVED in `doc.Meta["InfraScales"]` (per kind plan / profile / section; `load_saved` / `save_scales`) and do NOT change with the wheel: zooming only magnifies, so the H : V ratio stays. Typing a scale puts the view at true size (1 mm of the screen, `screen_dpi`, = N mm of the model: `px per metre = dpi / 25.4 * 1000 / N`; `ky = ppm(Nv) / e` with `e` = V.Exag). `fit_rect` (used by every `_fit_all`) zooms to a rectangle keeping the declared proportions; the wheel is uniform in all views (no Ctrl / Shift one-axis zoom). `annotation_scale()` gives the item scale `(sx, sy)` for an annotation of fixed sheet size and `zoom()` the zoom relative to true size. **Scale lock:** every scale field has a padlock button (drawn with QPainter) on its right; `ScaleOverlay.set_locked` blocks wheel zoom (`wheel_zoom`, also used by the Zoom in / out actions), makes `fit_rect` only centre, and makes the fields read only; all fields of a view share the state (not saved). **Orthogonal drawing in the profile:** with Shift held (`QApplication.keyboardModifiers`) `ProfileEditMode._ortho` puts the new PVI on the horizontal or vertical (on the screen) line through the previous point (`_ref_of`); used by `_insert_pvi`, `_update_insert_preview`, `_update_auto_preview`.

**Trap:** `QGraphicsItemGroup.addToGroup` bakes the translation of an item's transform into its position - a transform written in pixels (the profile `_label` offsets) turns into metres. Parent such items with `setParentItem(group)`. **Grades toggle:** toolbar `Grades` sets `ShowGrades` on all profiles of the alignment (`_toggle_grades`, state synced in `_rebuild_scene`).

**Annotative texts (`Views/Annotative.py`):** `AnnotativeManager` (one per view) turns every `QGraphicsSimpleTextItem` that still carries `ItemIgnoresTransformations` into an annotative one (flag removed; the item's own transform is kept as `base` in data slot 8 and the item gets `base * scale(annotation_scale())`), so a text has its natural size at the declared scale and grows / shrinks with the zoom; it listens to `scene.changed` (new items) and `scale_changed` (new factors); after an exaggeration change call `convert_now()` + `refresh()`. Handles, dots and other interactive marks keep a constant pixel size on purpose. Rotated texts in the profile / section are sheared when H and V factors differ.

**Profile grid and rulers.** Painted by `ProfileGraphicsView` itself, not by scene items: `drawBackground` = the grid, infinite VERTICALLY (it spans the visible rect) and limited HORIZONTALLY to the alignment length; steps are nice numbers in the document unit chosen from the zoom (>= 90 px between station lines, >= 50 px between elevation lines, minor lines a fifth of that); stations are ABSOLUTE and on multiples of the step. `paintEvent` draws the ruler bands: elevations along the left and right edges, distances along the top and bottom edges (`ruler_values()` is the testable part). Toolbar toggles: `Grid`, `Elevations`, `Distances`. `_fit_all` fits the whole alignment length. The graphics view uses `FullViewportUpdate` (the rulers are painted over the viewport; a scroll blit would drag stale bands and leave parts unpainted), the scene has a fixed huge `sceneRect` (the middle button pans anywhere; an items-sized rect stops the scroll bars at the content), the ruler bands are only as wide as their labels, and the centre / fit rectangle comes from `_content_rect()` (alignment length x PVI elevations), never from `itemsBoundingRect()` - texts that keep their pixel size would inflate it. The scale fields read `Scale 1:`.

**Tab, selection and the default coordinate system.** `CoordSystems.install_tab_cycle` calls the owner's `on_tab()` first (`PlanView.on_tab`, `ProfileView.on_tab`): in Edit mode -> Drawing; with a selected object -> Edit; otherwise it returns False and the key cycles the coordinate systems. The plan's selection is `_sel_alignment` (click on an alignment = `select_alignment`; click on empty space in Drawing mode = `clear_selection`; a bus `selection_changed` from the model tree; entering Edit selects the alignment) plus `Gui.Selection`; the profile view's is `_sel_profile` (click on a profile line - the path items carry `setData(1, profile.Name)` - or a selected PVI). A view that BECOMES active (`showEvent`, graphics view `focusInEvent`) calls `CoordSystems.activate_view(owner, key)`: the plan switches to **World**, the profile and section views to **the system of their alignment** (`align:<Name>`); nothing happens while the same view stays active, so Tab inside a view is not undone.

**Names of new objects.** `Views/NewObjectDialogs.py`: `NewAlignmentDialog` (name + axis type; used by `Infra_CreateAlignment_*` via `_ask_alignment_type`, then `apply_label` also renames the development space) and `NewProfileDialog` (name + kind, + initial elevation in `Infra_CreateProfile`; also the Profile View's `New profile`). The proposed name is `Alignment N` / `Profile N`, an empty name falls back to it; a profile created automatically by the first Line click gets the default name without a dialog.

**Drawing tools and automatic joining.** There is NO Select tool and no "extend" buttons. Line is the default tool, and **every tool button is a toggle**: a second click on the active button (or the same Ctrl+digit) switches it OFF (`TOOL_NONE` / `"none"`: plain editing, nothing is built; while drawing it ends the drawing). Hotkeys, Edit mode, also while drawing: Ctrl+1 Line, Ctrl+2 Arc, Ctrl+3 Clothoid, Ctrl+4 Delete (`PlanView._handle_tool_key`); profile: Ctrl+1 Line, 2 Parabola, 3 Arc, 4 Transition, 5 Delete. **Preview:** with Line / Arc active and nothing under way, moving the mouse shows what the next click does (`PlanView.update_extend_preview`: ring on the end it joins, dashed figure, status hint; nothing over a point / figure, where a click selects; profile: `ProfileEditMode._update_auto_preview`). A click on a point selects it (click again = drag), a click on a figure selects it, a click on EMPTY space draws (`AlignmentEditMode._on_lmb` end -> `PlanView.auto_extend`): the figure joins the END OF THE ALIGNMENT NEAREST TO THE CLICK - the start (`start_extend_at_start`: data reversed while drawing, stations before the old start are negative) or the end; on an empty alignment the click is the first point. Arc works the same. Delete is a ONE-SHOT tool: after a deletion the panel returns to Line so drawing goes on. Profile: with the Line tool a click on empty space adds a PVI to the profile being edited (`ProfileEditMode._auto_add`, end of `_on_lmb`; none yet = a new profile of the panel's kind is created): a Function profile inserts by station, a Polyline joins the nearest end and keeps drawing on that side. `Gaps.merge_coincident` collapses the duplicate points tangent arcs leave, so deleting an arc leaves no stray points.

**`InfraProfile/ProfileSpace.py` (development space).** Every alignment gets a `ProfileSpace` (Part::FeaturePython, link `Alignment`, `ZMin` / `ZMax`, `ShowIntersections`, optional `Objects`, `Deflection`): the vertical sheet along the axis in (s, z). Created by `make_infra_alignment` (and on demand by `ensure_profile_space` for old documents / profile creation / Profile View load); profiles link to it through `Profile.Space`. `intersections(space)` = `sheet.section(object.Shape)` mapped to (s, z); the Profile View draws them grey (toolbar `Intersections`). Deleting an alignment does not delete its space yet.

**Profile View layout.** Like the plan: mode tabs `Drawing` / `Edit profile` on top, `ProfileToolPanel` (figure tools Line / Parabola / Arc / Transition / Delete, profile kind, New profile / Add points / No curve) on the left in Edit mode. Curve tools act on a clicked PVI (dialog for the length / radius), the Delete tool on a clicked figure.

**`InfraProfile/ProfileElements.py`** — the vertical twin of `AlignmentElements.py`, deliberately mirroring its structure:

| plan (`AlignmentElements`) | profile (`ProfileElements`) |
|---|---|
| `Points` — (X, Y) PI | `PVIPoints` — (s, z) PVI |
| `LineElement` / `ArcElement` | `GradeElement` / `VerticalCurveElement` (future) |
| geometry in the XY plane | geometry as the scalar function `z(s)` |

A profile element is one-dimensional — it maps station to elevation, with no direction or bearing. `GradeElement` (straight grade) is the only implemented type; `build_grade_elements(pvi)` sorts PVI by station, skips coincident ones, and returns one grade per interval. `evaluate_z(elements, s)` / `evaluate_grade(elements, s)` evaluate the assembled table and **clamp** outside the first/last element rather than extrapolating. `serialize_elements` / `deserialize_elements` mirror the alignment versions, and `_ELEMENT_REGISTRY` at the bottom of the file is the single place to register a new type.

**Grade units:** stored dimensionless (`dz/ds`, e.g. `0.025`), presented in per-mille (e.g. `25.0`). Use `GradeElement.grade_promille` (read/write property), `GradeElement.from_promille()`, or the module functions `grade_to_promille` / `promille_to_grade` at every UI boundary — same pattern as bearings being stored in degrees but computed in radians.

`ProfileScene` (inside `ProfileView.py`) layers: `GridLayer`, `GradeLineLayer`, `SectionLayer`, `LabelLayer`, `ProfileLayer`. Vertical exaggeration (`V.Exag`, default 10×) multiplies scene Y by `vexag`; cursor Z display divides back by `vexag`. Every Profile object whose `ParentAxis` is the active alignment is drawn as a green design line (`_draw_profiles` → `_draw_one_profile`), sampled through `evaluate_z` so future vertical curves render smoothly, with darker green PVI dots. The view rebuilds on the `profile_changed` bus event. **PVI editing in Profile View is not yet implemented** — the drawn PVI dots are not draggable, and PVI points are set programmatically or via console.

**`CrossSection/`** — a cutting plane defined by `(ParentAlignment, Station, Angle)`. Rendered as a flat rectangle in 3D. Station is distance along the alignment axis. Factory: `make_cross_section(parent_alignment, station, angle, name)`. `Cmd_AddCrossSectionSeries` creates multiple sections at a regular station interval in one operation.

Key properties: `Station` (float, meters), `Angle` (degrees, 0 = perpendicular), `HalfWidth`/`HalfHeight` (visualization size), `StationLabel` (read-only, e.g. "PK 1+050.00"). To intersect with a 3D shape: `obj.Proxy.get_cut_wire(obj, some_part_shape)` returns a `Part.Shape` compound of edges.

**`CoordinateManager/`** — coordinate transforms between world XYZ and alignment-local `(s, n, z)`. Delegates all geometry math to `AlignmentElement` objects (parsed from the `Elements` JSON property; falls back to building from `Points` if `Elements` is absent). Adding a new element type (arc, clothoid) requires only implementing the element class — `CoordinateManager` needs no changes.
- `s` = station (distance along axis)
- `n` = lateral offset (positive = right)
- `z` = elevation

```python
from CoordinateManager.CoordinateManager import CoordinateManager
cm = CoordinateManager(alignment_obj)   # or: get_manager(alignment_obj)
s, n, z = cm.world_to_station(Vector(x, y, z))
pt      = cm.station_to_world(s=150.0, n=3.5, z=10.0)
pt      = cm.point_on_axis(s=150.0)
pts     = cm.build_offset_polyline(offset=3.5, step=1.0)  # parallel axis points
label   = cm.station_label(s)          # "PK 1+050.00"
normal  = cm.normal_at_station(s)      # unit right-hand normal in XY
bearing = cm.bearing_at_station(s)     # azimuth in degrees (0=North, CW positive)
```

Elements are cached by `(Elements JSON, len(Points))` hash; call `cm.invalidate_cache()` after programmatically modifying alignment `Points`.

Station labels are formatted as `"PK X+YY.YY"` (e.g. `"PK 1+050.00"`) — Eastern European highway convention, 1 PK = 100 m.

**`Views/`** — four coordinated engineering views (Plan, Profile, Section, 3D) sharing state via `ViewSyncBus`. All views subscribe to the bus; when any view changes selection or station, it publishes an event and other views update. Views use **PySide2** (not PySide6) — `from PySide2 import QtWidgets, QtCore, QtGui`.

`PlanView.py` scene is organized into named `QGraphicsItemGroup` layers: `GridLayer`, `AlignmentLayer`, `OffsetLayer`, `SectionLayer`, `ObjectLayer`. **The plan shows every alignment of the document**, not only the active one: `PlanScene.full_rebuild(active)` redraws all alignments and their sections, and the active alignment only decides what is editable (handles, tool panel). This is what keeps existing alignments visible when a new one is created or a new view is opened — do not reintroduce a per-alignment scene. Line colour, width, type, ticks and labels come from the alignment's own `Style` properties (default orange for Alignment, blue for Structure); purple=offset lines and red=section markers are still constants. A change of any alignment redraws the whole plan (`_on_alignment_changed`). `ViewLayoutManager.open_layout` raises an already-open layout instead of rebuilding it.

**Plan modes.** `PlanView` has a strip on top: tabs **Drawing / Edit alignment**, a caption of the current mode, and the CS selector. `PlanView.mode()` / `set_mode()` / `edit_alignment(obj)`. Drawing (default): the alignment is just one more coordinate system, no PI / radius / clothoid handles, tool panel hidden (`AlignmentEditMode.enabled = False`; every `set_alignment` call is gated inside the edit mode, so the many call sites need no change). Edit: handles and panel, entered by the tab, by `edit_alignment()`, by the context-menu / `Infra_EditAlignment` command, or by `start_add_points` (creating an alignment). Right-click on an alignment line in Drawing mode opens a menu (Edit / Offset / Detach); alignment lines carry `setData(1, alignment.Name)` for the hit test. **Station picking:** `PlanView.pick_station(alignment, callback, prompt)` — the next click is projected onto the alignment and `callback(absolute_station)` is called (`None` on Esc / RMB); used by the dialogs in `AlignmentTools.py`.

`CoordSystems.py` — coordinate systems shared by all views: `"world"`, `"ucs:<name>"` (origin + rotation, saved as JSON in `doc.Meta["InfraUCS"]`), `"align:<ObjName>"` (PK / n / z, one per alignment). `list_systems()` is the Tab order; `current_key()` is process-wide; `set_current(key)` publishes the bus event **`cs_changed`** (`data["key"]`); `cycle()`; `describe_point(world_pt)` formats a point in the current CS (used by the status bars of all four views). `CoordSystemSelector` is the toolbar field (click = list, Add / Remove UCS) and `install_tab_cycle(owner, target)` installs the **Tab** shortcut (a `QShortcut`, active while the target view has focus). The CS currently only drives the cursor read-out, it does not yet rotate the plan or constrain input.

**Plan view orientation.** The scene is drawn with Y = -world Y and the view keeps an IDENTITY transform (an extra `scale(1,-1)` used to mirror the plan: north down, left / right swapped). Do not add it back. PI dots are drawn only in Edit mode; the active alignment gets a translucent halo (`PlanScene._is_active`); a click on an alignment makes it active (`PlanView.activate_alignment`, no refit); hovering over one for 1 s shows its name; the right-click menu (Edit / Offset / Detach) works in both modes.

**Start and direction (`AlignmentTransform.py`, panel group "Alignment").** Extend at end = the normal builder. Extend at start = `PlanView.start_extend_at_start`: the data is reversed (`reverse_data`), the builder appends at the end, `_finish_prepend` (from `_stop_add_points`) reverses back and calls `extend_start_finish`: **StartStation drops by the added length, sections and profile PVI move by +d**, so every old station keeps its value and the new part is negative. Local stations of sections / profiles are distances from the first point; anything new that stores a local station must be shifted in `shift_dependents`. `reverse_alignment` mirrors them (s -> L - s) and refuses alignments that have offset alignments or are derived. `split_station` / `format_station` print negatives as `PK -0+50.00`. `StartDialog` sets start station, start point and reverses. `Views/Widgets.NumberSpin` replaces `QDoubleSpinBox` where users type numbers (the stock one loses the decimal mark under a Russian locale; this one accepts `.` and `,`).

`AlignmentTools.py` — `OffsetDialog` (side + distance + scope) and `DetachDialog`; both use `StationScopeWidget`: whole / from a station / up to a station / any number of ranges, stations typed or picked on the plan. Modeless (they hide while picking). Commands `Infra_EditAlignment`, `Infra_OffsetAlignment`, `Infra_DetachAlignment` live in `InfraAlignmentCommands.py` (`open_plan_for(alignment)`).

`PlanToolPanel.py` — the always-visible left panel inside `PlanView` (a plain side widget; `PlanView` is a `QWidget`, so a real `QDockWidget` is not available). Shape selector Line / Arc / Clothoid (icons drawn with `QPainter` because `Icons/` has none; the clothoid tool works on a finished alignment, see `AlignmentEditMode`) and the style controls, which write straight into the active alignment's `Style` properties and `recompute()`. `tool_changed` signal; `PlanView.current_tool()` returns `"line"`/`"arc"`/`"clothoid"`. Spin boxes commit on Enter/focus loss (`setKeyboardTracking(False)`) so typing `100` does not redraw three times.

`AlignmentBuilder.py` — construction state machine owned by `PlanView` (`start_add_points` / `_stop_add_points`; `PlanGraphicsView` routes click, move and keys to it while `_input_mode == "add_points"`, and builder keys take priority over edit-mode keys so I/X do not fire while building). **Line**: a click adds a point; right after an arc the point is projected onto the arc end tangent and a click behind the arc end is rejected (line after line stays free). **Arc**: with a tangent it starts at the last point along the last segment direction and ends at the click, the radius follows; `R` locks a radius (arc tool only, tangent mode). Without a tangent — first figure, or after Esc — it is a 3-point arc: start = last point, 1st click = point on the arc, 2nd = end. Esc: cancels a half-made arc → resets the tangent binding → (second Esc) finishes. **Esc does not start a figure elsewhere**: an alignment is one connected polyline, so a reset only drops the tangent and the next figure still starts at the last point, possibly with a kink; a real gap would need multi-part alignments. Preview items go through `PlanView._add_preview_items` / `_clear_add_preview`, because `scene.clear()` deletes them and that method tolerates the dangling C++ items.

`AlignmentEditMode.py` manages PI point editing within PlanView as a state machine: `IDLE → DRAG_POINT` (LMB on handle), `IDLE → SEG_SELECTED → TWO_SEG → ARC_PREVIEW` (arc insertion via I key on two selected segments), `IDLE → INSERT_SEG` (I key on single segment to insert a point), `IDLE → RADIUS_DRAG`. Delete point: X key while a handle is selected. **Curve groups**: `_curve_groups(elements)` turns the `Elements` table into one record per curved PI — `[clothoid] arc [clothoid]` sharing a `pi_index` — with the PI, both tangents, the radius, the two transition lengths and the room in the neighbouring straights (the run of collinear `Line` elements, same rule as the builder). All curve handles are made from it in `_rebuild_arc_handles`. **Radius handle**: a diamond at the arc midpoint; it drags immediately (no select-first step, unlike PI handles); dragging **into** the arc enlarges the radius, **out** shrinks it (`radius_from_handle`, or the numeric `radius_for_midpoint` when transitions exist), limited by the room in the straights; release writes `CurveParams[pi_idx]["radius"]` and leaves `spiral_in`/`spiral_out` alone; Esc restores. The angle vertex is the existing PI handle (select, then drag) and keeps the radius. **Clothoid tool** (`TOOL_CLOTHOID`, while not constructing): LMB picks a figure, the second LMB the adjacent one (`_on_clothoid_pick` → `_insert_clothoid`); a line + arc pair writes a default `spiral_in` (line first) or `spiral_out` (arc first) of `default_spiral_length(R)`, capped to what fits. A straight that is several collinear `Line` elements counts as one figure (`_line_run`). If nothing fits the status line says so and nothing is written. **Clothoid handles**: green squares at both ends of every clothoid (one on the straight, one on the arc), always visible; dragging either end solves the length that puts it under the cursor (`solve_spiral_length`), the radius and PI stay fixed, so the curve grows/shrinks symmetrically around the arc; release writes the length, under 0.5 m removes the key, RMB on a square → "Remove transition curve", Esc restores. Arc-to-arc transitions are not supported.

`AlignmentGeometryEditor.py` — tabular dialog for precise PI point entry. Columns: Index, X, Y, Z, Type (Line/Arc), Radius. Reads/writes `Points` and `CurveParams` back to the FreeCAD object on OK; it has no transition columns, so it copies `spiral_in`/`spiral_out` from the old entry of each row it keeps as an Arc. Open via right-click → Alignment Properties.

`SectionView.py` — `(n, z)` cross-section view. `SectionScene` draws grid, axes, a section info block, and cut geometry obtained from `CrossSectionFeature.get_cut_wire`. Tracks one active section at a time; `_reload_sections` rebuilds the section list when the alignment changes.

`View3D.py` — a wrapper around FreeCAD's own 3D viewer, not a `QGraphicsScene`. It embeds a viewer, mirrors bus selection into the model tree (`_select_alignment_in_tree`), and maintains an info label.

**`ViewLayoutManager`** manages opening views in FreeCAD's MDI area:
```python
from Views.ViewLayoutManager import ViewLayoutManager, LAYOUT_ENGINEERING, LAYOUT_ALL
ViewLayoutManager.instance().open_layout(LAYOUT_ENGINEERING)   # classic 3-panel
ViewLayoutManager.instance().open_layout(LAYOUT_ALL)           # 2x2 quad
```
Layout constants: `LAYOUT_PLAN`, `LAYOUT_PROFILE`, `LAYOUT_SECTION`, `LAYOUT_3D`, `LAYOUT_PLAN_PROFILE`, `LAYOUT_ENGINEERING`, `LAYOUT_ALL` (2×2 grid), and more combinations.

`ViewCommands.py` defines all view-opening commands as thin subclasses of `_BaseViewCmd` (each just sets a layout constant) and registers them in a loop at the bottom of the file — adding a view combination means adding a subclass to that list, not writing a new command class body. All command IDs are prefixed `Infra_` (`Infra_AddCrossSection`, `Infra_CreateProfile`, …).

**`ContextMenu/`** — `InfraContextMenu.py` builds the right-click menu dynamically based on the selected object type (alignment, section, etc.).

### ViewSyncBus Pattern

`ViewSyncBus` is a process-level singleton (pub/sub). Views call `bus.publish(event)` and register with `bus.subscribe(event_type, callback, subscriber=self)`. The `source=self` parameter on publish prevents a view from reacting to its own events (echo prevention). Dead C++ subscribers are auto-removed on the next publish.

Event types defined in `ViewSyncBus.py`:
- `selection_changed` — `data["objects"]`: list of FreeCAD objects
- `section_changed` — `data["section"]`, `data["station"]`
- `alignment_changed` — `data["alignment"]`
- `active_alignment` — `data["alignment"]`
- `object_added` / `object_removed` — `data["object"]`
- `object_moved` — `data["object"]`, `data["new_placement"]`
- `profile_changed` — `data["profile"]`: published by `ProfileFeature.onChanged` when `PVIPoints`/`ParentAxis`/`Baked` change
- `cs_changed` — `data["key"]`: published by `CoordSystems.set_current`
- `view_reset` — no data payload

Convenience helpers: `bus.set_active_alignment(obj)`, `bus.set_active_section(obj)`, `bus.notify_alignment_changed(obj)`, `bus.notify_selection(objects)`. Wildcard subscription `bus.subscribe("*", callback)` receives all event types. Views must call `bus.unsubscribe_all(self)` in `closeEvent`.

Module shorthand: `from Views.ViewSyncBus import get_bus; bus = get_bus()`.

### Views — Qt drawing

Views are `QWidget` containing a `QGraphicsView` / `QGraphicsScene`. Scene items are organized into `QGraphicsItemGroup` layers (grid, alignment, sections, objects, labels). **Qt Y-axis is flipped**: scene Y = `–world_Y` everywhere in drawing code. The initial `QTransform` on `QGraphicsView` applies `scale(1.0, -1.0)` to handle this automatically.

### Adding a New Feature Object

1. Create `MyFeature/MyFeatureFeature.py` — subclass `FeaturePython`, set `PROXY_TYPE = "MyFeatureFeature"` as a class constant, define all state as `App::Property*` properties in `__init__`, implement `execute(obj)` for geometry recompute. Add `__getstate__`/`__setstate__` returning/accepting `{"type": self.PROXY_TYPE}` for FreeCAD document serialization.
2. Create `MyFeature/MyFeatureViewProvider.py` — implement `onChanged`, `updateData`, and `getDisplayModes`. Expose an `attach_view_provider(obj)` function that instantiates the view provider and assigns it.
3. Create `MyFeature/MyFeatureCommands.py` — implement `GetResources()` (including `"Pixmap"` path to `Icons/`) and `Activated()`. After creating the object, always call `attach_view_provider(obj)` and `App.ActiveDocument.recompute()`. Register with `FreeCADGui.addCommand("Infra_...", Cmd_...)`.
4. Register the command in `InitGui.py` `Initialize()` (import + `self.appendMenu` / `self.appendToolbar`).
5. Add a `_is_myfeature(obj)` helper in `InfraModel.py` (checks `obj.Proxy.PROXY_TYPE`) and wire it into the relevant query methods.

Object type identification throughout the codebase always uses `PROXY_TYPE`:
```python
getattr(obj.Proxy, "PROXY_TYPE", "") == "InfraAlignmentFeature"
```

### Hotkeys

`InitGui.py` registers no accelerators. Every hotkey is an `"Accel"` entry returned by a command's own `GetResources()`; for view commands that means the `accel` **class attribute** on the `_BaseViewCmd` subclass in `Views/ViewCommands.py`. Change a hotkey there, not in `InitGui.py`.

| Accel | Command |
|---|---|
| Alt+1 / Alt+2 / Alt+3 / Alt+4 | Plan / Profile / Section / 3D View |
| Alt+0 | Engineering Layout **and** All 4 Views — both classes declare `accel = "Alt+0"`, so the binding is ambiguous and only one wins. Fix by giving `Cmd_OpenAllViews` its own key. |
| A,I / A,S | Create Alignment (Interactive / From Selection) |
| C,S / C,R | Add Cross Section / Section Series |
| P,C | Create Profile |
| Tab | Plan / Profile view with an object of its own SELECTED (an alignment clicked in the plan or picked in the tree; a profile clicked / one of its PVI): switches Drawing <-> Edit (in Edit it always goes back to Drawing; the selection stays). With nothing selected, and in the Section / 3D views: next coordinate system (World -> UCS... -> alignments) |

Multi-view combination commands (`Plan + Profile`, the triples) have `accel = ""` and are menu-only.

Plan View keys are handled by the view itself, not by commands. While **constructing**: Ctrl+1 / Ctrl+2 = Line / Arc (matched by key code and native virtual key, so any layout), R = lock arc radius, Esc = cancel half-made arc / reset tangent, Esc Esc = finish AND switch the tool off. **RMB while drawing does exactly what Esc does** (plan: `AlignmentBuilder._on_escape`; profile: add-points ends and the tool goes off). Outside drawing Esc cancels / deselects first, and when there is nothing left to cancel it switches the active tool off (plan and profile). Ctrl+3 selects the clothoid tool, but clothoids are inserted into a **finished** alignment (finish with Esc Esc first). While **editing**: I = insert point / arc, X or Del = delete selected PI, Esc = cancel / deselect (also cancels a half-made clothoid pick). With the clothoid tool: click a line, then the adjacent arc.

### Missing icons

Several commands and view providers point `Pixmap` / `getIcon()` at SVGs that are **not** in `Icons/`: `create_profile.svg`, `profile.svg`, `cross_section.svg`, `view_plan_profile.svg`, `view_plan_section.svg`, `view_plan_3d.svg`, `view_profile_section.svg`, `view_profile_3d.svg`, `view_section_3d.svg`, `view_triple.svg`. The view providers guard with `os.path.exists` and return `""`; the command classes do not, and FreeCAD simply renders no icon. A blank toolbar button is this, not a wiring bug.

## FreeCAD-Specific Patterns

- **`FeaturePython` objects**: the data object and its `ViewProvider` are separate classes. The data object must serialize all state as `App::Property*` properties (not Python attributes) so documents save correctly. Every Proxy class needs `__getstate__` / `__setstate__`.
- **`App.ActiveDocument.recompute()`** must be called after modifying object properties programmatically.
- **`FreeCADGui` vs `FreeCAD`**: `FreeCAD` (App) is always available; `FreeCADGui` (Gui) is only available when running with a GUI — guard GUI-only code with `if FreeCAD.GuiUp:`.
- **Document observer** (`InfraDocumentObserver`): module-level `attach()` / `detach()` functions (not class methods) register a singleton observer that keeps `InfraModel` in sync with opened/closed documents and sets the active alignment in `ViewSyncBus` when documents switch. `ViewSyncBus` has its own internal `_DocumentObserver` that translates document slot callbacks (`slotChangedObject`) into bus events for alignment/section property changes.
- **Read-only properties**: use `obj.setEditorMode("PropName", 1)` after `addProperty()` to mark as read-only in the property panel.
- **`TotalLength` is `App::PropertyLength`, everything else is `App::PropertyFloat`.** A `PropertyLength` returns a `Quantity`, not a float, so mixing it into arithmetic raises `Quantity::operator -(): Unit mismatch`. Every call site already wraps it — `float(alignment.TotalLength)` — and new code must too. FreeCAD also labels it "mm" in the property panel while the codebase means metres; the number itself round-trips correctly, so this is cosmetic, but do not "fix" it by scaling.
