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

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
import FreeCAD as App
from PySide2 import QtCore, QtGui, QtWidgets
from PySide2.QtCore import Qt

import InfraUnits as U
from InfraBlocks import Insertion as INS
from InfraBlocks import Blocks as B
from CoordinateManager.CoordinateManager import CoordinateManager

FIELDS = {INS.AXIS: ("PK", _tr("Offset"), _tr("Elevation")), INS.WORLD: ("X", "Y", "Z")}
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
    def __init__(self, kind, blk, alignment, widget, doc, section_station=None, finished=None,
                 source=None, copy=False):
        super().__init__(widget)
        self.source, self.copy = source, copy       # an instance to move / copy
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
        if source is not None:
            b = source.Placement.Base
            self.world = [b.x, b.y, b.z]
            self.vals = self._values_for(self.mode)
            d = INS.data_of(source)
            if d is None:
                self.padlock.setChecked(False)

    # -- panel ---------------------------------------------------------------
    def _make_panel(self):
        p = QtWidgets.QFrame(self.widget)
        p.setFrameShape(QtWidgets.QFrame.StyledPanel)
        p.setStyleSheet("QFrame { background: rgba(255,255,255,235); }")
        lay = QtWidgets.QGridLayout(p)
        lay.setContentsMargins(4, 3, 4, 3)
        lay.setSpacing(2)
        what = "" if self.source is None else (_tr("Copy: ") if self.copy else _tr("Move: "))
        self.title = QtWidgets.QLabel(what + B.block_title(self.blk))
        self.title.setStyleSheet("font-weight: bold;")
        lay.addWidget(self.title, 0, 0, 1, 2)
        self.combo = _combo()
        self.combo.addItem("Axis CS (pk / offset / elevation)", INS.AXIS)
        self.combo.addItem("World CS (X / Y / Z)", INS.WORLD)
        self.combo.setCurrentIndex(0 if self.mode == INS.AXIS else 1)
        self.combo.setEnabled(self.alignment is not None)
        self.combo.currentIndexChanged.connect(self._mode_changed)
        lay.addWidget(self.combo, 1, 0, 1, 2)
        self.padlock = QtWidgets.QCheckBox(_tr("Lock to the axis CS"))
        self.padlock.setChecked(self.lock)
        self.padlock.setToolTip(_tr("Locked: the object keeps station / offset / elevation and "
                                "follows the axis. Unlocked: it is fixed in world coordinates."))
        self.padlock.toggled.connect(lambda v: setattr(self, "lock", v))
        lay.addWidget(self.padlock, 2, 0, 1, 2)
        # the three values sit by the projection line (see _place_panel)
        self.labels, self.edits, self.boxes = [], [], []
        for i in range(3):
            box = QtWidgets.QFrame(self.widget)
            box.setFrameShape(QtWidgets.QFrame.StyledPanel)
            box.setStyleSheet("QFrame { background: rgba(255,255,250,235); }")
            row = QtWidgets.QHBoxLayout(box)
            row.setContentsMargins(3, 1, 3, 1)
            row.setSpacing(3)
            lab = QtWidgets.QLabel("")
            ed = _Edit(self, i)
            row.addWidget(lab)
            row.addWidget(ed)
            box.hide()
            self.labels.append(lab)
            self.edits.append(ed)
            self.boxes.append(box)
        self.hint = QtWidgets.QLabel(_tr("Ctrl+1/2/3 field, Enter next, Esc = back to mouse"))
        self.hint.setStyleSheet("color: #666; font-size: 9px;")
        lay.addWidget(self.hint, 3, 0, 1, 2)
        p.adjustSize()
        self._relabel()
        return p

    def _relabel(self):
        names = FIELDS[self.mode]
        for i in range(3):
            unit = U.dim_unit() if self._is_dim(i) else U.length_unit()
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
        if self._is_dim(i):
            return U.fmt_dim(v)
        return "%.3f" % U.to_display(v)

    def _is_dim(self, i):
        # the offset from the axis is a dimension, the rest are metres
        return self.mode == INS.AXIS and i == 1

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
        if self._is_dim(i):
            return U.from_dim(v)
        return v if (self.mode == INS.AXIS and i == 0) else U.from_display(v)

    # -- what the views feed ------------------------------------------------------
    def move(self, wpos, x=None, y=None, s=None, n=None, z=None, foot=None):
        """Mouse moved (ignored while detached). Plan gives x, y; profile s, z;
        section n, z."""
        if self.panel.isHidden():
            self.panel.show()
            for b in self.boxes:
                b.show()
        self._place_panel(wpos, foot)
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

    def _place_panel(self, wpos, foot=None):
        """Controls by the cursor; the values above and below the line from the
        base point to its projection on the axis (foot): PK at the foot, the
        offset on the line, the elevation at the object."""
        if self.detached:
            return
        r = self.widget.viewport().rect()
        x = wpos.x() + 18
        y = wpos.y() + 18
        if x + self.panel.width() > r.width():
            x = wpos.x() - self.panel.width() - 18
        if y + self.panel.height() > r.height():
            y = wpos.y() - self.panel.height() - 18
        self.panel.move(max(x, 0), max(y, 0))
        cx, cy = wpos.x(), wpos.y()
        if foot is not None and self.mode == INS.AXIS:
            fx, fy = foot.x(), foot.y()
            above = fy <= cy                      # the axis lies above the object
            spots = [(fx - 40, fy - 24 if above else fy + 4),
                     ((fx + cx) / 2 + 6, (fy + cy) / 2 - 10),
                     (cx - 40, cy + 6 if above else cy - 28)]
        elif self.kind == "plan":
            spots = [(cx - 40, cy - 52), (cx - 40, cy - 28), (cx - 40, cy + 8)]
        else:                                    # profile / section: above and below
            spots = [(cx - 40, cy - 28), (cx - 40, cy - 28), (cx - 40, cy + 8)]
            if self.kind == "profile":
                spots[1] = (cx + 14, cy - 10)    # the offset is not on the screen
            else:
                spots[0] = (cx + 14, cy - 10)    # the station is not on the screen
        for box, (bx, by) in zip(self.boxes, spots):
            box.adjustSize()
            box.move(int(min(max(bx, 0), r.width() - box.width())),
                     int(min(max(by, 0), r.height() - box.height())))
            box.raise_()

    def detach(self):
        self.detached = True
        self.hint.setText(_tr("Detached from the mouse. Esc = attach again"))

    def attach(self):
        self.detached = False
        self.hint.setText(_tr("Ctrl+1/2/3 field, Enter next, Esc = back to mouse"))
        self.widget.setFocus(Qt.OtherFocusReason)

    # -- committing ------------------------------------------------------------------
    def commit(self):
        """Insert (or move / copy) at the current values. Inserting and copying
        go on for more copies; a move ends."""
        self.doc.openTransaction("Move block" if self.source is not None and not self.copy
                                 else "Insert block")
        try:
            if self.source is not None and not self.copy:
                inst = self._move_source()
                self.doc.recompute()
                self.doc.commitTransaction()
                self.count += 1
                self.finish()
                return inst
            if self.source is not None:
                inst = self._copy_source()
            elif self.mode == INS.AXIS and self.cm is not None:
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

    def _target(self):
        """(placement, lock data or None) for the typed / picked values."""
        if self.mode == INS.AXIS and self.cm is not None:
            s = self.vals[0] - self.start
            x, y, z = INS.to_world(self.cm, s, self.vals[1], self.vals[2])
            return INS.placement(x, y, z, INS.yaw_at(self.cm, s)), (s, self.vals[1], self.vals[2])
        return INS.placement(self.vals[0], self.vals[1], self.vals[2]), None

    def _move_source(self):
        inst = self.source
        pl, data = self._target()
        INS.unbind(inst)
        inst.Placement = pl
        if data is not None and self.lock:
            INS.bind(inst, self.alignment, *data)
        return inst

    def _copy_source(self):
        import json
        src = self.source
        pl, data = self._target()
        try:
            params = json.loads(src.Overrides) if src.Overrides else {}
        except ValueError:
            params = {}
        inst = B.make_instance(src.Block, self.doc, pl, name=src.InstanceName,
                               material=src.Material, params=params)
        if data is not None and self.lock:
            INS.bind(inst, self.alignment, *data)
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
                self.hint.setText(_tr("Not a number: %s") % ed.text())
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
                for w in [self.panel] + self.boxes:
                    w.hide()
                    w.deleteLater()
            except RuntimeError:
                pass
            self.panel = None
        cb, self.finished = self.finished, None
        if cb is not None:
            cb(self.count)


def _ins():
    return INS


def active_view_for_placement(blk, doc, source=None, copy=False):
    """Start the insertion in the view the user is in (the active MDI window if
    it is a Plan / Profile / Section view, else any open one). True if started."""
    import FreeCADGui as Gui
    from Views.PlanView import PlanView
    from Views.ProfileView import ProfileView
    from Views.SectionView import SectionView
    from Views.SectionMarks import find_view
    cur = None
    try:
        from Views import Mdi
        sub = Mdi.active()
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
    if source is not None:
        alignment = INS.data_of(source) and source.InsertAxis or alignment
        view.start_place_block(blk, alignment, doc, source=source, copy=copy)
    else:
        view.start_place_block(blk, alignment, doc)
    return True
