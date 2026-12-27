# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraModel/InfraDocumentObserver.py
#
# InfraDocumentObserver - FreeCAD document lifecycle observer.
#
# Responsibilities:
#   - Creates InfraModel when a document is opened/created
#   - Removes InfraModel when a document is closed
#   - Activates correct alignment in ViewSyncBus when document changes
#
# Registered once in InfraWorkbench.Activated().

import FreeCAD as App


class InfraDocumentObserver:
    """
    Observes FreeCAD document lifecycle events.
    Keeps InfraModel registry in sync with open documents.
    """

    def slotCreatedDocument(self, doc):
        """New document created."""
        try:
            from InfraModel.InfraModel import InfraModel
            InfraModel.get_or_create(doc)
        except Exception as e:
            App.Console.PrintWarning(
                "[InfraDocumentObserver] slotCreatedDocument: %s\n" % str(e)
            )

    def slotDeletedDocument(self, doc):
        """Document closed/deleted."""
        try:
            from InfraModel.InfraModel import InfraModel
            InfraModel.remove(doc)
        except Exception as e:
            App.Console.PrintWarning(
                "[InfraDocumentObserver] slotDeletedDocument: %s\n" % str(e)
            )

    def slotActivateDocument(self, doc):
        """
        User switched to a different document.
        Update ViewSyncBus active alignment to first Route in new document.
        """
        try:
            from InfraModel.InfraModel import InfraModel
            from Views.ViewSyncBus import get_bus

            model  = InfraModel.get_or_create(doc)
            alignments = model.get_alignments()

            if alignments:
                get_bus().set_active_alignment(alignments[0])
                App.Console.PrintLog(
                    "[InfraDocumentObserver] Active alignment: %s\n"
                    % alignments[0].Label
                )

        except Exception as e:
            App.Console.PrintWarning(
                "[InfraDocumentObserver] slotActivateDocument: %s\n" % str(e)
            )

    def slotRelabelDocument(self, doc):
        """Document renamed - update registry key."""
        pass   # InfraModel uses doc.Name which doesn't change on relabel


# -------------------------------------------------------------------------
#  Registration helpers
# -------------------------------------------------------------------------

_observer_instance = None


def attach():
    """
    Attach InfraDocumentObserver to FreeCAD.
    Safe to call multiple times - only attaches once.
    """
    global _observer_instance
    if _observer_instance is None:
        _observer_instance = InfraDocumentObserver()
        App.addDocumentObserver(_observer_instance)
        App.Console.PrintLog(
            "[InfraDocumentObserver] Attached\n"
        )

        # Bootstrap: create InfraModel for all already-open documents
        for doc in App.listDocuments().values():
            from InfraModel.InfraModel import InfraModel
            InfraModel.get_or_create(doc)


def detach():
    """Detach observer when workbench is deactivated."""
    global _observer_instance
    if _observer_instance is not None:
        App.removeDocumentObserver(_observer_instance)
        _observer_instance = None
        App.Console.PrintLog(
            "[InfraDocumentObserver] Detached\n"
        )
