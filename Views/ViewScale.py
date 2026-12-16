# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/ViewScale.py
#
# The DRAWING (annotation) SCALE of a graphics view, CAD style.
#
#   "Scale 1:1000" is a property of the drawing, like the annotation scale in
#   AutoCAD. It is typed by the user, SAVED with the document and does NOT
#   change when the user zooms with the wheel: zooming only magnifies the
#   picture. The proportions between the horizontal and the vertical scale
#   therefore stay as declared, and so do the annotation factors (see
#   annotation_scale): a text or a mark has a fixed size on the sheet for the
#   declared scale, so it grows and shrinks with the drawing when zooming.
#
#   Typing a scale puts the view at TRUE size (1 mm of the screen = N mm of the
#   model at the monitor's real size), zoom 1.
#
# Scene units are METRES. ppm(N) = (dpi / 25.4) * 1000 / N pixels per metre at
# true size. With zoom z:
#   plan               kx = ky = z * ppm(N)
#   profile / section  kx = z * ppm(Nh);  ky = z * ppm(Nv) / e
#                      (scene y = -(elevation * e), e = the exaggeration)
#
# ScaleOverlay puts the fields in the LOWER LEFT corner of the view:
#   plan               "Scale 1:"
#   profile / section  "Horizontal scale 1:" above "Vertical scale 1:"

from InfraI18n import tr as _tr
import json

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt

PLAN_DEFAULT = 1000
OTHER_DEFAULT = 100

_MAX_SCALE = 10000000
META_KEY = "InfraScales"


def screen_dpi():
    """Dots per inch of the primary screen (sane fallback 96)."""
    try:
        scr = QtGui.QGuiApplication.primaryScreen()
        dpi = scr.physicalDotsPerInch()
        if not (40.0 <= dpi <= 400.0):
            dpi = scr.logicalDotsPerInch()
        if 40.0 <= dpi <= 400.0:
            return float(dpi)
    except Exception:
        pass
    return 96.0


def px_per_metre(scale_n):
    """Screen pixels for one metre of the model at true size, 1:scale_n."""
    return screen_dpi() / 25.4 * 1000.0 / float(scale_n)


def scale_of(px_per_m):
    """The N of 1:N for a given pixels-per-metre (inverse of px_per_metre)."""
    if px_per_m <= 1e-12:
        return float(_MAX_SCALE)
    return screen_dpi() / 25.4 * 1000.0 / px_per_m


# ---- persistence (in the document, like the user coordinate systems) --------

def load_saved(kind, doc=None):
    """Saved scales of a view kind ("plan" | "profile" | "section") as a list
    of ints ([N] or [Nh, Nv]), or None."""
    try:
        import FreeCAD as App
        doc = doc or App.ActiveDocument
        if doc is None:
            return None
        raw = doc.Meta.get(META_KEY, "")
        data = json.loads(raw) if raw else {}
        vals = data.get(kind)
        if isinstance(vals, list) and vals and all(
                isinstance(v, (int, float)) and v >= 1 for v in vals):
            return [int(v) for v in vals]
    except Exception:
        pass
    return None


def save_scales(kind, values, doc=None):
    try:
        import FreeCAD as App
        doc = doc or App.ActiveDocument
        if doc is None:
            return
        raw = doc.Meta.get(META_KEY, "")
        data = json.loads(raw) if raw else {}
        data[kind] = [int(v) for v in values]
        meta = dict(doc.Meta)
        meta[META_KEY] = json.dumps(data)
        doc.Meta = meta
    except Exception:
        pass


def _lock_icon(locked):
    """Padlock drawn with QPainter (the Icons folder has none)."""
    pm = QtGui.QPixmap(16, 16)
    pm.fill(Qt.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    col = QtGui.QColor("#c03030" if locked else "#555555")
    pen = QtGui.QPen(col, 1.6)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    if locked:
        p.drawArc(QtCore.QRectF(4.5, 1.5, 7, 8), 0, 180 * 16)
        p.drawLine(QtCore.QPointF(4.5, 5.5), QtCore.QPointF(4.5, 8))
        p.drawLine(QtCore.QPointF(11.5, 5.5), QtCore.QPointF(11.5, 8))
    else:
        p.drawArc(QtCore.QRectF(1.5, 0.5, 7, 8), 0, 180 * 16)
        p.drawLine(QtCore.QPointF(1.5, 4.5), QtCore.QPointF(1.5, 8))
    p.setBrush(QtGui.QBrush(col))
    p.drawRect(QtCore.QRectF(3, 8, 10, 6.5))
    p.end()
    return QtGui.QIcon(pm)


class ScaleField(QtWidgets.QFrame):
    """'<prefix>1:' and an input field; `changed(int)` when the user commits."""

    changed = QtCore.Signal(int)
    lock_toggled = QtCore.Signal(bool)

    def __init__(self, prefix, tooltip, parent=None):
        super().__init__(parent)
        self.setObjectName("scaleField")
        self.setStyleSheet(
            "QFrame#scaleField { background: rgba(255,255,255,215); "
            "border: 1px solid #aaa; border-radius: 3px; }"
            "QLabel { color: #333; font-size: 11px; } "
            "QLineEdit { border: 1px solid #bbb; background: white; "
            "font-size: 11px; max-width: 64px; }")
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(5, 2, 5, 2)
        row.setSpacing(3)
        self.label = QtWidgets.QLabel(prefix + "1:")
        row.addWidget(self.label)
        self.edit = QtWidgets.QLineEdit()
        self.edit.setValidator(QtGui.QIntValidator(1, _MAX_SCALE, self))
        self.edit.setToolTip(tooltip)
        self.edit.setFixedWidth(64)
        self.edit.editingFinished.connect(self._commit)
        row.addWidget(self.edit)
        self.lock = QtWidgets.QToolButton()
        self.lock.setCheckable(True)
        self.lock.setAutoRaise(True)
        self.lock.setFixedSize(20, 20)
        self.lock.setIcon(_lock_icon(False))
        self.lock.setToolTip(_tr("Lock the scale: zooming the view is disabled"))
        self.lock.toggled.connect(self.lock_toggled)
        row.addWidget(self.lock)
        self.setToolTip(tooltip)
        self._value = 0
        self.adjustSize()

    def value(self):
        return self._value

    def set_value(self, n):
        """Show `n` (does not emit)."""
        n = int(round(n))
        self._value = n
        if not self.edit.hasFocus():
            self.edit.setText(str(n))

    def _commit(self):
        try:
            n = int(self.edit.text())
        except ValueError:
            self.edit.setText(str(self._value))
            return
        if n < 1:
            self.edit.setText(str(self._value))
            return
        if n != self._value:
            self._value = n
            self.changed.emit(n)
        else:
            self.edit.setText(str(n))


class ScaleOverlay(QtCore.QObject):
    """The drawing scale of a QGraphicsView and the fields that show it.

    kind          "plan" (one scale) | "profile" | "section" (horizontal +
                  vertical)
    exaggeration  callable: the scene's y factor e (1 for the plan)
    """

    # emitted after the DECLARED scales changed (typed, loaded)
    scale_changed = QtCore.Signal()

    def __init__(self, view, mode="profile", exaggeration=None, parent=None):
        super().__init__(parent or view)
        self._view = view
        self._kind = mode
        self._mode = mode
        self._plan = (mode == "plan")
        self._exag = exaggeration or (lambda: 1.0)
        vp = view.viewport()
        if self._plan:
            self.h = ScaleField(_tr("Scale "), _tr("Drawing scale of the plan. Zooming "
                                "with the wheel does not change it."), vp)
            self.v = None
            self._n = [PLAN_DEFAULT]
        else:
            self.h = ScaleField(_tr("Horizontal scale "), _tr("Horizontal scale 1:N. "
                                "Zooming with the wheel does not change it."), vp)
            self.v = ScaleField(_tr("Vertical scale "), _tr("Vertical scale 1:N. "
                                "Zooming with the wheel does not change it."), vp)
            self.v.changed.connect(self.set_v)
            self._n = [OTHER_DEFAULT, OTHER_DEFAULT]
        self.h.changed.connect(self.set_h)
        self.locked = False
        self.h.lock_toggled.connect(self.set_locked)
        if self.v is not None:
            self.v.lock_toggled.connect(self.set_locked)
        saved = load_saved(mode)
        if saved and len(saved) == len(self._n):
            self._n = saved
        vp.installEventFilter(self)
        # scrolling moves the children of the viewport: put the fields back
        view.horizontalScrollBar().valueChanged.connect(self._place)
        view.verticalScrollBar().valueChanged.connect(self._place)
        self._show_values()
        self._place()

    def set_locked(self, on):
        """Lock: no wheel zoom, no Fit all zoom, the fields are read only."""
        on = bool(on)
        self.locked = on
        for f in (self.h, self.v):
            if f is None:
                continue
            f.lock.blockSignals(True)
            f.lock.setChecked(on)
            f.lock.setIcon(_lock_icon(on))
            f.lock.blockSignals(False)
            f.edit.setReadOnly(on)
        self.h.adjustSize()
        if self.v is not None:
            self.v.adjustSize()
        self._place()

    def wheel_zoom(self, view, factor):
        """Wheel zoom of the owning view, unless the scale is locked."""
        if self.locked:
            return False
        view.scale(factor, factor)
        return True

    # -- the declared scales --------------------------------------------------
    def declared(self):
        """(Nh, Nv); the plan has the same number twice."""
        if self._plan:
            return float(self._n[0]), float(self._n[0])
        return float(self._n[0]), float(self._n[1])

    def _show_values(self):
        self.h.set_value(self._n[0])
        if self.v is not None:
            self.v.set_value(self._n[1])

    # compatibility: the declared scales, whatever the zoom is
    def current_h(self):
        return self.declared()[0]

    def current_v(self):
        return self.declared()[1]

    def sync(self):
        self._show_values()

    def annotation_scale(self):
        """(sx, sy): the item scale that makes an annotation of 1 px at
        true size z times that at zoom z (sy includes the exaggeration)."""
        nh, nv = self.declared()
        e = max(float(self._exag()), 1e-9)
        return 1.0 / px_per_metre(nh), e / px_per_metre(nv)

    def zoom(self):
        """The zoom factor of the view relative to true size."""
        nh, _nv = self.declared()
        return abs(self._view.transform().m11()) / px_per_metre(nh)

    # -- layout ---------------------------------------------------------------
    def _place(self, *_):
        vp = self._view.viewport()
        x, bottom = 8, 8
        if self._plan:
            self.h.move(x, vp.height() - self.h.height() - bottom)
        else:
            self.v.move(x, vp.height() - self.v.height() - bottom)
            self.h.move(x, self.v.y() - self.h.height() - 4)
        self.h.raise_()
        if self.v is not None:
            self.v.raise_()

    def eventFilter(self, obj, event):
        t = event.type()
        if t == QtCore.QEvent.Resize or t == QtCore.QEvent.Paint:
            self._place()
        return False

    # -- setting the view -----------------------------------------------------
    def _centre_scene(self):
        vp = self._view.viewport()
        return self._view.mapToScene(vp.rect().center())

    def _set_transform(self, zoom, centre=None):
        """Put the view at `zoom` (1 = true size) for the declared scales."""
        nh, nv = self.declared()
        e = max(float(self._exag()), 1e-9)
        kx = zoom * px_per_metre(nh)
        ky = kx if self._plan else zoom * px_per_metre(nv) / e
        if centre is None:
            centre = self._centre_scene()
        t = QtGui.QTransform()
        t.scale(kx, ky)
        self._view.setTransform(t)
        self._view.centerOn(centre)

    def _declared_changed(self):
        save_scales(self._kind, self._n)
        self.scale_changed.emit()

    def set_h(self, n):
        """Typed: declare the horizontal (or the only) scale, true size."""
        if n < 1:
            return
        self._n[0] = int(n)
        self._show_values()
        self._set_transform(1.0)
        self._declared_changed()

    def set_v(self, n):
        if n < 1 or self._plan:
            return
        self._n[1] = int(n)
        self._show_values()
        self._set_transform(1.0)
        self._declared_changed()

    apply_h = set_h
    apply_v = set_v

    def apply_defaults(self, h=None, v=None, centre=None):
        """First time: the saved scales (else plan 1:1000, others 1:100 /
        1:100) at true size, centred on `centre`."""
        if h:
            self._n[0] = int(h)
        if v and not self._plan:
            self._n[1] = int(v)
        self._show_values()
        view = self._view
        if centre is None:
            rect = view.scene().itemsBoundingRect() if view.scene() else QtCore.QRectF()
            centre = rect.center() if not rect.isNull() else self._centre_scene()
        self._set_transform(1.0, centre)
        self._declared_changed()

    def keep_proportions(self):
        """After the exaggeration changed: restore the transform of the
        declared scales, keeping the zoom."""
        z = self.zoom()
        self._set_transform(z if z > 1e-9 else 1.0)

    def fit_rect(self, rect, margin=0.0):
        """Zoom (only zoom: the declared scales stay) so that `rect` fills
        the view with the proportions of the declared scales."""
        if self.locked:                      # no zoom: only bring it to the centre
            self._view.centerOn(rect.center())
            return
        nh, nv = self.declared()
        e = max(float(self._exag()), 1e-9)
        vp = self._view.viewport()
        w, h = max(vp.width(), 1), max(vp.height(), 1)
        px_x = px_per_metre(nh)
        px_y = px_x if self._plan else px_per_metre(nv) / e
        rw = max(rect.width(), 1e-6) * (1.0 + margin)
        rh = max(rect.height(), 1e-6) * (1.0 + margin)
        z = min(w / (rw * px_x), h / (rh * px_y))
        self._set_transform(z, rect.center())
