# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/GeoDialogs.py
#
# Editors of the geology model: soil layers, boreholes with their logs, the water
# level, CSV import / export, and the dialog that makes sections.
# Nothing is written to the document until Apply / OK.

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
import FreeCAD as App

from PySide2 import QtWidgets, QtCore, QtGui

from InfraGeology import GeoData as GD
from InfraGeology import GeologyFeature as GF
from InfraGeology import SectionGeo as SG

_OPEN = []


def _num(text, default=None):
    try:
        return float(str(text).replace(",", ".").strip())
    except Exception:
        return default


def _fmt(v, nd=3):
    if v is None:
        return ""
    return ("%.*f" % (nd, v)).rstrip("0").rstrip(".") or "0"


class _Table(QtWidgets.QTableWidget):
    def __init__(self, headers, parent=None):
        super().__init__(0, len(headers), parent)
        self.setHorizontalHeaderLabels(headers)
        self.horizontalHeader().setStretchLastSection(True)
        self.verticalHeader().setDefaultSectionSize(22)
        self.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)

    def put(self, r, c, text, editable=True):
        it = QtWidgets.QTableWidgetItem(text)
        if not editable:
            it.setFlags(it.flags() & ~QtCore.Qt.ItemIsEditable)
        self.setItem(r, c, it)
        return it

    def text(self, r, c):
        it = self.item(r, c)
        return it.text() if it is not None else ""


class GeologyEditor(QtWidgets.QDialog):
    """Layers | boreholes | log of the selected borehole."""

    LAYER_COLS = [_tr("Layer"), _tr("Colour")] + [lab for _k, lab, _d in GD.SOIL_PROPS] + [_tr("Soil")]

    def __init__(self, model, parent=None):
        super().__init__(parent)
        self.model = model
        self.data = GF.load_data(model)
        self._loading = False
        self.setWindowTitle(_tr("Geology - boreholes and layers (%s)") % model.Label)
        self.resize(1100, 640)
        self._build_ui()
        self._fill_layers()
        self._fill_boreholes()

    # -- layout --------------------------------------------------------------
    def _build_ui(self):
        top = QtWidgets.QVBoxLayout(self)
        self.tabs = QtWidgets.QTabWidget()
        top.addWidget(self.tabs, 1)

        # soil layers
        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        v.addWidget(QtWidgets.QLabel(
            _tr("Soil strata from the TOP to the BOTTOM of the ground (one common order for all boreholes). "
            "A soil that occurs twice in a log (sand - clay - sand) needs a second stratum: 'Repeat layer'. "
            "Strata of the same Soil share colour and parameters. Double click the colour cell to change it.")))
        self.t_layers = _Table(self.LAYER_COLS)
        self.t_layers.cellDoubleClicked.connect(self._layer_cell_dbl)
        v.addWidget(self.t_layers, 1)
        row = QtWidgets.QHBoxLayout()
        for text, fn in ((_tr("Add"), self._add_layer), (_tr("Repeat layer"), self._repeat_layer),
                         (_tr("Delete"), self._del_layer),
                         (_tr("Up"), lambda: self._move_layer(-1)), (_tr("Down"), lambda: self._move_layer(1))):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        self.tabs.addTab(w, _tr("Soil layers"))

        # boreholes
        w = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(w)
        left = QtWidgets.QVBoxLayout()
        left.addWidget(QtWidgets.QLabel(_tr("Boreholes (X, Y, collar elevation Z, depth, water level = depth below the collar)")))
        self.t_bh = _Table([_tr("Name"), "X", "Y", "Z (collar)", _tr("Depth"), _tr("Water depth"), _tr("Notes")])
        self.t_bh.itemSelectionChanged.connect(self._select_bh)
        self.t_bh.cellChanged.connect(self._bh_changed)
        left.addWidget(self.t_bh, 1)
        row = QtWidgets.QHBoxLayout()
        for text, fn in ((_tr("Add"), self._add_bh), (_tr("Delete"), self._del_bh),
                         (_tr("Import CSV..."), self._import_csv), (_tr("Export CSV..."), self._export_csv)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        left.addLayout(row)
        h.addLayout(left, 3)
        right = QtWidgets.QVBoxLayout()
        self.lbl_log = QtWidgets.QLabel(_tr("Log of the selected borehole (depths from the collar)"))
        right.addWidget(self.lbl_log)
        self.t_log = _Table([_tr("Layer"), _tr("From"), _tr("To")])
        self.t_log.cellChanged.connect(self._log_changed)
        right.addWidget(self.t_log, 1)
        row = QtWidgets.QHBoxLayout()
        for text, fn in ((_tr("Add interval"), self._add_iv), (_tr("Delete interval"), self._del_iv),
                         (_tr("Fill from previous"), self._chain_iv)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        right.addLayout(row)
        self.lbl_hint = QtWidgets.QLabel("")
        self.lbl_hint.setWordWrap(True)
        right.addWidget(self.lbl_hint)
        h.addLayout(right, 2)
        self.tabs.addTab(w, _tr("Boreholes"))

        # settings
        w = QtWidgets.QWidget()
        f = QtWidgets.QFormLayout(w)
        self.c_method = _combo()
        self.c_method.addItems(["tps  (smooth)", "linear  (no overshoot)", "idw  (inside the data range)"])
        self.c_method.setCurrentIndex(max(0, GF.METHODS.index(self.model.Method)))
        f.addRow(_tr("Interpolation"), self.c_method)
        from Views.Widgets import NumberSpin
        self.s_step = NumberSpin()
        self.s_step.setRange(0, 1000)
        self.s_step.setValue(self.model.GridStep)
        self.s_step.setSuffix(_tr(" m  (0 = automatic)"))
        f.addRow(_tr("Grid cell"), self.s_step)
        self.s_smooth = NumberSpin()
        self.s_smooth.setRange(0, 100)
        self.s_smooth.setDecimals(4)
        self.s_smooth.setValue(self.model.Smoothing)
        f.addRow(_tr("Smoothing"), self.s_smooth)
        self.s_margin = NumberSpin()
        self.s_margin.setRange(0, 100000)
        self.s_margin.setValue(self.model.Margin)
        self.s_margin.setSuffix(_tr(" m  (0 = automatic)"))
        f.addRow(_tr("Margin around boreholes"), self.s_margin)
        self.tabs.addTab(w, _tr("Settings"))

        self.lbl_problems = QtWidgets.QLabel("")
        self.lbl_problems.setWordWrap(True)
        self.lbl_problems.setStyleSheet("color: #b05000;")
        top.addWidget(self.lbl_problems)
        bb = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Apply | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        bb.button(QtWidgets.QDialogButtonBox.Apply).clicked.connect(self.apply)
        top.addWidget(bb)

    # -- layers --------------------------------------------------------------
    def _fill_layers(self):
        t = self.t_layers
        self._loading = True
        t.setRowCount(0)
        for lay in self.data["layers"]:
            r = t.rowCount()
            t.insertRow(r)
            t.put(r, 0, lay["name"])
            it = t.put(r, 1, "", editable=False)
            c = lay["color"]
            it.setBackground(QtGui.QColor(int(c[0] * 255), int(c[1] * 255), int(c[2] * 255)))
            for j, (key, _l, _d) in enumerate(GD.SOIL_PROPS):
                t.put(r, 2 + j, _fmt(lay["props"].get(key), 4))
            t.put(r, 2 + len(GD.SOIL_PROPS), lay.get("soil", lay["name"]))
        self._loading = False

    def _read_layers(self):
        t = self.t_layers
        old = self.data["layers"]
        for r in range(min(t.rowCount(), len(old))):
            lay = old[r]
            new = t.text(r, 0).strip() or lay["name"]
            if new != lay["name"] and GD.layer_index(self.data, new) < 0:
                GD.rename_layer(self.data, lay["name"], new)
            for j, (key, _l, d) in enumerate(GD.SOIL_PROPS):
                lay["props"][key] = _num(t.text(r, 2 + j), d)
            soil = t.text(r, 2 + len(GD.SOIL_PROPS)).strip()
            lay["soil"] = soil or lay.get("soil", lay["name"])
        # strata of one soil share colour and parameters: the FIRST stratum leads
        first = {}
        for lay in old:
            lead = first.setdefault(lay["soil"], lay)
            if lead is not lay:
                lay["props"] = dict(lead["props"])
                lay["color"] = list(lead["color"])

    def _layer_cell_dbl(self, r, c):
        if c != 1 or r >= len(self.data["layers"]):
            return
        lay = self.data["layers"][r]
        col = QtGui.QColor(*[int(v * 255) for v in lay["color"]])
        col = QtWidgets.QColorDialog.getColor(col, self, _tr("Layer colour"))
        if col.isValid():
            for j, other in enumerate(self.data["layers"]):
                if other.get("soil") == lay.get("soil"):
                    other["color"] = [col.redF(), col.greenF(), col.blueF()]
                    self.t_layers.item(j, 1).setBackground(col)

    def _add_layer(self):
        self._read_layers()
        r = self.t_layers.currentRow()
        GD.add_layer(self.data, "Layer", position=None if r < 0 else r + 1)
        self._fill_layers()
        self._fill_log()

    def _repeat_layer(self):
        self._read_layers()
        r = self.t_layers.currentRow()
        if 0 <= r < len(self.data["layers"]):
            GD.add_repeat(self.data, self.data["layers"][r]["name"])
            self._fill_layers()
            self._fill_log()
            self.t_layers.selectRow(r + 1)

    def _del_layer(self):
        self._read_layers()
        r = self.t_layers.currentRow()
        if 0 <= r < len(self.data["layers"]):
            name = self.data["layers"][r]["name"]
            if QtWidgets.QMessageBox.question(
                    self, _tr("Delete layer"), _tr("Delete '%s' with its intervals in all boreholes?") % name
            ) == QtWidgets.QMessageBox.Yes:
                GD.remove_layer(self.data, name)
                self._fill_layers()
                self._fill_log()

    def _move_layer(self, d):
        self._read_layers()
        r = self.t_layers.currentRow()
        if 0 <= r < len(self.data["layers"]) and 0 <= r + d < len(self.data["layers"]):
            GD.move_layer(self.data, self.data["layers"][r]["name"], r + d)
            self._fill_layers()
            self.t_layers.selectRow(r + d)

    # -- boreholes -----------------------------------------------------------
    def _fill_boreholes(self):
        t = self.t_bh
        self._loading = True
        t.setRowCount(0)
        for bh in self.data["boreholes"]:
            r = t.rowCount()
            t.insertRow(r)
            t.put(r, 0, bh["name"])
            t.put(r, 1, _fmt(bh["x"]))
            t.put(r, 2, _fmt(bh["y"]))
            t.put(r, 3, _fmt(bh["z"]))
            t.put(r, 4, _fmt(bh.get("depth")))
            t.put(r, 5, _fmt(bh.get("gwl")))
            t.put(r, 6, str(bh["attrs"].get("notes", "")))
        self._loading = False
        self._fill_log()
        self._problems()

    def _bh(self):
        r = self.t_bh.currentRow()
        if 0 <= r < len(self.data["boreholes"]):
            return self.data["boreholes"][r]
        return None

    def _bh_changed(self, r, c):
        if self._loading or r >= len(self.data["boreholes"]):
            return
        bh = self.data["boreholes"][r]
        t = self.t_bh
        if c == 0:
            nm = t.text(r, 0).strip()
            if nm and all(b["name"] != nm for b in self.data["boreholes"] if b is not bh):
                bh["name"] = nm
        elif c in (1, 2, 3):
            key = "xyz"[c - 1]
            bh[key] = _num(t.text(r, c), bh[key])
        elif c == 4:
            bh["depth"] = _num(t.text(r, c))
        elif c == 5:
            bh["gwl"] = _num(t.text(r, c))
        elif c == 6:
            bh["attrs"]["notes"] = t.text(r, c)
        self._problems()

    def _add_bh(self):
        xs = [b["x"] for b in self.data["boreholes"]]
        x = (max(xs) + 20.0) if xs else 0.0
        y = self.data["boreholes"][-1]["y"] if self.data["boreholes"] else 0.0
        z = self.data["boreholes"][-1]["z"] if self.data["boreholes"] else 0.0
        GD.add_borehole(self.data, "BH%d" % (len(xs) + 1), x, y, z)
        self._fill_boreholes()
        self.t_bh.selectRow(self.t_bh.rowCount() - 1)

    def _del_bh(self):
        bh = self._bh()
        if bh is not None:
            GD.remove_borehole(self.data, bh["id"])
            self._fill_boreholes()

    def _select_bh(self):
        self._fill_log()

    # -- log -----------------------------------------------------------------
    def _fill_log(self):
        t = self.t_log
        self._loading = True
        t.setRowCount(0)
        bh = self._bh()
        self.lbl_log.setText(_tr("Log of %s (depths from the collar)") % (bh["name"] if bh else "-"))
        if bh is not None:
            for iv in bh["intervals"]:
                r = t.rowCount()
                t.insertRow(r)
                self._layer_combo(r, iv["layer"])
                t.put(r, 1, _fmt(iv["from"]))
                t.put(r, 2, _fmt(iv["to"]))
        self._loading = False
        self._hint(bh)

    def _layer_combo(self, r, current):
        cb = _combo()
        cb.addItems(GD.layer_names(self.data))
        i = cb.findText(current)
        cb.setCurrentIndex(max(0, i))
        cb.currentIndexChanged.connect(lambda _=0: self._log_changed(0, 0))
        self.t_log.setCellWidget(r, 0, cb)

    def _log_changed(self, r, c):
        if self._loading:
            return
        bh = self._bh()
        if bh is None:
            return
        out = []
        for i in range(self.t_log.rowCount()):
            cb = self.t_log.cellWidget(i, 0)
            if cb is None:
                continue
            d0 = _num(self.t_log.text(i, 1))
            d1 = _num(self.t_log.text(i, 2))
            if d0 is None or d1 is None:
                continue
            out.append({"layer": cb.currentText(), "from": d0, "to": d1})
        out.sort(key=lambda v: (v["from"], v["to"]))
        bh["intervals"] = out
        if out and (bh.get("depth") is None or bh["depth"] < max(v["to"] for v in out)):
            bh["depth"] = max(v["to"] for v in out)
            self._loading = True
            self.t_bh.item(self.t_bh.currentRow(), 4).setText(_fmt(bh["depth"]))
            self._loading = False
        self._hint(bh)
        self._problems()

    def _add_iv(self):
        bh = self._bh()
        if bh is None or not self.data["layers"]:
            return
        last = max([iv["to"] for iv in bh["intervals"]] or [0.0])
        used = [GD.layer_index(self.data, iv["layer"]) for iv in bh["intervals"]]
        nxt = min(len(self.data["layers"]) - 1, (max(used) + 1) if used else 0)
        bh["intervals"].append({"layer": self.data["layers"][nxt]["name"], "from": last, "to": last + 1.0})
        self._fill_log()

    def _del_iv(self):
        bh = self._bh()
        r = self.t_log.currentRow()
        if bh is not None and 0 <= r < len(bh["intervals"]):
            bh["intervals"].pop(r)
            self._fill_log()
            self._problems()

    def _chain_iv(self):
        """Make every interval start where the previous one ends."""
        bh = self._bh()
        if bh is None:
            return
        d = 0.0
        for iv in bh["intervals"]:
            th = iv["to"] - iv["from"]
            iv["from"] = d
            iv["to"] = d + th
            d = iv["to"]
        self._fill_log()
        self._problems()

    def _hint(self, bh):
        if bh is None:
            self.lbl_hint.setText("")
            return
        known, probs = GD.borehole_contacts(self.data, bh)
        self.lbl_hint.setText(
            _tr("A layer that is not in the log is taken as ABSENT here (pinch-out / lens). "
            "Intervals must follow the layer order and have no gaps. %s") % ("; ".join(probs)))

    # -- csv -----------------------------------------------------------------
    def _import_csv(self):
        fn, _ = QtWidgets.QFileDialog.getOpenFileName(self, _tr("Import boreholes"), "", "CSV (*.csv *.txt);;All (*)")
        if not fn:
            return
        try:
            with open(fn, "r", encoding="utf-8-sig") as f:
                text = f.read()
        except Exception:
            with open(fn, "r", encoding="cp1251") as f:
                text = f.read()
        n, probs = GD.import_csv(text, self.data)
        self._fill_layers()
        self._fill_boreholes()
        msg = _tr("%d boreholes read.") % n
        if probs:
            msg += "\n" + "\n".join(probs[:10])
        QtWidgets.QMessageBox.information(self, _tr("Import"), msg)

    def _export_csv(self):
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(self, _tr("Export boreholes"), "boreholes.csv", "CSV (*.csv)")
        if fn:
            with open(fn, "w", encoding="utf-8") as f:
                f.write(GD.export_csv(self.data))

    # -- apply ---------------------------------------------------------------
    def _problems(self):
        self.lbl_problems.setText("; ".join(GD.validate(self.data)[:4]))

    def apply(self):
        self._read_layers()
        m = self.model
        doc = m.Document
        doc.openTransaction("Edit geology")
        try:
            GF.save_data(m, self.data)
            m.Method = GF.METHODS[self.c_method.currentIndex()]
            m.GridStep = self.s_step.value()
            m.Smoothing = self.s_smooth.value()
            m.Margin = self.s_margin.value()
            GF.build_all(m)
        finally:
            doc.commitTransaction()
        self.data = GF.load_data(m)
        self._fill_layers()
        self._fill_boreholes()

    def _ok(self):
        self.apply()
        self.accept()


def open_editor(model):
    from FreeCADGui import getMainWindow
    dlg = GeologyEditor(model, getMainWindow())
    dlg.setAttribute(QtCore.Qt.WA_DeleteOnClose)
    _OPEN.append(dlg)
    dlg.destroyed.connect(lambda _=None, d=dlg: _OPEN.remove(d) if d in _OPEN else None)
    dlg.show()
    return dlg


# ----------------------------------------------------------------------------
#  sections
# ----------------------------------------------------------------------------

class NewSectionDialog(QtWidgets.QDialog):
    """Pick the way to make sections; result: a list of (name, path)."""

    MODES = [
        "Between two boreholes",
        "Through boreholes in the order selected (fence)",
        "By two points",
        "Through a point at an angle",
        "Every neighbouring pair of boreholes",
        "Every pair of boreholes",
        "Parallel to X (grid)",
        "Parallel to Y (grid)",
    ]

    def __init__(self, model, parent=None):
        super().__init__(parent)
        self.model = model
        self.data = GF.load_data(model)
        self.dom = GF.domain_of(model, self.data)
        self.result = []
        self.setWindowTitle(_tr("New geological sections"))
        v = QtWidgets.QVBoxLayout(self)
        self.c_mode = _combo()
        self.c_mode.addItems(self.MODES)
        self.c_mode.currentIndexChanged.connect(self._mode)
        v.addWidget(self.c_mode)
        self.lst = QtWidgets.QListWidget()
        self.lst.setSelectionMode(QtWidgets.QAbstractItemView.MultiSelection)
        for b in self.data["boreholes"]:
            self.lst.addItem(b["name"])
        v.addWidget(QtWidgets.QLabel(_tr("Boreholes (click in the order the section goes):")))
        v.addWidget(self.lst)
        from Views.Widgets import NumberSpin
        f = QtWidgets.QFormLayout()
        self.sp = {}
        d = self.dom
        for key, label, val in (("x1", "X1", d[0]), ("y1", "Y1", d[2]), ("x2", "X2", d[1]), ("y2", "Y2", d[3]),
                                ("ang", _tr("Angle, deg (from +X)"), 0.0), ("step", _tr("Step of the grid, m"), 25.0)):
            s = NumberSpin()
            s.setRange(-1e7, 1e7)
            s.setDecimals(3)
            s.setValue(val)
            self.sp[key] = s
            f.addRow(label, s)
        v.addLayout(f)
        self.edit_name = QtWidgets.QLineEdit("Section")
        v.addWidget(self.edit_name)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self._order = []
        self.lst.itemClicked.connect(self._clicked)
        self._mode()

    def _clicked(self, item):
        n = item.text()
        if item.isSelected():
            if n not in self._order:
                self._order.append(n)
        elif n in self._order:
            self._order.remove(n)

    def _mode(self):
        i = self.c_mode.currentIndex()
        self.lst.setEnabled(i in (0, 1))
        for key in ("x1", "y1"):
            self.sp[key].setEnabled(i in (2, 3))
        for key in ("x2", "y2"):
            self.sp[key].setEnabled(i == 2)
        self.sp["ang"].setEnabled(i == 3)
        self.sp["step"].setEnabled(i in (6, 7))

    def _ok(self):
        i = self.c_mode.currentIndex()
        base = self.edit_name.text().strip() or "Section"
        p = dict((k, s.value()) for k, s in self.sp.items())
        out = []
        if i in (0, 1):
            names = list(self._order)
            if (i == 0 and len(names) != 2) or (i == 1 and len(names) < 2):
                QtWidgets.QMessageBox.warning(self, _tr("Sections"), _tr("Pick %s boreholes.") % (_tr("two") if i == 0 else _tr("at least two")))
                return
            out.append((base, SG.path_between(self.data, names)))
        elif i == 2:
            out.append((base, [(p["x1"], p["y1"]), (p["x2"], p["y2"])]))
        elif i == 3:
            out.append((base, SG.line_through((p["x1"], p["y1"]), p["ang"], self.dom)))
        elif i in (4, 5):
            pairs = SG.neighbour_pairs(self.data) if i == 4 else SG.all_pairs(self.data)
            for a, b in pairs:
                out.append(("%s %s-%s" % (base, a, b), SG.path_between(self.data, [a, b])))
        else:
            paths = SG.grid_paths(self.dom, max(1.0, p["step"]), "x" if i == 6 else "y")
            for n, path in enumerate(paths, 1):
                out.append(("%s %s%d" % (base, "X" if i == 6 else "Y", n), path))
        self.result = out
        self.accept()


def create_sections(model, parent=None):
    """Ask what to make and make it. Returns the new section objects."""
    dlg = NewSectionDialog(model, parent)
    if dlg.exec_() != QtWidgets.QDialog.Accepted:
        return []
    doc = model.Document
    doc.openTransaction("New geological sections")
    made = []
    try:
        for name, path in dlg.result:
            if len(path) >= 2:
                made.append(GF.make_section(model, path, name))
        doc.recompute()
    finally:
        doc.commitTransaction()
    return made
