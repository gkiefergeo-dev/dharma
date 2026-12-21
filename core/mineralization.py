# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tratamento dos assays de sondagem: intercepções mineralizadas, superfícies e estatística.

**Intercepções** (por furo, para um elemento e um teor de corte):
- começa numa amostra ≥ corte e segue enquanto o composto continua ≥ corte;
- aceita estéril interno até `max_waste` m seguidos, só se depois dele vier minério e o composto
  (ponderado pelo comprimento) continuar ≥ corte – a regra usual de "incluindo diluição";
- lacuna de amostragem > `max_gap` m fecha a intercepção;
- intercepção com menos de `min_len` m é descartada.

**Por furo** (para as superfícies): espessura mineralizada (soma das intercepções, ao longo do furo ou na
vertical), teor médio ponderado, teor × espessura (GT), profundidade e cota do topo da mineralização.
Furo sem intercepção entra com espessura 0 e GT 0 (fecha as isópacas); teor e topo só onde há minério.

**Superfícies:** grades IDW (geochem.interpolate, sem log) + isolinhas: isópacas (espessura), isoteores (teor
médio), GT e topo da mineralização (cota). A posição de cada furo é a do meio da intercepção principal (furo
inclinado fica no lugar certo); furo estéril usa o ponto a meia profundidade.

**Estatística:** por elemento (n, mínimo, quartis, P90, P97,5, máximo, média aritmética e ponderada pelo
comprimento, CV) e correlação de Spearman entre elementos analisados no mesmo intervalo."""
from .i18n import tr_
import math
import os
import re
import sqlite3

from osgeo import ogr

from . import geochem as G
from . import sections as S


def elements(gpkg):
    return S.assay_elements(gpkg)


def intercepts(rows, cutoff, min_len=1.0, max_waste=2.0, max_gap=0.5):
    """rows: [(from, to, grade)] ordenados de um furo. Devolve [{from_m, to_m, len, grade, gt, n}]."""
    out = []
    iv = [(float(a), float(b), float(g)) for a, b, g in rows if a is not None and b is not None and g is not None
          and b > a]
    i = 0
    while i < len(iv):
        if iv[i][2] < cutoff:
            i += 1
            continue
        a0, b0, g0 = iv[i]
        acc_l, acc_m, end, j, n = b0 - a0, (b0 - a0) * g0, i, i + 1, 1
        while j < len(iv):
            if iv[j][0] - iv[j - 1][1] > max_gap:
                break
            if iv[j][2] >= cutoff:
                acc_l += iv[j][1] - iv[j][0]
                acc_m += (iv[j][1] - iv[j][0]) * iv[j][2]
                end, n, j = j, n + 1, j + 1
                continue
            # estéril interno: procura o próximo minério dentro do limite de diluição
            k, waste_l, waste_m, ok = j, 0.0, 0.0, False
            while k < len(iv) and iv[k][2] < cutoff:
                if k > j and iv[k][0] - iv[k - 1][1] > max_gap:
                    break
                waste_l += iv[k][1] - iv[k][0]
                waste_m += (iv[k][1] - iv[k][0]) * iv[k][2]
                if waste_l > max_waste:
                    break
                k += 1
            if waste_l <= max_waste and k < len(iv) and iv[k][2] >= cutoff and iv[k][0] - iv[k - 1][1] <= max_gap:
                ll = acc_l + waste_l + (iv[k][1] - iv[k][0])
                mm = acc_m + waste_m + (iv[k][1] - iv[k][0]) * iv[k][2]
                if mm / ll >= cutoff:
                    acc_l, acc_m, end, n, j, ok = ll, mm, k, n + (k - j) + 1, k + 1, True
            if not ok:
                break
        a, b = iv[i][0], iv[end][1]
        if acc_l >= min_len:
            out.append({"from_m": round(a, 3), "to_m": round(b, 3), "len": round(acc_l, 3),
                        "grade": acc_m / acc_l, "gt": acc_m, "n": n})
        i = end + 1
    return out


def per_hole(gpkg, element, cutoff, min_len=1.0, max_waste=2.0, vertical=False, max_gap=0.5):
    """Uma linha por furo com análise do elemento: posição, espessura, teor, GT, topo e intercepções."""
    holes = S.load_holes(gpkg)
    assays = S.load_assays(gpkg, element)
    out = []
    for hid, rows in assays.items():
        h = holes.get(hid)
        if h is None:
            continue
        ints = intercepts(rows, cutoff, min_len, max_waste, max_gap)
        thick, mass = 0.0, 0.0
        for it in ints:
            if vertical:
                z0, z1 = h.at(it["from_m"])[2], h.at(it["to_m"])[2]
                L = abs(z0 - z1)
            else:
                L = it["len"]
            it["esp"] = L
            thick += L
            mass += L * it["grade"]
        main = max(ints, key=lambda x: x["gt"]) if ints else None
        ref = ((main["from_m"] + main["to_m"]) / 2.0) if main else min(h.length, max(r[1] for r in rows)) / 2.0
        x, y, z = h.at(ref)
        top = ints[0]["from_m"] if ints else None
        out.append({"hole_id": hid, "x": x, "y": y, "z_ref": z, "n_int": len(ints),
                    "espessura": round(thick, 2), "teor": (mass / thick) if thick else None,
                    "gt": round(mass, 3), "topo_prof": top, "topo_cota": round(h.at(top)[2], 1) if ints else None,
                    "intercepcoes": "; ".join(f"{i['from_m']:g}–{i['to_m']:g} m: {i['len']:.1f} m @ {_fmt(i['grade'])}"
                                              for i in ints),
                    "_ints": ints})
    return out


def _fmt(v):
    a = abs(v)
    return f"{v:.0f}" if a >= 100 else f"{v:.2f}" if a >= 1 else f"{v:.3g}"


def write_holes(gpkg, name, rows, epsg, element, cutoff):
    ds, lyr = G._new_layer(gpkg, name, epsg, ogr.wkbPoint, [
        ("hole_id", ogr.OFTString), ("elemento", ogr.OFTString), ("corte", ogr.OFTReal), ("n_int", ogr.OFTInteger),
        ("espessura", ogr.OFTReal), ("teor", ogr.OFTReal), ("gt", ogr.OFTReal), ("topo_prof", ogr.OFTReal),
        ("topo_cota", ogr.OFTReal), ("intercepcoes", ogr.OFTString)])
    lyr.StartTransaction()
    for r in rows:
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField("hole_id", r["hole_id"])
        f.SetField("elemento", element)
        f.SetField("corte", float(cutoff))
        for k in ("n_int", "espessura", "teor", "gt", "topo_prof", "topo_cota"):
            if r[k] is not None:
                f.SetField(k, r[k])
        f.SetField("intercepcoes", r["intercepcoes"][:250])
        f.SetGeometry(ogr.CreateGeometryFromWkt(f"POINT ({r['x']} {r['y']})"))
        lyr.CreateFeature(f)
    lyr.CommitTransaction()
    del lyr, ds


def levels(vals, n=8):
    vals = [v for v in vals if v is not None and not math.isnan(v)]
    if not vals:
        return []
    lo, hi = min(vals), max(vals)
    span = hi - lo
    if span <= 0:
        return [lo]
    raw = span / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    first = math.ceil(lo / step) * step
    out, v = [], first
    while v <= hi + 1e-9 and len(out) < 40:
        out.append(round(v, 10))
        v += step
    return out


SURFACES = [("espessura", "isopacas", "Isópacas – espessura mineralizada (m)", True),
            ("teor", "isoteores", "Isoteores – teor médio da mineralização", False),
            ("gt", "gt", "Teor × espessura (GT)", True),
            ("topo_cota", "topo", "Topo da mineralização (cota, m)", False)]


def surfaces(gpkg, rows, epsg, out_dir, prefix, cell=None, which=("espessura", "teor", "gt", "topo_cota"),
             power=2.0, radius=None):
    """Grades + isolinhas. Devolve [{chave, titulo, tif, contornos (camada), niveis, n_pts}] e avisos."""
    os.makedirs(out_dir, exist_ok=True)
    xy = [(r["x"], r["y"]) for r in rows]
    if len(xy) < 3:
        raise ValueError(tr_("são precisos pelo menos 3 furos com análise do elemento"))
    cell = cell or G.suggest_cell(xy)[0]
    res, notes = [], []
    for key, suf, title, with_zero in SURFACES:
        if key not in which:
            continue
        pts = [(r["x"], r["y"], r[key]) for r in rows if r[key] is not None and (with_zero or r["n_int"])]
        if len(pts) < 3:
            notes.append(tr_("{0}: menos de 3 furos com valor – não gerada").format(title))
            continue
        tif = os.path.join(out_dir, f"{prefix}_{suf}.tif")
        try:
            g = G.interpolate(pts, tif, epsg, cell, method="idw", radius=radius, power=power, use_log=False)
        except ValueError as e:
            notes.append(f"{title}: {e}")
            continue
        lv = levels([p[2] for p in pts])
        if key in ("espessura", "gt"):
            lv = [v for v in lv if v > 0]
        name = f"{prefix}_{suf}"
        n = G.contours(tif, gpkg, name, lv, epsg)
        res.append({"chave": key, "titulo": title, "tif": tif, "camada": name, "niveis": lv, "n_linhas": n,
                    "n_pts": len(pts), "cell": g["cell"]})
    return res, notes


def layer_prefix(element, cutoff):
    c = (f"{cutoff:g}").replace(".", "p").replace("-", "m")
    return re.sub(r"[^A-Za-z0-9_]", "_", f"min_{element}_{c}").lower()


# ----------------------------------------------------------------------
# Estatística dos assays
# ----------------------------------------------------------------------
def _pct(v, q):
    return G._pct(v, q)


def stats(gpkg):
    """[{elemento, unidade, n, min, p25, p50, media, media_pond, p75, p90, p975, max, cv}]"""
    con = sqlite3.connect(gpkg)
    try:
        rows = con.execute("SELECT element, units, grade, to_m - from_m FROM assays WHERE grade IS NOT NULL "
                           "AND element IS NOT NULL").fetchall()
    finally:
        con.close()
    by = {}
    for e, u, g, L in rows:
        d = by.setdefault(e, {"u": u or "", "v": [], "w": []})
        d["v"].append(float(g))
        d["w"].append(float(L) if L and L > 0 else 1.0)
    out = []
    for e, d in sorted(by.items(), key=lambda kv: -len(kv[1]["v"])):
        v = sorted(d["v"])
        n = len(v)
        m = sum(v) / n
        sd = math.sqrt(sum((x - m) ** 2 for x in v) / (n - 1)) if n > 1 else 0.0
        mw = sum(g * w for g, w in zip(d["v"], d["w"])) / sum(d["w"])
        out.append({"elemento": e, "unidade": d["u"], "n": n, "min": v[0], "p25": _pct(v, 25), "p50": _pct(v, 50),
                    "media": m, "media_pond": mw, "p75": _pct(v, 75), "p90": _pct(v, 90), "p975": _pct(v, 97.5),
                    "max": v[-1], "cv": (sd / m) if m else None})
    return out


def correlation(gpkg, els=None, min_pairs=10):
    """Spearman entre elementos analisados no mesmo intervalo (furo, de, até). (elementos, matriz, n)"""
    import numpy as np
    con = sqlite3.connect(gpkg)
    try:
        rows = con.execute("SELECT hole_id, from_m, to_m, element, grade FROM assays WHERE grade IS NOT NULL").fetchall()
    finally:
        con.close()
    tab = {}
    for h, a, b, e, g in rows:
        tab.setdefault((h, round(a or 0, 2), round(b or 0, 2)), {})[e] = g
    els = els or [s["elemento"] for s in stats(gpkg)][:15]
    full = [r for r in tab.values() if all(e in r for e in els)]
    if len(full) < min_pairs and len(els) > 2:       # muitos elementos: usa os mais analisados juntos
        cnt = {e: sum(e in r for r in tab.values()) for e in els}
        els = sorted(els, key=lambda e: -cnt[e])
        while len(els) > 2 and len([r for r in tab.values() if all(e in r for e in els)]) < min_pairs:
            els.pop()
        full = [r for r in tab.values() if all(e in r for e in els)]
    if len(els) < 2 or len(full) < min_pairs:
        return els, None, len(full)
    X = np.array([[r[e] for e in els] for r in full], dtype=float)
    return els, G.spearman(X), len(full)


def thresholds(gpkg, element):
    """Limiares de anomalia do elemento pelos métodos do módulo de geoquímica (percentis, Tukey, MAD, C–A)."""
    con = sqlite3.connect(gpkg)
    try:
        v = [float(g) for (g,) in con.execute("SELECT grade FROM assays WHERE element = ? AND grade > 0",
                                              (element,))]
    finally:
        con.close()
    if len(v) < 10:
        return []
    return G.compare_methods(v)
