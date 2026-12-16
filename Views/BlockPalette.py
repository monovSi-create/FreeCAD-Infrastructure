# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/BlockPalette.py
#
# BLOCK PALETTE: a dock panel of the main window.
#   Palette          - the PERSISTENT list (InfraBlocks/Library.py, kept in the
#                      user parameters): blocks added once stay until removed
#                      by the user or until their file is gone; their files are
#                      opened hidden only when a block is used
#   This document    - definitions of the active document
#   <open documents> - definitions of the other open documents
#   Library folder   - .FCStd files of a folder (opened hidden on expand)
# The CATEGORY combo on top shows one category everywhere; the text field
# filters by name / category / description.
# Insert = the instance dialog (a definition from another document is copied
# into the active one once, see Blocks.import_definition); Replace = selected
# instances take the chosen block, keeping position, rotation and name.

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
import os

import FreeCAD as App

from PySide2 import QtWidgets, QtCore, QtGui

from InfraBlocks import Blocks as B
from InfraBlocks import Library as L

PARAM_PATH = L.PARAM_PATH
_PALETTE = None

ROLE_KIND = QtCore.Qt.UserRole
ROLE_DATA = QtCore.Qt.UserRole + 1

ALL = _tr("All categories")
NO_CAT = "(no category)"


def _icon(name):
    from InfraBlocks.BlockViewProvider import icon_path
    return QtGui.QIcon(icon_path(name))


def library_folder():
    return App.ParamGet(PARAM_PATH).GetString("BlockLibrary", "")


def set_library_folder(path):
    App.ParamGet(PARAM_PATH).SetString("BlockLibrary", path or "")


def _open_hidden(path):
    return L.open_hidden(path)


class BlockPalette(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        row = QtWidgets.QHBoxLayout()
        self.category = _combo()
        self.category.setToolTip(_tr("Show the blocks of one category"))
        self.category.addItem(ALL)
        self.category.currentIndexChanged.connect(lambda *_: self.refresh())
        row.addWidget(self.category, 1)
        self.filter = QtWidgets.QLineEdit()
        self.filter.setPlaceholderText(_tr("Filter..."))
        self.filter.textChanged.connect(lambda *_: self.refresh())
        row.addWidget(self.filter, 1)
        lay.addLayout(row)
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.itemExpanded.connect(self._on_expand)
        self.tree.itemDoubleClicked.connect(self._on_double)
        self.tree.currentItemChanged.connect(self._on_current)
        self.tree.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        lay.addWidget(self.tree, 3)
        QtWidgets.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key_Delete), self.tree,
                            self.remove_from_palette, context=QtCore.Qt.WidgetShortcut)
        self.info = QtWidgets.QLabel()
        self.info.setWordWrap(True)
        self.info.setTextFormat(QtCore.Qt.RichText)
        self.info.setAlignment(QtCore.Qt.AlignTop)
        self.info.setMinimumHeight(80)
        lay.addWidget(self.info, 1)
        grid = QtWidgets.QGridLayout()
        lay.addLayout(grid)

        def button(text, tip, fn, icon=None):
            b = QtWidgets.QPushButton(_icon(icon), text) if icon else QtWidgets.QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            return b

        self.b_insert = button(_tr("Insert"), _tr("Insert the chosen block into the active document"),
                               self.insert, "block_instance.svg")
        self.b_replace = button(_tr("Replace selected"), _tr("Selected block instances take the "
                                "chosen block (position, rotation and name stay)"),
                                self.replace, "replace_block.svg")
        self.b_part = button(_tr("Add to part..."), _tr("Place the chosen block along the selected "
                             "linear part (spacing, insertion point, fuse / cut)"),
                             self.add_to_part, "part_array.svg")
        self.b_add = button(_tr("Add to palette"), _tr("Keep the chosen block in the palette "
                            "(its document must be saved)"), self.add_to_palette, "block_palette.svg")
        self.b_remove = button(_tr("Remove from palette"), _tr("Remove the chosen palette entry "
                               "(Del); the block itself is not touched"), self.remove_from_palette)
        self.b_file = button(_tr("Add file..."), _tr("Add all blocks of an .FCStd file to the palette"),
                             self.add_file)
        self.b_make = button(_tr("Make block..."), _tr("Make the object selected in the model tree "
                             "a block"), self.make, "make_block.svg")
        self.b_edit = button(_tr("Definition..."), _tr("Edit the chosen block definition (name, "
                             "category, unit, insertion point, parameters)"),
                             self.edit_definition, "block.svg")
        self.b_lib = button(_tr("Library folder..."), _tr("Show the .FCStd files of a folder"),
                            self.choose_library)
        self.b_ref = button(_tr("Refresh"), _tr("Read the documents again"), self.refresh)
        grid.addWidget(self.b_insert, 0, 0)
        grid.addWidget(self.b_replace, 0, 1)
        grid.addWidget(self.b_part, 1, 0)
        grid.addWidget(self.b_add, 1, 1)
        grid.addWidget(self.b_remove, 2, 0)
        grid.addWidget(self.b_file, 2, 1)
        grid.addWidget(self.b_make, 3, 0)
        grid.addWidget(self.b_edit, 3, 1)
        grid.addWidget(self.b_lib, 4, 0)
        grid.addWidget(self.b_ref, 4, 1)
        self._refreshing = False
        self.refresh()

    # -- filtering ---------------------------------------------------------
    def _category(self):
        c = self.category.currentText()
        return None if c in ("", ALL) else ("" if c == NO_CAT else c)

    def _matches(self, title, category, description=""):
        c = self._category()
        if c is not None and (category or "") != c:
            return False
        f = self.filter.text().strip().lower()
        if not f:
            return True
        return f in " ".join([title, category or "", description or ""]).lower()

    def _fill_categories(self, cats):
        cur = self.category.currentText()
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItem(ALL)
        for c in sorted(cats, key=lambda x: x.lower()):
            self.category.addItem(c or NO_CAT)
        i = self.category.findText(cur)
        self.category.setCurrentIndex(i if i >= 0 else 0)
        self.category.blockSignals(False)

    # -- content -----------------------------------------------------------
    def _holder(self, parent, cats, cat):
        if not cat or self._category() is not None:
            return parent
        holder = cats.get(cat)
        if holder is None:
            holder = QtWidgets.QTreeWidgetItem(parent, [cat])
            holder.setExpanded(True)
            cats[cat] = holder
        return holder

    def _add_blocks(self, parent, doc):
        cats = {}
        n = 0
        for d in sorted(B.definitions(doc), key=lambda o: B.block_title(o).lower()):
            if getattr(d, "BlockSource", "") and doc is not App.ActiveDocument:
                continue                     # an imported copy in another file
            if not self._matches(B.block_title(d), d.BlockCategory,
                                 getattr(d, "BlockDescription", "")):
                continue
            it = QtWidgets.QTreeWidgetItem(self._holder(parent, cats, d.BlockCategory or ""),
                                           [B.block_title(d)])
            it.setIcon(0, _icon("block.svg"))
            it.setData(0, ROLE_KIND, "block")
            it.setData(0, ROLE_DATA, (doc.Name, d.Name))
            if L.contains(d):
                it.setToolTip(0, _tr("In the palette"))
            n += 1
        return n

    def _add_entries(self, parent, entries):
        cats = {}
        n = 0
        for e in sorted(entries, key=lambda e: e["title"].lower()):
            if not self._matches(e["title"], e["category"]):
                continue
            it = QtWidgets.QTreeWidgetItem(self._holder(parent, cats, e["category"]),
                                           [e["title"]])
            it.setIcon(0, _icon("block.svg"))
            it.setData(0, ROLE_KIND, "entry")
            it.setData(0, ROLE_DATA, (e["file"], e["object"]))
            it.setToolTip(0, e["file"])
            n += 1
        return n

    def refresh(self, *_):
        if self._refreshing:
            return
        self._refreshing = True
        try:
            self._refresh()
        finally:
            self._refreshing = False

    def _refresh(self):
        keep = self._current_key()
        L.prune()
        entries = L.sync_open_documents()
        active = App.ActiveDocument
        lib = library_folder()
        lib_paths = set()
        if lib and os.path.isdir(lib):
            for fn in sorted(os.listdir(lib)):
                if fn.lower().endswith(".fcstd"):
                    lib_paths.add(os.path.normcase(os.path.abspath(os.path.join(lib, fn))))
        others = [d for d in App.listDocuments().values()
                  if d is not active and d.Name not in L.HIDDEN and B.definitions(d)
                  and os.path.normcase(os.path.abspath(d.FileName or "?")) not in lib_paths]
        # categories of everything that can be shown
        cats = {e["category"] for e in entries}
        for d in ([active] if active is not None else []) + others:
            cats |= {o.BlockCategory or "" for o in B.definitions(d)}
        self._fill_categories(cats)

        self.tree.clear()
        bold = QtGui.QFont()
        bold.setBold(True)
        top = QtWidgets.QTreeWidgetItem(self.tree, [_tr("Palette")])
        top.setFont(0, bold)
        top.setIcon(0, _icon("block_palette.svg"))
        if not self._add_entries(top, entries):
            QtWidgets.QTreeWidgetItem(top, [
                _tr("(empty - choose a block below and press 'Add to palette', "
                "or 'Add file...')") if not entries else _tr("(nothing in this category)")]
            ).setDisabled(True)
        top.setExpanded(True)
        if active is not None:
            top = QtWidgets.QTreeWidgetItem(self.tree, [_tr("This document (%s)") % active.Label])
            top.setFont(0, bold)
            if not self._add_blocks(top, active):
                QtWidgets.QTreeWidgetItem(top, ["(no blocks)"]).setDisabled(True)
            top.setExpanded(True)
        for doc in others:
            top = QtWidgets.QTreeWidgetItem(self.tree, [doc.Label])
            top.setFont(0, bold)
            if self._add_blocks(top, doc):
                top.setExpanded(True)
            else:
                QtWidgets.QTreeWidgetItem(top, [_tr("(nothing in this category)")]).setDisabled(True)
        if lib:
            top = QtWidgets.QTreeWidgetItem(self.tree, [_tr("Library folder: %s") % lib])
            top.setFont(0, bold)
            if not lib_paths:
                QtWidgets.QTreeWidgetItem(top, ["(no .FCStd files)"]).setDisabled(True)
            for p in sorted(lib_paths):
                it = QtWidgets.QTreeWidgetItem(top, [os.path.basename(p)])
                it.setData(0, ROLE_KIND, "file")
                it.setData(0, ROLE_DATA, p)
                it.setChildIndicatorPolicy(QtWidgets.QTreeWidgetItem.ShowIndicator)
            top.setExpanded(True)
        self._restore_current(keep)
        self._on_current(self.tree.currentItem(), None)

    def _current_key(self):
        it = self.tree.currentItem()
        if it is None or it.data(0, ROLE_KIND) not in ("entry", "block"):
            return None
        return (it.data(0, ROLE_KIND), tuple(it.data(0, ROLE_DATA)))

    def _restore_current(self, key):
        if key is None:
            return
        it_ = QtWidgets.QTreeWidgetItemIterator(self.tree)
        while it_.value():
            it = it_.value()
            if (it.data(0, ROLE_KIND), tuple(it.data(0, ROLE_DATA) or ())) == key:
                self.tree.setCurrentItem(it)
                return
            it_ += 1

    def _on_expand(self, item):
        if item.data(0, ROLE_KIND) != "file" or item.childCount():
            return
        try:
            doc = _open_hidden(item.data(0, ROLE_DATA))
        except Exception as e:
            QtWidgets.QTreeWidgetItem(item, [_tr("cannot open: %s") % e]).setDisabled(True)
            return
        if not self._add_blocks(item, doc):
            QtWidgets.QTreeWidgetItem(item, ["(no blocks)"]).setDisabled(True)

    # -- the chosen block ----------------------------------------------------
    def _kind(self):
        it = self.tree.currentItem()
        return it.data(0, ROLE_KIND) if it is not None else None

    def chosen(self, quiet=False):
        """The chosen block definition; a palette entry opens its file hidden."""
        it = self.tree.currentItem()
        if it is None:
            return None
        kind = it.data(0, ROLE_KIND)
        if kind == "block":
            dn, on = it.data(0, ROLE_DATA)
            try:
                return App.getDocument(dn).getObject(on)
            except Exception:
                return None
        if kind == "entry":
            path, name = it.data(0, ROLE_DATA)
            entry = L.find_entry(L.load_entries(), path, name)
            blk = None
            if entry is not None:
                try:
                    blk = L.resolve(entry)
                except Exception as e:
                    App.Console.PrintWarning("[Blocks] palette: %s\n" % e)
            if blk is None and not quiet:
                r = QtWidgets.QMessageBox.question(
                    self, _tr("Block palette"),
                    _tr("'%s' is no longer a block in\n%s\n\nRemove it from the palette?")
                    % (it.text(0), path))
                if r == QtWidgets.QMessageBox.Yes:
                    L.remove(path, name)
                    self.refresh()
            return blk
        return None

    def _peek(self):
        """The chosen block WITHOUT opening a file (None for an entry whose file
        is not open)."""
        it = self.tree.currentItem()
        if it is None:
            return None
        if it.data(0, ROLE_KIND) == "entry":
            path, name = it.data(0, ROLE_DATA)
            d = L.open_document(path)
            o = d.getObject(name) if d is not None else None
            return o if o is not None and B.is_block(o) else None
        return self.chosen(quiet=True)

    def _on_current(self, cur, _prev):
        kind = self._kind()
        usable = kind in ("entry", "block")
        for b in (self.b_insert, self.b_replace, self.b_part, self.b_edit):
            b.setEnabled(usable)
        self.b_remove.setEnabled(kind == "entry")
        blk = self._peek() if usable else None
        self.b_add.setEnabled(kind == "block" and blk is not None and not L.contains(blk))
        if not usable:
            self.info.setText(_tr("<i>Choose a block. Make one from any solid: select it "
                              "in the model tree and press 'Make block...'. Blocks "
                              "added to the Palette stay there between sessions.</i>"))
            return
        if blk is None:
            path, _name = cur.data(0, ROLE_DATA)
            self.info.setText(_tr("<b>%s</b><br>File: %s<br><i>The file is opened when the "
                              "block is used.</i>") % (cur.text(0), path))
            return
        params = B.block_params(blk)
        rows = "".join("<li>%s = %s</li>" % (p["prop"], p["value"]) for p in params[:12])
        more = "<li>...</li>" if len(params) > 12 else ""
        where = blk.Document.FileName or blk.Document.Label
        self.info.setText(
            _tr("<b>%s</b> [%s]<br>%s<br>Drawn in %s, material: %s, instances here: %d<br>"
            "<small>%s</small><ul style='margin:2px'>%s%s</ul>") % (
                B.block_title(blk), blk.BlockCategory or "-", blk.BlockDescription or "",
                B.block_unit(blk), blk.BlockMaterial or "-",
                len(B.instances_of(blk)) if blk.Document is App.ActiveDocument else 0,
                where, rows or "<li>no parameters</li>", more))

    def _on_double(self, item, _col):
        if item.data(0, ROLE_KIND) in ("block", "entry"):
            self.insert()

    def _context_menu(self, pos):
        it = self.tree.itemAt(pos)
        if it is None or it.data(0, ROLE_KIND) not in ("block", "entry"):
            return
        self.tree.setCurrentItem(it)
        m = QtWidgets.QMenu(self.tree)
        m.addAction(_icon("block_instance.svg"), _tr("Insert"), self.insert)
        m.addAction(_icon("replace_block.svg"), _tr("Replace selected"), self.replace)
        m.addAction(_icon("part_array.svg"), _tr("Add to part..."), self.add_to_part)
        m.addSeparator()
        if it.data(0, ROLE_KIND) == "entry":
            m.addAction(_tr("Remove from palette"), self.remove_from_palette)
        else:
            a = m.addAction(_icon("block_palette.svg"), _tr("Add to palette"), self.add_to_palette)
            a.setEnabled(self.b_add.isEnabled())
        m.addAction(_icon("block.svg"), _tr("Definition..."), self.edit_definition)
        m.exec_(self.tree.viewport().mapToGlobal(pos))

    # -- actions -----------------------------------------------------------
    def insert(self):
        blk = self.chosen()
        if blk is None:
            return
        from Views.BlockDialogs import insert_block
        insert_block(blk)

    def replace(self):
        blk = self.chosen()
        if blk is None:
            return
        import FreeCADGui as Gui
        from Views.BlockDialogs import replace_instances
        replace_instances(Gui.Selection.getSelection(), blk)

    def add_to_part(self):
        blk = self.chosen()
        if blk is None:
            return
        from InfraParts.PartCommands import selected_part
        part = selected_part()
        if part is None:
            QtWidgets.QMessageBox.information(
                self, _tr("Add to part"), _tr("Select a linear part in the model tree first "
                "(make one with New linear part...)."))
            return
        from Views.PartDialogs import add_elements
        add_elements(part, block=blk)

    def add_to_palette(self):
        blk = self.chosen()
        if blk is None:
            return
        try:
            L.add(blk)
        except ValueError as e:
            QtWidgets.QMessageBox.information(self, _tr("Add to palette"), str(e))
            return
        self.refresh()

    def remove_from_palette(self):
        it = self.tree.currentItem()
        if it is None or it.data(0, ROLE_KIND) != "entry":
            return
        path, name = it.data(0, ROLE_DATA)
        L.remove(path, name)
        self.refresh()

    def add_file(self):
        start = library_folder() or os.path.expanduser("~")
        paths, _f = QtWidgets.QFileDialog.getOpenFileNames(
            self, _tr("Add blocks of files to the palette"), start, "FreeCAD (*.FCStd)")
        total = 0
        for p in paths:
            try:
                total += L.add_file(p)
            except Exception as e:
                QtWidgets.QMessageBox.warning(self, _tr("Add file"), "%s:\n%s" % (p, e))
        if paths:
            if not total:
                QtWidgets.QMessageBox.information(
                    self, _tr("Add file"), _tr("No block definitions in the chosen file(s). "
                    "Open the file, select a Body and press 'Make block...' first."))
            self.refresh()

    def make(self):
        import FreeCADGui as Gui
        sel = Gui.Selection.getSelection()
        if not sel:
            QtWidgets.QMessageBox.information(
                self, _tr("Make block"), _tr("Select the object (a Body, a Part solid ...) "
                "in the model tree first."))
            return
        from Views.BlockDialogs import make_block_ui
        make_block_ui(sel[0])

    def edit_definition(self):
        blk = self.chosen()
        if blk is None:
            return
        from Views.BlockDialogs import make_block_ui
        make_block_ui(blk)
        if blk.Document.FileName and L.contains(blk):
            L.add(blk)                       # new title / category
        self.refresh()

    def choose_library(self):
        path = QtWidgets.QFileDialog.getExistingDirectory(
            self, _tr("Block library folder"), library_folder() or os.path.expanduser("~"))
        if path:
            set_library_folder(path)
            self.refresh()

    def showEvent(self, ev):
        super().showEvent(ev)
        self.refresh()


def show_palette():
    """Show (create once) the palette dock on the right of the main window."""
    global _PALETTE
    import FreeCADGui as Gui
    mw = Gui.getMainWindow()
    dock = None
    if _PALETTE is not None:
        try:
            dock = _PALETTE.parent()
            dock.isVisible()
        except Exception:
            dock = None
    if dock is None:
        dock = QtWidgets.QDockWidget(_tr("Blocks"), mw)
        dock.setObjectName("InfraBlockPalette")
        _PALETTE = BlockPalette(dock)
        dock.setWidget(_PALETTE)
        mw.addDockWidget(QtCore.Qt.RightDockWidgetArea, dock)
    dock.show()
    dock.raise_()
    _PALETTE.refresh()
    return _PALETTE


def refresh_palette():
    if _PALETTE is None:
        return
    try:
        _PALETTE.refresh()
    except Exception:
        pass
