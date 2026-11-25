# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/Widgets.py
#
# Small shared widgets.

from PySide2 import QtWidgets, QtCore


class NumberSpin(QtWidgets.QDoubleSpinBox):
    """QDoubleSpinBox that takes both '.' and ',' as the decimal mark.

    The stock box follows the system locale: with a Russian locale typing
    "124.569" silently loses the fraction (or the dot), which turned station
    entries like 352.075 into something else. Here the locale is fixed to C
    and a comma typed by the user is turned into a dot."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setLocale(QtCore.QLocale(QtCore.QLocale.C))

    def validate(self, text, pos):
        return super().validate(text.replace(",", "."), pos)

    def valueFromText(self, text):
        return super().valueFromText(text.replace(",", "."))

    def fixup(self, text):
        return super().fixup(text.replace(",", "."))
