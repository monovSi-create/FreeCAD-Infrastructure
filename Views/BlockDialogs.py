# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/BlockDialogs.py
#
# Dialogs of the blocks (InfraBlocks/Blocks.py):
#   MakeBlockDialog   mark an object as a block definition: name, category,
#                     material, drawing unit, insertion point, parameters
#   InstanceDialog    insert a block / edit an instance: name, material,
#                     position and rotation, parameters of THIS instance
#                     (the definition is never changed from here)
#   PickBlockDialog   choose a definition (replace)
# Entry points: make_block_ui(obj), insert_block(blk), edit_instance(inst),
# replace_instances(insts, blk=None).

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
import FreeCAD as App

from PySide2 import QtWidgets, QtCore

from InfraBlocks import Blocks as B
from Views.Widgets import NumberSpin, LengthSpin


def _main():
    try:
        import FreeCADGui as Gui
        return Gui.getMainWindow()
    except Exception:
        return None


def material_combo(current=""):
    cb = _combo()
    cb.setEditable(True)
    cb.addItem("")
    cb.addItems(B.material_names())
    cb.setInsertPolicy(QtWidgets.QComboBox.NoInsert)
    comp = cb.completer()
    if comp is not None:
        comp.setFilterMode(QtCore.Qt.MatchContains)
        comp.setCaseSensitivity(QtCore.Qt.CaseInsensitive)
    cb.setEditText(current or "")
    cb.setToolTip(_tr("Material from the FreeCAD material library (density -> mass)"))
    return cb


def _num(value, lo=-1e9, hi=1e9, dec=3, suffix=""):
    sp = NumberSpin()
    sp.setRange(lo, hi)
    sp.setDecimals(dec)
    sp.setValue(value)
    if suffix:
        sp.setSuffix(suffix)
    return sp


def _len(value):
    sp = LengthSpin()
    sp.setRange(-1e9, 1e9)
    sp.setDecimals(3)
    sp.setValue(value)
    return sp


def _buttons(dlg):
    box = QtWidgets.QDialogButtonBox(
        QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
    box.accepted.connect(dlg.accept)
    box.rejected.connect(dlg.reject)
    return box


def _unit_of(ptype, blk):
    if ptype in ("App::PropertyLength", "App::PropertyDistance"):
        return B.block_unit(blk)
    if ptype == "App::PropertyAngle":
        return "deg"
    return ""


# -------------------------------------------------------------------------
#  Make block
# -------------------------------------------------------------------------

class MakeBlockDialog(QtWidgets.QDialog):
    def __init__(self, obj, parent=None):
        super().__init__(parent or _main())
        self.obj = obj
        self.setWindowTitle(_tr("Block definition - %s") % obj.Label)
        lay = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        lay.addLayout(form)
        was = B.is_block(obj)
        self.name = QtWidgets.QLineEdit(getattr(obj, "InfraBlockName", "") or obj.Label)
        form.addRow(_tr("Block name"), self.name)
        self.category = QtWidgets.QLineEdit(getattr(obj, "BlockCategory", ""))
        self.category.setPlaceholderText(_tr("e.g. Embedded parts"))
        form.addRow(_tr("Category"), self.category)
        self.material = material_combo(getattr(obj, "BlockMaterial", ""))
        form.addRow(_tr("Default material"), self.material)
        self.unit = _combo()
        self.unit.addItems(B.UNITS)
        self.unit.setCurrentText(B.block_unit(obj) if was else "mm")
        self.unit.setToolTip(_tr("The unit the block is drawn in. The workbench "
                             "world is in metres: a block drawn in mm is "
                             "scaled by 0.001 when inserted."))
        form.addRow(_tr("Drawn in"), self.unit)
        ins = getattr(obj, "BlockInsert", App.Vector())
        row = QtWidgets.QHBoxLayout()
        self.ix, self.iy, self.iz = _num(ins.x), _num(ins.y), _num(ins.z)
        for lab, w in (("X", self.ix), ("Y", self.iy), ("Z", self.iz)):
            row.addWidget(QtWidgets.QLabel(lab))
            row.addWidget(w)
        form.addRow(_tr("Insertion point (block units)"), row)
        self.desc = QtWidgets.QLineEdit(getattr(obj, "BlockDescription", ""))
        form.addRow(_tr("Description"), self.desc)

        lay.addWidget(QtWidgets.QLabel(
            _tr("Parameters an instance may change (VarSet properties and "
            "spreadsheet aliases are ticked by default):")))
        self.params = QtWidgets.QListWidget()
        chosen = set(B._load(getattr(obj, "BlockParams", ""), [])) if was else None
        for c in B.candidate_params(obj):
            it = QtWidgets.QListWidgetItem(
                "%s   [%s]" % (c["label"], c["type"].replace("App::Property", "")))
            it.setData(QtCore.Qt.UserRole, c["key"])
            on = (c["key"] in chosen) if chosen is not None else c["default"]
            it.setFlags(it.flags() | QtCore.Qt.ItemIsUserCheckable)
            it.setCheckState(QtCore.Qt.Checked if on else QtCore.Qt.Unchecked)
            self.params.addItem(it)
        if self.params.count() == 0:
            lay.addWidget(QtWidgets.QLabel(
                _tr("<i>No parameters found. Put the sizes into a VarSet (or "
                "spreadsheet aliases) and bind the features to them by "
                "expressions.</i>")))
        lay.addWidget(self.params)
        lay.addWidget(_buttons(self))
        self.resize(520, 520)

    def keys(self):
        out = []
        for i in range(self.params.count()):
            it = self.params.item(i)
            if it.checkState() == QtCore.Qt.Checked:
                out.append(it.data(QtCore.Qt.UserRole))
        return out

    def apply(self):
        B.make_block(self.obj, self.name.text().strip() or self.obj.Label,
                     material=self.material.currentText().strip(),
                     unit=self.unit.currentText(),
                     category=self.category.text().strip(),
                     description=self.desc.text().strip(),
                     params=self.keys(),
                     insert=App.Vector(self.ix.value(), self.iy.value(), self.iz.value()))
        # instances pick up new / removed parameters
        for inst in B.instances_of(self.obj):
            B.update_from_definition(inst)


def make_block_ui(obj):
    if not hasattr(obj, "Shape"):
        QtWidgets.QMessageBox.warning(_main(), _tr("Make block"),
                                      _tr("%s has no shape.") % obj.Label)
        return None
    if B.is_instance(obj):
        QtWidgets.QMessageBox.warning(
            _main(), _tr("Make block"),
            _tr("%s is an instance of a block. Select the definition "
            "(right click > Select block definition).") % obj.Label)
        return None
    dlg = MakeBlockDialog(obj)
    if dlg.exec_() != QtWidgets.QDialog.Accepted:
        return None
    doc = obj.Document
    doc.openTransaction("Make block")
    try:
        dlg.apply()
        doc.recompute()
    finally:
        doc.commitTransaction()
    _refresh_palette()
    return obj


# -------------------------------------------------------------------------
#  Insert / edit instance
# -------------------------------------------------------------------------

class ParamTable(QtWidgets.QTableWidget):
    """Parameters of a block for ONE instance: Parameter | Block | This
    instance | Changed. inst = None: values for a new instance (keyed by
    parameter key, make_instance maps them)."""

    COL_NAME, COL_DEF, COL_VAL, COL_CHG = range(4)

    def __init__(self, parent=None):
        super().__init__(0, 4, parent)
        self.setHorizontalHeaderLabels([_tr("Parameter"), _tr("Block"), _tr("This instance"), _tr("Changed")])
        self.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.verticalHeader().setVisible(False)
        self._rows = []
        self.blk = None
        self.itemChanged.connect(self._on_item)

    def set_block(self, blk, inst=None):
        self.blockSignals(True)
        self.setRowCount(0)
        self._rows = []
        self.blk = blk
        if blk is None:
            self.blockSignals(False)
            return
        if inst is not None and inst.Block is blk:
            pm = B.param_map(inst)
            ov = B.overrides(inst)
            by_key = {k: m for m, k in pm.items()}
        else:
            inst, ov, by_key = None, {}, {}
        for p in B.block_params(blk):
            # new instance: the key (make_instance maps it to its mirror)
            mirror = by_key.get(p["key"]) or (p["key"] if inst is None else None)
            if mirror is None:
                continue        # a new parameter: "Update from block definition" adds it
            shown = mirror if ":" not in mirror else p["prop"]
            unit = _unit_of(p["type"], blk)
            r = self.rowCount()
            self.insertRow(r)
            name = QtWidgets.QTableWidgetItem(shown + ("  [%s]" % unit if unit else ""))
            name.setFlags(QtCore.Qt.ItemIsEnabled)
            name.setToolTip(p["key"])
            self.setItem(r, self.COL_NAME, name)
            d = QtWidgets.QTableWidgetItem(_fmt(p["value"]))
            d.setFlags(QtCore.Qt.ItemIsEnabled)
            self.setItem(r, self.COL_DEF, d)
            cur = ov.get(p["key"], p["value"])
            v = QtWidgets.QTableWidgetItem()
            if p["type"] == "App::PropertyBool":
                v.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsUserCheckable)
                v.setCheckState(QtCore.Qt.Checked if cur else QtCore.Qt.Unchecked)
            else:
                v.setText(_fmt(cur))
            self.setItem(r, self.COL_VAL, v)
            c = QtWidgets.QTableWidgetItem()
            c.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsUserCheckable)
            c.setCheckState(QtCore.Qt.Checked if p["key"] in ov else QtCore.Qt.Unchecked)
            self.setItem(r, self.COL_CHG, c)
            self._rows.append({"mirror": mirror, "param": p, "was": p["key"] in ov})
        self.blockSignals(False)

    def _on_item(self, item):
        r = item.row()
        if item.column() == self.COL_VAL:
            self.blockSignals(True)
            self.item(r, self.COL_CHG).setCheckState(QtCore.Qt.Checked)
            self.blockSignals(False)
        elif item.column() == self.COL_CHG and item.checkState() != QtCore.Qt.Checked:
            p = self._rows[r]["param"]
            self.blockSignals(True)
            v = self.item(r, self.COL_VAL)
            if p["type"] == "App::PropertyBool":
                v.setCheckState(QtCore.Qt.Checked if p["value"] else QtCore.Qt.Unchecked)
            else:
                v.setText(_fmt(p["value"]))
            self.blockSignals(False)

    def reset_all(self):
        for r in range(self.rowCount()):
            self.item(r, self.COL_CHG).setCheckState(QtCore.Qt.Unchecked)

    def _value(self, r):
        p = self._rows[r]["param"]
        it = self.item(r, self.COL_VAL)
        t = p["type"]
        if t == "App::PropertyBool":
            return it.checkState() == QtCore.Qt.Checked
        text = it.text().strip()
        if t == "App::PropertyString":
            return text
        num = float(text.replace(",", "."))
        if t in ("App::PropertyInteger", "App::PropertyIntegerConstraint",
                 "App::PropertyPercent"):
            return int(round(num))
        return num

    def changes(self):
        """({mirror or key: value} to override, [mirror] to reset). Raises
        ValueError with the parameter name on a bad number."""
        sets, resets = {}, []
        for r, row in enumerate(self._rows):
            on = self.item(r, self.COL_CHG).checkState() == QtCore.Qt.Checked
            if on:
                try:
                    sets[row["mirror"]] = self._value(r)
                except ValueError:
                    raise ValueError(row["mirror"])
            elif row["was"]:
                resets.append(row["mirror"])
        return sets, resets


def _fmt(v):
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        return ("%.6f" % v).rstrip("0").rstrip(".")
    return str(v)


def apply_param_changes(inst, sets, resets):
    """Write a ParamTable's changes into an existing instance."""
    if resets:
        B.reset_overrides(inst, resets)
    ov = B.overrides(inst)
    pm = B.param_map(inst)
    by_key = {k: m for m, k in pm.items()}
    for m, v in sets.items():
        m = by_key.get(m, m)
        if m in pm and (pm[m] not in ov or not B._same(ov[pm[m]], v)):
            B.set_override(inst, m, v)


class InstanceDialog(QtWidgets.QDialog):
    """inst = None: inserting blk; otherwise editing inst."""

    def __init__(self, blk=None, inst=None, parent=None):
        super().__init__(parent or _main())
        self.inst = inst
        self.blk = inst.Block if inst is not None else blk
        blk = self.blk
        self.setWindowTitle((_tr("Edit block instance - %s") % inst.Label) if inst
                            else (_tr("Insert block - %s") % B.block_title(blk)))
        lay = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        lay.addLayout(form)
        form.addRow(QtWidgets.QLabel(_tr("Block: <b>%s</b> (%s, drawn in %s)") % (
            B.block_title(blk), blk.Document.Label, B.block_unit(blk))))
        self.name = QtWidgets.QLineEdit(
            inst.InstanceName if inst else B.block_title(blk))
        form.addRow(_tr("Name in the construction"), self.name)
        self.material = material_combo(
            inst.Material if inst else getattr(blk, "BlockMaterial", ""))
        form.addRow(_tr("Material"), self.material)

        pl = inst.Placement if inst else App.Placement()
        row = QtWidgets.QHBoxLayout()
        self.px, self.py, self.pz = _len(pl.Base.x), _len(pl.Base.y), _len(pl.Base.z)
        for lab, w in (("X", self.px), ("Y", self.py), ("Z", self.pz)):
            row.addWidget(QtWidgets.QLabel(lab))
            row.addWidget(w)
        form.addRow(_tr("Position"), row)
        yaw, pitch, roll = pl.Rotation.toEuler()
        row = QtWidgets.QHBoxLayout()
        self.rz = _num(yaw, -360, 360, 3, " deg")
        self.ry = _num(pitch, -360, 360, 3, " deg")
        self.rx = _num(roll, -360, 360, 3, " deg")
        for lab, w in (("about Z", self.rz), ("about Y", self.ry), ("about X", self.rx)):
            row.addWidget(QtWidgets.QLabel(lab))
            row.addWidget(w)
        form.addRow(_tr("Rotation"), row)

        lay.addWidget(QtWidgets.QLabel(
            _tr("Parameters of this instance (the block definition is not changed):")))
        self.table = ParamTable()
        self.table.set_block(blk, inst)
        lay.addWidget(self.table)
        reset = QtWidgets.QPushButton(_tr("Reset all to the block"))
        reset.clicked.connect(self.table.reset_all)
        lay.addWidget(reset, 0, QtCore.Qt.AlignLeft)
        lay.addWidget(_buttons(self))
        self.resize(620, 520)

    def changes(self):
        return self.table.changes()

    def placement(self):
        rot = App.Rotation(self.rz.value(), self.ry.value(), self.rx.value())
        return App.Placement(App.Vector(self.px.value(), self.py.value(), self.pz.value()), rot)

    def accept(self):
        try:
            self.changes()
        except ValueError as e:
            QtWidgets.QMessageBox.warning(self, _tr("Block"), _tr("Not a number: %s") % e)
            return
        super().accept()

    def apply(self, doc=None):
        sets, resets = self.changes()
        name = self.name.text().strip() or B.block_title(self.blk)
        mat = self.material.currentText().strip()
        if self.inst is None:
            return B.make_instance(self.blk, doc, placement=self.placement(),
                                   name=name, material=mat, params=sets)
        inst = self.inst
        apply_param_changes(inst, sets, resets)
        inst.InstanceName = name
        inst.Material = mat
        inst.Placement = self.placement()
        return inst


def insert_block(blk, doc=None):
    doc = doc or App.ActiveDocument
    if doc is None:
        doc = App.newDocument()
    dlg = InstanceDialog(blk=blk)
    if dlg.exec_() != QtWidgets.QDialog.Accepted:
        return None
    doc.openTransaction("Insert block")
    try:
        inst = dlg.apply(doc)
        doc.recompute()
    finally:
        doc.commitTransaction()
    try:
        import FreeCADGui as Gui
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(inst)
    except Exception:
        pass
    _refresh_palette()
    return inst


def edit_instance(inst):
    if inst.Block is None:
        QtWidgets.QMessageBox.warning(_main(), _tr("Block"),
                                      _tr("%s has lost its block definition.") % inst.Label)
        return
    dlg = InstanceDialog(inst=inst)
    if dlg.exec_() != QtWidgets.QDialog.Accepted:
        return
    doc = inst.Document
    doc.openTransaction("Edit block instance")
    try:
        dlg.apply()
        doc.recompute()
    finally:
        doc.commitTransaction()


# -------------------------------------------------------------------------
#  Replace
# -------------------------------------------------------------------------

class PickBlockDialog(QtWidgets.QDialog):
    def __init__(self, title, parent=None):
        super().__init__(parent or _main())
        self.setWindowTitle(title)
        lay = QtWidgets.QVBoxLayout(self)
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderLabels([_tr("Block"), _tr("Category"), _tr("Document")])
        for doc, defs in B.all_definitions():
            for d in defs:
                it = QtWidgets.QTreeWidgetItem([B.block_title(d), d.BlockCategory, doc.Label])
                it.setData(0, QtCore.Qt.UserRole, (doc.Name, d.Name))
                self.tree.addTopLevelItem(it)
        self.tree.itemDoubleClicked.connect(lambda *_: self.accept())
        lay.addWidget(self.tree)
        lay.addWidget(_buttons(self))
        self.resize(480, 380)

    def block(self):
        it = self.tree.currentItem()
        if it is None:
            return None
        dn, on = it.data(0, QtCore.Qt.UserRole)
        doc = App.getDocument(dn)
        return doc.getObject(on) if doc else None


def replace_instances(insts, blk=None):
    insts = [i for i in insts if B.is_instance(i)]
    if not insts:
        QtWidgets.QMessageBox.information(_main(), _tr("Replace block"),
                                          _tr("Select one or more block instances."))
        return
    if blk is None:
        dlg = PickBlockDialog(_tr("Replace %d instance(s) with...") % len(insts))
        if dlg.exec_() != QtWidgets.QDialog.Accepted:
            return
        blk = dlg.block()
        if blk is None:
            return
    doc = insts[0].Document
    report = []
    doc.openTransaction("Replace block")
    try:
        for i in insts:
            dropped = B.replace_block(i, blk)
            if dropped:
                report.append("%s: %s" % (i.Label, ", ".join(dropped)))
        doc.recompute()
    finally:
        doc.commitTransaction()
    if report:
        QtWidgets.QMessageBox.information(
            _main(), _tr("Replace block"),
            _tr("Position, rotation and name are kept. These changed parameters "
            "have no counterpart in the new block and were dropped:\n\n") +
            "\n".join(report))


def _refresh_palette():
    try:
        from Views.BlockPalette import refresh_palette
        refresh_palette()
    except Exception:
        pass
