# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Is

A **FreeCAD Workbench addon** (Python) for parametric linear infrastructure design — alignments (axes), cross-sections, and coordinated engineering views. There is no build step; the workbench runs directly inside FreeCAD.

## CRITICAL: Encoding Rules
- NO Cyrillic characters in string literals, docstrings, f-strings, or variable names
- Only ASCII in all executable code
- Cyrillic allowed ONLY in # comments
- Reason: FreeCAD on Windows reads .py files as cp1251, UTF-8 Cyrillic bytes cause UnicodeDecodeError
- Migration: old documents with `AlignmentType="Route"` are auto-upgraded to `"Alignment"` on first `execute()` via `_migrate_alignment_type()`

## Testing
- Tests run in FreeCAD Python Console via: `exec(open(r"path\to\test.py").read())`
- No pytest — FreeCAD has its own isolated Python environment
- After code changes: restart FreeCAD to reload modules
- Quick model inspection in console: `InfraModel.InfraModel.get_or_create(App.ActiveDocument).print_summary()`
- Run validation: `InfraModel.InfraModel.get_or_create(App.ActiveDocument).validate_and_report()`
- Debug bus: `from Views.ViewSyncBus import get_bus; get_bus().debug_subscribers()`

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

**Testing:** There is no test suite. Changes are validated by running FreeCAD and exercising the feature manually.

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
- `build_elements_with_curves(points, curve_params)` — builds elements with arc insertion at PIs; `curve_params` is a list of `{"radius": float}` dicts, one per PI (index 0 = first PI after start)
- `serialize_elements(elements)` / `deserialize_elements(json_str)` — JSON storage

Each element implements: `point_at(s_local)`, `tangent_at(s_local)`, `normal_at(s_local)`, `bearing_at(s_local)`, `project_point(point)`, `to_dict()`.

The `Elements` JSON property stores the computed element table (written by `execute()`, read by `CoordinateManager`). Adding a new element type requires only a new subclass — `CoordinateManager` calls the element's own methods without knowing the type.

Interactive point creation has two modes:
- **Plan View** (primary): `plan_view.start_add_points(obj)` — LMB = add point, RMB/ESC = finish. Used by `Cmd_CreateAlignment_Interactive`.
- **3D View** (fallback): `AlignmentInteractiveHandler(obj).start()` — same LMB/RMB protocol on `SoMouseButtonEvent`.

**`InfraProfile/`** — longitudinal profile geometry that lives in the `(s, z)` space of a parent horizontal axis (`InfraAlignment`). A profile stores PVI points as `(s, z, 0)` vectors (x = station, y = elevation, z ignored) and rebuilds its 3D polyline by mapping each PVI through the parent axis `CoordinateManager`. Unlike `InfraAlignment` (hidden in 3D), a profile is visible in the 3D viewport as a red polyline. Factory: `make_profile(parent_axis, name)`, then `attach_view_provider(obj)`.

Key properties: `PVIPoints` (VectorList, `(s, z, 0)` — primary user input), `ParentAxis` (link to InfraAlignment), `Baked` (Bool), `BakedPoints` (VectorList, read-only), `Length3D` (read-only). **Baking**: when a parent axis is deleted, `bake(obj)` freezes world XYZ into `BakedPoints`, sets `Baked=True`, clears `ParentAxis` — the profile keeps its last shape as a self-contained object. Baking must be called from the axis `ViewProvider.onDelete` before the axis is removed.

`ProfileScene` (inside `ProfileView.py`) layers: `GridLayer`, `GradeLineLayer`, `SectionLayer`, `LabelLayer`. Vertical exaggeration (`V.Exag`, default 10×) multiplies scene Y by `vexag`; cursor Z display divides back by `vexag`. PVI editing in Profile View is not yet implemented — PVI points are currently set programmatically or via console.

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

**`ViewLayoutManager`** manages opening views in FreeCAD's MDI area:
```python
from Views.ViewLayoutManager import ViewLayoutManager, LAYOUT_ENGINEERING, LAYOUT_ALL
ViewLayoutManager.instance().open_layout(LAYOUT_ENGINEERING)   # classic 3-panel
ViewLayoutManager.instance().open_layout(LAYOUT_ALL)           # 2x2 quad
```
Layout constants: `LAYOUT_PLAN`, `LAYOUT_PROFILE`, `LAYOUT_SECTION`, `LAYOUT_3D`, `LAYOUT_PLAN_PROFILE`, `LAYOUT_ENGINEERING`, `LAYOUT_ALL` (2×2 grid), and more combinations.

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
