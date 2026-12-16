# -*- coding: utf-8 -*-
# Interface languages: dictionaries, the translating combo box, node tooltips.
import ast
import glob
import io
import json
import os
import re
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("INFRA_LANG", None)
ROOT = r"C:\FreeCAD_Mod\infrastructure"
sys.path.insert(0, ROOT)

import InfraI18n as I

failures = []


def check(ok, what):
    print("  %s  %s" % ("ok  " if ok else "FAIL", what))
    if not ok:
        failures.append(what)


print("[1] language and tr()")
check(I.language() == "en" and I.tr("Alignment") == "Alignment", "headless runs are English")
I.set_language("ru")
ru = I.table()
check(len(ru) > 1200, "the Russian dictionary loads (%d entries)" % len(ru))
check(I.tr("Alignment") != "Alignment", "a known string is translated")
check(I.tr("no such string") == "no such string", "an unknown string stays English")

print("[2] placeholders of every translation match the original")
PH = re.compile(r"%[-+0-9.]*[sdfgr]")
bad = [k for k, v in ru.items() if PH.findall(k.replace("%%", "")) != PH.findall(v.replace("%%", ""))]
check(not bad, "%%s / %%d / %%f order %s" % bad[:5])

bad = [k for k, v in ru.items()
       if (len(k) - len(k.lstrip(" ")), len(k) - len(k.rstrip(" ")))
       != (len(v) - len(v.lstrip(" ")), len(v) - len(v.rstrip(" ")))]
check(not bad, "leading / trailing spaces are kept (labels are glued to other text) %s" % bad[:5])

print("[3] every literal passed to _tr() has a translation")
missing = []
for f in glob.glob(os.path.join(ROOT, "**", "*.py"), recursive=True):
    rel = os.path.relpath(f, ROOT)
    if rel.startswith(("tests", "stubs", ".claude")):
        continue
    for n in ast.walk(ast.parse(io.open(f, encoding="utf-8-sig").read())):
        if (isinstance(n, ast.Call) and getattr(n.func, "id", None) == "_tr" and n.args
                and isinstance(n.args[0], ast.Constant) and n.args[0].value not in ru):
            missing.append("%s:%d %r" % (rel, n.lineno, n.args[0].value))
check(not missing, "no untranslated _tr() strings %s" % missing[:10])

print("[4] node types and the Add menu")
from InfraSolids import Graph as G
missing = [v[0] for v in G.NODE_TYPES.values() if v[0] not in ru]
check(not missing, "every node title is translated %s" % missing)

print("[5] a combo box shows the translation and speaks English")
from PySide2 import QtWidgets
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
c = I.combo()
c.addItems(["Function", "Polyline"])
check(c.itemText(1) == ru["Polyline"], "the list shows the translation")
c.setCurrentText("Polyline")
check(c.currentIndex() == 1 and c.currentText() == "Polyline", "set / read by the English value")
check(c.findText("Function") == 0, "findText by the English value")
c.addItem("User name", 7)
c.setCurrentIndex(2)
check(c.currentText() == "User name" and c.itemData(2) == 7, "other items keep their text and data")
c.setEditable(True)
c.setEditText("typed")
check(c.currentText() == "typed", "typed text of an editable combo is returned as is")

print("[6] node tooltips in both languages")
from Views import NodeHelp as NH
for lang in I.LANGUAGES:
    I.set_language(lang)
    nodes = NH.data()["nodes"]
    missing = []
    for t_, spec in G.NODE_TYPES.items():
        if t_ != "group" and not nodes.get(t_, {}).get("text"):
            missing.append(t_)
        missing += ["%s.%s" % (t_, p[0]) for p in spec[1] if not NH.port_text(t_, p[0], False)]
        missing += ["%s.%s" % (t_, p[0]) for p in spec[2] if not NH.port_text(t_, p[0], True)]
    check(not missing, "%s: every node, input and output is described %s" % (lang, missing[:10]))
I.set_language("en")
check(NH.data()["labels"]["input"] == "Input", "English tooltips in the English interface")

print()
if failures:
    print("%d FAILED" % len(failures))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
