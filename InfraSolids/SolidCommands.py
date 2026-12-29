# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/SolidCommands.py
#
#   Infra_ExtrudeAlongProfile  select a Profile (+ optionally a closed planar
#                              shape placed at a station of it)
#   Infra_ArrayAlongPath       select the object to copy, then the alignment
#                              or profile to place it along
#
# Parameters stay editable afterwards in the property panel (the objects are
# parametric: they recompute when the alignment or profile changes).

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
import json
import os

import FreeCAD as App
import FreeCADGui as Gui

from PySide2 import QtWidgets, QtCore

from Views.Widgets import NumberSpin, LengthSpin, DimSpin
from InfraAlignment.InfraAlignmentFeature import is_alignment


def _icons_dir():
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Icons")


def _type(obj):
    return getattr(getattr(obj, "Proxy", None), "PROXY_TYPE", "")


def _spin(value, lo=-1e9, hi=1e9, decimals=3, suffix=" m"):
    sp = LengthSpin() if suffix.strip() == "m" else NumberSpin()
    sp.setRange(lo, hi)
    sp.setDecimals(decimals)
    sp.setValue(value)
    sp.setSuffix(suffix)
    return sp


def _dim(value, lo=-1e9, hi=1e9):
    sp = DimSpin()
    sp.setRange(lo, hi)
    sp.setValue(value)
    return sp


def _show_in_tree(obj):
    try:
        obj.ViewObject.Visibility = True
    except Exception:
        pass


# -------------------------------------------------------------------------
#  Extrude along a profile
# -------------------------------------------------------------------------

class _ExtrudeDialog(QtWidgets.QDialog):
    def __init__(self, profile, have_shape, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_tr("Extrude along profile"))
        form = QtWidgets.QFormLayout(self)
        form.addRow(QtWidgets.QLabel(_tr("Profile: <b>%s</b>") % profile.Label))
        start = float(profile.ParentAxis.StartStation)
        total = float(profile.ParentAxis.TotalLength)
        self.station = _spin(start + 0.5 * total)
        self.width = _dim(8.0, 0.001, 1e6)
        self.height = _dim(1.0, 0.001, 1e6)
        self.top = _dim(0.0)
        if have_shape:
            form.addRow(_tr("Station of the section shape"), self.station)
        else:
            form.addRow(_tr("Width"), self.width)
            form.addRow(_tr("Height"), self.height)
            form.addRow(_tr("Top is above the profile by"), self.top)
        self.step = _spin(5.0, 0.25, 1000.0)
        form.addRow(_tr("Section spacing"), self.step)
        self.orient = _combo()
        self.orient.addItems(["Vertical", "Normal"])
        self.orient.setToolTip(_tr("Vertical: the section stays in a vertical "
                               "plane (road convention). Normal: perpendicular "
                               "to the sloped profile."))
        form.addRow(_tr("Section plane"), self.orient)
        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)


class Cmd_ExtrudeAlongProfile:
    def GetResources(self):
        return {
            "Pixmap": os.path.join(_icons_dir(), "create_profile.svg"),
            "MenuText": _tr("Extrude Along Profile..."),
            "ToolTip": (_tr("Build a solid by moving a cross-section along the "
                        "selected profile in space.\nSelect a Profile; "
                        "optionally also a closed planar shape (sketch, "
                        "polygon) placed at a station of the profile - that "
                        "shape becomes the section.")),
        }

    def IsActive(self):
        return App.ActiveDocument is not None and \
            any(_type(o) == "ProfileFeature" for o in Gui.Selection.getSelection())

    def Activated(self):
        sel = Gui.Selection.getSelection()
        prof = next((o for o in sel if _type(o) == "ProfileFeature"), None)
        shape_obj = next((o for o in sel if o is not prof and hasattr(o, "Shape")
                          and not o.Shape.isNull() and o.Shape.Wires), None)
        if prof is None:
            return
        dlg = _ExtrudeDialog(prof, shape_obj is not None)
        if dlg.exec_() != QtWidgets.QDialog.Accepted:
            return
        from InfraSolids.SolidFeatures import make_profile_solid, section_from_shape
        try:
            if shape_obj is not None:
                pts = section_from_shape(shape_obj.Shape, prof, dlg.station.value(),
                                         dlg.orient.currentText())
            else:
                w, h, t = dlg.width.value(), dlg.height.value(), dlg.top.value()
                pts = [(-w / 2, t - h), (w / 2, t - h), (w / 2, t), (-w / 2, t)]
            obj = make_profile_solid(prof, pts, step=dlg.step.value(),
                                     orientation=dlg.orient.currentText())
            App.ActiveDocument.recompute()
            _show_in_tree(obj)
            App.Console.PrintMessage("[Solids] '%s' built, volume %.2f m3\n"
                                     % (obj.Label, float(obj.Volume3D)))
        except Exception as e:
            App.Console.PrintError("[Solids] Extrude failed: %s\n" % str(e))
            QtWidgets.QMessageBox.warning(None, _tr("Extrude along profile"), str(e))


# -------------------------------------------------------------------------
#  Array along a path
# -------------------------------------------------------------------------

class _ArrayDialog(QtWidgets.QDialog):
    def __init__(self, source, path, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_tr("Array along path"))
        form = QtWidgets.QFormLayout(self)
        is_profile = _type(path) == "ProfileFeature"
        axis = path.ParentAxis if is_profile else path
        start = float(axis.StartStation)
        total = float(axis.TotalLength)
        form.addRow(QtWidgets.QLabel(
            _tr("Copy <b>%s</b> along <b>%s</b> (%s)") % (
                source.Label, path.Label,
                _tr("profile: elevation follows") if is_profile
                else _tr("alignment: plan only"))))
        self.spacing = _dim(10.0, 0.01, 1e6)
        self.frm = _spin(start)
        self.to = _spin(start + total)
        form.addRow(_tr("Spacing"), self.spacing)
        form.addRow(_tr("From station"), self.frm)
        form.addRow(_tr("To station"), self.to)
        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)


class Cmd_ArrayAlongPath:
    def GetResources(self):
        return {
            "Pixmap": os.path.join(_icons_dir(), "add_cross_section_series.svg"),
            "MenuText": _tr("Array Along Path..."),
            "ToolTip": (_tr("Place copies of an object along an alignment (plan "
                        "only) or a profile (with elevation and slope).\n"
                        "Select the object first, then the alignment or "
                        "profile (Ctrl+click).")),
        }

    @staticmethod
    def _pick():
        sel = Gui.Selection.getSelection()
        path = next((o for o in sel if _type(o) in
                     ("InfraAlignmentFeature", "ProfileFeature")), None)
        src = next((o for o in sel if o is not path and hasattr(o, "Shape")
                    and not o.Shape.isNull()), None)
        return src, path

    def IsActive(self):
        if App.ActiveDocument is None:
            return False
        src, path = self._pick()
        return src is not None and path is not None

    def Activated(self):
        src, path = self._pick()
        if src is None or path is None:
            return
        dlg = _ArrayDialog(src, path)
        if dlg.exec_() != QtWidgets.QDialog.Accepted:
            return
        from InfraSolids.SolidFeatures import make_path_array
        obj = make_path_array(src, path, dlg.spacing.value(), dlg.frm.value(),
                              dlg.to.value())
        App.ActiveDocument.recompute()
        try:
            src.ViewObject.Visibility = False      # the array replaces it
        except Exception:
            pass
        _show_in_tree(obj)
        App.Console.PrintMessage("[Solids] '%s': %d copies\n" % (obj.Label, int(obj.Count)))


class Cmd_CreateBody:
    """Create a body: figures of a cross section pulled along an offset axis
    (an assembly that can be opened and worked on separately)."""

    def GetResources(self):
        return {
            "Pixmap": os.path.join(_icons_dir(), "create_profile.svg"),
            "MenuText": _tr("Create Body..."),
            "ToolTip": (_tr("Make a body (assembly): pick figures of a cross section and the "
                        "offset of the extrusion axis, then confirm a horizontal "
                        "extrusion or draw a profile.\n"
                        "Select an alignment (or a profile / section of it).")),
        }

    @staticmethod
    def _alignment():
        for o in Gui.Selection.getSelection():
            if is_alignment(o):
                return o
            for attr in ("ParentAxis", "ParentAlignment", "Alignment"):
                a = getattr(o, attr, None)
                if is_alignment(a):
                    return a
        doc = App.ActiveDocument
        if doc is not None:
            found = [o for o in doc.Objects if is_alignment(o)]
            if len(found) == 1:
                return found[0]
        return None

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        al = self._alignment()
        if al is None:
            QtWidgets.QMessageBox.information(None, _tr("Create body"), _tr("Select an alignment first."))
            return
        from Views.SolidDialogs import open_create_body
        open_create_body(al)


class Cmd_OpenBody:
    """Open the selected body for separate work (everything else is hidden);
    a second press returns to the whole model."""

    def GetResources(self):
        return {
            "Pixmap": os.path.join(_icons_dir(), "create_profile.svg"),
            "MenuText": _tr("Open / Close Body"),
            "ToolTip": _tr("Work inside the selected body alone, press again to return"),
        }

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        from InfraSolids import Body
        doc = App.ActiveDocument
        if Body.opened_body(doc) is not None:
            Body.close_body(doc)
            return
        sel = [o for o in Gui.Selection.getSelection() if Body.is_body(o)]
        if not sel:
            QtWidgets.QMessageBox.information(None, _tr("Open body"), _tr("Select a body (assembly) in the tree."))
            return
        Body.open_body(sel[0])
        from Views.SolidDialogs import open_body_panel
        open_body_panel(sel[0])



# -------------------------------------------------------------------------
#  Section templates (stage B: the template designer)
# -------------------------------------------------------------------------

def _selected_template():
    from InfraSolids import SectionTemplate as ST
    for o in Gui.Selection.getSelection():
        if ST.is_template(o):
            return o
        tpl = getattr(o, "Template", None)
        if tpl is not None and ST.is_template(tpl):
            return tpl
    return None


class Cmd_NewSectionTemplate:
    """Create a section template and open it in the designer."""

    def GetResources(self):
        return {
            "Pixmap": os.path.join(_icons_dir(), "section_template.svg"),
            "MenuText": _tr("New Section Template"),
            "ToolTip": (_tr("Create a parametric cross section (template) and open "
                        "the template designer: points with dependencies, "
                        "parameters, solids / shells / surfaces, and a "
                        "behaviour check (Tab).")),
        }

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        from InfraSolids import SectionTemplate as ST
        doc = App.ActiveDocument
        label, ok = QtWidgets.QInputDialog.getText(
            None, _tr("New section template"), _tr("Name:"), text=ST.next_label(doc))
        if not ok:
            return
        doc.openTransaction("New section template")
        tpl = ST.make_template(doc, "SectionTemplate", None, label.strip() or ST.next_label(doc))
        doc.recompute()
        doc.commitTransaction()
        from Views.NodeDesigner import open_designer
        open_designer(tpl)


class Cmd_EditSectionTemplate:
    def GetResources(self):
        return {
            "Pixmap": os.path.join(_icons_dir(), "section_template.svg"),
            "MenuText": _tr("Template Designer"),
            "ToolTip": _tr("Open the selected section template (or the template of "
                       "the selected solid) in the designer"),
        }

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        from InfraSolids import SectionTemplate as ST
        tpl = _selected_template()
        if tpl is None:
            found = ST.templates(App.ActiveDocument)
            if len(found) == 1:
                tpl = found[0]
        if tpl is None:
            QtWidgets.QMessageBox.information(
                None, _tr("Template designer"),
                _tr("Select a section template (or a solid built from one), or "
                "create one with New Section Template."))
            return
        from Views.NodeDesigner import open_designer
        open_designer(tpl)


class _TemplateSolidDialog(QtWidgets.QDialog):
    def __init__(self, profile, templates, current=None, parent=None):
        super().__init__(parent)
        from InfraSolids import SectionTemplate as ST
        from InfraSolids import TemplateEdit as TE
        self._ST, self._TE = ST, TE
        self.setWindowTitle(_tr("Solid from a section template"))
        self._templates = templates
        form = QtWidgets.QFormLayout(self)
        form.addRow(QtWidgets.QLabel(_tr("Profile: <b>%s</b>") % profile.Label))
        self.combo = _combo()
        for t in templates:
            self.combo.addItem(t.Label)
        if current in templates:
            self.combo.setCurrentIndex(templates.index(current))
        self.combo.currentIndexChanged.connect(self._fill)
        form.addRow(_tr("Template"), self.combo)
        self.step = _spin(5.0, 0.25, 1000.0)
        form.addRow(_tr("Section spacing"), self.step)
        self.orient = _combo()
        self.orient.addItems(["Vertical", "Normal"])
        form.addRow(_tr("Section plane"), self.orient)
        self.table = QtWidgets.QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([_tr("Parameter"), _tr("Template"), _tr("This solid")])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setToolTip(_tr("Leave This solid empty to use the template value; "
                              "a number there overrides it for this solid only"))
        form.addRow(self.table)
        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)
        self._fill()

    def template(self):
        return self._templates[self.combo.currentIndex()]

    def _fill(self, _i=0):
        asm = self._ST.read_assembly(self.template())
        params = list((asm.get("params") or {}).keys())
        from InfraSolids import DimUI as DU
        kinds = DU.param_kinds(asm)
        self._k = {n: DU.number(1.0, kinds[n]) for n in params}
        self.table.setRowCount(len(params))
        for r, name in enumerate(params):
            spec = self._TE.param_spec(asm, name)
            value = spec["value"]
            if DU.is_number(value):
                value = "%.10g" % (float(value) * self._k[name])
            elif kinds[name] == DU.LEN:
                value = DU.show(asm, value)
            title = "%s, %s" % (name, DU.unit()) if kinds[name] == DU.LEN else name
            for c, text in enumerate((title, str(value), "")):
                it = QtWidgets.QTableWidgetItem(text)
                it.setData(QtCore.Qt.UserRole, name)
                if c < 2:
                    it.setFlags(it.flags() & ~QtCore.Qt.ItemIsEditable)
                self.table.setItem(r, c, it)

    def overrides(self):
        out = {}
        for r in range(self.table.rowCount()):
            text = (self.table.item(r, 2).text() if self.table.item(r, 2) else "").strip()
            if text:
                name = self.table.item(r, 0).data(QtCore.Qt.UserRole)
                out[name] = float(text.replace(",", ".")) / self._k[name]
        return out


class Cmd_SolidFromTemplate:
    def GetResources(self):
        return {
            "Pixmap": os.path.join(_icons_dir(), "section_template.svg"),
            "MenuText": _tr("Solid From Template..."),
            "ToolTip": (_tr("Build the section template along the selected profile. "
                        "The solid stays linked to the template: saving the "
                        "template in the designer rebuilds it.\n"
                        "Select a profile (and optionally the template).")),
        }

    def IsActive(self):
        return App.ActiveDocument is not None and \
            any(_type(o) == "ProfileFeature" for o in Gui.Selection.getSelection())

    def Activated(self):
        from InfraSolids import SectionTemplate as ST
        sel = Gui.Selection.getSelection()
        prof = next((o for o in sel if _type(o) == "ProfileFeature"), None)
        if prof is None:
            return
        tpls = ST.templates(App.ActiveDocument)
        if not tpls:
            QtWidgets.QMessageBox.information(
                None, _tr("Solid from template"),
                _tr("The document has no section template yet: create one with "
                "New Section Template."))
            return
        dlg = _TemplateSolidDialog(prof, tpls, _selected_template())
        if dlg.exec_() != QtWidgets.QDialog.Accepted:
            return
        try:
            ov = dlg.overrides()
        except ValueError:
            QtWidgets.QMessageBox.warning(None, _tr("Solid from template"), _tr("Overrides must be numbers."))
            return
        import json
        from InfraSolids.SolidFeatures import make_profile_solid
        doc = App.ActiveDocument
        doc.openTransaction("Solid from template")
        try:
            obj = make_profile_solid(prof, [], name="TemplateSolid", step=dlg.step.value(),
                                     orientation=dlg.orient.currentText())
            obj.Template = dlg.template()
            obj.AssemblyOverrides = json.dumps(ov) if ov else ""
            obj.Label = "%s on %s" % (dlg.template().Label, prof.Label)
            doc.recompute()
        finally:
            doc.commitTransaction()
        _show_in_tree(obj)
        edit_targets(obj)
        info = json.loads(obj.ShapeInfo or "[]")
        why = "\n".join(list(obj.BuildProblems)[:5])
        if not info:
            QtWidgets.QMessageBox.warning(
                None, _tr("Solid from template"),
                _tr("Nothing was built: check the template in the designer "
                "(Problems list, behaviour check).") + ("\n\n" + why if why else ""))
        elif why and "Stopped at" in why:
            QtWidgets.QMessageBox.warning(None, _tr("Solid from template"), why)
        App.Console.PrintMessage("[Solids] '%s': %d part(s), %.2f m3\n"
                                 % (obj.Label, len(info), float(obj.Volume3D)))


class _TargetsDialog(QtWidgets.QDialog):
    """Objects for the targets of a solid's template."""

    def __init__(self, solid, parent=None):
        super().__init__(parent)
        from InfraSolids import SolidFeatures as SF
        from InfraSolids import TargetSources as TS
        self.solid = solid
        self.setWindowTitle(_tr("Targets of %s") % solid.Label)
        form = QtWidgets.QFormLayout(self)
        current = SF.target_assignments(solid)
        picked = []                     # faces selected in the 3D view
        for sel in Gui.Selection.getSelectionEx():
            picked += [(sel.Object, s) for s in sel.SubElementNames if s.startswith("Face")]
        self.combos = {}
        for name, decl in (SF.assembly_of(solid).get("targets") or {}).items():
            kind = decl.get("type", "surface")
            combo = _combo()
            items = [None]
            combo.addItem(_tr("(none: template default %s)") % decl.get("default", 0.0))
            found = TS.candidates(solid.Document, kind, solid)
            for o in found:
                items.append((o, ""))
                combo.addItem(o.Label)
            have = current.get(name)
            extra = [p for p in picked if kind == "surface" and p[0] in found]
            if have and have[1] and have not in extra:
                extra.append(have)
            for o, sub in extra:
                items.append((o, sub))
                combo.addItem("%s : %s" % (o.Label, sub))
            if have and have in items:
                combo.setCurrentIndex(items.index(have))
            label = "%s (%s)" % (name, kind)
            if decl.get("desc"):
                label += " - %s" % decl["desc"]
            form.addRow(label, combo)
            self.combos[name] = (combo, items)
        hint = QtWidgets.QLabel(_tr("A surface is a mesh or a shape; to use one face, select "
                                "it in the 3D view before opening this window."))
        hint.setWordWrap(True)
        form.addRow(hint)
        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)

    def assignments(self):
        return {name: items[combo.currentIndex()]
                for name, (combo, items) in self.combos.items()}


def edit_targets(solid):
    """Ask for the objects of the targets and rebuild the solid."""
    from InfraSolids import SolidFeatures as SF
    if not SF.assembly_of(solid).get("targets"):
        return False
    dlg = _TargetsDialog(solid)
    if dlg.exec_() != QtWidgets.QDialog.Accepted:
        return False
    doc = solid.Document
    doc.openTransaction("Set targets")
    try:
        SF.ensure_target_properties(solid)
        SF.set_targets(solid, dlg.assignments())
        doc.recompute()
    except ValueError as e:
        QtWidgets.QMessageBox.warning(None, _tr("Targets"), str(e))
    finally:
        doc.commitTransaction()
    if solid.BuildProblems:
        QtWidgets.QMessageBox.warning(None, _tr("Targets"), _tr("Built with problems:\n")
                                      + "\n".join(solid.BuildProblems[:8]))
    return True


def _selected_template_solid():
    for o in Gui.Selection.getSelection():
        o = getattr(o, "Base", None) if _type(o) == "InfraPartFeature" else o
        if o is not None and "Template" in getattr(o, "PropertiesList", []):
            return o
    return None


class Cmd_SetTargets:
    def GetResources(self):
        return {
            "Pixmap": os.path.join(_icons_dir(), "section_template.svg"),
            "MenuText": _tr("Set Targets..."),
            "ToolTip": (_tr("Choose the profiles, alignments and surfaces the template "
                        "of the selected solid follows")),
        }

    def IsActive(self):
        return App.ActiveDocument is not None and _selected_template_solid() is not None

    def Activated(self):
        solid = _selected_template_solid()
        if solid is not None and not edit_targets(solid):
            from InfraSolids import SolidFeatures as SF
            if not SF.assembly_of(solid).get("targets"):
                QtWidgets.QMessageBox.information(
                    None, _tr("Targets"), _tr("The template of this solid declares no targets."))


class _PiecesDialog(QtWidgets.QDialog):
    """Choose pieces of a template solid (rings, spans) by number or stations."""

    def __init__(self, rows, title, hint, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(520, 480)
        self.rows = rows
        lay = QtWidgets.QVBoxLayout(self)
        lbl = QtWidgets.QLabel(hint)
        lbl.setWordWrap(True)
        lay.addWidget(lbl)
        self.table = QtWidgets.QTableWidget(len(rows), 3)
        self.table.setHorizontalHeaderLabels([_tr("Piece"), _tr("From, m"), _tr("To, m")])
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        for i, r in enumerate(rows):
            for c, text in enumerate((str(r["piece"]), "%.2f" % r["from_s"] if "from_s" in r else "",
                                      "%.2f" % r["to_s"] if "to_s" in r else "")):
                self.table.setItem(i, c, QtWidgets.QTableWidgetItem(text))
        lay.addWidget(self.table)
        if rows and "from_s" in rows[0]:
            row = QtWidgets.QHBoxLayout()
            self.s1 = _spin(rows[0]["from_s"], -1e9, 1e9, 2)
            self.s2 = _spin(rows[-1]["to_s"], -1e9, 1e9, 2)
            pick = QtWidgets.QPushButton(_tr("Select stations"))
            pick.clicked.connect(self._select_range)
            for w in (QtWidgets.QLabel(_tr("From")), self.s1, QtWidgets.QLabel(_tr("to")),
                      self.s2, pick):
                row.addWidget(w)
            lay.addLayout(row)
        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def _select_range(self):
        lo, hi = sorted((self.s1.value(), self.s2.value()))
        self.table.clearSelection()
        for i, r in enumerate(self.rows):
            if r["to_s"] >= lo and r["from_s"] <= hi:
                self.table.selectRow(i)

    def picked(self):
        return sorted(set(self.rows[i.row()]["piece"] for i in self.table.selectedIndexes()))


def _selected_piece_solid():
    for o in Gui.Selection.getSelection():
        if _type(o) == "ProfileSolidFeature":
            return o
    return None


class Cmd_DetachPieces:
    def GetResources(self):
        return {
            "Pixmap": os.path.join(_icons_dir(), "section_template.svg"),
            "MenuText": _tr("Detach Pieces..."),
            "ToolTip": _tr("Take chosen repeated pieces (rings, spans) out of the template solid: "
                           "they become independent solids you can edit by hand. Pick faces in the "
                           "3D view first, or choose the pieces in the list."),
        }

    def IsActive(self):
        return App.ActiveDocument is not None and _selected_piece_solid() is not None

    def Activated(self):
        from InfraSolids import Detach as DT
        obj = _selected_piece_solid()
        faces = []
        for sel in Gui.Selection.getSelectionEx():
            if sel.Object is obj:
                faces += [n for n in sel.SubElementNames if n.startswith("Face")]
        try:
            if faces:
                pieces = DT.pieces_of_faces(obj, faces)
            else:
                rows = DT.piece_table(obj)
                if not rows:
                    QtWidgets.QMessageBox.information(
                        None, _tr("Detach pieces"),
                        _tr("This solid has no repeated pieces (a contour with a layout along the axis)."))
                    return
                dlg = _PiecesDialog(rows, _tr("Detach pieces"),
                                    _tr("Select the pieces to take out. A piece includes all its "
                                        "parts (e.g. every segment of a ring)."))
                if dlg.exec_() != QtWidgets.QDialog.Accepted:
                    return
                pieces = dlg.picked()
            if not pieces:
                return
            obj.Document.openTransaction("Detach pieces")
            try:
                made = DT.detach(obj, pieces)
            finally:
                obj.Document.commitTransaction()
        except ValueError as e:
            QtWidgets.QMessageBox.warning(None, _tr("Detach pieces"), str(e))
            return
        App.Console.PrintMessage("[Solids] %d piece(s) detached: %d independent solid(s)\n"
                                 % (len(pieces), len(made)))


class Cmd_RestorePieces:
    def GetResources(self):
        return {
            "Pixmap": os.path.join(_icons_dir(), "section_template.svg"),
            "MenuText": _tr("Restore Pieces..."),
            "ToolTip": _tr("Put detached pieces back into the template solid. The independent "
                           "solids made from them are deleted."),
        }

    def IsActive(self):
        o = _selected_piece_solid()
        return App.ActiveDocument is not None and o is not None and \
            bool(json.loads(getattr(o, "Excluded", "[]") or "[]"))

    def Activated(self):
        from InfraSolids import Detach as DT
        obj = _selected_piece_solid()
        rows = DT.excluded_table(obj)
        dlg = _PiecesDialog(rows, _tr("Restore pieces"),
                            _tr("Select the pieces to put back. Your manual changes to them are lost."))
        if dlg.exec_() != QtWidgets.QDialog.Accepted or not dlg.picked():
            return
        obj.Document.openTransaction("Restore pieces")
        try:
            DT.restore(obj, dlg.picked())
        finally:
            obj.Document.commitTransaction()


def register_commands():
    Gui.addCommand("Infra_SetTargets", Cmd_SetTargets())
    Gui.addCommand("Infra_DetachPieces", Cmd_DetachPieces())
    Gui.addCommand("Infra_RestorePieces", Cmd_RestorePieces())
    Gui.addCommand("Infra_CreateBody", Cmd_CreateBody())
    Gui.addCommand("Infra_OpenBody", Cmd_OpenBody())
    Gui.addCommand("Infra_ExtrudeAlongProfile", Cmd_ExtrudeAlongProfile())
    Gui.addCommand("Infra_ArrayAlongPath", Cmd_ArrayAlongPath())
    Gui.addCommand("Infra_NewSectionTemplate", Cmd_NewSectionTemplate())
    Gui.addCommand("Infra_EditSectionTemplate", Cmd_EditSectionTemplate())
    Gui.addCommand("Infra_SolidFromTemplate", Cmd_SolidFromTemplate())
