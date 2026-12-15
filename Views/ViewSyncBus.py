# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/ViewSyncBus.py
#
# ViewSyncBus - central event bus connecting all views to the model.
#
# Pattern: publish/subscribe (pub/sub)
#   - Model changes  -> bus.publish(event) -> all subscribed views update
#   - View edits     -> bus.publish(event) -> model updates + other views sync
#
# Event types (ViewEvent.type):
#   "selection_changed"  - user selected/deselected an object
#   "object_moved"       - object position changed
#   "object_added"       - new object added to model
#   "object_removed"     - object removed from model
#   "section_changed"    - active cross section changed (station or angle)
#   "alignment_changed"  - alignment points changed
#   "active_alignment"   - user switched active alignment
#   "view_reset"         - request all views to reset/refresh
#
# Usage:
#   bus = ViewSyncBus.instance()
#
#   # Subscribe a view:
#   bus.subscribe("selection_changed", my_view.on_selection_changed)
#
#   # Publish an event from anywhere:
#   bus.publish(ViewEvent("selection_changed", source=self, obj=freecad_obj))
#
#   # Unsubscribe when view is closed:
#   bus.unsubscribe_all(my_view)

import FreeCAD as App


# -------------------------------------------------------------------------
#  ViewEvent - event data container
# -------------------------------------------------------------------------

class ViewEvent:
    """
    Data container for a sync event.

    Attributes:
        event_type - string identifying the event (see list above)
        source     - the object that fired the event (view or command)
                     used to avoid echo (a view should not react to its own events)
        data       - dict with event-specific payload (see each type below)

    Common data keys per event type:
        "selection_changed" : {"objects": [list of FreeCAD objects]}
        "object_moved"      : {"object": obj, "new_placement": Placement}
        "object_added"      : {"object": obj}
        "object_removed"    : {"object": obj}
        "section_changed"   : {"section": CrossSection obj, "station": float}
        "alignment_changed" : {"alignment": InfraAlignment obj}
        "active_alignment"  : {"alignment": InfraAlignment obj}
        "view_reset"        : {}
    """

    def __init__(self, event_type, source=None, **data):
        self.event_type = event_type
        self.source     = source
        self.data       = data

    def __repr__(self):
        return "ViewEvent('%s' from %s)" % (self.event_type, self.source)


# -------------------------------------------------------------------------
#  ViewSyncBus - singleton event bus
# -------------------------------------------------------------------------

class ViewSyncBus:
    """
    Singleton pub/sub bus for synchronising all Infrastructure views.

    Guaranteed single instance via ViewSyncBus.instance().
    Thread-safe for FreeCAD's single-threaded GUI model.
    """

    _instance = None

    @classmethod
    def instance(cls):
        """
        Return the singleton ViewSyncBus instance.
        Creates it on first call.

        Example:
            bus = ViewSyncBus.instance()
        """
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def __init__(self):
        # _subscribers: dict { event_type: list of (subscriber_id, callback) }
        self._subscribers = {}

        # _active_alignment: currently focused InfraAlignment object
        self._active_alignment = None

        # _active_section: currently focused CrossSection object
        self._active_section = None

        # _blocked: set of subscriber_ids currently blocked (to prevent echo)
        self._blocked = set()

        App.Console.PrintLog("[ViewSyncBus] Initialized\n")

    # -------------------------------------------------------------------------
    #  Subscribe / Unsubscribe
    # -------------------------------------------------------------------------

    def subscribe(self, event_type, callback, subscriber=None):
        """
        Subscribe a callback to an event type.

        Args:
            event_type  - string event type (or "*" for all events)
            callback    - callable(ViewEvent)
            subscriber  - the subscribing object (used for unsubscribe_all)
                          if None, uses the callback itself as key

        Example:
            bus.subscribe("selection_changed", self.on_selection)
            bus.subscribe("*", self.on_any_event)
        """
        key = id(subscriber) if subscriber is not None else id(callback)

        if event_type not in self._subscribers:
            self._subscribers[event_type] = []

        # Avoid duplicate subscriptions
        existing_keys = [k for k, _ in self._subscribers[event_type]]
        if key not in existing_keys:
            self._subscribers[event_type].append((key, callback))

        App.Console.PrintLog(
            "[ViewSyncBus] Subscribed %s to '%s'\n" % (key, event_type)
        )

    def unsubscribe(self, event_type, subscriber):
        """
        Remove a specific subscription.

        Args:
            event_type  - string event type
            subscriber  - the object passed to subscribe()
        """
        key = id(subscriber)
        if event_type in self._subscribers:
            self._subscribers[event_type] = [
                (k, cb) for k, cb in self._subscribers[event_type]
                if k != key
            ]

    def unsubscribe_all(self, subscriber):
        """
        Remove all subscriptions for a subscriber.
        Call this when a view is closed.

        Example:
            def closeEvent(self, event):
                ViewSyncBus.instance().unsubscribe_all(self)
        """
        key = id(subscriber)
        for event_type in list(self._subscribers.keys()):
            self._subscribers[event_type] = [
                (k, cb) for k, cb in self._subscribers[event_type]
                if k != key
            ]
        App.Console.PrintLog(
            "[ViewSyncBus] Unsubscribed all for %s\n" % key
        )

    # -------------------------------------------------------------------------
    #  Publish
    # -------------------------------------------------------------------------

    def publish(self, event):
        """
        Publish a ViewEvent to all subscribers.

        Subscribers with the same id as event.source are skipped
        (prevents a view from reacting to its own edits).

        Args:
            event - ViewEvent instance

        Example:
            bus.publish(ViewEvent(
                "selection_changed",
                source=self,
                objects=[selected_obj]
            ))
        """
        source_key = id(event.source) if event.source is not None else None

        # Collect callbacks: specific type + wildcard "*"
        callbacks = []
        for etype in (event.event_type, "*"):
            for key, cb in self._subscribers.get(etype, []):
                # Skip source (echo prevention)
                if key == source_key:
                    continue
                # Skip blocked subscribers
                if key in self._blocked:
                    continue
                callbacks.append((key, cb))

        # Fire callbacks - auto-remove dead subscribers
        dead_keys = []
        for key, cb in callbacks:
            try:
                cb(event)
            except RuntimeError as e:
                # C++ object deleted - remove subscriber silently
                if "already deleted" in str(e):
                    dead_keys.append(key)
                else:
                    App.Console.PrintError(
                        "[ViewSyncBus] Error in subscriber %s "
                        "handling '%s': %s\n"
                        % (key, event.event_type, str(e))
                    )
            except Exception as e:
                App.Console.PrintError(
                    "[ViewSyncBus] Error in subscriber %s "
                    "handling '%s': %s\n"
                    % (key, event.event_type, str(e))
                )

        # Remove dead subscribers
        if dead_keys:
            for etype in list(self._subscribers.keys()):
                self._subscribers[etype] = [
                    (k, cb) for k, cb in self._subscribers[etype]
                    if k not in dead_keys
                ]

    # -------------------------------------------------------------------------
    #  Active alignment / section state
    # -------------------------------------------------------------------------

    def set_active_alignment(self, alignment_obj, source=None):
        """
        Set the currently active InfraAlignment.
        Publishes 'active_alignment' event to all views.

        Args:
            alignment_obj - InfraAlignment FreeCAD object
            source        - caller (to prevent echo)
        """
        self._active_alignment = alignment_obj
        self.publish(ViewEvent(
            "active_alignment",
            source=source,
            alignment=alignment_obj
        ))
        App.Console.PrintLog(
            "[ViewSyncBus] Active alignment: %s\n"
            % (alignment_obj.Label if alignment_obj else "None")
        )

    def get_active_alignment(self):
        """
        Return the currently active InfraAlignment object.
        Returns None if none is set.
        """
        return self._active_alignment

    def set_active_section(self, section_obj, source=None):
        """
        Set the currently active CrossSection.
        Publishes 'section_changed' event to all views.

        Args:
            section_obj - CrossSection FreeCAD object
            source      - caller (to prevent echo)
        """
        self._active_section = section_obj
        station = float(section_obj.Station) if section_obj else 0.0
        self.publish(ViewEvent(
            "section_changed",
            source=source,
            section=section_obj,
            station=station
        ))

    def get_active_section(self):
        """Return the currently active CrossSection object."""
        return self._active_section

    # -------------------------------------------------------------------------
    #  Convenience publish helpers
    # -------------------------------------------------------------------------

    def notify_selection(self, objects, source=None):
        """
        Shorthand: publish selection_changed event.

        Args:
            objects - list of selected FreeCAD objects
            source  - calling view
        """
        self.publish(ViewEvent(
            "selection_changed",
            source=source,
            objects=objects
        ))

    def notify_object_moved(self, obj, new_placement, source=None):
        """
        Shorthand: publish object_moved event.

        Args:
            obj           - FreeCAD object that was moved
            new_placement - App.Placement with new position
            source        - calling view
        """
        self.publish(ViewEvent(
            "object_moved",
            source=source,
            object=obj,
            new_placement=new_placement
        ))

    def notify_alignment_changed(self, alignment_obj, source=None):
        """
        Shorthand: publish alignment_changed event.
        Call after modifying alignment Points.
        """
        self.publish(ViewEvent(
            "alignment_changed",
            source=source,
            alignment=alignment_obj
        ))

    def notify_view_reset(self, source=None):
        """Shorthand: request all views to fully refresh."""
        self.publish(ViewEvent("view_reset", source=source))

    # -------------------------------------------------------------------------
    #  FreeCAD document observer integration
    # -------------------------------------------------------------------------

    def attach_document_observer(self):
        """
        Attach a FreeCAD document observer so the bus automatically
        publishes events when document objects change.

        Call once after workbench activation:
            ViewSyncBus.instance().attach_document_observer()
        """
        observer = _DocumentObserver(self)
        App.addDocumentObserver(observer)
        self._doc_observer = observer
        App.Console.PrintLog(
            "[ViewSyncBus] Document observer attached\n"
        )

    def detach_document_observer(self):
        """Detach the document observer on workbench deactivation."""
        if hasattr(self, "_doc_observer"):
            App.removeDocumentObserver(self._doc_observer)
            App.Console.PrintLog(
                "[ViewSyncBus] Document observer detached\n"
            )

    # -------------------------------------------------------------------------
    #  Debug
    # -------------------------------------------------------------------------

    def debug_subscribers(self):
        """Print current subscriber list to FreeCAD console."""
        App.Console.PrintMessage("[ViewSyncBus] Subscribers:\n")
        for etype, subs in self._subscribers.items():
            App.Console.PrintMessage(
                "  '%s': %d subscribers\n" % (etype, len(subs))
            )


# -------------------------------------------------------------------------
#  FreeCAD document observer
# -------------------------------------------------------------------------

class _DocumentObserver:
    """
    Observes FreeCAD document changes and translates them
    into ViewSyncBus events.

    Fires:
        object_added   - when a new object is added to the document
        object_removed - when an object is deleted
        alignment_changed / section_changed - when relevant objects change
    """

    def __init__(self, bus):
        self._bus = bus

    def slotCreatedObject(self, obj):
        self._bus.publish(ViewEvent("object_added", source=self, object=obj))

    def slotDeletedObject(self, obj):
        self._bus.publish(ViewEvent("object_removed", source=self, object=obj))

    def slotChangedObject(self, obj, prop):
        """Called when any property of any object changes."""
        if prop in ("Shape", "Visibility"):
            # fires from inside recomputes: subscribers must only schedule work
            self._bus.publish(ViewEvent("model_changed", source=self, object=obj))
        if not hasattr(obj, "Proxy"):
            return

        proxy_type = getattr(obj.Proxy, "PROXY_TYPE", None)

        if proxy_type == "InfraAlignmentFeature":
            from InfraAlignment.AlignmentStyle import STYLE_PROP_NAMES
            if (prop in ("Points", "StartStation", "AlignmentType",
                         "SourceAlignment", "BaseOffset", "OffsetZones",
                         "DetachedParts")
                    or prop in STYLE_PROP_NAMES):
                self._bus.notify_alignment_changed(obj, source=self)

        elif proxy_type == "CrossSectionFeature":
            from CrossSection.SectionStyle import STYLE_PROP_NAMES as _SSN
            if prop in ("Station", "Angle", "ParentAlignment", "WidthLeft",
                        "WidthRight", "ZMin", "ZMax", "Label") or prop in _SSN:
                if hasattr(obj, "Station"):
                    self._bus.publish(ViewEvent(
                        "section_changed",
                        source=self,
                        section=obj,
                        station=float(obj.Station)
                    ))


# -------------------------------------------------------------------------
#  Module-level convenience
# -------------------------------------------------------------------------

def get_bus():
    """
    Module-level shorthand for ViewSyncBus.instance().

    Example:
        from Views.ViewSyncBus import get_bus
        bus = get_bus()
        bus.subscribe("selection_changed", self.on_selection)
    """
    return ViewSyncBus.instance()
