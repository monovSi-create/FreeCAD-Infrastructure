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


class LengthSpin(NumberSpin):
    """A length input that follows the document's unit system.

    The program side always talks METRES (value() / setValue() / setRange()),
    the box shows and takes the document's unit (m or ft, see InfraUnits).
    NOTE: the valueChanged signal carries the DISPLAYED number; read value()
    (metres) in the slot instead of using the signal argument."""

    def __init__(self, parent=None):
        super().__init__(parent)
        import InfraUnits as U
        self._k = U.length_factor()
        self._unit = U.length_unit()
        super().setSuffix(" " + self._unit)

    # program side: metres
    def setRange(self, lo, hi):
        super().setRange(lo * self._k, hi * self._k)

    def setValue(self, v):
        super().setValue(v * self._k)

    def value(self):
        return super().value() / self._k

    def setSingleStep(self, v):
        super().setSingleStep(v * self._k)

    def setSuffix(self, text):
        # callers pass " m": the unit of the document replaces it
        if text.strip() in ("m", "ft"):
            super().setSuffix(" " + self._unit)
        else:
            super().setSuffix(text)
