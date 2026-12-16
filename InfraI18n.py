# -*- coding: utf-8 -*-
# Interface language of the Infrastructure and Geology workbenches.
#
# English is the source language: every visible string is written in English in
# the code and wrapped in tr(); the other languages live in i18n/<code>.json as
# {english: translation}. A string without an entry is shown in English.
#
# The language follows the language of FreeCAD and is read once per session
# (menus and toolbars are built once), so a change needs a restart. Headless
# runs (freecadcmd, the smoke tests) are English. The environment variable
# INFRA_LANG overrides both.
#
# Combo boxes: their texts are often VALUES ("Solid", "Line") that are compared
# and written into properties. Use combo() instead of QComboBox(): it SHOWS the
# translation while currentText / setCurrentText / findText keep speaking
# English. A slot of activated[str] / currentTextChanged receives the shown
# text - read combo.currentText() there instead.

import io
import json
import os

LANGUAGES = ("en", "ru")

_lang = None
_table = None
_combo_class = None


def _detect():
    forced = os.environ.get("INFRA_LANG", "").strip().lower()
    if forced in LANGUAGES:
        return forced
    try:
        import FreeCAD
        if not FreeCAD.GuiUp:
            return "en"
        import FreeCADGui
        name = str(FreeCADGui.getLocale()).lower()
    except Exception:
        return "en"
    return "ru" if name.startswith(("ru", "russian")) else "en"


def language():
    global _lang
    if _lang is None:
        _lang = _detect()
    return _lang


def set_language(code):
    """For tests: switch the language of everything built from now on."""
    global _lang, _table
    _lang, _table = code, None


def table():
    global _table
    if _table is None:
        _table = {}
        if language() != "en":
            path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "i18n",
                                "%s.json" % language())
            try:
                with io.open(path, encoding="utf-8") as f:
                    _table = json.load(f)
            except (IOError, ValueError):
                _table = {}
    return _table


def tr(text):
    return table().get(text, text)


def combo(*args):
    """A QComboBox that shows translations and speaks English values."""
    global _combo_class
    if _combo_class is None:
        from PySide2 import QtCore, QtWidgets
        role = QtCore.Qt.UserRole + 77

        class Combo(QtWidgets.QComboBox):
            def addItem(self, *a):
                k = 0 if a and isinstance(a[0], str) else 1
                if len(a) <= k or not isinstance(a[k], str):
                    return QtWidgets.QComboBox.addItem(self, *a)
                value = a[k]
                QtWidgets.QComboBox.addItem(self, *(a[:k] + (tr(value),) + a[k + 1:]))
                self.setItemData(self.count() - 1, value, role)

            def addItems(self, texts):
                for t in texts:
                    self.addItem(t)

            def currentText(self):
                shown = QtWidgets.QComboBox.currentText(self)
                value = self.itemData(self.currentIndex(), role)
                if value is not None and shown == tr(value):
                    return value
                return shown

            def findText(self, text, *flags):
                for i in range(self.count()):
                    if self.itemData(i, role) == text:
                        return i
                return QtWidgets.QComboBox.findText(self, text, *flags)

            def setCurrentText(self, text):
                i = self.findText(text)
                if i >= 0:
                    self.setCurrentIndex(i)
                else:
                    QtWidgets.QComboBox.setCurrentText(self, text)

        _combo_class = Combo
    return _combo_class(*args)
