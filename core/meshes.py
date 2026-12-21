# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Sólidos e superfícies 3D vindos de softwares de modelagem (Leapfrog, Datamine, Micromine, Vulcan…).

Formatos lidos, sem bibliotecas externas:
- **DXF** (texto): 3DFACE, POLYLINE "polyface mesh" (flag 64) e MESH (AutoCAD 2010+, só a malha base);
  cada camada (layer) vira um sólido;
- **OBJ** (Wavefront): v / f (polígonos triangulados em leque), grupos `o`/`g` viram sólidos;
- **STL** (texto ou binário).

As coordenadas precisam estar no mesmo sistema do projeto (o Leapfrog exporta no CRS do projeto dele).
Malhas grandes são simplificadas por agrupamento de vértices numa grade (vertex clustering) até caber no
orçamento de triângulos do visualizador – a forma é mantida, os detalhes finos somem."""
from .i18n import tr_
import math
import os
import re
import struct

MAX_TRIS_HTML = 60000


class MeshError(ValueError):
    pass


def _mesh(name):
    return {"name": name, "v": [], "t": [], "_idx": {}}


def _vid(m, x, y, z, tol=1e-4):
    k = (round(x / tol), round(y / tol), round(z / tol))
    i = m["_idx"].get(k)
    if i is None:
        i = m["_idx"][k] = len(m["v"])
        m["v"].append((x, y, z))
    return i


def _add_poly(m, pts):
    ids = [_vid(m, *p) for p in pts]
    ids = [i for k, i in enumerate(ids) if i != ids[k - 1]] if len(ids) > 1 else ids
    for k in range(1, len(ids) - 1):
        if len({ids[0], ids[k], ids[k + 1]}) == 3:
            m["t"].append((ids[0], ids[k], ids[k + 1]))


# ----------------------------------------------------------------------------- DXF
def _pairs(path):
    with open(path, "r", encoding="latin-1", errors="replace") as fh:
        lines = fh.read().splitlines()
    if lines and lines[0].startswith("AutoCAD Binary DXF"):
        raise MeshError(tr_("DXF binário não é lido – exporte em DXF texto (ASCII)"))
    for i in range(0, len(lines) - 1, 2):
        try:
            yield int(lines[i].strip()), lines[i + 1].strip()
        except ValueError:
            continue


def read_dxf(path):
    """{camada: malha}"""
    meshes = {}

    def M(layer):
        return meshes.setdefault(layer or "0", _mesh(layer or "0"))

    ent, cur, in_ent = None, {}, False
    poly = None                          # polyface em leitura: {"layer", "pos": [], "faces": []}
    mesh_ent = None

    def flush():
        nonlocal poly, mesh_ent
        if ent == "3DFACE":
            pts = []
            for k in range(4):
                try:
                    pts.append((float(cur[10 + k]), float(cur[20 + k]), float(cur.get(30 + k, 0))))
                except (KeyError, ValueError):
                    pass
            if len(pts) >= 3:
                if len(pts) == 4 and pts[3] == pts[2]:
                    pts = pts[:3]
                _add_poly(M(cur.get(8)), pts)
        elif ent == "POLYLINE":
            fl = int(cur.get(70, 0) or 0)
            poly = {"layer": cur.get(8), "pos": [], "faces": []} if fl & 64 else None
        elif ent == "VERTEX" and poly is not None:
            fl = int(cur.get(70, 0) or 0)
            if fl & 128 and fl & 64:
                poly["pos"].append((float(cur.get(10, 0)), float(cur.get(20, 0)), float(cur.get(30, 0))))
            elif fl & 128:
                idx = [abs(int(cur[c])) for c in (71, 72, 73, 74) if c in cur and int(cur[c]) != 0]
                if len(idx) >= 3:
                    poly["faces"].append(idx)
        elif ent == "SEQEND" and poly is not None:
            m = M(poly["layer"])
            for f in poly["faces"]:
                try:
                    _add_poly(m, [poly["pos"][i - 1] for i in f])
                except IndexError:
                    continue
            poly = None
        elif ent == "MESH" and mesh_ent is not None:
            m = M(mesh_ent["layer"])
            v, f = mesh_ent["v"], mesh_ent["f"]
            i = 0
            while i < len(f):
                n = f[i]
                ids = f[i + 1:i + 1 + n]
                i += 1 + n
                try:
                    _add_poly(m, [v[j] for j in ids])
                except IndexError:
                    continue
            mesh_ent = None

    section = None
    mesh_state = None
    for code, val in _pairs(path):
        if code == 0:
            if in_ent:
                flush()
            if val == "SECTION":
                section, in_ent = "?", False
                continue
            if val == "ENDSEC":
                section, in_ent = None, False
                continue
            in_ent = section in ("ENTITIES", "BLOCKS")
            ent, cur = val, {}
            if val == "MESH":
                mesh_ent, mesh_state = {"layer": None, "v": [], "f": [], "nv": 0, "nf": 0, "xyz": []}, None
            continue
        if section == "?" and code == 2:
            section = val
            continue
        if not in_ent:
            continue
        if ent == "MESH" and mesh_ent is not None:
            if code == 8:
                mesh_ent["layer"] = val
            elif code == 92:
                mesh_state, mesh_ent["nv"] = "v", int(val)
            elif code == 93:
                mesh_state, mesh_ent["nf"] = "f", int(val)
            elif code in (94, 95):
                mesh_state = None
            elif mesh_state == "v" and code in (10, 20, 30):
                mesh_ent["xyz"].append(float(val))
                if len(mesh_ent["xyz"]) == 3:
                    mesh_ent["v"].append(tuple(mesh_ent["xyz"]))
                    mesh_ent["xyz"] = []
            elif mesh_state == "f" and code == 90:
                mesh_ent["f"].append(int(val))
                if len(mesh_ent["f"]) >= mesh_ent["nf"]:
                    mesh_state = None
            continue
        if code not in cur:
            cur[code] = val
    if in_ent:
        flush()
    return {k: m for k, m in meshes.items() if m["t"]}


# ----------------------------------------------------------------------------- OBJ / STL
def read_obj(path):
    meshes, verts = {}, []
    name = os.path.splitext(os.path.basename(path))[0]
    m = meshes.setdefault(name, _mesh(name))
    with open(path, "r", encoding="latin-1", errors="replace") as fh:
        for ln in fh:
            p = ln.split()
            if not p:
                continue
            if p[0] == "v" and len(p) >= 4:
                verts.append((float(p[1]), float(p[2]), float(p[3])))
            elif p[0] in ("o", "g") and len(p) > 1:
                nm = " ".join(p[1:])
                m = meshes.setdefault(nm, _mesh(nm))
            elif p[0] == "f":
                ids = []
                for tok in p[1:]:
                    i = int(tok.split("/")[0])
                    ids.append(verts[i - 1] if i > 0 else verts[i])
                _add_poly(m, ids)
    return {k: v for k, v in meshes.items() if v["t"]}


def read_stl(path):
    name = os.path.splitext(os.path.basename(path))[0]
    m = _mesh(name)
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:5].lower() == b"solid" and b"facet" in data[:1000]:
        pts = []
        for ln in data.decode("latin-1", errors="replace").splitlines():
            p = ln.split()
            if p[:1] == ["vertex"]:
                pts.append((float(p[1]), float(p[2]), float(p[3])))
            elif p[:1] == ["endloop"]:
                _add_poly(m, pts)
                pts = []
    else:
        n = struct.unpack("<I", data[80:84])[0]
        for k in range(n):
            o = 84 + k * 50 + 12
            vals = struct.unpack("<9f", data[o:o + 36])
            _add_poly(m, [vals[0:3], vals[3:6], vals[6:9]])
    return {name: m} if m["t"] else {}


def read(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".dxf":
        out = read_dxf(path)
    elif ext == ".obj":
        out = read_obj(path)
    elif ext == ".stl":
        out = read_stl(path)
    else:
        raise MeshError(tr_("formato não suportado: {0} (use DXF, OBJ ou STL)").format(ext))
    if not out:
        raise MeshError(tr_("nenhuma face 3D encontrada (3DFACE, polyface mesh, MESH, OBJ ou STL)"))
    base = os.path.splitext(os.path.basename(path))[0]
    res = []
    for k, m in out.items():
        m.pop("_idx", None)
        m["name"] = k if len(out) > 1 or k != base else base
        m["file"] = os.path.basename(path)
        res.append(m)
    return res


# ----------------------------------------------------------------------------- simplificação
def simplify(m, max_tris):
    """Agrupamento de vértices em grade até o nº de triângulos caber em max_tris."""
    if len(m["t"]) <= max_tris:
        return m
    xs, ys, zs = zip(*m["v"])
    ext = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)) or 1.0
    cell = ext / (math.sqrt(max_tris) * 1.5)
    for _ in range(12):
        idx, nv, cnt = {}, [], []
        remap = []
        for x, y, z in m["v"]:
            k = (int(x // cell), int(y // cell), int(z // cell))
            i = idx.get(k)
            if i is None:
                i = idx[k] = len(nv)
                nv.append([0.0, 0.0, 0.0])
                cnt.append(0)
            nv[i][0] += x
            nv[i][1] += y
            nv[i][2] += z
            cnt[i] += 1
            remap.append(i)
        tris = set()
        for a, b, c in m["t"]:
            a, b, c = remap[a], remap[b], remap[c]
            if a != b and b != c and a != c:
                tris.add((a, b, c))
        if len(tris) <= max_tris:
            return {**m, "v": [(p[0] / n, p[1] / n, p[2] / n) for p, n in zip(nv, cnt)], "t": list(tris),
                    "simplified": len(m["t"])}
        cell *= 1.4
    return {**m, "v": [(p[0] / n, p[1] / n, p[2] / n) for p, n in zip(nv, cnt)], "t": list(tris)[:max_tris],
            "simplified": len(m["t"])}


def bounds(meshes):
    xs = [v[0] for m in meshes for v in m["v"]]
    ys = [v[1] for m in meshes for v in m["v"]]
    zs = [v[2] for m in meshes for v in m["v"]]
    return (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)) if xs else None


SOLID_RGB = ["#e8a93a", "#5fd3ee", "#d94f70", "#7fbc41", "#a78bfa", "#f4a261", "#2ec4b6", "#e76f51", "#9ad1d4",
             "#c9ada7"]


def for_scene(meshes, origin, budget=MAX_TRIS_HTML):
    """Lista leve para o HTML (coordenadas relativas à origem da cena)."""
    total = sum(len(m["t"]) for m in meshes) or 1
    out = []
    for i, m in enumerate(meshes):
        share = max(500, int(budget * len(m["t"]) / total))
        s = simplify(m, share)
        ox, oy = origin
        out.append({"name": s["name"], "file": s.get("file", ""), "color": SOLID_RGB[i % len(SOLID_RGB)],
                    "v": [round(c, 2) for x, y, z in s["v"] for c in (x - ox, y - oy, z)],
                    "t": [k for tri in s["t"] for k in tri], "n_orig": len(m["t"]), "n": len(s["t"])})
    return out


def check_crs(meshes, scene_origin, scene_meters, tol_factor=50.0):
    """Aviso quando o sólido está longe dos furos (CRS diferente ou coordenadas locais)."""
    b = bounds(meshes)
    if not b:
        return ""
    cx, cy = (b[0] + b[3]) / 2, (b[1] + b[4]) / 2
    d = math.hypot(cx - scene_origin[0], cy - scene_origin[1])
    lim = max(5000.0, tol_factor * max(scene_meters, 100.0) / 10)
    if d > lim:
        return (tr_("o sólido está a {0:,.1f} km dos furos – confira se foi exportado no mesmo sistema de coordenadas do projeto").format(d / 1000)).replace(",", "X").replace(".", ",").replace("X", ".")
    return ""


def safe_name(s):
    return re.sub(r"[^\w\-. ]", "_", s)[:60]
