# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Is

A **FreeCAD Workbench addon** (Python) for parametric linear infrastructure design — alignments (axes), cross-sections, and coordinated engineering views. There is no build step; the workbench runs directly inside FreeCAD.

## CRITICAL: Encoding Rules
- NO Cyrillic characters in string literals, docstrings, f-strings, or variable names
- Only ASCII in all executable code
- Cyrillic allowed ONLY in # comments
- Every `.py` file starts with `# -*- coding: utf-8 -*-`
- Reason: FreeCAD on Windows reads .py files as cp1251, UTF-8 Cyrillic bytes cause UnicodeDecodeError
- Migration: old documents with `AlignmentType="Route"` are auto-upgraded to `"Alignment"` on first `execute()` via `_migrate_alignment_type()`

## Testing

There is **no pytest** — FreeCAD has its own isolated Python environment, so tests are plain scripts that build a document and assert on the recomputed result. Most validation is still manual: run FreeCAD and exercise the feature. Ad-hoc scripts are run in the FreeCAD Python Console via `exec(open(r"path\to\script.py").read())`.

`tests/smoke_profile.py` is the one scripted regression test — it covers the alignment → profile geometry path (element table, arc sampling step, profile station range, `ProfileElements` maths) and takes a couple of seconds:
```bash
"/c/Program Files/FreeCAD 1.0/bin/freecadcmd.exe" C:\FreeCAD_Mod\infrastructure\tests\smoke_profile.py
```
It prints `ALL CHECKS PASSED` or a list of failures, and exits non-zero on failure. Run it after touching alignment or profile geometry. It deliberately imports nothing from `Views/`; the GUI layer is checked structurally via AST in its section 6, because a function accidentally defined at column 0 inside a class body silently truncates the class.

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
The `Feature` modules (`InfraAlignmentFeature`, `ProfileFeature`) import only `FreeCAD`/`Part`, so they work headless; anything under `Views/` pulls in PySide2 and does not. Two traps:
- **The script path must be pure ASCII.** `freecadcmd` fails with a bare "Unknown exception while processing file" on a path containing Cyrillic — the same cp1251 issue as the source-encoding rule above. Keep scratch scripts outside `C:\Users\<Cyrillic name>\`.
- Errors inside the script surface as `Exception while processing file: ... [message]` on the *first* line of output, before FreeCAD's banner, and the partial stdout is printed twice. Read the top of the output, not the bottom.

`sys.path.insert(0, r"C:\FreeCAD_Mod\infrastructure")` at the top of the script is enough to import the workbench packages; `Mod/infrastructure_loader/` does the same thing for the installed GUI copy.

## Git workflow
- Branch per feature: `git checkout -b feature/name`
- Commit after each working feature
- main branch must always load without errors in FreeCAD

## Development Setup

**Installation:** Copy this folder to FreeCAD's `Mod/` directory:
- Windows: `C:\Users\<username>\AppData\Roaming\FreeCAD\Mod\infrastructure`
- Linux: `~/.FreeCAD/Mod/infrastructure`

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

Key properties: `Points` (VectorList, PI points — primary user input), `Elements` (JSON string, computed element table — read-only), `TotalLength` (read-only), `AlignmentType` ("Alignment"/"Structure"), `StartStation` (Alignment), `ParentAlignment`/`StationStart`/`StationEnd`/`Offset` (Structure).

**`InfraAlignment/AlignmentElements.py`** — geometry element classes that compose an alignment, mirroring Civil 3D / Topomatic Robur segment-based architecture:
- `LineElement(station_start, start_pt, end_pt)` — straight segment, full implementation
- `ArcElement(station_start, start_pt, bearing_start_deg, radius, length, direction)` — circular arc, full implementation
- `ClothoidElement(...)` — Euler spiral stub (serializable, geometry not yet implemented)
- `build_elements_from_points(points)` — builds LineElements from PI point list (straight lines only)
- `build_elements_with_curves(points, curve_params)` — builds elements with arc insertion at PIs. `curve_params` is a **dict keyed by PI index as a string**: `{"1": {"type": "Arc", "radius": 100.0}}`. Endpoints (index 0 and N-1) cannot carry a curve. This is the parsed form of the `CurveParams` JSON property; back-to-back arcs work via an `effective_start` pointer
- `serialize_elements(elements)` / `deserialize_elements(json_str)` — JSON storage

Each element implements: `point_at(s_local)`, `tangent_at(s_local)`, `normal_at(s_local)`, `bearing_at(s_local)`, `project_point(point)`, `to_dict()`.

The `Elements` JSON property stores the computed element table (written by `execute()`, read by `CoordinateManager`). Adding a new element type requires only a new subclass — `CoordinateManager` calls the element's own methods without knowing the type.

**The `Elements` JSON is a cross-module contract, not a private cache.** Several modules parse it directly with `json.loads(axis.Elements)` instead of going through `CoordinateManager` — notably `InfraProfile/ProfileCommands._seed_pvi_from_axis` and `ProfileFeature._collect_stations`, which read `type`, `station_start`, `length`, and (for arcs) `radius` to place PVI at element boundaries and to sample arcs at a fixed angular step. Changing a `to_dict()` key breaks those consumers silently. Current keys:
- all: `type` (`"Line"`/`"Arc"`/`"Clothoid"`), `station_start`, `length`
- `Line`: `start`, `end` (as `[x, y, z]`)
- `Arc`: `radius`, `direction`, `bearing_start`, `bearing_end`, `start`, `center`

Stations must always come from this table rather than from `Shape.Edges` cumulative length — the shape is tessellated, so edge lengths disagree with `TotalLength` on curved axes.

Interactive point creation has two modes:
- **Plan View** (primary): `plan_view.start_add_points(obj)` — LMB = add point, RMB/ESC = finish. Used by `Cmd_CreateAlignment_Interactive`.
- **3D View** (fallback): `AlignmentInteractiveHandler(obj).start()` — same LMB/RMB protocol on `SoMouseButtonEvent`.

**`InfraProfile/`** — longitudinal profile geometry that lives in the `(s, z)` space of a parent horizontal axis (`InfraAlignment`). A profile stores PVI points as `(s, z, 0)` vectors (x = station, y = elevation, z ignored) and rebuilds its 3D polyline by mapping each PVI through the parent axis `CoordinateManager`. Unlike `InfraAlignment` (hidden in 3D), a profile is visible in the 3D viewport as a red polyline. Factory: `make_profile(parent_axis, name)`, then `attach_view_provider(obj)`.

Key properties: `PVIPoints` (VectorList, `(s, z, 0)` — primary user input), `ParentAxis` (link to InfraAlignment), `Baked` (Bool), `BakedPoints` (VectorList, read-only), `Length3D` (read-only). **Baking**: when a parent axis is deleted, `bake(obj)` freezes world XYZ into `BakedPoints`, sets `Baked=True`, clears `ParentAxis` — the profile keeps its last shape as a self-contained object. Baking must be called from the axis `ViewProvider.onDelete` before the axis is removed.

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

`PlanView.py` scene is organized into named `QGraphicsItemGroup` layers: `GridLayer`, `AlignmentLayer`, `OffsetLayer`, `SectionLayer`, `ObjectLayer`. Colors: orange=Alignment, blue=Structure, purple=offset lines, red=section markers.

`AlignmentEditMode.py` manages PI point editing within PlanView as a state machine: `IDLE → DRAG_POINT` (LMB on handle), `IDLE → SEG_SELECTED → TWO_SEG → ARC_PREVIEW` (arc insertion via I key on two selected segments), `IDLE → INSERT_SEG` (I key on single segment to insert a point). Delete point: X key while a handle is selected.

`AlignmentGeometryEditor.py` — tabular dialog for precise PI point entry. Columns: Index, X, Y, Z, Type (Line/Arc), Radius. Reads/writes `Points` and `CurveParams` back to the FreeCAD object on OK. Open via right-click → Alignment Properties.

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

### View Hotkeys

Registered in `InitGui.py`:
- Alt+1: Plan View
- Alt+2: Profile View
- Alt+3: Section View
- Alt+0: Engineering Layout (Plan + Profile + Section combined)

## FreeCAD-Specific Patterns

- **`FeaturePython` objects**: the data object and its `ViewProvider` are separate classes. The data object must serialize all state as `App::Property*` properties (not Python attributes) so documents save correctly. Every Proxy class needs `__getstate__` / `__setstate__`.
- **`App.ActiveDocument.recompute()`** must be called after modifying object properties programmatically.
- **`FreeCADGui` vs `FreeCAD`**: `FreeCAD` (App) is always available; `FreeCADGui` (Gui) is only available when running with a GUI — guard GUI-only code with `if FreeCAD.GuiUp:`.
- **Document observer** (`InfraDocumentObserver`): module-level `attach()` / `detach()` functions (not class methods) register a singleton observer that keeps `InfraModel` in sync with opened/closed documents and sets the active alignment in `ViewSyncBus` when documents switch. `ViewSyncBus` has its own internal `_DocumentObserver` that translates document slot callbacks (`slotChangedObject`) into bus events for alignment/section property changes.
- **Read-only properties**: use `obj.setEditorMode("PropName", 1)` after `addProperty()` to mark as read-only in the property panel.
- **`TotalLength` is `App::PropertyLength`, everything else is `App::PropertyFloat`.** A `PropertyLength` returns a `Quantity`, not a float, so mixing it into arithmetic raises `Quantity::operator -(): Unit mismatch`. Every call site already wraps it — `float(alignment.TotalLength)` — and new code must too. FreeCAD also labels it "mm" in the property panel while the codebase means metres; the number itself round-trips correctly, so this is cosmetic, but do not "fix" it by scaling.
