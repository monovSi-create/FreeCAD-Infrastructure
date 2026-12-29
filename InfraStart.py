# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraStart.py
#
# "Infrastructure project" card in the "New file" row of FreeCAD's Start page.
#
# The Start page is written in C++ and its cards are hard coded, so the card is
# added to the row widget from outside. The page can be closed and opened again
# (Help > Start page), therefore a timer looks for a row without the card.
# Every wrapper of a FreeCAD window is kept (see Views/Mdi.py).

import os

import FreeCAD as App
import FreeCADGui as Gui
from PySide2 import QtCore, QtGui, QtWidgets

from InfraI18n import tr as _tr
from Views import Mdi

ROW_NAME = "CreateNewRow"
CARD_NAME = "InfraNewProject"
WORKBENCH = "InfrastructureWorkbench"

_ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Icons",
                     "infra_workbench.svg")
_timer = None


def new_project():
    """An empty document in the Infrastructure workbench with the Plan view."""
    Gui.activateWorkbench(WORKBENCH)
    doc = App.newDocument("Project")
    from Views.ViewLayoutManager import ViewLayoutManager, LAYOUT_PLAN
    ViewLayoutManager.instance().open_layout(LAYOUT_PLAN)
    return doc


class _Card(QtWidgets.QPushButton):
    """A button that is as large as its content, like the built-in cards."""

    def __init__(self, parent, like):
        super(_Card, self).__init__(parent)
        self._like = like
        self.setObjectName(CARD_NAME)

        row = QtWidgets.QHBoxLayout(self)
        row.setAlignment(QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft)

        icon = QtWidgets.QLabel(self)
        icon.setPixmap(QtGui.QIcon(_ICON).pixmap(48, 48))
        icon.setSizePolicy(QtWidgets.QSizePolicy.Fixed, QtWidgets.QSizePolicy.Fixed)
        row.addWidget(icon)

        texts = QtWidgets.QVBoxLayout()
        texts.setSpacing(0)
        title = QtWidgets.QLabel(_tr("Infrastructure project"), self)
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        about = QtWidgets.QLabel(_tr("Create an empty linear infrastructure project"), self)
        about.setWordWrap(True)
        width = 180
        if like is not None and like.layout() is not None:
            # as wide as the neighbours: their size minus icon and margins
            margins = row.contentsMargins()
            width = (like.layout().sizeHint().width() - 48 - row.spacing()
                     - margins.left() - margins.right())
        about.setFixedWidth(width)
        texts.addWidget(title)
        texts.addWidget(about)
        row.addLayout(texts)

    def sizeHint(self):
        size = self.layout().sizeHint()
        if self._like is not None and self._like.layout() is not None:
            size = size.expandedTo(self._like.layout().sizeHint())
        return size

    def minimumSizeHint(self):
        return self.sizeHint()


def add_card(row):
    """Put the card into one "New file" row; None when it is already there."""
    layout = row.layout()
    if layout is None or row.findChild(QtWidgets.QPushButton, CARD_NAME) is not None:
        return None
    others = row.findChildren(QtWidgets.QPushButton)   # the built-in cards
    card = Mdi.keep(_Card(row, Mdi.keep(others[0]) if others else None))
    # after the click has been handled: the Start page may close meanwhile
    card.clicked.connect(lambda *a: QtCore.QTimer.singleShot(0, new_project))
    layout.addWidget(card)
    card.show()
    return card


def match_size(row):
    """The card as large as the built-in ones, once they are laid out."""
    buttons = [Mdi.keep(b) for b in row.findChildren(QtWidgets.QPushButton)]
    card = next((b for b in buttons if b.objectName() == CARD_NAME), None)
    like = next((b for b in buttons if b.objectName() != CARD_NAME), None)
    if card is not None and like is not None and like.isVisible() \
            and card.size() != like.size():
        card.setFixedSize(like.size())


def _look():
    try:
        window = Mdi.keep(Gui.getMainWindow())
        for row in window.findChildren(QtWidgets.QWidget, ROW_NAME):
            add_card(Mdi.keep(row))
            match_size(row)
    except Exception as e:
        # once, not twice a second
        _timer.stop()
        App.Console.PrintError("[Infrastructure] Start page card: %s\n" % e)


def install():
    """Watch for the Start page; safe to call twice."""
    global _timer
    if _timer is not None:
        return
    _timer = QtCore.QTimer(Mdi.keep(Gui.getMainWindow()))
    _timer.timeout.connect(_look)
    _timer.start(500)
