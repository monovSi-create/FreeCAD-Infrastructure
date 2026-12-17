# -*- coding: utf-8 -*-
# Infrastructure Workbench - CrossSection/ModelObjects.py
#
# Which objects of a document ARE the model that the 2D views show (cross
# section, profile intersections, plan). doc.Objects also holds things that must
# never be cut or projected: origin planes (infinite), sketches, the features
# inside a PartDesign Body, block definitions, hidden sources of parts.

_SKIP_PROXIES = ("CrossSectionFeature", "ProfileSpaceFeature")
# alignments are hidden in 3D by design, their visibility says nothing
_ALWAYS_VISIBLE = ("InfraAlignmentFeature",)


def proxy_type(obj):
    return getattr(getattr(obj, "Proxy", None), "PROXY_TYPE", "")


def _visible(obj):
    try:
        return bool(getattr(obj, "Visibility", True))
    except Exception:
        return True


def is_model(obj):
    try:
        type_id = str(obj.TypeId)
        if type_id.startswith("App::") or type_id.startswith("Sketcher::"):
            return False
        if not hasattr(obj, "Shape") or obj.Shape.isNull():
            return False
        kind = proxy_type(obj)
        if kind in _SKIP_PROXIES:
            return False
        if "InfraBlockName" in obj.PropertiesList and kind != "InfraBlockInstance":
            return False
        if kind not in _ALWAYS_VISIBLE and not _visible(obj):
            return False
        parent = obj.getParentGeoFeatureGroup()
        while parent is not None:
            if str(parent.TypeId) == "PartDesign::Body" or not _visible(parent):
                return False
            parent = parent.getParentGeoFeatureGroup()
        return True
    except Exception:
        return False


def world_shape(obj):
    """The shape of obj in world coordinates (obj.Shape is local to the
    App::Part that holds the object)."""
    shape = obj.Shape
    try:
        parent = obj.getParentGeoFeatureGroup()
        if parent is not None:
            shape = shape.copy()
            shape.Placement = parent.getGlobalPlacement().multiply(shape.Placement)
    except Exception:
        pass
    return shape


def model_objects(doc):
    return [o for o in doc.Objects if is_model(o)] if doc is not None else []
