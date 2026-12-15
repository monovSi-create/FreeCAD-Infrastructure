# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraModel/InfraModel.py
#
# InfraModel - central registry of all Infrastructure objects in a document.
#
# Responsibilities:
#   1. Registry   - tracks all InfraAlignment and CrossSection objects
#   2. Relations  - knows which sections belong to which alignment
#   3. Queries    - find objects by type, station range, name
#   4. Validation - checks for duplicate stations, orphaned sections
#   5. Notifications - publishes to ViewSyncBus when structure changes
#
# One InfraModel instance per FreeCAD document.
# Access via InfraModel.get_or_create(doc).
#
# InfraModel itself is NOT a FreeCAD FeaturePython object.
# It is a Python-only registry that reads from the FreeCAD document.
# This means it is always in sync with the document - no separate save needed.

import FreeCAD as App


# -------------------------------------------------------------------------
#  InfraModel
# -------------------------------------------------------------------------

class InfraModel:
    """
    Central registry of Infrastructure objects for one FreeCAD document.

    Usage:
        model = InfraModel.get_or_create(App.ActiveDocument)

        # Query alignments
        routes = model.get_alignments(atype="Route")

        # Query sections for an alignment
        sections = model.get_sections(alignment_obj)

        # Find section nearest to a station
        sec = model.nearest_section(alignment_obj, station=150.0)

        # Validate
        issues = model.validate()
    """

    # Class-level registry: { doc_name: InfraModel }
    _instances = {}

    @classmethod
    def get_or_create(cls, doc):
        """
        Return InfraModel for the given document.
        Creates a new one if not yet registered.

        Args:
            doc - FreeCAD document object

        Returns:
            InfraModel instance
        """
        if doc is None:
            raise ValueError("[InfraModel] Document is None")

        name = doc.Name
        if name not in cls._instances:
            cls._instances[name] = cls(doc)
            App.Console.PrintLog(
                "[InfraModel] Created for document '%s'\n" % name
            )
        return cls._instances[name]

    @classmethod
    def get(cls, doc):
        """
        Return existing InfraModel for document or None.
        Does not create a new one.
        """
        if doc is None:
            return None
        return cls._instances.get(doc.Name)

    @classmethod
    def remove(cls, doc):
        """Remove InfraModel instance when document is closed."""
        if doc and doc.Name in cls._instances:
            del cls._instances[doc.Name]
            App.Console.PrintLog(
                "[InfraModel] Removed for document '%s'\n" % doc.Name
            )

    # -------------------------------------------------------------------------

    def __init__(self, doc):
        self._doc = doc

    # -------------------------------------------------------------------------
    #  Alignment queries
    # -------------------------------------------------------------------------

    def get_alignments(self, atype=None):
        """
        Return all InfraAlignment objects in the document.

        Args:
            atype - filter by "Alignment", "Structure", or None for all.
                    "Route" is accepted as legacy alias for "Alignment".

        Returns:
            list of FreeCAD objects sorted by Label
        """
        # Normalize legacy "Route" alias
        if atype == "Route":
            atype = "Alignment"

        results = []
        for obj in self._doc.Objects:
            if _is_alignment(obj):
                obj_type = obj.AlignmentType
                # Treat legacy "Route" same as "Alignment"
                if obj_type == "Route":
                    obj_type = "Alignment"
                if atype is None or obj_type == atype:
                    results.append(obj)
        results.sort(key=lambda o: o.Label)
        return results

    def get_routes(self):
        """Return all main Alignment axes (formerly called Routes)."""
        return self.get_alignments(atype="Alignment")

    def get_structures(self):
        """Return all Structure alignments."""
        return self.get_alignments(atype="Structure")

    def get_alignment_by_name(self, name):
        """
        Find alignment by object Name or Label.

        Args:
            name - FreeCAD object Name (e.g. 'InfraAlignment') or Label

        Returns:
            FreeCAD object or None
        """
        for obj in self._doc.Objects:
            if _is_alignment(obj):
                if obj.Name == name or obj.Label == name:
                    return obj
        return None

    # -------------------------------------------------------------------------
    #  Section queries
    # -------------------------------------------------------------------------

    def get_sections(self, alignment_obj, sorted_by_station=True):
        """
        Return all CrossSection objects for a given alignment.

        Args:
            alignment_obj      - InfraAlignment FreeCAD object
            sorted_by_station  - sort by station value (default True)

        Returns:
            list of CrossSection FreeCAD objects
        """
        results = []
        for obj in self._doc.Objects:
            if (_is_section(obj) and
                    obj.ParentAlignment is not None and
                    obj.ParentAlignment.Name == alignment_obj.Name):
                results.append(obj)

        if sorted_by_station:
            results.sort(key=lambda o: float(o.Station))

        return results

    def get_block_instances(self, block=None):
        """Block instances of the document (of one definition if given)."""
        return [o for o in self._doc.Objects
                if _is_block_instance(o) and (block is None or o.Block is block)]

    def get_sections_in_range(self, alignment_obj, s_start, s_end):
        """
        Return sections within a station range [s_start, s_end].

        Args:
            alignment_obj - InfraAlignment object
            s_start       - start station (meters)
            s_end         - end station (meters)

        Returns:
            list of CrossSection objects, sorted by station
        """
        return [
            obj for obj in self.get_sections(alignment_obj)
            if s_start <= float(obj.Station) <= s_end
        ]

    def nearest_section(self, alignment_obj, station):
        """
        Find the CrossSection nearest to a given station.

        Args:
            alignment_obj - InfraAlignment object
            station       - target station (meters)

        Returns:
            CrossSection object or None
        """
        sections = self.get_sections(alignment_obj)
        if not sections:
            return None
        return min(sections, key=lambda o: abs(float(o.Station) - station))

    def prev_section(self, alignment_obj, station):
        """
        Return the section immediately before the given station.
        Returns None if no section exists before this station.
        """
        sections = self.get_sections(alignment_obj)
        before = [o for o in sections if float(o.Station) < station - 1e-6]
        return before[-1] if before else None

    def next_section(self, alignment_obj, station):
        """
        Return the section immediately after the given station.
        Returns None if no section exists after this station.
        """
        sections = self.get_sections(alignment_obj)
        after = [o for o in sections if float(o.Station) > station + 1e-6]
        return after[0] if after else None

    def get_section_by_label(self, alignment_obj, label):
        """
        Find section by its StationLabel string (e.g. 'PK 1+50.00').

        Returns:
            CrossSection object or None
        """
        for obj in self.get_sections(alignment_obj):
            if obj.StationLabel == label:
                return obj
        return None

    # -------------------------------------------------------------------------
    #  Structure queries
    # -------------------------------------------------------------------------

    def get_structures_on_alignment(self, alignment_obj):
        """
        Return all Structure alignments whose ParentAlignment is alignment_obj.

        Args:
            alignment_obj - main Alignment object (formerly called route_obj)

        Returns:
            list of Structure InfraAlignment objects
        """
        results = []
        for obj in self._doc.Objects:
            if (_is_alignment(obj) and
                    obj.AlignmentType == "Structure" and
                    obj.ParentAlignment is not None and
                    obj.ParentAlignment.Name == alignment_obj.Name):
                results.append(obj)
        results.sort(key=lambda o: float(o.StationStart))
        return results

    # -------------------------------------------------------------------------
    #  Document summary
    # -------------------------------------------------------------------------

    def summary(self):
        """
        Return a dict with counts of Infrastructure objects.

        Returns:
            {
              "routes":     int,
              "structures": int,
              "sections":   int,
              "total":      int,
            }
        """
        routes     = len(self.get_routes())
        structures = len(self.get_structures())
        sections   = sum(
            len(self.get_sections(a)) for a in self.get_routes()
        )
        return {
            "routes":     routes,
            "structures": structures,
            "sections":   sections,
            "total":      routes + structures + sections,
        }

    def print_summary(self):
        """Print document summary to FreeCAD console."""
        s = self.summary()
        App.Console.PrintMessage(
            "[InfraModel] Document '%s':\n"
            "  Routes:     %d\n"
            "  Structures: %d\n"
            "  Sections:   %d\n"
            "  Total:      %d\n"
            % (self._doc.Name, s["routes"], s["structures"],
               s["sections"], s["total"])
        )

    # -------------------------------------------------------------------------
    #  Validation
    # -------------------------------------------------------------------------

    def validate(self):
        """
        Validate Infrastructure objects in the document.

        Checks:
          - Sections with station outside alignment length
          - Duplicate section stations on same alignment
          - Structure alignments with missing ParentAlignment
          - Sections with missing ParentAlignment

        Returns:
            list of issue dicts:
            [
              {
                "severity": "warning" | "error",
                "object":   FreeCAD object or None,
                "message":  str,
              },
              ...
            ]
        """
        issues = []

        # Check all alignments
        for alignment in self.get_alignments():
            total_len = float(alignment.TotalLength)

            # Structure must have ParentAlignment
            if (alignment.AlignmentType == "Structure" and
                    alignment.ParentAlignment is None):
                issues.append({
                    "severity": "warning",
                    "object":   alignment,
                    "message":  "Structure '%s' has no ParentAlignment" % alignment.Label
                })

            # Check sections
            sections  = self.get_sections(alignment)
            stations  = [float(o.Station) for o in sections]

            for obj in sections:
                s = float(obj.Station)

                # Station out of range
                if s < 0 or s > total_len + 1e-3:
                    issues.append({
                        "severity": "error",
                        "object":   obj,
                        "message":  "Section '%s' station %.2f is outside "
                                    "alignment length %.2f" % (
                                        obj.Label, s, total_len
                                    )
                    })

            # Duplicate stations
            seen = set()
            for s in stations:
                key = round(s, 2)
                if key in seen:
                    issues.append({
                        "severity": "warning",
                        "object":   alignment,
                        "message":  "Duplicate section station %.2f "
                                    "on alignment '%s'" % (s, alignment.Label)
                    })
                seen.add(key)

        # Check orphaned sections
        for obj in self._doc.Objects:
            if _is_section(obj) and obj.ParentAlignment is None:
                issues.append({
                    "severity": "error",
                    "object":   obj,
                    "message":  "Section '%s' has no ParentAlignment" % obj.Label
                })

        return issues

    def validate_and_report(self):
        """Run validation and print results to FreeCAD console."""
        issues = self.validate()
        if not issues:
            App.Console.PrintMessage(
                "[InfraModel] Validation OK - no issues found.\n"
            )
            return

        App.Console.PrintMessage(
            "[InfraModel] Validation found %d issue(s):\n" % len(issues)
        )
        for issue in issues:
            obj_name = issue["object"].Label if issue["object"] else "?"
            if issue["severity"] == "error":
                App.Console.PrintError(
                    "  [ERROR] %s (%s)\n" % (issue["message"], obj_name)
                )
            else:
                App.Console.PrintWarning(
                    "  [WARN]  %s (%s)\n" % (issue["message"], obj_name)
                )

    # -------------------------------------------------------------------------
    #  Bus integration
    # -------------------------------------------------------------------------

    def notify_change(self, event_type, obj=None):
        """
        Publish a change event to ViewSyncBus.
        Call after programmatically modifying objects.

        Args:
            event_type - "alignment_changed", "section_changed", etc.
            obj        - the changed FreeCAD object
        """
        try:
            from Views.ViewSyncBus import get_bus, ViewEvent
            bus = get_bus()

            if event_type == "alignment_changed" and obj is not None:
                bus.notify_alignment_changed(obj, source=self)
            elif event_type == "section_changed" and obj is not None:
                bus.set_active_section(obj, source=self)
            else:
                bus.publish(ViewEvent(event_type, source=self, object=obj))

        except Exception as e:
            App.Console.PrintWarning(
                "[InfraModel] notify_change error: %s\n" % str(e)
            )


# -------------------------------------------------------------------------
#  Private helpers
# -------------------------------------------------------------------------

def _is_alignment(obj):
    """Return True if obj is an InfraAlignment."""
    return (
        hasattr(obj, "Proxy") and
        getattr(obj.Proxy, "PROXY_TYPE", "") == "InfraAlignmentFeature"
    )


def _is_section(obj):
    """Return True if obj is a CrossSection."""
    return (
        hasattr(obj, "Proxy") and
        getattr(obj.Proxy, "PROXY_TYPE", "") == "CrossSectionFeature"
    )

def _is_profile(obj):
    return(hasattr(obj, "Proxy") and
           getattr(obj.Proxy, "PROXY_TYPE","") == "ProfileFeature")

def _is_block_instance(obj):
    return (hasattr(obj, "Proxy") and
            getattr(obj.Proxy, "PROXY_TYPE", "") == "InfraBlockInstance")
