# -*- coding: utf-8 -*-
# Infrastructure Workbench - CrossSection/CrossSectionCommands.py
#
# Commands for creating CrossSection objects:
#
#   Infra_AddCrossSection          - add single section at clicked station
#   Infra_AddCrossSectionSeries    - add multiple sections at regular interval

from InfraI18n import tr as _tr
import os
import FreeCAD as App
import FreeCADGui as Gui
from InfraAlignment.InfraAlignmentFeature import is_alignment


# -------------------------------------------------------------------------
#  Command 1: Add single cross section
# -------------------------------------------------------------------------

class Cmd_AddCrossSection:
    """
    Add a single CrossSection to the selected InfraAlignment.
    User picks station and angle in a dialog.
    """

    def GetResources(self):
        return {
            "Pixmap":   os.path.join(_icons_dir(), "add_cross_section.svg"),
            "MenuText": _tr("Add Cross Section"),
            "ToolTip":  _tr("Add a cross section to the selected alignment.\n"
                        "Select an InfraAlignment first."),
            "Accel":    "C, S",
        }

    def IsActive(self):
        """Active when an InfraAlignment is selected."""
        return _get_selected_alignment() is not None

    def Activated(self):
        alignment = _get_selected_alignment()
        if alignment is None:
            App.Console.PrintWarning(
                "[CrossSection] Select an InfraAlignment first.\n"
            )
            return

        from Views.SectionDialogs import AddSectionDialog
        dlg = AddSectionDialog(alignment, Gui.getMainWindow())
        _OPEN_DIALOGS.append(dlg)
        dlg.finished.connect(lambda _=0, d=dlg: _OPEN_DIALOGS.remove(d) if d in _OPEN_DIALOGS else None)
        dlg.show()


_OPEN_DIALOGS = []      # non-modal dialogs must be kept alive


# -------------------------------------------------------------------------
#  Command 2: Add series of cross sections
# -------------------------------------------------------------------------

class Cmd_AddCrossSectionSeries:
    """
    Add multiple CrossSections at regular interval along the alignment.
    User picks start station, end station, interval and angle.
    """

    def GetResources(self):
        return {
            "Pixmap":   os.path.join(_icons_dir(), "add_cross_section_series.svg"),
            "MenuText": _tr("Add Section Series"),
            "ToolTip":  _tr("Add multiple cross sections at regular interval.\n"
                        "Select an InfraAlignment first."),
            "Accel":    "C, R",
        }

    def IsActive(self):
        return _get_selected_alignment() is not None

    def Activated(self):
        alignment = _get_selected_alignment()
        if alignment is None:
            App.Console.PrintWarning(
                "[CrossSection] Select an InfraAlignment first.\n"
            )
            return

        total_len = float(alignment.TotalLength)
        params = _ask_series_params(total_len)
        if params is None:
            return

        start, end, interval, angle = params

        if interval <= 0:
            App.Console.PrintWarning("[CrossSection] Interval must be > 0.\n")
            return

        from CrossSection.CrossSectionFeature import make_cross_section
        from CrossSection.CrossSectionViewProvider import attach_view_provider

        count   = 0
        station = start

        while station <= end + 1e-6:
            cs = make_cross_section(
                parent_alignment=alignment,
                station=round(station, 4),
                angle=angle,
                name="CrossSection"
            )
            attach_view_provider(cs)
            station += interval
            count   += 1

        App.ActiveDocument.recompute()

        App.Console.PrintMessage(
            "[CrossSection] Added %d sections from %.2f to %.2f "
            "every %.2f m, angle=%.1f\n"
            % (count, start, end, interval, angle)
        )


# -------------------------------------------------------------------------
#  Registration
# -------------------------------------------------------------------------

def register_commands():
    """Register all CrossSection commands. Called from InitGui.py."""
    Gui.addCommand("Infra_AddCrossSection",       Cmd_AddCrossSection())
    Gui.addCommand("Infra_AddCrossSectionSeries", Cmd_AddCrossSectionSeries())
    App.Console.PrintLog("[CrossSection] Commands registered\n")


# -------------------------------------------------------------------------
#  Private helpers
# -------------------------------------------------------------------------

def _icons_dir():
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "Icons"
    )

def _get_selected_alignment():
    """Return first selected InfraAlignment object or None."""
    for obj in Gui.Selection.getSelection():
        if is_alignment(obj):
            return obj
    return None

def _ask_section_params(alignment):
    """
    Dialog: pick station and angle for a single section.
    Returns (station, angle) or None if cancelled.
    """
    from PySide2 import QtWidgets
    from CoordinateManager.CoordinateManager import CoordinateManager

    total_len = float(alignment.TotalLength)
    cm = CoordinateManager(alignment)

    dialog = QtWidgets.QDialog(Gui.getMainWindow())
    dialog.setWindowTitle(_tr("Add Cross Section"))
    dialog.setMinimumWidth(320)

    layout = QtWidgets.QFormLayout(dialog)

    # Station
    spin_station = QtWidgets.QDoubleSpinBox()
    spin_station.setRange(0.0, total_len)
    spin_station.setDecimals(2)
    spin_station.setSuffix(_tr(" m"))
    spin_station.setValue(0.0)
    layout.addRow(_tr("Station:"), spin_station)

    # Station label preview
    lbl_pk = QtWidgets.QLabel(cm.station_label(0.0))
    layout.addRow("", lbl_pk)

    def on_station_changed(val):
        try:
            lbl_pk.setText(cm.station_label(val))
        except Exception:
            pass

    spin_station.valueChanged.connect(on_station_changed)

    # Angle
    spin_angle = QtWidgets.QDoubleSpinBox()
    spin_angle.setRange(-89.9, 89.9)
    spin_angle.setDecimals(1)
    spin_angle.setSuffix(_tr(" deg"))
    spin_angle.setValue(0.0)
    layout.addRow(_tr("Angle from perpendicular:"), spin_angle)

    # Alignment info
    info = QtWidgets.QLabel(_tr("Alignment length: %.2f m") % total_len)
    info.setStyleSheet("color: gray; font-size: 11px;")
    layout.addRow(info)

    buttons = QtWidgets.QDialogButtonBox(
        QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addRow(buttons)

    if dialog.exec_() == QtWidgets.QDialog.Accepted:
        return (spin_station.value(), spin_angle.value())
    return None

def _ask_series_params(total_len):
    """
    Dialog: pick start, end, interval, angle for section series.
    Returns (start, end, interval, angle) or None if cancelled.
    """
    from PySide2 import QtWidgets

    dialog = QtWidgets.QDialog(Gui.getMainWindow())
    dialog.setWindowTitle(_tr("Add Section Series"))
    dialog.setMinimumWidth(320)

    layout = QtWidgets.QFormLayout(dialog)

    spin_start = QtWidgets.QDoubleSpinBox()
    spin_start.setRange(0.0, total_len)
    spin_start.setDecimals(2)
    spin_start.setSuffix(_tr(" m"))
    spin_start.setValue(0.0)
    layout.addRow(_tr("Start station:"), spin_start)

    spin_end = QtWidgets.QDoubleSpinBox()
    spin_end.setRange(0.0, total_len)
    spin_end.setDecimals(2)
    spin_end.setSuffix(_tr(" m"))
    spin_end.setValue(total_len)
    layout.addRow(_tr("End station:"), spin_end)

    spin_interval = QtWidgets.QDoubleSpinBox()
    spin_interval.setRange(0.1, 9999.0)
    spin_interval.setDecimals(1)
    spin_interval.setSuffix(_tr(" m"))
    spin_interval.setValue(10.0)
    layout.addRow(_tr("Interval:"), spin_interval)

    spin_angle = QtWidgets.QDoubleSpinBox()
    spin_angle.setRange(-89.9, 89.9)
    spin_angle.setDecimals(1)
    spin_angle.setSuffix(_tr(" deg"))
    spin_angle.setValue(0.0)
    layout.addRow(_tr("Angle from perpendicular:"), spin_angle)

    # Count preview
    lbl_count = QtWidgets.QLabel()
    layout.addRow(_tr("Sections count:"), lbl_count)

    def update_count():
        try:
            s  = spin_start.value()
            e  = spin_end.value()
            iv = spin_interval.value()
            if iv > 0 and e >= s:
                import math
                n = int(math.floor((e - s) / iv)) + 1
                lbl_count.setText(str(n))
            else:
                lbl_count.setText("-")
        except Exception:
            pass

    spin_start.valueChanged.connect(update_count)
    spin_end.valueChanged.connect(update_count)
    spin_interval.valueChanged.connect(update_count)
    update_count()

    buttons = QtWidgets.QDialogButtonBox(
        QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addRow(buttons)

    if dialog.exec_() == QtWidgets.QDialog.Accepted:
        return (
            spin_start.value(),
            spin_end.value(),
            spin_interval.value(),
            spin_angle.value()
        )
    return None
