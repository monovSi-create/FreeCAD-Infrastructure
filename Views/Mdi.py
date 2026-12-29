# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/Mdi.py
#
# FreeCAD's own MDI area and its tabs, seen from Python.
#
# NEVER take these wrappers anywhere else. PySide2 wraps the area / a tab on
# demand; a wrapper that becomes garbage (they end up in reference cycles)
# makes the garbage collector destroy the REAL window - FreeCAD then closes
# the document at a random moment, e.g. in the middle of a recompute, and
# crashes ("Not enough memory", access violation, silent exit). So every
# wrapper handed out here is kept for the whole session.

import FreeCADGui as Gui
from PySide2 import QtWidgets

_KEEP = {}


def keep(obj):
    if obj is not None:
        _KEEP[id(obj)] = obj
    return obj


def area():
    """FreeCAD's MDI area, or None."""
    try:
        for child in keep(Gui.getMainWindow()).findChildren(QtWidgets.QMdiArea):
            return keep(child)
    except Exception:
        pass
    return None


def subwindow_of(widget):
    """The MDI tab that holds `widget`, or None."""
    parent = widget.parentWidget()
    while parent is not None:
        keep(parent)
        if parent.metaObject().className() == "QMdiSubWindow":
            return parent
        parent = parent.parentWidget()
    return None


def add(widget):
    """A new tab with `widget`, or None without an MDI area."""
    mdi = area()
    return keep(mdi.addSubWindow(widget)) if mdi is not None else None


def tabs():
    mdi = area()
    return [keep(w) for w in mdi.subWindowList()] if mdi is not None else []


def active():
    mdi = area()
    return keep(mdi.activeSubWindow()) if mdi is not None else None


def activate(sub):
    """Bring a tab to the front."""
    sub.show()
    mdi = keep(sub.mdiArea())
    if mdi is not None:
        mdi.setActiveSubWindow(sub)
