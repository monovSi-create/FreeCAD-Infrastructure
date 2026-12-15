# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/BlockPlacement.py
#
# Interactive insertion of a block (a point object) in the Plan, the Profile
# and the Section view.
#
# The cursor carries the object. Under it a small panel shows the position in
# the coordinate system of the axis (station / offset / elevation, the
# perpendicular from the base point to the axis) or in the world (X, Y, Z):
#   Plan     the mouse gives the plan position (station + offset); elevation
#            comes from the profile (or what was typed);
#   Profile  station + elevation; the offset keeps its value;
#   Section  offset + elevation; the station is the one of the section.
# Typing detaches the object from the mouse: Enter fixes a field and goes to
# the next (Enter in the last one inserts), Ctrl+1/2/3 jump to a field, a click
# on a field edits it. Esc gives the mouse back; Esc again (or RMB) ends.
# The AXIS system can be locked: the instance remembers station / offset /
# elevation and follows the axis (InfraBlocks.Insertion).

import FreeCAD as App
from PySide2 import QtCore, QtGui, QtWidgets
from PySide2.QtCore import Qt

import InfraUnits as U
from InfraBlocks import Insertion as INS
from InfraBlocks import Blocks as B
from CoordinateManager.CoordinateManager import CoordinateManager

FIELDS = {INS.AXIS: ("PK", "Offset", "Elevation"), INS.WORLD: ("X", "Y", "Z")}
_DIGITS = {Qt.Key_1: 0, Qt.Key_2: 1, Qt.Key_3: 2}


class _Edit(QtWidgets.QLineEdit):
    def __init__(self, session, index):
        super().__init__()
        self.session, self.index = session, index
        self.setFixedWidth(84)
        self.setAlignment(Qt.AlignRight)

    def keyPressEvent(self, event):
        if self.session.on_field_key(self, event):
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event):
        self.session.detach()
        super().mousePressEvent(event)


class PlacementSession(QtCore.QObject):
    def __init__(self, kind, blk, alignment, widget, doc, section_station=None, finished=None):
        super().__init__(widget)
        self.kind, self.blk, self.alignment, self.widget = kind, blk, alignment, widget
        self.doc, self.finished = doc, finished
        self.fixed_s = section_station             # LOCAL station of the section view
        self.mode = INS.AXIS if alignment is not None else INS.WORLD
        self.lock = alignment is not None
        self.vals = [0.0, 0.0, 0.0]                # PK(abs) / n / z  or  X / Y / Z
        self.world = [0.0, 0.0, 0.0]
        self.detached = False
        self.count = 0
        self.cm = CoordinateManager(alignment) if alignment is not None else None
        self.start = self.cm.start_station() if self.cm else 0.0
        self.panel = self._make_panel()
        self.panel.hide()

    # -- panel ---------------------------------------------------------------
    def _make_panel(self):
        p = QtWidgets.QFrame(self.widget)
        p.setFrameShape(QtWidgets.QFrame.StyledPanel)
        p.setStyleSheet("QFrame { background: rgba(255,255,255,235); }")
        lay = QtWidgets.QGridLayout(p)
        lay.setContentsMargins(4, 3, 4, 3)
        lay.setSpacing(2)
        self.title = QtWidgets.QLabel(B.block_title(self.blk) if hasattr(B, "block_title") else "")
        self.title.setStyleSheet("font-weight: bold;")
        lay.addWidget(self.title, 0, 0, 1, 2)
        self.combo = QtWidgets.QComboBox()
        self.combo.addItem("Axis CS (pk / offset / elevation)", INS.AXIS)
        self.combo.addItem("World CS (X / Y / Z)", INS.WORLD)
        self.combo.setCurrentIndex(0 if self.mode == INS.AXIS else 1)
        self.combo.setEnabled(self.alignment is not None)
        self.combo.currentIndexChanged.connect(self._mode_changed)
        lay.addWidget(self.combo, 1, 0, 1, 2)
        self.padlock = QtWidgets.QCheckBox("Lock to the axis CS")
        self.padlock.setChecked(self.lock)
        self.padlock.setToolTip("Locked: the object keeps station / offset / elevation and "
                                "follows the axis. Unlocked: it is fixed in world coordinates.")
        self.padlock.toggled.connect(lambda v: setattr(self, "lock", v))
        lay.addWidget(self.padlock, 2, 0, 1, 2)
        self.labels, self.edits = [], []
        for i in range(3):
            lab = QtWidgets.QLabel("")
            ed = _Edit(self, i)
            lay.addWidget(lab, 3 + i, 0)
            lay.addWidget(ed, 3 + i, 1)
            self.labels.append(lab)
            self.edits.append(ed)
        self.hint = QtWidgets.QLabel("Ctrl+1/2/3 field, Enter next, Esc = back to mouse")
        self.hint.setStyleSheet("color: #666; font-size: 9px;")
        lay.addWidget(self.hint, 6, 0, 1, 2)
        p.adjustSize()
        self._relabel()
        return p

    def _relabel(self):
        names = FIELDS[self.mode]
        unit = U.length_unit()
        for i in range(3):
            tail = "" if (self.mode == INS.AXIS and i == 0) else " [%s]" % unit
            self.labels[i].setText(names[i] + tail)
        self.padlock.setEnabled(self.mode == INS.AXIS)
        self._show()

    def _mode_changed(self, _i):
        self.mode = self.combo.currentData()
        self.vals = self._values_for(self.mode)
        self._relabel()

    def _values_for(self, mode):
        x, y, z = self.world
        if mode == INS.WORLD or self.cm is None:
            return [x, y, z]
        s, n = INS.foot(self.cm, x, y)
        return [s + self.start, n, z]

    def _fmt(self, i, v):
        if self.mode == INS.AXIS and i == 0:
            from InfraAlignment.AlignmentStyle import format_station
            return format_station("{pk}+{rest:05.2f}", v)
        return "%.3f" % U.to_display(v)

    def _show(self):
        for i, ed in enumerate(self.edits):
            if not ed.hasFocus():
                ed.setText(self._fmt(i, self.vals[i]))

    def _parse(self, i, text):
        t = text.strip().replace(",", ".")
        if self.mode == INS.AXIS and i == 0 and "+" in t:     # 1+050.00
            a, b = t.split("+", 1)
            return float(a or 0) * 100.0 + float(b or 0) if not t.startswith("-") else \
                -(abs(float(a)) * 100.0 + float(b))
        v = float(t)
        return v if (self.mode == INS.AXIS and i == 0) else U.from_display(v)

    # -- what the views feed ------------------------------------------------------
    def move(self, wpos, x=None, y=None, s=None, n=None, z=None):
        """Mouse moved (ignored while detached). Plan gives x, y; profile s, z;
        section n, z."""
        if self.panel.isHidden():
            self.panel.show()
        self._place_panel(wpos)
        if self.detached:
            return
        if x is not None and self.cm is not None and self.kind == "plan":
            ls, nn = INS.foot(self.cm, x, y)
            zz = INS.axis_z(self.alignment, ls)
            self.world = list(INS.to_world(self.cm, ls, nn, zz))
            self.world[0], self.world[1] = x, y
            self.vals = ([ls + self.start, nn, zz] if self.mode == INS.AXIS
                         else [x, y, zz])
        elif x is not None:
            self.world = [x, y, self.world[2]]
            self.vals = [x, y, self.world[2]]
        elif self.kind == "profile" and self.cm is not None:
            ls = max(0.0, min(s, self.cm.total_length()))
            n0 = self.vals[1] if self.mode == INS.AXIS else INS.foot(
                self.cm, self.world[0], self.world[1])[1]
            self._set_axis(ls, n0, z)
        elif self.kind == "section" and self.cm is not None:
            self._set_axis(self.fixed_s or 0.0, n, z)
        self._show()

    def _set_axis(self, ls, n, z):
        w = INS.to_world(self.cm, ls, n, z)
        self.world = list(w)
        self.vals = [ls + self.start, n, z] if self.mode == INS.AXIS else list(w)

    def _place_panel(self, wpos):
        x = wpos.x() + 18
        y = wpos.y() + 18
        r = self.widget.viewport().rect()
        if x + self.panel.width() > r.width():
            x = wpos.x() - self.panel.width() - 18
        if y + self.panel.height() > r.height():
            y = wpos.y() - self.panel.height() - 18
        if not self.detached:
            self.panel.move(max(x, 0), max(y, 0))

    def detach(self):
        self.detached = True
        self.hint.setText("Detached from the mouse. Esc = attach again")

    def attach(self):
        self.detached = False
        self.hint.setText("Ctrl+1/2/3 field, Enter next, Esc = back to mouse")
        self.widget.setFocus(Qt.OtherFocusReason)

    # -- committing ------------------------------------------------------------------
    def commit(self):
        """Insert at the current values. The session goes on (more copies)."""
        self.doc.openTransaction("Insert block")
        try:
            if self.mode == INS.AXIS and self.cm is not None:
                inst = INS.place(self.blk, self.doc, self.alignment, INS.AXIS,
                                 self.vals[0] - self.start, self.vals[1], self.vals[2],
                                 lock=self.lock)
            else:
                yaw_inst = INS.place(self.blk, self.doc, None, INS.WORLD, 0, 0,
                                     self.vals[2], x=self.vals[0], y=self.vals[1])
                inst = yaw_inst
            self.doc.recompute()
            self.doc.commitTransaction()
        except Exception as e:
            self.doc.abortTransaction()
            App.Console.PrintError("[Insert] %s\n" % e)
            return None
        self.count += 1
        self.attach()
        return inst

    def on_click(self):
        if not self.detached:
            return self.commit()

    # -- keys -------------------------------------------------------------------------
    def focus_field(self, i):
        self.detach()
        self.edits[i].setFocus()
        self.edits[i].selectAll()

    def on_key(self, event):
        """From the view (no field focused). True if used."""
        if event.modifiers() & Qt.ControlModifier and event.key() in _DIGITS:
            self.focus_field(_DIGITS[event.key()])
            return True
        if event.key() == Qt.Key_Escape:
            if self.detached:
                self.attach()
            else:
                self.finish()
            return True
        return False

    def on_field_key(self, ed, event):
        key = event.key()
        if event.modifiers() & Qt.ControlModifier and key in _DIGITS:
            self.focus_field(_DIGITS[key])
            return True
        if key == Qt.Key_Escape:
            self._show()
            self.attach()
            return True
        if key in (Qt.Key_Return, Qt.Key_Enter):
            try:
                self.vals[ed.index] = self._parse(ed.index, ed.text())
            except ValueError:
                self.hint.setText("Not a number: %s" % ed.text())
                return True
            self._apply_typed()
            if ed.index < 2:
                self.focus_field(ed.index + 1)
            else:
                self.commit()
            return True
        if key not in (Qt.Key_Shift, Qt.Key_Control, Qt.Key_Alt, Qt.Key_Tab):
            self.detach()
        return False

    def _apply_typed(self):
        if self.mode == INS.AXIS and self.cm is not None:
            self.world = list(INS.to_world(self.cm, self.vals[0] - self.start,
                                           self.vals[1], self.vals[2]))
        else:
            self.world = list(self.vals)

    def finish(self):
        if self.panel is not None:
            try:
                self.panel.hide()
                self.panel.deleteLater()
            except RuntimeError:
                pass
            self.panel = None
        cb, self.finished = self.finished, None
        if cb is not None:
            cb(self.count)


def active_view_for_placement(blk, doc):
    """Start the insertion in the view the user is in (the active MDI window if
    it is a Plan / Profile / Section view, else any open one). True if started."""
    import FreeCADGui as Gui
    from Views.PlanView import PlanView
    from Views.ProfileView import ProfileView
    from Views.SectionView import SectionView
    from Views.SectionMarks import find_view
    cur = None
    try:
        sub = Gui.getMainWindow().findChild(QtWidgets.QMdiArea).activeSubWindow()
        cur = sub.widget() if sub is not None else None
    except Exception:
        cur = None
    classes = (PlanView, ProfileView, SectionView)
    view = cur if isinstance(cur, classes) else None
    if view is None:
        for cls in classes:
            view = find_view(cls)
            if view is not None:
                break
    if view is None:
        return False
    alignment = getattr(view, "_alignment", None)
    view.start_place_block(blk, alignment, doc)
    return True
