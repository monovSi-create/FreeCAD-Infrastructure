# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraProfile/ProfileCommands.py
#
# Command for creating Profile objects:
#
#   Infra_CreateProfile  - add a profile to the selected InfraAlignment
#
# The profile is seeded with two PVI points (start and end of the axis) at a
# user-given constant elevation, so a visible polyline appears immediately
# and can be verified as a follower (drag the axis -> profile bends with it).
# Further PVI editing happens via console for now, and via the ProfileView
# editor later.

from InfraI18n import tr as _tr
import os
import FreeCAD as App
import FreeCADGui as Gui
from FreeCAD import Vector
from InfraAlignment.InfraAlignmentFeature import is_alignment


# -------------------------------------------------------------------------
#  Command: Create profile on selected alignment
# -------------------------------------------------------------------------

class Cmd_CreateProfile:
    """
    Add a Profile to the selected InfraAlignment.
    Seeds a flat starter profile at a chosen elevation, opens Profile View.
    """

    def GetResources(self):
        return {
            "Pixmap":   os.path.join(_icons_dir(), "create_profile.svg"),
            "MenuText": _tr("Create Profile"),
            "ToolTip":  _tr("Create a longitudinal profile on the selected axis.\n"
                        "Select an InfraAlignment first."),
            "Accel":    "P, C",
        }

    def IsActive(self):
        """Active when an InfraAlignment is selected."""
        return _get_selected_alignment() is not None

    def Activated(self):
        alignment = _get_selected_alignment()
        if alignment is None:
            App.Console.PrintWarning(
                "[Profile] Select an InfraAlignment first.\n"
            )
            return

        asked = _ask_profile_params(alignment)
        if asked is None:
            return
        label, kind, elev = asked

        total_len = float(getattr(alignment, "TotalLength", 0.0))
        if total_len <= 0.0:
            App.Console.PrintWarning(
                "[Profile] Axis has zero length, cannot seed profile.\n"
            )
            return

        from InfraProfile.ProfileFeature import make_profile
        from InfraProfile.ProfileViewProvider import attach_view_provider

        obj = make_profile(alignment, name="Profile")
        obj.Label = label
        obj.ProfileKind = kind
        
        pvi = _seed_pvi_from_axis(alignment, elev)
        if len(pvi) < 2:
            App.Console.PrintWarning("[Profile] Could not derive PVI from axis elements.\n")
            App.ActiveDocument.removeObject(obj.Name)
            return
        obj.PVIPoints = pvi

        attach_view_provider(obj)
        App.ActiveDocument.recompute()

        # Make the axis active and open the Profile View
        try:
            from Views.ViewLayoutManager import ViewLayoutManager, LAYOUT_PROFILE
            from Views.ViewSyncBus import get_bus
            get_bus().set_active_alignment(alignment)
            ViewLayoutManager.instance().open_layout(LAYOUT_PROFILE)
        except Exception as e:
            App.Console.PrintWarning(
                "[Profile] Could not open Profile View: %s\n" % str(e)
            )

        App.Console.PrintMessage(
            "[Profile] Created on '%s' at elevation %.3f m, length %.3f m\n"
            % (alignment.Label, elev, obj.Length3D)
        )


# -------------------------------------------------------------------------
#  Registration
# -------------------------------------------------------------------------

def register_commands():
    """Register all Profile commands. Called from InitGui.py."""
    Gui.addCommand("Infra_CreateProfile", Cmd_CreateProfile())
    App.Console.PrintLog("[Profile] Commands registered\n")


# -------------------------------------------------------------------------
#  Private helpers
# -------------------------------------------------------------------------

def _icons_dir():
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "Icons"
    )


def _get_selected_alignment():
    """Return first selected InfraAlignment object or None."""
    for obj in Gui.Selection.getSelection():
        if is_alignment(obj):
            return obj
    return None

def _seed_pvi_from_axis(alignment, elev):
    """
    Build PVI inheriting the axis plan: one PVI at the start (station 0) and
    one at the end station of each plan element (line/arc boundary). Stations
    come from the Elements table (same system as TotalLength), NOT from the
    tessellated Shape edges. Returns a list of (s, elev, 0).
    """
    import json
    raw = getattr(alignment, "Elements", "") or "[]"
    try:
        elements = json.loads(raw)
    except Exception:
        elements = []
    
    if not elements:
        return []

    pvi = [Vector(0.0, elev, 0.0)]
    for el in elements:
        s_start = el.get("station_start")
        length = el.get("length")
        if s_start is None:
            continue
        s_end = float(s_start)+float(length)
        pvi.append(Vector(s_end, elev, 0.0))
    return pvi

def _ask_profile_params(alignment):
    """Dialog for a new profile: name, kind and the starting elevation.
    Returns (name, kind, elevation) or None."""
    from Views.NewObjectDialogs import ask_profile
    return ask_profile(alignment, with_elevation=True)
