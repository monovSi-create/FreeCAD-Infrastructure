# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/Annotative.py
#
# Annotative texts. A text item that used to keep its pixel size at any zoom
# (ItemIgnoresTransformations) is given the scale of the view's DECLARED
# drawing scale instead: its size on the sheet is fixed for 1:N, so it grows
# and shrinks together with the drawing when the user zooms, and changes only
# when the user types another scale (see ViewScale.ScaleOverlay.annotation_scale).

from PySide2 import QtWidgets, QtCore, QtGui

_KEY = 9          # item data slot: the QGraphicsScale of a converted text
_FLAG = QtWidgets.QGraphicsItem.ItemIgnoresTransformations


class AnnotativeManager(QtCore.QObject):
    def __init__(self, scene, overlay, parent=None):
        super().__init__(parent or scene)
        self._scene = scene
        self._overlay = overlay
        self._busy = False
        scene.changed.connect(self._on_changed)
        overlay.scale_changed.connect(self.refresh)

    def _convert(self, item):
        sx, sy = self._overlay.annotation_scale()
        sc = QtWidgets.QGraphicsScale()
        sc.setXScale(sx)
        sc.setYScale(sy)
        item.setFlag(_FLAG, False)
        item.setTransformations([sc])
        item.setData(_KEY, True)
        self._scales = getattr(self, "_scales", [])
        self._scales.append(sc)      # keep the python wrapper alive

    def _on_changed(self, *_):
        if self._busy:
            return
        self._busy = True
        try:
            for it in self._scene.items():
                if isinstance(it, QtWidgets.QGraphicsSimpleTextItem) \
                        and (it.flags() & _FLAG):
                    self._convert(it)
        finally:
            self._busy = False

    def refresh(self):
        """The declared scale (or the exaggeration) changed: new factors."""
        sx, sy = self._overlay.annotation_scale()
        self._busy = True
        try:
            for it in self._scene.items():
                if it.data(_KEY):
                    for t in it.transformations():
                        t.setXScale(sx)
                        t.setYScale(sy)
        finally:
            self._busy = False
        self._scene.update()

    def convert_now(self):
        self._on_changed()
