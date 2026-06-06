# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraAlignment/InfraAlignmentCommands.py
#
# FreeCAD commands for creating InfraAlignment objects:
#
#   Infra_CreateAlignment_Interactive   - click points in 3D view
#   Infra_CreateAlignment_FromSelection - from selected Draft/Sketch objects
#
# Also contains AlignmentInteractiveHandler reused by ViewProvider context menu.

import FreeCAD as App
import FreeCADGui as Gui
import Part
from FreeCAD import Vector
from Views.ViewLayoutManager import LAYOUT_PLAN


# -------------------------------------------------------------------------
#  AlignmentInteractiveHandler - mouse event handler
# -------------------------------------------------------------------------

class AlignmentInteractiveHandler:
    """
    Handles mouse clicks in 3D view to build axis point by point.

    Usage:
        handler = AlignmentInteractiveHandler(obj)
        handler.start()

    LMB - add point
    RMB - finish input
    ESC - cancel (removes object if auto_created=True)
    """

    def __init__(self, obj, auto_created=False):
        self.obj          = obj
        self.auto_created = auto_created
        self._callback    = None
        self._view        = None

    def start(self):
        try:
            self._view     = Gui.ActiveDocument.ActiveView
            self._callback = self._view.addEventCallback(
                "SoMouseButtonEvent", self._on_mouse
            )
            App.Console.PrintMessage(
                "[InfraAlignment] LMB=add point | RMB=finish | ESC=cancel\n"
            )
        except Exception as e:
            App.Console.PrintError(
                "[InfraAlignment] Could not start handler: %s\n" % str(e)
            )

    def stop(self):
        if self._view and self._callback:
            try:
                self._view.removeEventCallback(
                    "SoMouseButtonEvent", self._callback
                )
            except Exception:
                pass
            self._callback = None

    def _on_mouse(self, info):
        # FreeCAD 1.0: info is a dict with keys:
        # Type, Position, State, Button, ShiftDown, CtrlDown, AltDown

        # Only handle mouse button events
        if info.get("Type") != "SoMouseButtonEvent":
            return False

        # Only on press (DOWN), not release (UP)
        if info.get("State") != "DOWN":
            return False

        button = info.get("Button", "")

        # LMB - add point
        if button == "BUTTON1":
            try:
                pos_2d = info["Position"]
                pos_3d = self._view.getPoint(pos_2d)
                point  = Vector(pos_3d.x, pos_3d.y, pos_3d.z)

                pts = list(self.obj.Points)
                pts.append(point)
                self.obj.Points = pts
                App.ActiveDocument.recompute()

                App.Console.PrintMessage(
                    "[InfraAlignment] Point %d: X=%.3f Y=%.3f Z=%.3f\n"
                    % (len(pts), point.x, point.y, point.z)
                )
            except Exception as e:
                App.Console.PrintError(
                    "[InfraAlignment] Add point error: %s\n" % str(e)
                )
            return True

        # RMB - finish
        if button == "BUTTON3":
            self.stop()
            App.Console.PrintMessage(
                "[InfraAlignment] Done. Points: %d, length: %.3f m\n"
                % (len(self.obj.Points), self.obj.TotalLength)
            )
            return True

        return False

    def cancel(self):
        self.stop()
        if self.auto_created and self.obj:
            try:
                doc = App.ActiveDocument
                doc.removeObject(self.obj.Name)
                doc.recompute()
                App.Console.PrintMessage("[InfraAlignment] Cancelled.\n")
            except Exception as e:
                App.Console.PrintWarning(
                    "[InfraAlignment] Could not remove object: %s\n" % str(e)
                )


# -------------------------------------------------------------------------
#  Command 1: Interactive creation
# -------------------------------------------------------------------------

class Cmd_CreateAlignment_Interactive:
    """Create InfraAlignment by clicking points in the Plan view."""

    def GetResources(self):
        icons_dir = _icons_dir()
        return {
            "Pixmap":   os.path.join(icons_dir, "create_alignment.svg"),
            "MenuText": "Create Alignment (Interactive)",
            "ToolTip":  "Create InfraAlignment by clicking points in Plan view.\n"
                        "LMB=add point | RMB=finish | ESC=cancel",
            "Accel":    "A, I",
        }

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        atype = _ask_alignment_type()
        if atype is None:
            return

        from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
        from InfraAlignment.InfraAlignmentViewProvider import attach_view_provider
        from Views.ViewLayoutManager import ViewLayoutManager, LAYOUT_PLAN

        obj = make_infra_alignment(
            name="InfraAlignment",
            alignment_type=atype
        )
        attach_view_provider(obj)
        App.ActiveDocument.recompute()

        # Открыть PlanView и активировать режим ввода точек
        from Views.ViewSyncBus import get_bus
        get_bus().set_active_alignment(obj)

        mgr = ViewLayoutManager.instance()
        mgr.open_layout(LAYOUT_PLAN)

        # Получить открытый PlanView и активировать режим ввода
        widget = mgr.get_open_layouts().get(LAYOUT_PLAN)
        if widget is not None:
            # PlanView либо сам виджет, либо обёрнут в _wrap
            plan_view = _find_plan_view(widget)
            if plan_view is not None:
                plan_view.start_add_points(obj)



        """
        from Views.ViewLayoutManager import ViewLayoutManager
        mgr = ViewLayoutManager()
        panel = mgr.open_view("plan", obj)
        if hasattr(panel, "start_add_points"):
            panel.start_add_points(obj)

        handler = AlignmentInteractiveHandler(obj, auto_created=True)
        handler.start()
        """


# -------------------------------------------------------------------------
#  Command 2: Create from selection
# -------------------------------------------------------------------------

class Cmd_CreateAlignment_FromSelection:
    """Create InfraAlignment from selected Draft/Sketch/Part objects."""

    def GetResources(self):
        icons_dir = _icons_dir()
        return {
            "Pixmap":   os.path.join(icons_dir, "create_alignment_sel.svg"),
            "MenuText": "Create Alignment (From Selection)",
            "ToolTip":  "Create InfraAlignment from selected objects.\n"
                        "Select Draft lines, Sketch, or Part edges first.",
            "Accel":    "A, S",
        }

    def IsActive(self):
        if App.ActiveDocument is None:
            return False
        return len(Gui.Selection.getSelection()) > 0

    def Activated(self):
        sel = Gui.Selection.getSelection()
        if not sel:
            App.Console.PrintWarning("[InfraAlignment] Nothing selected.\n")
            return

        all_edges = _collect_edges(sel)
        if not all_edges:
            App.Console.PrintWarning(
                "[InfraAlignment] Selected objects have no edges.\n"
            )
            return

        points = _edges_to_ordered_points(all_edges)
        if len(points) < 2:
            App.Console.PrintWarning(
                "[InfraAlignment] Not enough points to build axis.\n"
            )
            return

        atype = _ask_alignment_type()
        if atype is None:
            return

        from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
        from InfraAlignment.InfraAlignmentViewProvider import attach_view_provider

        obj = make_infra_alignment(name="InfraAlignment", alignment_type=atype)
        obj.Points = points
        attach_view_provider(obj)
        App.ActiveDocument.recompute()

        App.Console.PrintMessage(
            "[InfraAlignment] Created from selection. "
            "Points: %d, length: %.3f m\n"
            % (len(points), obj.TotalLength)
        )


# -------------------------------------------------------------------------
#  Registration
# -------------------------------------------------------------------------

def register_commands():
    """Register all InfraAlignment commands. Called from InitGui.py."""
    import os  # needed inside function scope for GetResources
    Gui.addCommand(
        "Infra_CreateAlignment_Interactive",
        Cmd_CreateAlignment_Interactive()
    )
    Gui.addCommand(
        "Infra_CreateAlignment_FromSelection",
        Cmd_CreateAlignment_FromSelection()
    )
    App.Console.PrintLog("[InfraAlignment] Commands registered\n")


# -------------------------------------------------------------------------
#  Private helpers
# -------------------------------------------------------------------------

import os

def _icons_dir():
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "Icons"
    )

def _ask_alignment_type():
    """Show dialog to choose axis type. Returns 'Route', 'Structure' or None."""
    from PySide2 import QtWidgets

    dialog = QtWidgets.QDialog(Gui.getMainWindow())
    dialog.setWindowTitle("New InfraAlignment")
    dialog.setMinimumWidth(280)

    layout = QtWidgets.QVBoxLayout(dialog)
    layout.addWidget(QtWidgets.QLabel("Select axis type:"))

    combo = QtWidgets.QComboBox()
    combo.addItems(["Route", "Structure"])
    layout.addWidget(combo)

    buttons = QtWidgets.QDialogButtonBox(
        QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)

    if dialog.exec_() == QtWidgets.QDialog.Accepted:
        return combo.currentText()
    return None

def _collect_edges(selection):
    edges = []
    for obj in selection:
        if hasattr(obj, "Shape") and obj.Shape:
            edges.extend(obj.Shape.Edges)
    return edges

def _edges_to_ordered_points(edges):
    """Sort edges into a connected chain, return ordered list of Vector."""
    if not edges:
        return []

    segments = []
    for e in edges:
        try:
            v0 = e.Vertexes[0].Point
            v1 = e.Vertexes[-1].Point
            segments.append((Vector(v0), Vector(v1)))
        except Exception:
            continue

    if not segments:
        return []

    ordered   = [segments[0][0], segments[0][1]]
    remaining = list(segments[1:])

    while remaining:
        last      = ordered[-1]
        best_idx  = None
        best_dist = float("inf")
        best_flip = False

        for i, (p0, p1) in enumerate(remaining):
            d0 = (p0 - last).Length
            d1 = (p1 - last).Length
            if d0 < best_dist:
                best_dist = d0
                best_idx  = i
                best_flip = False
            if d1 < best_dist:
                best_dist = d1
                best_idx  = i
                best_flip = True

        if best_idx is None:
            break

        p0, p1 = remaining.pop(best_idx)
        ordered.append(p0 if best_flip else p1)

    # Remove duplicate points closer than 1 mm
    result = [ordered[0]]
    for pt in ordered[1:]:
        if (pt - result[-1]).Length > 1e-3:
            result.append(pt)

    return result

def _find_plan_view(widget):
    """Find PlanView inside a layout widget (may be wrapped)."""
    from Views.PlanView import PlanView
    if isinstance(widget, PlanView):
        return widget
    # Искать рекурсивно в дочерних виджетах
    for child in widget.findChildren(PlanView):
        return child
    return None