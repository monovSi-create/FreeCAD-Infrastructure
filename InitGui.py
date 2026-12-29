# -*- coding: utf-8 -*-
# Infrastructure Workbench - InitGui.py

import os
import sys
import FreeCAD as App
import FreeCADGui as Gui

# On a hard crash (access violation) write the Python stack of every thread to
# <user data>/infra_crash_trace.log: FreeCAD's own crash.log shows only the
# native libraries, not which Python line was running.  The file must stay open.
try:
    import faulthandler
    _FAULT_LOG = open(os.path.join(App.getUserAppDataDir(), "infra_crash_trace.log"),
                      "w", encoding="utf-8")
    faulthandler.enable(file=_FAULT_LOG, all_threads=True)
except Exception:
    pass

# Safe path detection - __file__ may not be defined in all FreeCAD load contexts
try:
    INFRA_PATH = os.path.dirname(os.path.abspath(__file__))
except NameError:
    # Fallback: search sys.path for our InitGui.py
    INFRA_PATH = None
    for p in sys.path:
        candidate = os.path.join(p, "InitGui.py")
        if os.path.exists(candidate):
            # Check it's ours by looking for InfraAlignment subfolder
            if os.path.exists(os.path.join(p, "InfraAlignment")):
                INFRA_PATH = p
                break
    if INFRA_PATH is None:
        # Last resort: look in standard Mod directories
        for mod_dir in [
            os.path.join(
                os.path.dirname(sys.executable), "..", "Mod", "infrastructure"
            ),
            r"C:\Program Files\FreeCAD 1.0\Mod\infrastructure",
            r"C:\Program Files\FreeCAD\Mod\infrastructure",
        ]:
            if os.path.exists(os.path.join(mod_dir, "InfraAlignment")):
                INFRA_PATH = os.path.abspath(mod_dir)
                break

if INFRA_PATH is None:
    App.Console.PrintError(
        "[Infrastructure] Could not determine addon path!\n"
    )
else:
    App.Console.PrintLog(
        "[Infrastructure] Path: %s\n" % INFRA_PATH
    )
    if INFRA_PATH not in sys.path:
        sys.path.insert(0, INFRA_PATH)
    Gui.addIconPath(os.path.join(INFRA_PATH, "Icons"))


class InfrastructureWorkbench(Gui.Workbench):
    MenuText = __import__("InfraI18n").tr("Infrastructure")
    ToolTip  = __import__("InfraI18n").tr("Workbench for linear infrastructure structures")
    Icon     = "infra_workbench.svg"

    def Initialize(self):
        from InfraI18n import tr as _tr
        from InfraAlignment.InfraAlignmentCommands import register_commands as reg_align
        from CrossSection.CrossSectionCommands import register_commands as reg_cs
        from Views.ViewCommands import (
            register_commands as reg_views,
            SINGLE_VIEW_COMMANDS,
            MENU_SINGLE, MENU_DOUBLE, MENU_TRIPLE, MENU_ALL,
        )
        from InfraProfile.ProfileCommands import register_commands as reg_profile

        reg_align()
        reg_cs()
        reg_views()
        reg_profile()
        from InfraSolids.SolidCommands import register_commands as reg_solids
        reg_solids()
        from InfraBlocks.BlockCommands import register_commands as reg_blocks, BLOCK_COMMANDS
        reg_blocks()
        from InfraParts.PartCommands import register_commands as reg_parts, PART_COMMANDS
        reg_parts()

        self.appendToolbar(_tr("Alignment"), [
            "Infra_CreateAlignment_Interactive",
            "Infra_CreateAlignment_FromSelection",
            "Infra_EditAlignment",
            "Infra_OffsetAlignment",
            "Infra_DetachAlignment",
        ])

        self.appendToolbar(_tr("Cross Sections"), [
            "Infra_AddCrossSection",
            "Infra_AddCrossSectionSeries",
        ])

        self.appendToolbar(_tr("Views"), SINGLE_VIEW_COMMANDS)
        
        self.appendToolbar(_tr("Profile"),["Infra_CreateProfile"])
        self.appendToolbar(_tr("Solids"), ["Infra_CreateBody",
                                      "Infra_OpenBody",
                                      "Infra_ExtrudeAlongProfile",
                                      "Infra_ArrayAlongPath"])
        self.appendToolbar(_tr("Templates"), ["Infra_NewSectionTemplate",
                                         "Infra_EditSectionTemplate",
                                         "Infra_SolidFromTemplate",
                                         "Infra_SetTargets",
                                         "Infra_DetachPieces",
                                         "Infra_RestorePieces"])
        self.appendToolbar(_tr("Blocks"), BLOCK_COMMANDS)
        self.appendToolbar(_tr("Parts"), PART_COMMANDS)

        self.appendMenu(_tr("Infrastructure"), [
            "Infra_CreateAlignment_Interactive",
            "Infra_CreateAlignment_FromSelection",
            "Infra_EditAlignment",
            "Infra_OffsetAlignment",
            "Infra_DetachAlignment",
            "Separator",
            "Infra_AddCrossSection",
            "Infra_AddCrossSectionSeries",
            "Separator",
            "Infra_CreateProfile",
            "Separator",
            "Infra_CreateBody",
            "Infra_OpenBody",
            "Infra_ExtrudeAlongProfile",
            "Infra_ArrayAlongPath",
            "Separator",
            "Infra_NewSectionTemplate",
            "Infra_EditSectionTemplate",
            "Infra_SolidFromTemplate",
            "Infra_SetTargets",
            "Infra_DetachPieces",
            "Infra_RestorePieces",
            "Separator",
        ] + BLOCK_COMMANDS + ["Infra_UpdateBlockInstance", "Separator"] + PART_COMMANDS)

        views_menu = [_tr("Infrastructure"), _tr("Views")]
        self.appendMenu(views_menu, MENU_SINGLE)
        self.appendMenu(views_menu, ["Separator"])
        self.appendMenu(views_menu, MENU_DOUBLE)
        self.appendMenu(views_menu, ["Separator"])
        self.appendMenu(views_menu, MENU_TRIPLE)
        self.appendMenu(views_menu, ["Separator"])
        self.appendMenu(views_menu, MENU_ALL)

        App.Console.PrintLog("[Infrastructure] Workbench initialized\n")

    def Activated(self):
        from Views.ViewSyncBus import ViewSyncBus
        ViewSyncBus.instance().attach_document_observer()

        from InfraModel import InfraDocumentObserver
        InfraDocumentObserver.attach()

        App.Console.PrintLog("[Infrastructure] Activated\n")

    def Deactivated(self):
        from Views.ViewSyncBus import ViewSyncBus
        ViewSyncBus.instance().detach_document_observer()

        from InfraModel import InfraDocumentObserver
        InfraDocumentObserver.detach()

        App.Console.PrintLog("[Infrastructure] Deactivated\n")

    def setupContextMenu(self, recipient, menu):
        try:
            selection = Gui.Selection.getSelection()
            if not selection and recipient is not None:
                selection = [recipient]

            if not selection:
                return

            self._block_context_menu(selection, menu)

            has_infra = any(
                hasattr(obj, "Proxy") and
                getattr(obj.Proxy, "PROXY_TYPE", "") in (
                    "InfraAlignmentFeature",
                    "CrossSectionFeature",
                    "ProfileFeature"
                )
                for obj in selection
            )

            if not has_infra:
                return

            menu.addSeparator()
            infra_menu = menu.addMenu(__import__("InfraI18n").tr("Infrastructure"))

            from ContextMenu.InfraContextMenu import build_context_menu
            build_context_menu(infra_menu, selection)

        except Exception as e:
            App.Console.PrintError(
                "[Infrastructure] Context menu error: %s\n" % str(e)
            )

    def _block_context_menu(self, selection, menu):
        """Block entries for any solid: Make block / Insert block. Instances
        have their own menu (BlockViewProvider.setupContextMenu)."""
        try:
            from InfraBlocks import Blocks as B
            obj = selection[0]
            if len(selection) != 1 or not hasattr(obj, "Shape") or B.is_instance(obj):
                return
            if not hasattr(menu, "addAction"):
                return
            menu.addSeparator()
            if B.is_block(obj):
                menu.addAction(__import__("InfraI18n").tr("Insert block..."),
                               lambda: Gui.runCommand("Infra_InsertBlock"))
                menu.addAction(__import__("InfraI18n").tr("Block definition..."),
                               lambda: Gui.runCommand("Infra_MakeBlock"))
            else:
                menu.addAction(__import__("InfraI18n").tr("Make block..."),
                               lambda: Gui.runCommand("Infra_MakeBlock"))
        except Exception as e:
            App.Console.PrintError("[Infrastructure] block menu: %s\n" % e)

    def GetClassName(self):
        return "Gui::PythonWorkbench"


Gui.addWorkbench(InfrastructureWorkbench())

# "Infrastructure project" card on the Start page
try:
    __import__("InfraStart").install()
except Exception as e:
    App.Console.PrintError("[Infrastructure] Start page card: %s\n" % e)


class GeologyWorkbench(Gui.Workbench):
    """Geological model: boreholes, soil layers, sections and layer solids.
    Separate from the Infrastructure workbench but in the same document, so
    the solids can be cut by the sections and bodies of the infrastructure."""
    MenuText = __import__("InfraI18n").tr("Geology")
    ToolTip  = __import__("InfraI18n").tr("Geological model: boreholes, soil layers, editable sections, solids")
    Icon     = "geology_workbench.svg"

    _CMDS = [
        "Geo_NewModel",
        "Geo_EditBoreholes",
        "Geo_Build",
        "Separator",
        "Geo_NewSections",
        "Geo_SectionAlongAxis",
        "Geo_OpenSection",
        "Separator",
        "Geo_Export",
    ]

    def Initialize(self):
        from InfraI18n import tr as _tr
        from InfraGeology.GeologyCommands import register_commands
        register_commands()
        self.appendToolbar(_tr("Geology"), [c for c in self._CMDS if c != "Separator"])
        self.appendMenu(_tr("Geology"), self._CMDS)

    def Activated(self):
        pass

    def Deactivated(self):
        pass

    def GetClassName(self):
        return "Gui::PythonWorkbench"


Gui.addWorkbench(GeologyWorkbench())

# diagnostics: log deletions of alignments / profiles (InfraModel/DeletionLog.py)
try:
    from InfraModel import DeletionLog as _DeletionLog
    _DeletionLog.attach()
except Exception as _e:
    App.Console.PrintWarning("[Infrastructure] deletion log: %s\n" % _e)
