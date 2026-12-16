# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/ViewCommands.py
#
# All commands for opening view layouts.
# Registered in InitGui.py, appear in menu and toolbars.
# Hotkeys: Alt+1..4 single views, Alt+0 all four.

from InfraI18n import tr as _tr
import os
import FreeCAD as App
import FreeCADGui as Gui

from Views.ViewLayoutManager import (
    ViewLayoutManager,
    LAYOUT_PLAN, LAYOUT_PROFILE, LAYOUT_SECTION, LAYOUT_3D,
    LAYOUT_PLAN_PROFILE, LAYOUT_PLAN_SECTION, LAYOUT_PLAN_3D,
    LAYOUT_PROFILE_SECTION, LAYOUT_PROFILE_3D, LAYOUT_SECTION_3D,
    LAYOUT_PLAN_PROFILE_SECTION, LAYOUT_PLAN_PROFILE_3D, LAYOUT_PLAN_SECTION_3D,
    LAYOUT_ALL, LAYOUT_ENGINEERING,
)


def _icons_dir():
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "Icons"
    )


# -------------------------------------------------------------------------
#  Base command class - all view commands share the same pattern
# -------------------------------------------------------------------------

class _BaseViewCmd:
    """Base for all view-opening commands."""

    layout_key  = None   # override in subclass
    menu_text   = ""
    tool_tip    = ""
    accel       = ""
    icon_name   = ""

    def GetResources(self):
        icon_path = os.path.join(_icons_dir(), self.icon_name)
        return {
            "Pixmap":   icon_path,
            "MenuText": self.menu_text,
            "ToolTip":  self.tool_tip,
            "Accel":    self.accel,
        }

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        ViewLayoutManager.instance().open_layout(self.layout_key)


# -------------------------------------------------------------------------
#  Single view commands
# -------------------------------------------------------------------------

class Cmd_OpenPlanView(_BaseViewCmd):
    layout_key = LAYOUT_PLAN
    menu_text  = _tr("Plan View")
    tool_tip   = _tr("Open Plan View (top-down XY projection)\nAlt+1")
    accel      = "Alt+1"
    icon_name  = "view_plan.svg"


class Cmd_OpenProfileView(_BaseViewCmd):
    layout_key = LAYOUT_PROFILE
    menu_text  = _tr("Profile View")
    tool_tip   = _tr("Open Profile View (longitudinal section s,z)\nAlt+2")
    accel      = "Alt+2"
    icon_name  = "view_profile.svg"


class Cmd_OpenSectionView(_BaseViewCmd):
    layout_key = LAYOUT_SECTION
    menu_text  = _tr("Section View")
    tool_tip   = _tr("Open Section View (cross section n,z)\nAlt+3")
    accel      = "Alt+3"
    icon_name  = "view_section.svg"


class Cmd_Open3DView(_BaseViewCmd):
    layout_key = LAYOUT_3D
    menu_text  = _tr("3D View")
    tool_tip   = _tr("Open 3D View\nAlt+4")
    accel      = "Alt+4"
    icon_name  = "view_3d.svg"


# -------------------------------------------------------------------------
#  Double view commands
# -------------------------------------------------------------------------

class Cmd_OpenPlanProfile(_BaseViewCmd):
    layout_key = LAYOUT_PLAN_PROFILE
    menu_text  = _tr("Plan + Profile")
    tool_tip   = _tr("Open Plan and Profile views side by side")
    accel      = ""
    icon_name  = "view_plan_profile.svg"


class Cmd_OpenPlanSection(_BaseViewCmd):
    layout_key = LAYOUT_PLAN_SECTION
    menu_text  = _tr("Plan + Section")
    tool_tip   = _tr("Open Plan and Section views side by side")
    accel      = ""
    icon_name  = "view_plan_section.svg"


class Cmd_OpenPlan3D(_BaseViewCmd):
    layout_key = LAYOUT_PLAN_3D
    menu_text  = _tr("Plan + 3D")
    tool_tip   = _tr("Open Plan and 3D views side by side")
    accel      = ""
    icon_name  = "view_plan_3d.svg"


class Cmd_OpenProfileSection(_BaseViewCmd):
    layout_key = LAYOUT_PROFILE_SECTION
    menu_text  = _tr("Profile + Section")
    tool_tip   = _tr("Open Profile and Section views side by side")
    accel      = ""
    icon_name  = "view_profile_section.svg"


class Cmd_OpenProfileSection(_BaseViewCmd):
    layout_key = LAYOUT_PROFILE_3D
    menu_text  = _tr("Profile + 3D")
    tool_tip   = _tr("Open Profile and 3D views side by side")
    accel      = ""
    icon_name  = "view_profile_3d.svg"


class Cmd_OpenSectionSection(_BaseViewCmd):
    layout_key = LAYOUT_SECTION_3D
    menu_text  = _tr("Section + 3D")
    tool_tip   = _tr("Open Section and 3D views side by side")
    accel      = ""
    icon_name  = "view_section_3d.svg"


# -------------------------------------------------------------------------
#  Triple view commands
# -------------------------------------------------------------------------

class Cmd_OpenPlanProfileSection(_BaseViewCmd):
    layout_key = LAYOUT_PLAN_PROFILE_SECTION
    menu_text  = _tr("Plan + Profile + Section")
    tool_tip   = _tr("Open Plan (top), Profile and Section (bottom)")
    accel      = ""
    icon_name  = "view_triple.svg"


class Cmd_OpenPlanProfile3D(_BaseViewCmd):
    layout_key = LAYOUT_PLAN_PROFILE_3D
    menu_text  = _tr("Plan + Profile + 3D")
    tool_tip   = _tr("Open Plan (top), Profile and 3D (bottom)")
    accel      = ""
    icon_name  = "view_triple.svg"


class Cmd_OpenPlanSection3D(_BaseViewCmd):
    layout_key = LAYOUT_PLAN_SECTION_3D
    menu_text  = _tr("Plan + Section + 3D")
    tool_tip   = _tr("Open Plan (top), Section and 3D (bottom)")
    accel      = ""
    icon_name  = "view_triple.svg"


# -------------------------------------------------------------------------
#  Engineering layout
# -------------------------------------------------------------------------

class Cmd_OpenEngineeringLayout(_BaseViewCmd):
    layout_key = LAYOUT_ENGINEERING
    menu_text  = _tr('Engineering Layout')
    tool_tip   = _tr('Plan (top-left) + Profile (bottom-left) + Section (right)')
    accel      = 'Alt+0'
    icon_name  = 'view_engineering.svg'


# -------------------------------------------------------------------------
#  All four views
# -------------------------------------------------------------------------

class Cmd_OpenAllViews(_BaseViewCmd):
    layout_key = LAYOUT_ALL
    menu_text  = _tr("All 4 Views")
    tool_tip   = _tr("Open all four views in 2x2 grid\nAlt+0")
    accel      = "Alt+0"
    icon_name  = "view_all.svg"


# -------------------------------------------------------------------------
#  Registration
# -------------------------------------------------------------------------

# Map: command name -> class
_ALL_COMMANDS = {
    "Infra_OpenPlanView":            Cmd_OpenPlanView,
    "Infra_OpenProfileView":         Cmd_OpenProfileView,
    "Infra_OpenSectionView":         Cmd_OpenSectionView,
    "Infra_Open3DView":              Cmd_Open3DView,
    "Infra_OpenPlanProfile":         Cmd_OpenPlanProfile,
    "Infra_OpenPlanSection":         Cmd_OpenPlanSection,
    "Infra_OpenPlan3D":              Cmd_OpenPlan3D,
    "Infra_OpenProfileSection":      Cmd_OpenProfileSection,
    "Infra_OpenPlanProfileSection":  Cmd_OpenPlanProfileSection,
    "Infra_OpenPlanProfile3D":       Cmd_OpenPlanProfile3D,
    "Infra_OpenPlanSection3D":       Cmd_OpenPlanSection3D,
    "Infra_OpenEngineeringLayout":   Cmd_OpenEngineeringLayout,
    "Infra_OpenAllViews":            Cmd_OpenAllViews,
}

# Single-view command names for toolbar
SINGLE_VIEW_COMMANDS = [
    "Infra_OpenPlanView",
    "Infra_OpenProfileView",
    "Infra_OpenSectionView",
    "Infra_Open3DView",
    "Infra_OpenEngineeringLayout",
    "Infra_OpenAllViews",
]

# All commands for menu (grouped)
MENU_SINGLE = [
    "Infra_OpenPlanView",
    "Infra_OpenProfileView",
    "Infra_OpenSectionView",
    "Infra_Open3DView",
]

MENU_DOUBLE = [
    "Infra_OpenPlanProfile",
    "Infra_OpenPlanSection",
    "Infra_OpenPlan3D",
    "Infra_OpenProfileSection",
]

MENU_TRIPLE = [
    "Infra_OpenPlanProfileSection",
    "Infra_OpenPlanProfile3D",
    "Infra_OpenPlanSection3D",
]

MENU_ALL = ["Infra_OpenEngineeringLayout", "Infra_OpenAllViews"]


def register_commands():
    """Register all view commands in FreeCAD GUI. Called from InitGui.py."""
    for name, cls in _ALL_COMMANDS.items():
        Gui.addCommand(name, cls())
    App.Console.PrintLog(
        "[Views] %d view commands registered\n" % len(_ALL_COMMANDS)
    )
