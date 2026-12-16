# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/NodeHelp.py
#
# Texts of the tooltips of the node editor: one for a node, one for each input
# and output. The descriptions are in node_help_<language>.json (UTF-8), one
# file per interface language (see InfraI18n). No Qt: returns rich-text strings.

import html
import json
import os

import InfraI18n
from InfraSolids import Graph as G

_data = {}


def data():
    lang = InfraI18n.language()
    if lang not in _data:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "node_help_%s.json" % lang)
        with open(path, encoding="utf-8") as f:
            _data[lang] = json.load(f)
    return _data[lang]


def _label(key):
    return data()["labels"][key]


def _type(ptype):
    return data()["types"].get(ptype, ptype)


def _esc(text):
    return html.escape(str(text), quote=False)


def port_text(node_type, name, output):
    """The description of a port of a built-in node ('' if there is none)."""
    ports = data()["nodes"].get(node_type, {}).get("out" if output else "in", {})
    if name in ports:
        return ports[name]
    if name.startswith("p") and name[1:].isdigit():
        return ports.get("p*", "")
    return ""


def node_tip(asm, node, scope, title, error=None):
    t = node["type"]
    text = data()["nodes"].get(t, {}).get("text", "")
    if t == "group":
        text = _label("custom")
    parts = ["<b>%s</b>" % _esc(title)]
    if text:
        parts.append(_esc(text))
    ins, outs = G.ports(asm, node, scope)
    if t not in ("shape", "join"):
        for key, ports in (("inputs", ins), ("outputs", outs)):
            if ports:
                parts.append("%s: %s" % (_label(key), _esc(", ".join(p[0] for p in ports))))
    if error:
        parts.append("<span style='color:#c00000'><b>%s:</b> %s</span>"
                     % (_label("error"), _esc(error)))
    return _wrap(parts)


def port_tip(asm, node, scope, name, output, source_title=""):
    ins, outs = G.ports(asm, node, scope)
    spec = next((p for p in (outs if output else ins) if p[0] == name), None)
    if spec is None:
        return ""
    t = node["type"]
    parts = ["<b>%s: %s</b> &nbsp;(%s)" % (_label("output" if output else "input"),
                                           _esc(name), _esc(_type(spec[1])))]
    fields = node.get("fields", {})
    text = port_text(t, name, output)
    if t == "python":
        text = _label("python_out" if output else "python_in")
    elif t in ("group", "group_in", "group_out") and not text:
        text = _label("custom_out" if (output if t == "group" else t == "group_out")
                      else "custom_in")
        if t == "group":
            mode = G.loop_of(node)
            if output and name.endswith("_all"):
                text = _label("all")
            elif output and mode == G.LOOP_WHILE and name == fields.get("while"):
                text = _label("while")
            elif not output and mode == G.LOOP_EACH and name == fields.get("each"):
                text = _label("each")
    if text:
        parts.append(_esc(text))
    if not output:
        wire = G.wire_into(G.scope_of(asm, scope), node["id"], name)
        values = node.get("values", {})
        if wire is not None:
            parts.append("%s: %s (%s)" % (_label("from"), _esc(source_title or wire[0]),
                                          _esc(wire[1])))
        elif name in values:
            parts.append("%s: %s" % (_label("value"), _esc(values[name])))
        elif spec[2] is not None:
            parts.append("%s: %s" % (_label("default"), _esc("%g" % spec[2])))
        else:
            parts.append(_label("free"))
    return _wrap(parts)


def _wrap(parts):
    return "<qt><div style='max-width:340px'>%s</div></qt>" % "<br>".join(parts)
