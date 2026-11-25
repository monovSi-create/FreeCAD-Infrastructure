# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraAlignment/InfraAlignmentCommands.py
#
# FreeCAD commands for creating InfraAlignment objects:
#
#   Infra_CreateAlignment_Interactive   - click points in Plan View
#   Infra_CreateAlignment_FromSelection - from selected Draft/Sketch objects
#   Infra_EditAlignment                 - Plan View in Edit mode for the selection
#   Infra_OffsetAlignment               - alignment derived from another (offset)
#   Infra_DetachAlignment               - detach (parts of) a derived alignment
#
# Also contains AlignmentInteractiveHandler for 3D view point input (fallback).

import os
import FreeCAD as App
import FreeCADGui as Gui
import Part
from FreeCAD import Vector


# -------------------------------------------------------------------------
#  AlignmentInteractiveHandler - 3D view mouse event handler (fallback mode)
# -------------------------------------------------------------------------

class AlignmentInteractiveHandler:
    """
    Handles mouse clicks in the 3D view to build axis point by point.
    Primary interactive creation goes through PlanView.start_add_points().
    This handler is used when PlanView is not open (3D-only workflow).

    LMB - add point at cursor position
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
                "[InfraAlignment] 3D point input: LMB=add | RMB=finish | ESC=cancel\n"
            )
        except Exception as e:
            App.Console.PrintError(
                "[InfraAlignment] Could not start 3D handler: %s\n" % str(e)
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

    def _on_mouse(self, info):
        if info.get("Type") != "SoMouseButtonEvent":
            return False
        if info.get("State") != "DOWN":
            return False

        button = info.get("Button", "")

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

        if button == "BUTTON3":
            self.stop()
            App.Console.PrintMessage(
                "[InfraAlignment] Done. Points: %d, length: %.3f m\n"
                % (len(self.obj.Points), self.obj.TotalLength)
            )
            return True

        return False


# -------------------------------------------------------------------------
#  Command 1: Interactive creation via Plan View
# -------------------------------------------------------------------------

class Cmd_CreateAlignment_Interactive:
    """
    Create InfraAlignment by clicking points in the Plan View.
    Opens Plan View automatically and activates point-input mode.
    """

    def GetResources(self):
        return {
            "Pixmap":   os.path.join(_icons_dir(), "create_alignment.svg"),
            "MenuText": "Create Alignment (Interactive)",
            "ToolTip":  (
                "Create alignment by clicking points in Plan View.\n"
                "LMB = add point | RMB/ESC = finish"
            ),
            "Accel": "A, I",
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
        from Views.ViewSyncBus import get_bus

        obj = make_infra_alignment(name="InfraAlignment", alignment_type=atype)
        attach_view_provider(obj)
        App.ActiveDocument.recompute()

        # Set as active and open Plan View
        get_bus().set_active_alignment(obj)
        mgr = ViewLayoutManager.instance()
        mgr.open_layout(LAYOUT_PLAN)

        # Activate point-input mode in the Plan View
        widget = mgr.get_open_layouts().get(LAYOUT_PLAN)
        if widget is not None:
            plan_view = _find_plan_view(widget)
            if plan_view is not None:
                plan_view.start_add_points(obj)
                return

        # Fallback: use 3D view handler if Plan View is not available
        App.Console.PrintMessage(
            "[InfraAlignment] Plan View not found, using 3D view input.\n"
        )
        handler = AlignmentInteractiveHandler(obj, auto_created=True)
        handler.start()


# -------------------------------------------------------------------------
#  Command 2: Create from selection
# -------------------------------------------------------------------------

class Cmd_CreateAlignment_FromSelection:
    """Create InfraAlignment from selected Draft/Sketch/Part edge objects."""

    def GetResources(self):
        return {
            "Pixmap":   os.path.join(_icons_dir(), "create_alignment_sel.svg"),
            "MenuText": "Create Alignment (From Selection)",
            "ToolTip":  (
                "Create alignment from selected objects.\n"
                "Select Draft lines, Sketch, or Part edges first."
            ),
            "Accel": "A, S",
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
#  Commands 3-5: edit / offset / detach (work on the selected alignment)
# -------------------------------------------------------------------------

def _selected_alignment(need_derived=False):
    """The selected alignment object (first one), or None."""
    from InfraAlignment.DerivedAlignment import is_derived
    for obj in Gui.Selection.getSelection():
        if getattr(getattr(obj, "Proxy", None), "PROXY_TYPE", "") != "InfraAlignmentFeature":
            continue
        if need_derived and not is_derived(obj):
            continue
        return obj
    return None


def open_plan_for(alignment):
    """Make `alignment` active, open the Plan View and return it (or None)."""
    from Views.ViewLayoutManager import ViewLayoutManager, LAYOUT_PLAN
    from Views.ViewSyncBus import get_bus
    mgr = ViewLayoutManager.instance()
    mgr.open_layout(LAYOUT_PLAN)
    get_bus().set_active_alignment(alignment)
    widget = mgr.get_open_layouts().get(LAYOUT_PLAN)
    return _find_plan_view(widget) if widget is not None else None


class Cmd_EditAlignment:
    """Open the Plan View in Edit mode for the selected alignment."""

    def GetResources(self):
        return {
            "Pixmap":   os.path.join(_icons_dir(), "create_alignment.svg"),
            "MenuText": "Edit Alignment",
            "ToolTip":  "Edit the selected alignment in the Plan View",
        }

    def IsActive(self):
        return App.ActiveDocument is not None and _selected_alignment() is not None

    def Activated(self):
        obj = _selected_alignment()
        if obj is None:
            return
        plan = open_plan_for(obj)
        if plan is not None:
            plan.edit_alignment(obj)


class Cmd_OffsetAlignment:
    """Create an alignment from the selected one, shifted sideways."""

    def GetResources(self):
        return {
            "Pixmap":   os.path.join(_icons_dir(), "create_alignment_sel.svg"),
            "MenuText": "Offset Alignment...",
            "ToolTip":  (
                "Create an alignment derived from the selected one: offset "
                "for the whole length, from / up to a station, or between "
                "stations. It follows the parent until detached."
            ),
        }

    def IsActive(self):
        return App.ActiveDocument is not None and _selected_alignment() is not None

    def Activated(self):
        obj = _selected_alignment()
        if obj is None:
            return
        plan = open_plan_for(obj)
        if plan is not None:
            plan.open_offset_dialog(obj)
        else:
            from Views.AlignmentTools import OffsetDialog
            dlg = OffsetDialog(obj, plan_view=None)
            dlg.show()
            Cmd_OffsetAlignment._dlg = dlg


class Cmd_DetachAlignment:
    """Detach (parts of) a derived alignment from its parent."""

    def GetResources(self):
        return {
            "Pixmap":   os.path.join(_icons_dir(), "alignment_structure.svg"),
            "MenuText": "Detach from Parent...",
            "ToolTip":  (
                "Freeze parts of an offset alignment so that editing the "
                "parent no longer moves them (from / to a station, ranges, "
                "or the whole alignment)."
            ),
        }

    def IsActive(self):
        return (App.ActiveDocument is not None
                and _selected_alignment(need_derived=True) is not None)

    def Activated(self):
        obj = _selected_alignment(need_derived=True)
        if obj is None:
            return
        plan = open_plan_for(obj.SourceAlignment)
        if plan is not None:
            plan.open_detach_dialog(obj)
        else:
            from Views.AlignmentTools import DetachDialog
            dlg = DetachDialog(obj, plan_view=None)
            dlg.show()
            Cmd_DetachAlignment._dlg = dlg


# -------------------------------------------------------------------------
#  Registration
# -------------------------------------------------------------------------

def register_commands():
    """Register all InfraAlignment commands. Called from InitGui.py."""
    Gui.addCommand(
        "Infra_CreateAlignment_Interactive",
        Cmd_CreateAlignment_Interactive()
    )
    Gui.addCommand(
        "Infra_CreateAlignment_FromSelection",
        Cmd_CreateAlignment_FromSelection()
    )
    Gui.addCommand("Infra_EditAlignment", Cmd_EditAlignment())
    Gui.addCommand("Infra_OffsetAlignment", Cmd_OffsetAlignment())
    Gui.addCommand("Infra_DetachAlignment", Cmd_DetachAlignment())
    App.Console.PrintLog("[InfraAlignment] Commands registered\n")


# -------------------------------------------------------------------------
#  Private helpers
# -------------------------------------------------------------------------

def _icons_dir():
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "Icons"
    )


def _ask_alignment_type():
    """Show dialog to choose axis subtype. Returns 'Alignment', 'Structure' or None."""
    from PySide2 import QtWidgets

    dialog = QtWidgets.QDialog(Gui.getMainWindow())
    dialog.setWindowTitle("New Alignment")
    dialog.setMinimumWidth(280)

    layout = QtWidgets.QVBoxLayout(dialog)
    layout.addWidget(QtWidgets.QLabel("Select axis type:"))

    combo = QtWidgets.QComboBox()
    combo.addItems(["Alignment", "Structure"])
    combo.setToolTip(
        "Alignment - main road axis with independent stationing\n"
        "Structure - secondary axis referenced to a parent Alignment"
    )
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
    """Sort edges into a connected chain and return ordered list of Vector."""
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

    # Remove duplicate / near-duplicate points
    result = [ordered[0]]
    for pt in ordered[1:]:
        if (pt - result[-1]).Length > 1e-3:
            result.append(pt)

    return result


def _find_plan_view(widget):
    """Find PlanView widget inside a layout container."""
    from Views.PlanView import PlanView
    if isinstance(widget, PlanView):
        return widget
    for child in widget.findChildren(PlanView):
        return child
    return None
