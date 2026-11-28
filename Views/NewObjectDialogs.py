# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/NewObjectDialogs.py
#
# The dialogs shown when an alignment or a profile is created: a NAME (the
# object's Label) plus the choices that existed before (alignment type,
# profile kind, initial elevation). A default name is proposed
# ("Alignment 2", "Profile 3", ...); an empty name falls back to it.

import FreeCAD as App

from PySide2 import QtWidgets

from Views.Widgets import NumberSpin, LengthSpin


def default_label(doc, base, is_kind):
    """'<base> N' with N one more than the number of objects `is_kind` accepts."""
    n = 0
    if doc is not None:
        n = sum(1 for o in doc.Objects if is_kind(o))
    return "%s %d" % (base, n + 1)


def _is_alignment(o):
    return getattr(getattr(o, "Proxy", None), "PROXY_TYPE", "") == "InfraAlignmentFeature"


def _is_profile(o):
    return getattr(getattr(o, "Proxy", None), "PROXY_TYPE", "") == "ProfileFeature"


class NewAlignmentDialog(QtWidgets.QDialog):
    """Name and type of a new alignment."""

    def __init__(self, doc=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("New Alignment")
        self.setMinimumWidth(300)
        self._default = default_label(doc or App.ActiveDocument, "Alignment", _is_alignment)
        form = QtWidgets.QFormLayout(self)
        self.name = QtWidgets.QLineEdit(self._default)
        self.name.selectAll()
        form.addRow("Name", self.name)
        self.type = QtWidgets.QComboBox()
        self.type.addItems(["Alignment", "Structure"])
        self.type.setToolTip(
            "Alignment - main road axis with independent stationing\n"
            "Structure - secondary axis referenced to a parent Alignment")
        form.addRow("Axis type", self.type)
        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)

    def values(self):
        """(type, name)"""
        return self.type.currentText(), (self.name.text().strip() or self._default)


class NewProfileDialog(QtWidgets.QDialog):
    """Name, kind and (optionally) the starting elevation of a new profile."""

    def __init__(self, alignment=None, with_elevation=False, parent=None):
        super().__init__(parent)
        self.setWindowTitle("New Profile")
        self.setMinimumWidth(320)
        doc = alignment.Document if alignment is not None else App.ActiveDocument
        self._default = default_label(doc, "Profile", _is_profile)
        form = QtWidgets.QFormLayout(self)
        if alignment is not None:
            form.addRow(QtWidgets.QLabel("Alignment: <b>%s</b>" % alignment.Label))
        self.name = QtWidgets.QLineEdit(self._default)
        self.name.selectAll()
        form.addRow("Name", self.name)
        self.kind = QtWidgets.QComboBox()
        self.kind.addItems(["Function", "Polyline"])
        self.kind.setToolTip("Function: z = f(s), vertical jumps allowed.\n"
                             "Polyline: any layout in the plane (may loop).")
        form.addRow("Kind", self.kind)
        self.elev = None
        if with_elevation:
            self.elev = LengthSpin()
            self.elev.setRange(-10000.0, 10000.0)
            self.elev.setDecimals(3)
            self.elev.setSuffix(" m")
            form.addRow("Initial elevation", self.elev)
        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)

    def values(self):
        """(name, kind, elevation or None)"""
        return (self.name.text().strip() or self._default, self.kind.currentText(),
                None if self.elev is None else self.elev.value())


def ask_alignment(parent=None):
    """(type, name) or None."""
    dlg = NewAlignmentDialog(parent=parent)
    return dlg.values() if dlg.exec_() == QtWidgets.QDialog.Accepted else None


def ask_profile(alignment=None, with_elevation=False, parent=None):
    """(name, kind, elevation) or None."""
    dlg = NewProfileDialog(alignment, with_elevation, parent)
    return dlg.values() if dlg.exec_() == QtWidgets.QDialog.Accepted else None
