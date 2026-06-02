# Infrastructure Workbench for FreeCAD

Workbench for designing linear infrastructure structures:
bridges, tunnels, retaining walls and other engineering objects (ISSO).

## Requirements

- FreeCAD 1.0 or later
- Python 3.8+

## Installation

### Manual

1. Download or clone this repository
2. Copy the `Infrastructure` folder to your FreeCAD Mod directory:
   - **Windows:** `C:\Users\<username>\AppData\Roaming\FreeCAD\Mod\`
   - **Linux:**   `~/.FreeCAD/Mod/`
   - **macOS:**   `~/Library/Preferences/FreeCAD/Mod/`
3. Restart FreeCAD
4. Select **Infrastructure** from the workbench dropdown

### Via Addon Manager

Tools → Addon Manager → search "Infrastructure" → Install

---

## Features (v0.1)

### InfraAlignment

Parametric axis object supporting two types:

| Type      | Description |
|-----------|-------------|
| Route     | Main alignment with stationing (PK), offset alignments |
| Structure | Structure axis tied to a parent Route (station, offset) |

**Two creation modes:**
- **Interactive** — click points in 3D view (LMB=add, RMB=finish)
- **From Selection** — build axis from selected Draft/Sketch edges

### CoordinateManager

Transforms between World CS and Alignment CS:

```
world_to_station(X, Y, Z)  →  (s, n, z)
station_to_world(s, n, z)  →  (X, Y, Z)
```

Where:
- `s` — station (distance along axis, meters)
- `n` — lateral offset from axis (+ right, − left)
- `z` — elevation

### CrossSection

Cutting plane at a given station with optional skew angle.

- **Angle = 0** — orthogonal to axis (default)
- **Angle ≠ 0** — skewed section (e.g. for oblique bridges)
- Add single section or series at regular interval

### Views

| View | Hotkey | Description |
|------|--------|-------------|
| Plan View | Alt+1 | Top-down XY projection |
| Profile View | Alt+2 | Longitudinal profile (s, z) |
| Section View | Alt+3 | Cross section (n, z) |
| Engineering Layout | Alt+0 | Plan + Profile + Section |

**Engineering Layout** splits the viewport:
```
┌─────────────┬────────────┐
│   Plan      │            │
│   (top)     │  Section   │
├─────────────│            │
│   Profile   │            │
│   (bottom)  │            │
└─────────────┴────────────┘
     60%            40%
```

All views are synchronized via **ViewSyncBus**:
- Selecting a section in Plan highlights it in Profile and Section views
- Navigating sections with Prev/Next updates all views simultaneously

### Context Menu (Right-click)

Right-click on any Infrastructure object in the model tree:

**On InfraAlignment (Route):**
- Open Plan / Profile / Engineering Layout
- Add Cross Section / Section Series
- Add Points (Interactive)

**On CrossSection:**
- Open Section View (activates this section)
- Edit Station / Edit Angle
- Delete Section

---

## Project Structure

```
Infrastructure/
├── Init.py                          # FreeCAD addon registration
├── InitGui.py                       # Workbench class, menus, toolbars
├── package.xml                      # Addon Manager metadata
│
├── InfraAlignment/
│   ├── InfraAlignmentFeature.py     # Axis geometry and properties
│   ├── InfraAlignmentViewProvider.py# 3D display
│   └── InfraAlignmentCommands.py    # Create commands
│
├── CoordinateManager/
│   └── CoordinateManager.py        # World <-> Station transforms
│
├── CrossSection/
│   ├── CrossSectionFeature.py      # Section plane geometry
│   ├── CrossSectionViewProvider.py # 3D display
│   └── CrossSectionCommands.py     # Create commands
│
├── Views/
│   ├── ViewSyncBus.py              # Event bus (pub/sub)
│   ├── ViewLayoutManager.py        # Layout management
│   ├── ViewCommands.py             # View open commands
│   ├── PlanView.py                 # Plan view widget
│   ├── ProfileView.py              # Profile view widget
│   ├── SectionView.py              # Section view widget
│   └── View3D.py                   # 3D view controls
│
├── InfraModel/
│   ├── InfraModel.py               # Object registry and queries
│   └── InfraDocumentObserver.py    # Document lifecycle observer
│
├── ContextMenu/
│   └── InfraContextMenu.py         # Right-click menu builder
│
└── Icons/                          # SVG icons (to be added)
```

---

## Roadmap

### v0.2
- Offset alignment profiles (unfolding at offset from axis)
- BIM attributes (material, mark, dimensions)
- Terrain profile import

### v0.3
- Bridge parametric objects (spans, piers, abutments)
- Tunnel lining objects
- Retaining wall objects

### v0.4
- IFC export
- DXF export (plan and profiles)
- Quantity takeoff

---

## License

LGPL-2.1-or-later
