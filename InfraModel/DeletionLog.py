# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraModel/DeletionLog.py
#
# Diagnostics: an always-on document observer that records every deletion of
# an alignment or a profile (Report view + <user data>/infra_events.log with
# the Python stack), so it can be told later whether the user, an undo or a
# piece of code removed it. Closing a document is not logged.

import os
import time
import traceback

import FreeCAD as App

WATCHED = ("InfraAlignmentFeature", "ProfileFeature")
_observer = None


def _log_path():
    return os.path.join(App.getUserAppDataDir(), "infra_events.log")


def _write(text):
    try:
        with open(_log_path(), "a", encoding="utf-8") as f:
            f.write(text)
    except Exception:
        pass


class _Observer:
    def slotDeletedObject(self, obj):
        try:
            doc = obj.Document
            if doc is None or getattr(doc, "Restoring", False):
                return
            t = getattr(getattr(obj, "Proxy", None), "PROXY_TYPE", "")
            if t not in WATCHED:
                return
            undoing = bool(getattr(doc, "Undoing", False))
            stack = "".join(traceback.format_stack()[:-1])
            msg = "[%s] %s %s '%s' (%s) deleted from %s%s\n" % (
                time.strftime("%Y-%m-%d %H:%M:%S"), t, obj.Name, obj.Label,
                "undo" if undoing else "delete", doc.Label,
                "" if stack.strip() else " - no Python caller (GUI / C++)")
            App.Console.PrintWarning("[Infra] " + msg[msg.index("]") + 2:])
            _write(msg + (stack if stack.strip() else "") + "\n")
        except Exception:
            pass


def attach():
    global _observer
    if _observer is None:
        _observer = _Observer()
        App.addDocumentObserver(_observer)
