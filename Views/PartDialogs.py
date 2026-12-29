# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/PartDialogs.py
#
# Dialogs of the linear parts (InfraParts/Parts.py):
#   NewPartDialog     base = a section template along a profile (with
#                     parameters of this part) or an existing solid
#   PartDialog        name, material, detail, template parameters of THIS
#                     part, range of the base, list of the elements along the
#                     path (add / edit / delete act at once)
#   ElementDialog     source (block + its parameters, or a solid), role,
#                     placing (spacing / stations), insertion point (template
#                     point + offsets), facing / rotation, orientation
# Entry points: new_part(), edit_part(part), add_elements(part, block=None),
# edit_elements(array).

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
import InfraUnits as U
import json

import FreeCAD as App

from PySide2 import QtWidgets, QtCore

from InfraBlocks import Blocks as B
from InfraParts import Parts as P
from InfraSolids import PathFrames as PF
from InfraSolids import SectionTemplate as ST
from InfraSolids import DimUI as DU
from Views.Widgets import NumberSpin, LengthSpin, DimSpin
from Views.BlockDialogs import (material_combo, ParamTable, apply_param_changes,
                                _buttons, _fmt, _main)

NO_ANCHOR = _tr("(profile point)")


def _ptype(o):
    return getattr(getattr(o, "Proxy", None), "PROXY_TYPE", "")


def _len(value, lo=-1e9, hi=1e9):
    sp = LengthSpin()
    sp.setRange(lo, hi)
    sp.setDecimals(3)
    sp.setValue(value)
    return sp


def _dim(value, lo=-1e9, hi=1e9):
    sp = DimSpin()
    sp.setRange(lo, hi)
    sp.setValue(value)
    return sp


def _deg(value):
    sp = NumberSpin()
    sp.setRange(-360.0, 360.0)
    sp.setDecimals(2)
    sp.setValue(value)
    sp.setSuffix(_tr(" deg"))
    return sp


def _profiles(doc):
    return [o for o in doc.Objects if _ptype(o) == "ProfileFeature"]


def _paths(doc):
    return [o for o in doc.Objects if _ptype(o) in ("ProfileFeature", "InfraAlignmentFeature")]


def _solids(doc, exclude=()):
    out = []
    for o in doc.Objects:
        if o in exclude or P.is_part(o) or P.is_array(o) or B.is_instance(o):
            continue
        if o.TypeId.startswith("App::") or not hasattr(o, "Shape"):
            continue
        try:
            if o.Shape.isNull() or not o.Shape.Solids:
                continue
        except Exception:
            continue
        out.append(o)
    return out


def _next_label(doc, base):
    taken = {o.Label for o in doc.Objects}
    k = 1
    while "%s %d" % (base, k) in taken:
        k += 1
    return "%s %d" % (base, k)


def _run(doc, title, fn):
    doc.openTransaction(title)
    try:
        r = fn()
        doc.recompute()
    finally:
        doc.commitTransaction()
    return r


def _warn(parent, text):
    QtWidgets.QMessageBox.warning(parent, _tr("Part"), text)


# -------------------------------------------------------------------------
#  Template parameters of a part
# -------------------------------------------------------------------------

class TemplateParamTable(QtWidgets.QTableWidget):
    """Parameter | Template | This part | Changed."""

    def __init__(self, parent=None):
        super().__init__(0, 4, parent)
        self.setHorizontalHeaderLabels([_tr("Parameter"), _tr("Template"), _tr("This part"), _tr("Changed")])
        self.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.verticalHeader().setVisible(False)
        self._rows = []
        self.itemChanged.connect(self._on_item)

    def set_params(self, params, overrides, kinds=None):
        """params = [(name, template value)]; kinds = DimUI.param_kinds (a
        length is shown in mm)."""
        self.blockSignals(True)
        self.setRowCount(0)
        self._rows = list(params)
        kinds = kinds or {}
        self._k = {n: DU.number(1.0, kinds.get(n, DU.LEN)) for n, _v in params}
        for r, (name, val) in enumerate(params):
            self.insertRow(r)
            a = QtWidgets.QTableWidgetItem(name)
            a.setFlags(QtCore.Qt.ItemIsEnabled)
            k = self._k[name]
            if kinds.get(name, DU.LEN) == DU.LEN:
                a.setText("%s, %s" % (name, DU.unit()))
            b = QtWidgets.QTableWidgetItem(_fmt(float("%.10g" % (val * k))))
            b.setFlags(QtCore.Qt.ItemIsEnabled)
            c = QtWidgets.QTableWidgetItem(_fmt(float("%.10g" % (float(overrides.get(name, val)) * k))))
            d = QtWidgets.QTableWidgetItem()
            d.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsUserCheckable)
            d.setCheckState(QtCore.Qt.Checked if name in overrides else QtCore.Qt.Unchecked)
            for col, it in enumerate((a, b, c, d)):
                self.setItem(r, col, it)
        self.blockSignals(False)

    def _on_item(self, item):
        r = item.row()
        self.blockSignals(True)
        if item.column() == 2:
            self.item(r, 3).setCheckState(QtCore.Qt.Checked)
        elif item.column() == 3 and item.checkState() != QtCore.Qt.Checked:
            name, val = self._rows[r]
            self.item(r, 2).setText(_fmt(float("%.10g" % (val * self._k[name]))))
        self.blockSignals(False)

    def overrides(self):
        """{name: value} of the checked rows; ValueError(name) on a bad number."""
        out = {}
        for r, (name, _v) in enumerate(self._rows):
            if self.item(r, 3).checkState() == QtCore.Qt.Checked:
                try:
                    out[name] = float(self.item(r, 2).text().strip().replace(",", ".")) / self._k[name]
                except ValueError:
                    raise ValueError(name)
        return out


# -------------------------------------------------------------------------
#  New part
# -------------------------------------------------------------------------

class NewPartDialog(QtWidgets.QDialog):
    def __init__(self, doc, parent=None):
        super().__init__(parent or _main())
        self.doc = doc
        self.setWindowTitle(_tr("New linear part"))
        lay = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        lay.addLayout(form)
        self.name = QtWidgets.QLineEdit(_next_label(doc, "Part"))
        form.addRow(_tr("Name"), self.name)
        self.material = material_combo("Concrete-Generic")
        form.addRow(_tr("Material"), self.material)

        self.mode_tpl = QtWidgets.QRadioButton(_tr("Section template along a profile"))
        self.mode_solid = QtWidgets.QRadioButton(_tr("An existing solid"))
        self.mode_tpl.setChecked(True)
        form.addRow(_tr("Base"), self.mode_tpl)
        form.addRow("", self.mode_solid)

        # template page
        self.tpl_box = QtWidgets.QGroupBox(_tr("Base from a template"))
        tf = QtWidgets.QFormLayout(self.tpl_box)
        self.templates = ST.templates(doc)
        self.tpl = _combo()
        self.tpl.addItems([t.Label for t in self.templates])
        tf.addRow(_tr("Template"), self.tpl)
        self.profs = _profiles(doc)
        self.prof = _combo()
        self.prof.addItems(["%s (%s)" % (p.Label, getattr(p.ParentAxis, "Label", "?"))
                            for p in self.profs])
        tf.addRow(_tr("Profile"), self.prof)
        self.params = TemplateParamTable()
        self.params.setMinimumHeight(120)
        tf.addRow(self.params)
        self.limit = QtWidgets.QCheckBox(_tr("Only between stations"))
        row = QtWidgets.QHBoxLayout()
        self.s_from, self.s_to = _len(0.0), _len(100.0)
        row.addWidget(self.limit)
        row.addWidget(self.s_from)
        row.addWidget(QtWidgets.QLabel("-"))
        row.addWidget(self.s_to)
        tf.addRow(row)
        self.step = _len(5.0, 0.25, 1000.0)
        tf.addRow(_tr("Section spacing"), self.step)
        self.orient = _combo()
        self.orient.addItems(list(PF.ORIENTATIONS))
        tf.addRow(_tr("Section plane"), self.orient)
        lay.addWidget(self.tpl_box)

        # solid page
        self.solid_box = QtWidgets.QGroupBox(_tr("Base from a solid"))
        sf = QtWidgets.QFormLayout(self.solid_box)
        self.solids = _solids(doc)
        self.solid = _combo()
        self.solid.addItems([o.Label for o in self.solids])
        sf.addRow(_tr("Solid"), self.solid)
        self.paths = _paths(doc)
        self.path = _combo()
        self.path.addItems([o.Label for o in self.paths])
        self.path.setToolTip(_tr("Profile or alignment the elements are placed along"))
        sf.addRow(_tr("Path for elements"), self.path)
        lay.addWidget(self.solid_box)

        lay.addWidget(_buttons(self))
        self.mode_tpl.toggled.connect(self._mode)
        self.tpl.currentIndexChanged.connect(self._fill_params)
        self.prof.currentIndexChanged.connect(self._fill_range)
        self._fill_params()
        self._fill_range()
        self._mode()
        self.resize(560, 640)

    def _mode(self, *_):
        t = self.mode_tpl.isChecked()
        self.tpl_box.setVisible(t)
        self.solid_box.setVisible(not t)

    def _fill_params(self, *_):
        if not self.templates:
            self.params.set_params([], {})
            return
        tpl = self.templates[self.tpl.currentIndex()]
        asm = ST.read_assembly(tpl)
        params = []
        for name, v in (asm.get("params") or {}).items():
            val = v.get("value") if isinstance(v, dict) else v
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                params.append((name, float(val)))
        self.params.set_params(params, {}, DU.param_kinds(asm))

    def _fill_range(self, *_):
        if not self.profs:
            return
        p = self.profs[self.prof.currentIndex()]
        a = P._start_of(p)
        self.s_from.setValue(a)
        self.s_to.setValue(a + P._length_of(p))

    def accept(self):
        if self.mode_tpl.isChecked():
            if not self.templates:
                return _warn(self, _tr("The document has no section template: make one "
                                   "with New Section Template."))
            if not self.profs:
                return _warn(self, _tr("The document has no profile."))
            try:
                self.params.overrides()
            except ValueError as e:
                return _warn(self, _tr("Not a number: %s") % e)
        else:
            if not self.solids:
                return _warn(self, _tr("The document has no solid to use as the base."))
        super().accept()

    def apply(self):
        name = self.name.text().strip() or _next_label(self.doc, "Part")
        mat = self.material.currentText().strip()
        if self.mode_tpl.isChecked():
            lim = self.limit.isChecked()
            return P.make_template_part(
                self.profs[self.prof.currentIndex()],
                self.templates[self.tpl.currentIndex()],
                name=name, material=mat, overrides=self.params.overrides(),
                step=self.step.value(), orientation=self.orient.currentText(),
                from_station=self.s_from.value() if lim else None,
                to_station=self.s_to.value() if lim else None)
        path = self.paths[self.path.currentIndex()] if self.paths else None
        return P.make_part(self.solids[self.solid.currentIndex()], name, mat, path=path)


def new_part(doc=None):
    doc = doc or App.ActiveDocument
    if doc is None:
        return None
    dlg = NewPartDialog(doc)
    if dlg.exec_() != QtWidgets.QDialog.Accepted:
        return None
    part = _run(doc, "New part", dlg.apply)
    _select(part)
    return part


def _select(obj):
    try:
        import FreeCADGui as Gui
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(obj)
    except Exception:
        pass


# -------------------------------------------------------------------------
#  Edit part
# -------------------------------------------------------------------------

class PartDialog(QtWidgets.QDialog):
    def __init__(self, part, parent=None):
        super().__init__(parent or _main())
        self.part = part
        self.setWindowTitle(_tr("Part - %s") % part.Label)
        lay = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        lay.addLayout(form)
        self.name = QtWidgets.QLineEdit(part.PartName or part.Label)
        form.addRow(_tr("Name in the construction"), self.name)
        self.material = material_combo(part.Material)
        form.addRow(_tr("Material"), self.material)
        self.detail = _combo()
        self.detail.addItems(list(P.DETAILS))
        self.detail.setCurrentText(part.Detail)
        self.detail.setToolTip(_tr("Fast: no booleans (cuts are not shown), for long parts "
                               "while designing"))
        form.addRow(_tr("Detail"), self.detail)
        base = part.Base
        tpl = getattr(base, "Template", None) if base is not None else None
        form.addRow(_tr("Base"), QtWidgets.QLabel(
            "%s%s" % (base.Label if base else "-",
                      ("  (template <b>%s</b>)" % tpl.Label) if tpl else "")))

        self.params = TemplateParamTable()
        self.params.set_params(P.template_params(base), P.base_overrides(part),
                               DU.param_kinds(P.SF.assembly_of(base)))
        self.params.setMinimumHeight(110)
        if self.params.rowCount():
            lay.addWidget(QtWidgets.QLabel(
                _tr("Template parameters of this part (the template is not changed):")))
            lay.addWidget(self.params)
        else:
            self.params.hide()

        self.owned_ps = base is not None and part.OwnsBase and "LimitRange" in base.PropertiesList
        if self.owned_ps:
            box = QtWidgets.QGroupBox(_tr("Extent of the base"))
            bf = QtWidgets.QFormLayout(box)
            self.limit = QtWidgets.QCheckBox(_tr("Only between stations"))
            self.limit.setChecked(bool(base.LimitRange))
            a, b = P.part_range(part)
            self.s_from, self.s_to = _len(a), _len(b)
            row = QtWidgets.QHBoxLayout()
            row.addWidget(self.limit)
            row.addWidget(self.s_from)
            row.addWidget(QtWidgets.QLabel("-"))
            row.addWidget(self.s_to)
            bf.addRow(row)
            self.step = _len(float(base.Step), 0.25, 1000.0)
            bf.addRow(_tr("Section spacing"), self.step)
            self.off_n, self.off_z = _dim(float(base.OffsetN)), _dim(float(base.OffsetZ))
            self.off_n.setToolTip(_tr("Insertion of the body in the section: across (+ right)"))
            self.off_z.setToolTip(_tr("Insertion of the body in the section: up"))
            bf.addRow(_tr("Offset across (+ right)"), self.off_n)
            bf.addRow(_tr("Offset up"), self.off_z)
            lay.addWidget(box)

        lay.addWidget(QtWidgets.QLabel(_tr("Elements along the path:")))
        self.elems = QtWidgets.QTableWidget(0, 4)
        self.elems.setHorizontalHeaderLabels([_tr("Name"), _tr("Role"), _tr("Count"), _tr("Placing")])
        self.elems.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.elems.verticalHeader().setVisible(False)
        self.elems.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.elems.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.elems.itemDoubleClicked.connect(lambda *_: self._edit())
        lay.addWidget(self.elems)
        row = QtWidgets.QHBoxLayout()
        for text, fn in ((_tr("Add..."), self._add), (_tr("Edit..."), self._edit), (_tr("Delete"), self._delete)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.problems = QtWidgets.QLabel()
        self.problems.setWordWrap(True)
        lay.addWidget(self.problems)
        lay.addWidget(_buttons(self))
        self._fill_elems()
        self.resize(640, 680)

    def _fill_elems(self):
        part = self.part
        self.elems.setRowCount(0)
        for f in part.Features:
            r = self.elems.rowCount()
            self.elems.insertRow(r)
            where = ("every %s, %s - %s m" % (U.fmt_dim(float(f.Spacing), suffix=True), _fmt(float(f.FromStation)),
                                              _fmt(float(f.ToStation)))
                     if f.Placing == "Spacing" else "at %s" % f.Stations)
            if f.Anchor:
                where += ", at %s" % f.Anchor
            for c, t in enumerate((f.Label, f.Role, str(f.Count), where)):
                self.elems.setItem(r, c, QtWidgets.QTableWidgetItem(t))
        probs = [part.Problems] if part.Problems not in ("", "none") else []
        probs += ["%s: %s" % (f.Label, f.Problems) for f in part.Features
                  if f.Problems not in ("", "none")]
        self.problems.setText(("<span style='color:#b00'>%s</span>" % "<br>".join(probs))
                              if probs else "")

    def _current(self):
        r = self.elems.currentRow()
        feats = list(self.part.Features)
        return feats[r] if 0 <= r < len(feats) else None

    def _add(self):
        add_elements(self.part, parent=self)
        self._fill_elems()

    def _edit(self):
        a = self._current()
        if a is not None:
            edit_elements(a, parent=self)
            self._fill_elems()

    def _delete(self):
        a = self._current()
        if a is None:
            return
        if QtWidgets.QMessageBox.question(self, _tr("Part"), _tr("Delete '%s'?") % a.Label) != \
                QtWidgets.QMessageBox.Yes:
            return
        _run(self.part.Document, "Delete elements", lambda: P.remove_array(self.part, a))
        self._fill_elems()

    def accept(self):
        try:
            self.params.overrides()
        except ValueError as e:
            return _warn(self, _tr("Not a number: %s") % e)
        super().accept()

    def apply(self):
        part = self.part
        part.PartName = self.name.text().strip() or part.Label
        part.Label = part.PartName
        part.Material = self.material.currentText().strip()
        part.Detail = self.detail.currentText()
        if self.params.rowCount():
            ov = self.params.overrides()
            if ov != P.base_overrides(part):
                P.reset_params(part)
                for k, v in ov.items():
                    P.set_param(part, k, v)
        if self.owned_ps:
            base = part.Base
            base.LimitRange = self.limit.isChecked()
            base.FromStation, base.ToStation = self.s_from.value(), self.s_to.value()
            base.Step = self.step.value()
            base.OffsetN, base.OffsetZ = self.off_n.value(), self.off_z.value()


def edit_part(part):
    dlg = PartDialog(part)
    if dlg.exec_() != QtWidgets.QDialog.Accepted:
        part.Document.recompute()
        return
    _run(part.Document, "Edit part", dlg.apply)


# -------------------------------------------------------------------------
#  Elements along the path
# -------------------------------------------------------------------------

class ElementDialog(QtWidgets.QDialog):
    def __init__(self, part, array=None, block=None, parent=None, single=False):
        super().__init__(parent or _main())
        self.part, self.array = part, array
        doc = part.Document
        self.setWindowTitle((_tr("Elements - %s") % array.Label) if array
                            else _tr("Add elements along the path - %s") % part.Label)
        lay = QtWidgets.QVBoxLayout(self)
        top = QtWidgets.QHBoxLayout()
        lay.addLayout(top)
        left = QtWidgets.QVBoxLayout()
        right = QtWidgets.QVBoxLayout()
        top.addLayout(left, 1)
        top.addLayout(right, 1)

        # --- source
        src_box = QtWidgets.QGroupBox(_tr("What"))
        sf = QtWidgets.QFormLayout(src_box)
        self.mode_block = QtWidgets.QRadioButton(_tr("Block"))
        self.mode_solid = QtWidgets.QRadioButton(_tr("Solid of this document"))
        sf.addRow(self.mode_block, self.mode_solid)
        self.blocks = [d for _doc, defs in B.all_definitions() for d in defs]
        self.block = _combo()
        for d in self.blocks:
            self.block.addItem("%s  (%s)" % (B.block_title(d), d.Document.Label))
        sf.addRow(_tr("Block"), self.block)
        self.solids = _solids(doc, exclude=[part.Base])
        self.solid = _combo()
        self.solid.addItems([o.Label for o in self.solids])
        sf.addRow(_tr("Solid"), self.solid)
        self.ptable = ParamTable()
        self.ptable.setMinimumHeight(110)
        sf.addRow(self.ptable)
        left.addWidget(src_box)

        # --- role and name
        rf = QtWidgets.QFormLayout()
        self.name = QtWidgets.QLineEdit(array.Label if array else "")
        self.name.setPlaceholderText(_tr("default: block name and role"))
        rf.addRow(_tr("Name"), self.name)
        self.role = _combo()
        self.role.addItems(list(P.ROLES))
        self.role.setToolTip(_tr("Fuse: united with the part. Cut: subtracted (holes). "
                             "Separate: own solids of this part. Cutter: not in the part, "
                             "cuts other bodies in an assembly"))
        rf.addRow(_tr("Role"), self.role)
        left.addLayout(rf)

        # --- placing
        pl_box = QtWidgets.QGroupBox(_tr("Where along the path"))
        pf = QtWidgets.QFormLayout(pl_box)
        self.placing = _combo()
        self.placing.addItems(["Spacing", "Stations"])
        pf.addRow(_tr("Placing"), self.placing)
        a, b = P.part_range(part)
        self.spacing = _dim(5.0, 0.001, 1e6)
        pf.addRow(_tr("Spacing"), self.spacing)
        self.s_from, self.s_to = _len(a), _len(b)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.s_from)
        row.addWidget(QtWidgets.QLabel("-"))
        row.addWidget(self.s_to)
        pf.addRow(_tr("From - to (station)"), row)
        self.stations = QtWidgets.QLineEdit()
        self.stations.setPlaceholderText(_tr("e.g. 25; 40,5; 60"))
        pf.addRow(_tr("Stations"), self.stations)
        self.off_s = _dim(0.0)
        pf.addRow(_tr("Shift along"), self.off_s)
        right.addWidget(pl_box)

        # --- insertion
        in_box = QtWidgets.QGroupBox(_tr("Insertion point in the section and facing"))
        inf = QtWidgets.QFormLayout(in_box)
        self.anchor = _combo()
        self.anchor.setEditable(True)
        self.anchor.addItem(NO_ANCHOR)
        self.anchor.addItems(P.anchor_points(P.host_of(part)))
        self.anchor.setToolTip(_tr("Template point the elements hang on: they follow it "
                               "when the template parameters change"))
        inf.addRow(_tr("Hang on point"), self.anchor)
        self.off_n, self.off_z = _dim(0.0), _dim(0.0)
        inf.addRow(_tr("Offset across (+ right)"), self.off_n)
        inf.addRow(_tr("Offset up"), self.off_z)
        self.facing = _combo()
        self.facing.addItem("Custom")
        self.facing.addItems(["Block Z %s" % k.lower() for k in P.FACING])
        inf.addRow(_tr("Facing"), self.facing)
        self.rz, self.ry, self.rx = _deg(0.0), _deg(0.0), _deg(0.0)
        inf.addRow(_tr("Turn about vertical"), self.rz)
        inf.addRow(_tr("Turn about left axis"), self.ry)
        inf.addRow(_tr("Turn about path"), self.rx)
        self.orient = _combo()
        self.orient.addItems(list(PF.ORIENTATIONS))
        self.orient.setToolTip(_tr("Vertical: upright. Normal: tilted with the profile grade"))
        inf.addRow(_tr("Orientation"), self.orient)
        right.addWidget(in_box)

        lay.addWidget(_buttons(self))

        # initial state
        self._load(array, block)
        self.mode_block.toggled.connect(self._mode)
        self.block.currentIndexChanged.connect(self._block_changed)
        self.placing.currentIndexChanged.connect(self._placing)
        self.facing.currentIndexChanged.connect(self._facing)
        for w in (self.rz, self.ry, self.rx):
            w.valueChanged.connect(self._rot_edited)
        if single and array is None:
            self.placing.setCurrentText("Stations")
            self.stations.setText(_fmt(round(0.5 * (a + b), 3)))
        self._mode()
        self._placing()
        self.resize(900, 600)

    def _load(self, array, block):
        src = array.Source if array is not None else None
        inst = src if (src is not None and B.is_instance(src)) else None
        if array is None or inst is not None:
            self.mode_block.setChecked(True)
            blk = inst.Block if inst is not None else block
            if blk in self.blocks:
                self.block.setCurrentIndex(self.blocks.index(blk))
            elif blk is not None and B.is_block(blk):
                self.blocks.append(blk)
                self.block.addItem("%s  (%s)" % (B.block_title(blk), blk.Document.Label))
                self.block.setCurrentIndex(len(self.blocks) - 1)
            self.ptable.set_block(self._blk(), inst)
        else:
            self.mode_solid.setChecked(True)
            if src in self.solids:
                self.solid.setCurrentIndex(self.solids.index(src))
            elif src is not None:
                self.solids.append(src)
                self.solid.addItem(src.Label)
                self.solid.setCurrentIndex(len(self.solids) - 1)
        if array is None:
            return
        self.role.setCurrentText(array.Role)
        self.placing.setCurrentText(array.Placing)
        self.spacing.setValue(float(array.Spacing))
        self.s_from.setValue(float(array.FromStation))
        self.s_to.setValue(float(array.ToStation))
        self.stations.setText(array.Stations)
        self.off_s.setValue(float(array.OffsetS))
        self.anchor.setEditText(array.Anchor or NO_ANCHOR)
        self.off_n.setValue(float(array.OffsetN))
        self.off_z.setValue(float(array.OffsetZ))
        self.rz.setValue(float(array.RotZ))
        self.ry.setValue(float(array.RotY))
        self.rx.setValue(float(array.RotX))
        self.orient.setCurrentText(array.Orientation)
        self._rot_edited()

    def _blk(self):
        i = self.block.currentIndex()
        return self.blocks[i] if 0 <= i < len(self.blocks) else None

    def _mode(self, *_):
        b = self.mode_block.isChecked()
        self.block.setEnabled(b)
        self.ptable.setEnabled(b)
        self.solid.setEnabled(not b)

    def _block_changed(self, *_):
        src = self.array.Source if self.array is not None else None
        inst = src if (src is not None and B.is_instance(src)) else None
        self.ptable.set_block(self._blk(), inst)

    def _placing(self, *_):
        sp = self.placing.currentText() == "Spacing"
        for w in (self.spacing, self.s_from, self.s_to):
            w.setEnabled(sp)
        self.stations.setEnabled(not sp)

    def _facing(self, i):
        if i <= 0:
            return
        key = list(P.FACING.keys())[i - 1]
        z, y, x = P.FACING[key]
        for w, v in ((self.rz, z), (self.ry, y), (self.rx, x)):
            w.blockSignals(True)
            w.setValue(v)
            w.blockSignals(False)

    def _rot_edited(self, *_):
        cur = (self.rz.value(), self.ry.value(), self.rx.value())
        idx = 0
        for k, (key, v) in enumerate(P.FACING.items()):
            if all(abs(a - b) < 1e-9 for a, b in zip(cur, v)):
                idx = k + 1
        self.facing.blockSignals(True)
        self.facing.setCurrentIndex(idx)
        self.facing.blockSignals(False)

    def accept(self):
        if self.mode_block.isChecked():
            if self._blk() is None:
                return _warn(self, _tr("Choose a block (make one with Make block...)."))
            try:
                self.ptable.changes()
            except ValueError as e:
                return _warn(self, _tr("Not a number: %s") % e)
        elif not self.solids:
            return _warn(self, _tr("The document has no solid to copy."))
        if self.placing.currentText() == "Stations" and not P.parse_stations(self.stations.text()):
            return _warn(self, _tr("Type the stations, e.g. 25; 40,5; 60"))
        super().accept()

    def _anchor(self):
        t = self.anchor.currentText().strip()
        return "" if t in ("", NO_ANCHOR) else t

    def apply(self):
        part, arr = self.part, self.array
        doc = part.Document
        if self.mode_block.isChecked():
            blk = self._blk()
            sets, resets = self.ptable.changes()
            old = arr.Source if arr is not None else None
            if arr is not None and old is not None and arr.OwnsSource and B.is_instance(old):
                if old.Block is not blk:
                    B.replace_block(old, blk)
                    resets = []
                apply_param_changes(old, sets, resets)
                src, owns = old, True
            else:
                src = B.make_instance(blk, doc, params=sets,
                                      name="%s (element)" % B.block_title(blk))
                owns = True
        else:
            src, owns = self.solids[self.solid.currentIndex()], False
        role = self.role.currentText()
        kw = dict(role=role, spacing=self.spacing.value(), from_station=self.s_from.value(),
                  to_station=self.s_to.value(), anchor=self._anchor(),
                  offset_n=self.off_n.value(), offset_z=self.off_z.value(),
                  offset_s=self.off_s.value(),
                  rot=(self.rz.value(), self.ry.value(), self.rx.value()))
        if arr is None:
            stations = P.parse_stations(self.stations.text()) \
                if self.placing.currentText() == "Stations" else None
            default = ("%s (%s)" % (B.block_title(src.Block), role)) \
                if B.is_instance(src) else None
            arr = P.make_array(part, src, stations=stations, owns_source=owns,
                               name=self.name.text().strip() or default, **kw)
        else:
            old = arr.Source
            if old is not src:
                arr.Source = src
                if arr.OwnsSource and old is not None and not old.InList:
                    P._remove_source(old)
                arr.OwnsSource = owns
                P._hide(src)
            arr.Role = role
            arr.Spacing, arr.FromStation, arr.ToStation = kw["spacing"], kw["from_station"], kw["to_station"]
            arr.Stations = self.stations.text().strip()
            arr.Anchor = kw["anchor"]
            arr.OffsetN, arr.OffsetZ, arr.OffsetS = kw["offset_n"], kw["offset_z"], kw["offset_s"]
            arr.RotZ, arr.RotY, arr.RotX = kw["rot"]
            if self.name.text().strip():
                arr.Label = self.name.text().strip()
        arr.Placing = self.placing.currentText()
        arr.Orientation = self.orient.currentText()
        return arr


def add_elements(part, block=None, parent=None, single=False):
    dlg = ElementDialog(part, block=block, parent=parent, single=single)
    if dlg.exec_() != QtWidgets.QDialog.Accepted:
        return None
    arr = _run(part.Document, "Add elements", dlg.apply)
    if arr is not None and arr.Count == 0:
        _warn(parent or _main(), _tr("No element was placed: %s") % arr.Problems)
    return arr


def edit_elements(array, parent=None):
    part = P.part_of(array)
    if part is None:
        _warn(parent or _main(), _tr("%s is not in a part.") % array.Label)
        return None
    dlg = ElementDialog(part, array=array, parent=parent)
    if dlg.exec_() != QtWidgets.QDialog.Accepted:
        return None
    return _run(part.Document, "Edit elements", dlg.apply)
