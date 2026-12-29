# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/AssemblyDialogs.py
#
# Dialogs of the assemblies (InfraParts/Assemblies.py):
#   NewAssemblyDialog   name + the profile / alignment it is built along
#   AssemblyDialog      name, insertion of the assembly, members table
#                       (offsets across / up / along editable in place),
#                       add body from a template / elements / a single
#                       element / a copy of a part or assembly, edit,
#                       replace, cuts, remove; quantities by material
#   CutsDialog          which members cut cavities into a member part
#   PickMemberDialog    a part / assembly of any open document (to copy)
# Entry points: new_assembly(), edit_assembly(asm), edit_cuts(part).

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
import json

import FreeCAD as App

from PySide2 import QtWidgets, QtCore, QtGui

from InfraBlocks import Blocks as B
from InfraParts import Parts as P
from InfraParts import Assemblies as A
from InfraSolids import SectionTemplate as ST
from InfraSolids import DimUI as DU
from Views.BlockDialogs import material_combo, _buttons, _fmt, _main, PickBlockDialog
import InfraUnits as U
from Views.PartDialogs import (TemplateParamTable, _len, _dim, _paths, _run, _warn,
                               _next_label, _select, add_elements, edit_part)


def _kind(m):
    if A.is_assembly(m):
        return _tr("Assembly (%d)") % len(m.Members)
    if P.is_part(m):
        tpl = getattr(m.Base, "Template", None) if m.Base is not None else None
        if tpl is not None:
            return _tr("Body: %s") % tpl.Label
        if m.Base is not None:
            return _tr("Body: %s") % m.Base.Label
        blocks = {B.block_title(f.Source.Block) for f in m.Features
                  if f.Source is not None and B.is_instance(f.Source) and f.Source.Block}
        return _tr("Elements: %s") % ", ".join(sorted(blocks)) if blocks else _tr("Elements")
    return m.TypeId


# -------------------------------------------------------------------------
#  New assembly
# -------------------------------------------------------------------------

class NewAssemblyDialog(QtWidgets.QDialog):
    def __init__(self, doc, parent=None):
        super().__init__(parent or _main())
        self.setWindowTitle(_tr("New assembly"))
        form = QtWidgets.QFormLayout(self)
        self.name = QtWidgets.QLineEdit(_next_label(doc, "Assembly"))
        form.addRow(_tr("Name"), self.name)
        self.paths = _paths(doc)
        self.path = _combo()
        self.path.addItems(["%s (%s)" % (o.Label, "profile" if P._ptype(o) == "ProfileFeature"
                                         else "alignment") for o in self.paths])
        self.path.setToolTip(_tr("Bodies from section templates need a profile"))
        form.addRow(_tr("Built along"), self.path)
        form.addRow(_buttons(self))

    def path_obj(self):
        i = self.path.currentIndex()
        return self.paths[i] if 0 <= i < len(self.paths) else None


def new_assembly(doc=None):
    doc = doc or App.ActiveDocument
    if doc is None:
        return None
    dlg = NewAssemblyDialog(doc)
    if dlg.exec_() != QtWidgets.QDialog.Accepted:
        return None
    if dlg.path_obj() is None:
        _warn(None, _tr("The document has no profile or alignment."))
        return None
    asm = _run(doc, _tr("New assembly"),
               lambda: A.make_assembly(doc, dlg.name.text().strip() or "Assembly", dlg.path_obj()))
    _select(asm)
    edit_assembly(asm)
    return asm


# -------------------------------------------------------------------------
#  Body from a template
# -------------------------------------------------------------------------

class AddBodyDialog(QtWidgets.QDialog):
    def __init__(self, asm, parent=None):
        super().__init__(parent or _main())
        self.asm = asm
        doc = asm.Document
        self.setWindowTitle(_tr("Add body from a section template"))
        form = QtWidgets.QFormLayout(self)
        self.name = QtWidgets.QLineEdit(_next_label(doc, "Body"))
        form.addRow(_tr("Name"), self.name)
        self.material = material_combo("Concrete-Generic")
        form.addRow(_tr("Material"), self.material)
        self.templates = ST.templates(doc)
        self.tpl = _combo()
        self.tpl.addItems([t.Label for t in self.templates])
        form.addRow(_tr("Template"), self.tpl)
        self.params = TemplateParamTable()
        self.params.setMinimumHeight(120)
        form.addRow(self.params)
        self.off_n, self.off_z = _dim(0.0), _dim(0.0)
        form.addRow(_tr("Insertion across (+ right)"), self.off_n)
        form.addRow(_tr("Insertion up"), self.off_z)
        self.limit = QtWidgets.QCheckBox(_tr("Only between stations"))
        a = P._start_of(asm.Path)
        self.s_from, self.s_to = _len(a), _len(a + P._length_of(asm.Path))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.limit)
        row.addWidget(self.s_from)
        row.addWidget(QtWidgets.QLabel("-"))
        row.addWidget(self.s_to)
        form.addRow(row)
        self.step = _len(5.0, 0.25, 1000.0)
        form.addRow(_tr("Section spacing"), self.step)
        form.addRow(_buttons(self))
        self.tpl.currentIndexChanged.connect(self._fill)
        self._fill()
        self.resize(520, 560)

    def _fill(self, *_):
        if not self.templates:
            return
        asm = ST.read_assembly(self.templates[self.tpl.currentIndex()])
        params = []
        for name, v in (asm.get("params") or {}).items():
            val = v.get("value") if isinstance(v, dict) else v
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                params.append((name, float(val)))
        self.params.set_params(params, {}, DU.param_kinds(asm))

    def accept(self):
        if not self.templates:
            return _warn(self, _tr("The document has no section template."))
        if P._ptype(self.asm.Path) != "ProfileFeature":
            return _warn(self, _tr("The assembly is built along an alignment: a body from a "
                               "template needs a profile (set the assembly's Path)."))
        try:
            self.params.overrides()
        except ValueError as e:
            return _warn(self, _tr("Not a number: %s") % e)
        super().accept()

    def apply(self):
        lim = self.limit.isChecked()
        return A.add_part(self.asm, self.templates[self.tpl.currentIndex()],
                          name=self.name.text().strip() or "Body",
                          material=self.material.currentText().strip(),
                          overrides=self.params.overrides(),
                          offset_n=self.off_n.value(), offset_z=self.off_z.value(),
                          from_station=self.s_from.value() if lim else None,
                          to_station=self.s_to.value() if lim else None,
                          step=self.step.value())


# -------------------------------------------------------------------------
#  Elements member
# -------------------------------------------------------------------------

class ElementsMemberDialog(QtWidgets.QDialog):
    """First step of an elements member: block, host body, name, material.
    The placing is the element dialog that follows."""

    def __init__(self, asm, parent=None):
        super().__init__(parent or _main())
        self.asm = asm
        self.setWindowTitle(_tr("Add elements of a block"))
        form = QtWidgets.QFormLayout(self)
        self.blocks = [d for _doc, defs in B.all_definitions() for d in defs]
        self.block = _combo()
        for d in self.blocks:
            self.block.addItem("%s  (%s)" % (B.block_title(d), d.Document.Label))
        form.addRow(_tr("Block"), self.block)
        self.hosts = [m for m in A.parts_of(_top(asm)) if m.Base is not None]
        self.host = _combo()
        self.host.addItem("(none: the profile point)")
        self.host.addItems([h.Label for h in self.hosts])
        self.host.setToolTip(_tr("The body whose template points the elements hang on"))
        if self.hosts:
            self.host.setCurrentIndex(1)
        form.addRow(_tr("Hang on body"), self.host)
        self.name = QtWidgets.QLineEdit()
        self.name.setPlaceholderText(_tr("default: the block name"))
        form.addRow(_tr("Name"), self.name)
        self.material = material_combo("")
        self.material.setToolTip(_tr("Empty = the block's default material"))
        form.addRow(_tr("Material"), self.material)
        form.addRow(_buttons(self))
        self.block.currentIndexChanged.connect(self._mat)
        self._mat()

    def _mat(self, *_):
        b = self.blk()
        if b is not None:
            self.material.setEditText(getattr(b, "BlockMaterial", "") or "")

    def blk(self):
        i = self.block.currentIndex()
        return self.blocks[i] if 0 <= i < len(self.blocks) else None

    def host_obj(self):
        i = self.host.currentIndex() - 1
        return self.hosts[i] if 0 <= i < len(self.hosts) else None

    def accept(self):
        if self.blk() is None:
            return _warn(self, _tr("No block yet: make one with Make block..."))
        super().accept()


def _top(asm):
    anc = A.ancestors(asm)
    return anc[-1] if anc else asm


def add_elements_member(asm, single=False, parent=None):
    dlg = ElementsMemberDialog(asm, parent)
    if dlg.exec_() != QtWidgets.QDialog.Accepted:
        return None
    blk = dlg.blk()
    host = dlg.host_obj()
    doc = asm.Document
    doc.openTransaction("Add elements member")
    try:
        part = P.make_part(None, dlg.name.text().strip() or B.block_title(blk),
                           dlg.material.currentText().strip(), path=asm.Path,
                           host=P.host_of(host) if host is not None else None, doc=doc)
        A.add_member(asm, part)
    finally:
        doc.commitTransaction()
    arr = add_elements(part, block=blk, parent=parent, single=single)
    if arr is None:
        _run(doc, "Cancel elements member", lambda: A.remove_member(asm, part, delete=True))
        return None
    A.propagate(asm)
    doc.recompute()
    return part


# -------------------------------------------------------------------------
#  Pick a part / assembly to copy
# -------------------------------------------------------------------------

class PickMemberDialog(QtWidgets.QDialog):
    def __init__(self, title, exclude=(), parent=None):
        super().__init__(parent or _main())
        self.setWindowTitle(title)
        lay = QtWidgets.QVBoxLayout(self)
        lay.addWidget(QtWidgets.QLabel(
            _tr("A COPY is inserted: its parameters can be changed without touching "
            "the original. It keeps following its section templates and blocks.")))
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderLabels([_tr("Part / assembly"), _tr("Kind"), _tr("Document")])
        self._items = []
        for doc in App.listDocuments().values():
            for o in A.top_assemblies(doc) + [p for p in P.parts(doc) if A.parent_of(p) is None]:
                if o in exclude:
                    continue
                it = QtWidgets.QTreeWidgetItem([o.Label, _kind(o), doc.Label])
                it.setData(0, QtCore.Qt.UserRole, len(self._items))
                self._items.append(o)
                self.tree.addTopLevelItem(it)
        self.tree.itemDoubleClicked.connect(lambda *_: self.accept())
        lay.addWidget(self.tree)
        lay.addWidget(_buttons(self))
        self.resize(560, 400)

    def chosen(self):
        it = self.tree.currentItem()
        return self._items[it.data(0, QtCore.Qt.UserRole)] if it is not None else None


def _not_allowed(asm):
    return [asm] + A.ancestors(asm) + A.descendants(asm)


# -------------------------------------------------------------------------
#  Cuts
# -------------------------------------------------------------------------

class CutsDialog(QtWidgets.QDialog):
    def __init__(self, part, parent=None):
        super().__init__(parent or _main())
        self.part = part
        self.setWindowTitle(_tr("Cavities in %s") % part.Label)
        lay = QtWidgets.QVBoxLayout(self)
        lay.addWidget(QtWidgets.QLabel(
            _tr("Bodies that cut cavities into <b>%s</b>. <i>Cutters</i>: the Cutter elements "
            "prepared in the tool (e.g. sleeves around anchor bolts); <i>Shape</i>: the "
            "tool's whole shape.") % part.Label))
        self.table = QtWidgets.QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels([_tr("Tool"), _tr("Cut by")])
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        lay.addWidget(self.table)
        row = QtWidgets.QHBoxLayout()
        asm = A.parent_of(part)
        top = _top(asm) if asm is not None else None
        pool = A.descendants(top) if top is not None else P.parts(part.Document)
        self.cands = [m for m in pool if m is not part and part not in m.OutListRecursive]
        self.add_combo = _combo()
        self.add_combo.addItems([m.Label for m in self.cands])
        b_add = QtWidgets.QPushButton(_tr("Add"))
        b_add.clicked.connect(self._add)
        b_del = QtWidgets.QPushButton(_tr("Remove"))
        b_del.clicked.connect(self._remove)
        row.addWidget(self.add_combo, 1)
        row.addWidget(b_add)
        row.addWidget(b_del)
        lay.addLayout(row)
        lay.addWidget(_buttons(self))
        self.rows = [(t, P.cut_mode(part, t)) for t in part.CutBy]
        self._fill()
        self.resize(520, 380)

    def _fill(self):
        self.table.setRowCount(0)
        for t, mode in self.rows:
            r = self.table.rowCount()
            self.table.insertRow(r)
            it = QtWidgets.QTableWidgetItem(t.Label)
            it.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable)
            self.table.setItem(r, 0, it)
            cb = _combo()
            cb.addItems(list(P.CUT_MODES))
            cb.setCurrentText(mode)
            self.table.setCellWidget(r, 1, cb)

    def _sync(self):
        self.rows = [(t, self.table.cellWidget(r, 1).currentText())
                     for r, (t, _m) in enumerate(self.rows)]

    def _add(self):
        i = self.add_combo.currentIndex()
        if not (0 <= i < len(self.cands)):
            return
        self._sync()
        t = self.cands[i]
        if any(x is t for x, _m in self.rows):
            return
        self.rows.append((t, "Cutters"))
        self._fill()

    def _remove(self):
        r = self.table.currentRow()
        if 0 <= r < len(self.rows):
            self._sync()
            del self.rows[r]
            self._fill()

    def apply(self):
        self._sync()
        part = self.part
        for t in list(part.CutBy):
            P.remove_cut(part, t)
        errors = []
        for t, mode in self.rows:
            try:
                P.add_cut(part, t, mode)
            except ValueError as e:
                errors.append(str(e))
        return errors


def edit_cuts(part, parent=None):
    dlg = CutsDialog(part, parent)
    if dlg.exec_() != QtWidgets.QDialog.Accepted:
        return
    errors = _run(part.Document, "Cuts", dlg.apply)
    if errors:
        _warn(parent, "\n".join(errors))


# -------------------------------------------------------------------------
#  The assembly
# -------------------------------------------------------------------------

COLS = [_tr("Name"), _tr("Kind"), _tr("Material"), _tr("Across"), _tr("Up"), _tr("Along"), _tr("Volume m3"), _tr("Mass kg")]
C_N, C_Z, C_S = 3, 4, 5


class AssemblyDialog(QtWidgets.QDialog):
    def __init__(self, asm, parent=None):
        super().__init__(parent or _main())
        self.asm = asm
        self.setWindowTitle(_tr("Assembly - %s") % asm.Label)
        lay = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        lay.addLayout(form)
        self.name = QtWidgets.QLineEdit(asm.AssemblyName or asm.Label)
        form.addRow(_tr("Name"), self.name)
        form.addRow(_tr("Built along"), QtWidgets.QLabel(asm.Path.Label if asm.Path else "-"))
        row = QtWidgets.QHBoxLayout()
        self.in_n, self.in_z, self.in_s = _dim(float(asm.InsertN)), _dim(float(asm.InsertZ)), \
            _dim(float(asm.InsertS))
        for lab, w in (("across", self.in_n), ("up", self.in_z), ("along", self.in_s)):
            row.addWidget(QtWidgets.QLabel(lab))
            row.addWidget(w)
        form.addRow(_tr("Insertion of this assembly"), row)

        lay.addWidget(QtWidgets.QLabel(
            _tr("Members (offsets are editable: across + right, up, along; a body moves its "
            "section, elements their insertion):")))
        self.table = QtWidgets.QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(
            [t + (" [%s]" % U.dim_unit() if i in (C_N, C_Z, C_S) else "")
             for i, t in enumerate(COLS)])
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.itemDoubleClicked.connect(self._dbl)
        lay.addWidget(self.table)

        grid = QtWidgets.QGridLayout()
        lay.addLayout(grid)
        buttons = [(_tr("Add body from template..."), self._add_body),
                   (_tr("Add elements along..."), lambda: self._add_elems(False)),
                   (_tr("Add single element..."), lambda: self._add_elems(True)),
                   (_tr("Insert copy of part / assembly..."), self._add_copy),
                   (_tr("Edit..."), self._edit), (_tr("Replace..."), self._replace),
                   (_tr("Cavities (cuts)..."), self._cuts), (_tr("Remove"), self._remove)]
        for i, (text, fn) in enumerate(buttons):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(fn)
            grid.addWidget(b, i // 4, i % 4)
        self.quant = QtWidgets.QLabel()
        self.quant.setWordWrap(True)
        lay.addWidget(self.quant)
        lay.addWidget(_buttons(self))
        self._fill()
        self.resize(980, 620)

    # -- table -------------------------------------------------------------
    def _fill(self):
        doc = self.asm.Document
        doc.recompute()
        self._members = list(self.asm.Members)
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for m in self._members:
            r = self.table.rowCount()
            self.table.insertRow(r)
            n, z, s, _rot = A.member_offsets(m)
            mat = getattr(m, "Material", "") if P.is_part(m) else ""
            vol = float(getattr(m, "Volume", 0.0))
            mass = float(getattr(m, "Mass", 0.0))
            vals = [m.Label, _kind(m), mat, U.fmt_dim(n), U.fmt_dim(z), U.fmt_dim(s),
                    "%.3f" % vol, "%.1f" % mass]
            for c, t in enumerate(vals):
                it = QtWidgets.QTableWidgetItem(t)
                if c not in (C_N, C_Z, C_S) or (c == C_S and P.is_part(m) and m.Base is not None):
                    it.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable)
                self.table.setItem(r, c, it)
        self.table.blockSignals(False)
        rows = A.quantities(self.asm)
        self.quant.setText(_tr("<b>Quantities:</b> ") + ("; ".join(
            "%s: %.3f m3, %.1f kg (%d bodies)" % (q["material"], q["volume"], q["mass"], q["bodies"])
            for q in rows) or "-"))

    def _current(self):
        r = self.table.currentRow()
        return self._members[r] if 0 <= r < len(self._members) else None

    def _dbl(self, item):
        if item.column() not in (C_N, C_Z, C_S):
            self._edit()

    def _offsets_from_table(self):
        out = []
        for r, m in enumerate(self._members):
            try:
                vals = [U.from_dim(float(self.table.item(r, c).text().replace(",", ".")))
                        for c in (C_N, C_Z, C_S)]
            except ValueError:
                raise ValueError(m.Label)
            out.append((m, vals))
        return out

    def _commit_offsets(self):
        for m, (n, z, s) in self._offsets_from_table():
            on, oz, os_, rot = A.member_offsets(m)
            if any(U.fmt_dim(a) != U.fmt_dim(b) for a, b in ((n, on), (z, oz), (s, os_))):
                A.set_member_offsets(m, n, z, s, rot)

    def _act(self, fn):
        """Commit typed offsets, run fn, refresh."""
        try:
            _run(self.asm.Document, "Assembly offsets", self._commit_offsets)
        except ValueError as e:
            return _warn(self, _tr("Not a number in the row of %s") % e)
        fn()
        self._fill()

    # -- actions -----------------------------------------------------------
    def _add_body(self):
        def go():
            dlg = AddBodyDialog(self.asm, self)
            if dlg.exec_() == QtWidgets.QDialog.Accepted:
                _run(self.asm.Document, "Add body", dlg.apply)
        self._act(go)

    def _add_elems(self, single):
        self._act(lambda: add_elements_member(self.asm, single=single, parent=self))

    def _add_copy(self):
        def go():
            dlg = PickMemberDialog(_tr("Insert a copy into %s") % self.asm.Label,
                                   exclude=_not_allowed(self.asm), parent=self)
            if dlg.exec_() != QtWidgets.QDialog.Accepted or dlg.chosen() is None:
                return
            src = dlg.chosen()
            _run(self.asm.Document, "Insert copy", lambda: A.copy_member(src, self.asm))
        self._act(go)

    def _edit(self):
        m = self._current()
        if m is None:
            return

        def go():
            if A.is_assembly(m):
                edit_assembly(m, parent=self)
            elif P.is_part(m):
                if m.Base is None and len(m.Features) == 1:
                    from Views.PartDialogs import edit_elements
                    edit_elements(m.Features[0], parent=self)
                else:
                    edit_part(m)
        self._act(go)

    def _replace(self):
        m = self._current()
        if m is None:
            return
        menu = QtWidgets.QMenu(self)
        if P.is_part(m) and m.Base is not None and "Template" in m.Base.PropertiesList:
            menu.addAction(_tr("Other section template..."), lambda: self._act(lambda: self._rep_tpl(m)))
        if P.is_part(m) and any(f.Source is not None and B.is_instance(f.Source) for f in m.Features):
            menu.addAction(_tr("Other block..."), lambda: self._act(lambda: self._rep_block(m)))
        menu.addAction(_tr("Copy of another part / assembly..."),
                       lambda: self._act(lambda: self._rep_member(m)))
        menu.exec_(QtGui.QCursor.pos())

    def _rep_tpl(self, m):
        tpls = [t for d in App.listDocuments().values() for t in ST.templates(d)]
        if not tpls:
            return
        names = ["%s (%s)" % (t.Label, t.Document.Label) for t in tpls]
        name, ok = QtWidgets.QInputDialog.getItem(self, _tr("Replace template"), _tr("Template"), names, 0, False)
        if not ok:
            return
        tpl = tpls[names.index(name)]
        dropped, lost = _run(self.asm.Document, _tr("Replace template"),
                             lambda: A.replace_template(m, tpl))
        msg = []
        if dropped:
            msg.append(_tr("Changed parameters the new template lacks (dropped): %s") % ", ".join(dropped))
        if lost:
            msg.append(_tr("Points elements hang on that the new template lacks: %s") % ", ".join(lost))
        if msg:
            QtWidgets.QMessageBox.information(self, _tr("Replace template"), "\n".join(msg))

    def _rep_block(self, m):
        dlg = PickBlockDialog(_tr("Replace the block of %s") % m.Label, self)
        if dlg.exec_() != QtWidgets.QDialog.Accepted or dlg.block() is None:
            return
        blk = dlg.block()
        dropped = _run(self.asm.Document, _tr("Replace block"), lambda: A.replace_block(m, blk))
        if dropped:
            QtWidgets.QMessageBox.information(
                self, _tr("Replace block"), _tr("Changed parameters the new block lacks (dropped): %s")
                % ", ".join(dropped))

    def _rep_member(self, m):
        dlg = PickMemberDialog(_tr("Replace %s by a copy of...") % m.Label,
                               exclude=_not_allowed(self.asm) + [m], parent=self)
        if dlg.exec_() != QtWidgets.QDialog.Accepted or dlg.chosen() is None:
            return
        src = dlg.chosen()
        _run(self.asm.Document, "Replace member", lambda: A.replace_member(self.asm, m, src))

    def _cuts(self):
        m = self._current()
        if m is None or not P.is_part(m):
            return _warn(self, _tr("Choose a body (a part) of the assembly."))
        self._act(lambda: edit_cuts(m, parent=self))

    def _remove(self):
        m = self._current()
        if m is None:
            return
        if QtWidgets.QMessageBox.question(self, _tr("Assembly"), _tr("Remove '%s' with everything it "
                                          "owns?") % m.Label) != QtWidgets.QMessageBox.Yes:
            return
        self._act(lambda: _run(self.asm.Document, "Remove member",
                               lambda: A.remove_member(self.asm, m, delete=True)))

    # -- OK ----------------------------------------------------------------
    def accept(self):
        try:
            self._offsets_from_table()
        except ValueError as e:
            return _warn(self, _tr("Not a number in the row of %s") % e)
        super().accept()

    def apply(self):
        asm = self.asm
        self._commit_offsets()
        asm.AssemblyName = self.name.text().strip() or asm.Label
        asm.Label = asm.AssemblyName
        asm.InsertN, asm.InsertZ, asm.InsertS = self.in_n.value(), self.in_z.value(), \
            self.in_s.value()


def edit_assembly(asm, parent=None):
    dlg = AssemblyDialog(asm, parent)
    if dlg.exec_() != QtWidgets.QDialog.Accepted:
        asm.Document.recompute()
        return
    _run(asm.Document, "Edit assembly", dlg.apply)
