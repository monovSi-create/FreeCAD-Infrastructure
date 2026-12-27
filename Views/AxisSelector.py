# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/AxisSelector.py
#
# AxisSelector: the field of the Profile View toolbar that shows WHICH
# alignment (longitudinal axis) the view displays; a click opens the list of
# all alignments of the document (main axes, offset axes, structures) and the
# choice makes that alignment the active one (the bus event drives the view).
# Same look as CoordSystems.CoordSystemSelector.

from InfraI18n import tr as _tr
from PySide2 import QtWidgets
from InfraAlignment.InfraAlignmentFeature import is_alignment


def _alignments():
    import FreeCAD as App
    doc = App.ActiveDocument
    if doc is None:
        return []
    try:
        from InfraModel.InfraModel import InfraModel
        return list(InfraModel.get_or_create(doc).get_alignments())
    except Exception:
        return [o for o in doc.Objects if is_alignment(o)]


class AxisSelector(QtWidgets.QToolButton):
    """Shows the displayed axis; the menu lists every alignment."""

    def __init__(self, view, parent=None):
        super().__init__(parent)
        self._view = view
        self.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.setToolTip(_tr("Axis shown in this view"))
        self.setStyleSheet(
            "QToolButton { border: 1px solid #aaa; border-radius: 3px; "
            "padding: 1px 14px 1px 6px; background: #fff; color: #333; "
            "font-size: 11px; min-width: 130px; text-align: left; }"
            "QToolButton::menu-indicator { subcontrol-position: right center; }"
        )
        self._menu = QtWidgets.QMenu(self)
        self._menu.aboutToShow.connect(self._fill_menu)
        self.setMenu(self._menu)
        self.refresh()
        from Views.ViewSyncBus import get_bus
        get_bus().subscribe("active_alignment", lambda e: self.refresh(), self)

    def refresh(self):
        try:
            a = getattr(self._view, "_alignment", None)
            self.setText(a.Label if a is not None else _tr("(no axis)"))
        except RuntimeError:
            pass

    def _fill_menu(self):
        self._menu.clear()
        cur = getattr(self._view, "_alignment", None)
        items = _alignments()
        if not items:
            act = self._menu.addAction(_tr("(no alignments)"))
            act.setEnabled(False)
            return
        for a in items:
            act = self._menu.addAction(a.Label)
            act.setCheckable(True)
            act.setChecked(a is cur)
            act.triggered.connect(lambda _=False, al=a: self._choose(al))

    def _choose(self, alignment):
        from Views.ViewSyncBus import get_bus
        get_bus().set_active_alignment(alignment)
        # the bus does not echo to a view that is not subscribed to it
        if getattr(self._view, "_alignment", None) is not alignment:
            try:
                self._view._load_alignment(alignment)
            except Exception:
                pass
        self.refresh()
