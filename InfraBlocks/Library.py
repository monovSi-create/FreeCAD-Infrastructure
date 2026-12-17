# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraBlocks/Library.py
#
# The PERSISTENT block palette: a list of entries {file, object, title,
# category} kept in the user parameters of FreeCAD (not in a document), so a
# block once added stays in the palette across sessions until the user removes
# it or its file disappears. Title / category are cached so the palette can be
# shown without opening the files; a file is opened hidden only when its block
# is used (resolve). No Qt here.
#
#   BaseApp/Preferences/Mod/Infrastructure  BlockPaletteEntries  (JSON list)

import json
import os

import FreeCAD as App

from InfraBlocks import Blocks as B

PARAM_PATH = "User parameter:BaseApp/Preferences/Mod/Infrastructure"
PARAM_KEY = "BlockPaletteEntries"

# names of the documents this module opened hidden (not listed as "open
# documents" in the palette)
HIDDEN = set()


def _norm(path):
    return os.path.normcase(os.path.abspath(path)) if path else ""


def load_entries():
    try:
        data = json.loads(App.ParamGet(PARAM_PATH).GetString(PARAM_KEY, "") or "[]")
    except Exception:
        data = []
    out = []
    for e in data if isinstance(data, list) else []:
        if isinstance(e, dict) and e.get("file") and e.get("object"):
            out.append({"file": str(e["file"]), "object": str(e["object"]),
                        "title": str(e.get("title") or e["object"]),
                        "category": str(e.get("category") or "")})
    return out


def save_entries(entries):
    App.ParamGet(PARAM_PATH).SetString(PARAM_KEY, json.dumps(entries))


def _same(e, path, name):
    return _norm(e["file"]) == _norm(path) and e["object"] == name


def find_entry(entries, path, name):
    for e in entries:
        if _same(e, path, name):
            return e
    return None


def contains(blk):
    path = blk.Document.FileName
    return bool(path) and find_entry(load_entries(), path, blk.Name) is not None


def add(blk):
    """Add a block definition to the palette. Its document must be saved (the
    palette remembers the FILE). Returns the entry; an entry already there is
    refreshed (title / category)."""
    if not B.is_block(blk):
        raise ValueError("%s is not a block definition" % blk.Label)
    path = blk.Document.FileName
    if not path:
        raise ValueError("Save the document '%s' first: the palette remembers "
                         "the file a block lives in." % blk.Document.Label)
    entries = load_entries()
    e = find_entry(entries, path, blk.Name)
    if e is None:
        e = {"file": os.path.abspath(path), "object": blk.Name}
        entries.append(e)
    e["title"] = B.block_title(blk)
    e["category"] = getattr(blk, "BlockCategory", "") or ""
    save_entries(entries)
    return e


def add_file(path):
    """Add every block of an .FCStd file; returns the number added."""
    doc = open_hidden(path)
    n = 0
    for d in B.definitions(doc):
        if not getattr(d, "BlockSource", ""):     # skip imported copies
            add(d)
            n += 1
    return n


def remove(path, name):
    entries = load_entries()
    keep = [e for e in entries if not _same(e, path, name)]
    if len(keep) != len(entries):
        save_entries(keep)
        return True
    return False


def prune():
    """Drop the entries whose file no longer exists; returns them."""
    entries = load_entries()
    keep = [e for e in entries if os.path.isfile(e["file"])]
    gone = [e for e in entries if e not in keep]
    if gone:
        save_entries(keep)
    return gone


def open_document(path):
    """An already open document with this file, or None."""
    n = _norm(path)
    for d in App.listDocuments().values():
        if d.FileName and _norm(d.FileName) == n:
            return d
    return None


def open_hidden(path):
    d = open_document(path)
    if d is not None:
        return d
    active = App.ActiveDocument
    try:
        d = App.openDocument(path, hidden=True)
    except TypeError:
        d = App.openDocument(path)
    HIDDEN.add(d.Name)
    # opening a file must not change where blocks are inserted
    if active is not None and App.ActiveDocument is not active:
        try:
            App.setActiveDocument(active.Name)
            if App.GuiUp:
                import FreeCADGui as Gui
                Gui.setActiveDocument(active.Name)
        except Exception:
            pass
    return d


def resolve(entry):
    """The block definition of an entry (its file opened hidden if needed), or
    None when the object is no longer a block there. Refreshes the cached
    title / category."""
    if not os.path.isfile(entry["file"]):
        return None
    doc = open_hidden(entry["file"])
    blk = doc.getObject(entry["object"])
    if blk is None or not B.is_block(blk):
        return None
    title, cat = B.block_title(blk), getattr(blk, "BlockCategory", "") or ""
    if title != entry.get("title") or cat != entry.get("category"):
        entries = load_entries()
        e = find_entry(entries, entry["file"], entry["object"])
        if e is not None:
            e["title"], e["category"] = title, cat
            save_entries(entries)
        entry["title"], entry["category"] = title, cat
    return blk


def sync_open_documents():
    """Refresh title / category of entries whose file is open (a definition
    renamed or re-categorised in an open document)."""
    entries = load_entries()
    changed = False
    for e in entries:
        d = open_document(e["file"])
        blk = d.getObject(e["object"]) if d is not None else None
        if blk is None or not B.is_block(blk):
            continue
        title, cat = B.block_title(blk), getattr(blk, "BlockCategory", "") or ""
        if (title, cat) != (e["title"], e["category"]):
            e["title"], e["category"] = title, cat
            changed = True
    if changed:
        save_entries(entries)
    return entries
