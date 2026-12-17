# -*- coding: utf-8 -*-
# Infrastructure Workbench - CrossSection/CrossSectionViewProvider.py
#
# ViewProvider for CrossSection objects.
# Displays a semi-transparent cutting plane in 3D view.

from InfraI18n import tr as _tr
import os
import FreeCAD as App
import FreeCADGui as Gui


# Visual style
PLANE_COLOR      = (0.2, 0.6, 1.0)   # light blue
PLANE_OPACITY    = 0.35               # semi-transparent
PLANE_LINE_COLOR = (0.0, 0.4, 0.9)
PLANE_LINE_WIDTH = 1.5


class CrossSectionViewProvider:
    """
    ViewProvider for CrossSection.
    Shows semi-transparent cut plane in 3D view.
    Color changes when section is selected.
    """

    def __init__(self, vobj):
        vobj.Proxy = self
        self._apply_visual(vobj)

    # -------------------------------------------------------------------------

    def attach(self, vobj):
        self.Object = vobj.Object

    def getDisplayModes(self, vobj):
        return ["Flat Lines", "Shaded", "Wireframe"]

    def getDefaultDisplayMode(self):
        return "Shaded"

    def updateData(self, obj, prop):
        pass

    def onChanged(self, vobj, prop):
        pass

    def getIcon(self):
        icons_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "Icons"
        )
        icon_path = os.path.join(icons_dir, "cross_section.svg")
        if os.path.exists(icon_path):
            return icon_path
        return ""

    def setEdit(self, vobj, mode=0):
        """Double-click: open section properties panel."""
        _open_section_panel(vobj.Object)
        return True

    def unsetEdit(self, vobj, mode=0):
        Gui.Control.closeDialog()
        return False

    def doubleClicked(self, vobj):
        _open_section_panel(vobj.Object)
        return True

    def setupContextMenu(self, vobj, menu):
        try:
            from ContextMenu.InfraContextMenu import build_context_menu
            import FreeCADGui as Gui
            selection = Gui.Selection.getSelection()
            if not selection:
                selection = [vobj.Object]
            build_context_menu(menu, selection)
        except Exception as e:
            import FreeCAD as App
            App.Console.PrintError(
                "[CrossSection] Context menu error: %s" % str(e)
            )
        return True

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None

    # -------------------------------------------------------------------------

    def _apply_visual(self, vobj):
        try:
            vobj.ShapeColor   = PLANE_COLOR
            vobj.Transparency = int(PLANE_OPACITY * 100)
            vobj.LineColor    = PLANE_LINE_COLOR
            vobj.LineWidth    = PLANE_LINE_WIDTH
        except Exception as e:
            App.Console.PrintWarning(
                "[CrossSection] ViewProvider._apply_visual: %s\n" % str(e)
            )


# -------------------------------------------------------------------------
#  UI helpers
# -------------------------------------------------------------------------

def _open_section_panel(obj):
    """Open a simple dialog to edit section station and angle."""
    from PySide2 import QtWidgets

    dialog = QtWidgets.QDialog(Gui.getMainWindow())
    dialog.setWindowTitle(_tr("Cross Section - %s") % obj.Label)
    dialog.setMinimumWidth(300)

    layout = QtWidgets.QFormLayout(dialog)

    # Station input
    spin_station = QtWidgets.QDoubleSpinBox()
    spin_station.setRange(0.0, 999999.0)
    spin_station.setDecimals(2)
    spin_station.setSuffix(_tr(" m"))
    spin_station.setValue(float(obj.Station))
    layout.addRow(_tr("Station:"), spin_station)

    # Angle input
    spin_angle = QtWidgets.QDoubleSpinBox()
    spin_angle.setRange(-89.9, 89.9)
    spin_angle.setDecimals(1)
    spin_angle.setSuffix(_tr(" deg"))
    spin_angle.setValue(float(obj.Angle))
    layout.addRow(_tr("Angle from perpendicular:"), spin_angle)

    # HalfWidth
    spin_width = QtWidgets.QDoubleSpinBox()
    spin_width.setRange(1.0, 9999.0)
    spin_width.setDecimals(1)
    spin_width.setSuffix(_tr(" m"))
    spin_width.setValue(float(obj.HalfWidth))
    layout.addRow(_tr("Half-width:"), spin_width)

    # HalfHeight
    spin_height = QtWidgets.QDoubleSpinBox()
    spin_height.setRange(1.0, 9999.0)
    spin_height.setDecimals(1)
    spin_height.setSuffix(_tr(" m"))
    spin_height.setValue(float(obj.HalfHeight))
    layout.addRow(_tr("Half-height:"), spin_height)

    # Station label (read-only)
    label_station = QtWidgets.QLabel(obj.StationLabel)
    layout.addRow(_tr("Label:"), label_station)

    # Update label preview as station changes
    def on_station_changed(val):
        parent = obj.ParentAlignment
        if parent and len(parent.Points) >= 2:
            from CoordinateManager.CoordinateManager import CoordinateManager
            try:
                cm = CoordinateManager(parent)
                label_station.setText(cm.station_label(val))
            except Exception:
                pass

    spin_station.valueChanged.connect(on_station_changed)

    # Buttons
    buttons = QtWidgets.QDialogButtonBox(
        QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addRow(buttons)

    if dialog.exec_() == QtWidgets.QDialog.Accepted:
        obj.Station    = spin_station.value()
        obj.Angle      = spin_angle.value()
        obj.HalfWidth  = spin_width.value()
        obj.HalfHeight = spin_height.value()
        App.ActiveDocument.recompute()


def _cmd_open_section_view(obj):
    """Placeholder: open SectionView panel for this section. v0.2"""
    App.Console.PrintMessage(
        "[CrossSection] Open Section View for '%s' - planned for v0.2\n"
        % obj.Label
    )


def _cmd_edit_station(obj):
    """Quick station edit without full dialog."""
    from PySide2 import QtWidgets

    current = float(obj.Station)
    val, ok = QtWidgets.QInputDialog.getDouble(
        Gui.getMainWindow(),
        _tr("Edit Station"),
        _tr("Station (meters):"),
        current, 0.0, 999999.0, 2
    )
    if ok:
        obj.Station = val
        App.ActiveDocument.recompute()


# -------------------------------------------------------------------------
#  Attach helper
# -------------------------------------------------------------------------

def attach_view_provider(obj):
    """
    Attach CrossSectionViewProvider to a CrossSection object.
    Call after make_cross_section().

    Example:
        cs = make_cross_section(alignment_obj, station=150.0)
        attach_view_provider(cs)
    """
    if obj.ViewObject:
        CrossSectionViewProvider(obj.ViewObject)
