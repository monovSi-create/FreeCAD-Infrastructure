# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/BlockPalette.py
#
# BLOCK PALETTE: a dock panel of the main window listing the block
# definitions of the active document, of the other open documents and of a
# LIBRARY FOLDER of .FCStd files (opened hidden on demand). Insert = the
# instance dialog (a definition from another document is copied into the
# active one once, see Blocks.import_definition); Replace = selected
# instances take the chosen block, keeping position, rotation and name.
# The library folder is a user parameter:
#   BaseApp/Preferences/Mod/Infrastructure  BlockLibrary

import os

import FreeCAD as App

from PySide2 import QtWidgets, QtCore, QtGui

from InfraBlocks import Blocks as B

PARAM_PATH = "User parameter:BaseApp/Preferences/Mod/Infrastructure"
_PALETTE = None

ROLE_KIND = QtCore.Qt.UserRole
ROLE_DATA = QtCore.Qt.UserRole + 1


def _icon(name):
    from InfraBlocks.BlockViewProvider import icon_path
    return QtGui.QIcon(icon_path(name))


def library_folder():
    return App.ParamGet(PARAM_PATH).GetString("BlockLibrary", "")


def set_library_folder(path):
    App.ParamGet(PARAM_PATH).SetString("BlockLibrary", path or "")


def _open_hidden(path):
    for d in App.listDocuments().values():
        if os.path.normcase(os.path.abspath(d.FileName or "")) == os.path.normcase(os.path.abspath(path)):
            return d
    try:
        return App.openDocument(path, hidden=True)
    except TypeError:
        return App.openDocument(path)


class BlockPalette(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.filter = QtWidgets.QLineEdit()
        self.filter.setPlaceholderText("Filter blocks...")
        self.filter.textChanged.connect(self.refresh)
        lay.addWidget(self.filter)
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.itemExpanded.connect(self._on_expand)
        self.tree.itemDoubleClicked.connect(self._on_double)
        self.tree.currentItemChanged.connect(self._on_current)
        lay.addWidget(self.tree, 3)
        self.info = QtWidgets.QLabel()
        self.info.setWordWrap(True)
        self.info.setTextFormat(QtCore.Qt.RichText)
        self.info.setAlignment(QtCore.Qt.AlignTop)
        self.info.setMinimumHeight(80)
        lay.addWidget(self.info, 1)
        grid = QtWidgets.QGridLayout()
        lay.addLayout(grid)
        self.b_insert = QtWidgets.QPushButton(_icon("block_instance.svg"), "Insert")
        self.b_insert.setToolTip("Insert the chosen block into the active document")
        self.b_insert.clicked.connect(self.insert)
        self.b_replace = QtWidgets.QPushButton(_icon("replace_block.svg"), "Replace selected")
        self.b_replace.setToolTip("Selected block instances take the chosen block "
                                  "(position, rotation and name stay)")
        self.b_replace.clicked.connect(self.replace)
        self.b_make = QtWidgets.QPushButton(_icon("make_block.svg"), "Make block...")
        self.b_make.setToolTip("Make the object selected in the model tree a block")
        self.b_make.clicked.connect(self.make)
        self.b_edit = QtWidgets.QPushButton(_icon("block.svg"), "Definition...")
        self.b_edit.setToolTip("Edit the chosen block definition (name, unit, "
                               "insertion point, parameters)")
        self.b_edit.clicked.connect(self.edit_definition)
        self.b_part = QtWidgets.QPushButton(_icon("part_array.svg"), "Add to part...")
        self.b_part.setToolTip("Place the chosen block along the selected linear part "
                               "(spacing, insertion point, fuse / cut)")
        self.b_part.clicked.connect(self.add_to_part)
        self.b_lib = QtWidgets.QPushButton("Library folder...")
        self.b_lib.clicked.connect(self.choose_library)
        self.b_ref = QtWidgets.QPushButton("Refresh")
        self.b_ref.clicked.connect(self.refresh)
        grid.addWidget(self.b_insert, 0, 0)
        grid.addWidget(self.b_replace, 0, 1)
        grid.addWidget(self.b_make, 1, 0)
        grid.addWidget(self.b_edit, 1, 1)
        grid.addWidget(self.b_part, 2, 0, 1, 2)
        grid.addWidget(self.b_lib, 3, 0)
        grid.addWidget(self.b_ref, 3, 1)
        self.refresh()

    # -- content -----------------------------------------------------------
    def _matches(self, blk):
        f = self.filter.text().strip().lower()
        if not f:
            return True
        text = " ".join([B.block_title(blk), getattr(blk, "BlockCategory", ""),
                         getattr(blk, "BlockDescription", "")]).lower()
        return f in text

    def _add_blocks(self, parent, doc):
        cats = {}
        n = 0
        for d in sorted(B.definitions(doc), key=lambda o: B.block_title(o).lower()):
            if not self._matches(d):
                continue
            cat = d.BlockCategory or ""
            holder = parent
            if cat:
                holder = cats.get(cat)
                if holder is None:
                    holder = QtWidgets.QTreeWidgetItem(parent, [cat])
                    holder.setExpanded(True)
                    cats[cat] = holder
            it = QtWidgets.QTreeWidgetItem(holder, [B.block_title(d)])
            it.setIcon(0, _icon("block.svg"))
            it.setData(0, ROLE_KIND, "block")
            it.setData(0, ROLE_DATA, (doc.Name, d.Name))
            n += 1
        return n

    def refresh(self, *_):
        self.tree.clear()
        active = App.ActiveDocument
        bold = QtGui.QFont()
        bold.setBold(True)
        if active is not None:
            top = QtWidgets.QTreeWidgetItem(self.tree, ["This document (%s)" % active.Label])
            top.setFont(0, bold)
            if not self._add_blocks(top, active):
                QtWidgets.QTreeWidgetItem(top, ["(no blocks)"]).setDisabled(True)
            top.setExpanded(True)
        lib = library_folder()
        lib_paths = set()
        if lib and os.path.isdir(lib):
            for fn in sorted(os.listdir(lib)):
                if fn.lower().endswith(".fcstd"):
                    lib_paths.add(os.path.normcase(os.path.abspath(os.path.join(lib, fn))))
        for doc in App.listDocuments().values():
            if doc is active:
                continue
            if os.path.normcase(os.path.abspath(doc.FileName or "?")) in lib_paths:
                continue
            if not B.definitions(doc):
                continue
            top = QtWidgets.QTreeWidgetItem(self.tree, [doc.Label])
            top.setFont(0, bold)
            self._add_blocks(top, doc)
            top.setExpanded(True)
        if lib:
            top = QtWidgets.QTreeWidgetItem(self.tree, ["Library: %s" % lib])
            top.setFont(0, bold)
            if not lib_paths:
                QtWidgets.QTreeWidgetItem(top, ["(no .FCStd files)"]).setDisabled(True)
            for p in sorted(lib_paths):
                it = QtWidgets.QTreeWidgetItem(top, [os.path.basename(p)])
                it.setData(0, ROLE_KIND, "file")
                it.setData(0, ROLE_DATA, p)
                it.setChildIndicatorPolicy(QtWidgets.QTreeWidgetItem.ShowIndicator)
            top.setExpanded(True)
        self._on_current(self.tree.currentItem(), None)

    def _on_expand(self, item):
        if item.data(0, ROLE_KIND) != "file" or item.childCount():
            return
        try:
            doc = _open_hidden(item.data(0, ROLE_DATA))
        except Exception as e:
            QtWidgets.QTreeWidgetItem(item, ["cannot open: %s" % e]).setDisabled(True)
            return
        if not self._add_blocks(item, doc):
            QtWidgets.QTreeWidgetItem(item, ["(no blocks)"]).setDisabled(True)

    def chosen(self):
        it = self.tree.currentItem()
        if it is None or it.data(0, ROLE_KIND) != "block":
            return None
        dn, on = it.data(0, ROLE_DATA)
        try:
            return App.getDocument(dn).getObject(on)
        except Exception:
            return None

    def _on_current(self, cur, _prev):
        blk = self.chosen()
        for b in (self.b_insert, self.b_replace, self.b_edit, self.b_part):
            b.setEnabled(blk is not None)
        if blk is None:
            self.info.setText("<i>Choose a block. Make one from any solid: "
                              "select it in the model tree and press "
                              "'Make block...'.</i>")
            return
        params = B.block_params(blk)
        rows = "".join("<li>%s = %s</li>" % (p["prop"], p["value"]) for p in params[:12])
        more = "<li>...</li>" if len(params) > 12 else ""
        self.info.setText(
            "<b>%s</b><br>%s<br>Drawn in %s, material: %s, instances here: %d"
            "<ul style='margin:2px'>%s%s</ul>" % (
                B.block_title(blk), blk.BlockDescription or "",
                B.block_unit(blk), blk.BlockMaterial or "-",
                len(B.instances_of(blk)) if blk.Document is App.ActiveDocument else 0,
                rows or "<li>no parameters</li>", more))

    def _on_double(self, item, _col):
        if item.data(0, ROLE_KIND) == "block":
            self.insert()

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
                self, "Add to part", "Select a linear part in the model tree first "
                "(make one with New linear part...).")
            return
        from Views.PartDialogs import add_elements
        add_elements(part, block=blk)

    def make(self):
        import FreeCADGui as Gui
        sel = Gui.Selection.getSelection()
        if not sel:
            QtWidgets.QMessageBox.information(
                self, "Make block", "Select the object (a Body, a Part solid ...) "
                "in the model tree first.")
            return
        from Views.BlockDialogs import make_block_ui
        make_block_ui(sel[0])

    def edit_definition(self):
        blk = self.chosen()
        if blk is None:
            return
        from Views.BlockDialogs import make_block_ui
        make_block_ui(blk)

    def choose_library(self):
        path = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Block library folder", library_folder() or os.path.expanduser("~"))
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
        dock = QtWidgets.QDockWidget("Blocks", mw)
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
