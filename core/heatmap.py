# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Mapas de calor da Data Intelligence: favorabilidade por bem mineral numa grade regular.

Cada célula recebe a mesma nota usada nos alvos para requerimento (intel._favor), agora contínua:
  0,45 · afinidade litológica da célula (geologia 1:1M)
+ 0,40 · saturação da soma das ocorrências e depósitos do bem, com decaimento exponencial de 2 km
+ 0,15 · saturação das lavras do bem (mineralização comprovada) a até 3 km, com decaimento de 1 km
Com as bases complementares do SGB baixadas, entram também (pesos renormalizados):
+ 0,15 · geoquímica regional do bem (bateia, pintas, anomalias ≥ P95), decaimento de 1,2 km
+ 0,10 · proximidade de zonas de cisalhamento/falhas (só bens de controle estrutural), decaimento de 1,5 km
multiplicada pelo potencial regional do bem (0,55 + 0,45 · nota/100) e levada a 0–100. Só critérios
geológicos. Faixas da legenda: muito alta ≥ 70, alta ≥ 55, média ≥ 40, baixa ≥ 15 (abaixo, transparente).

Também a densidade de ocorrências (kernel quártico ponderado pela importância).
Só usa GDAL/OGR e numpy (testável fora do QGIS).
"""
import math
import os

import numpy as np
from osgeo import gdal, ogr, osr

from . import intel as I

gdal.UseExceptions()
ogr.UseExceptions()

CLASSES = [(70.0, "Muito alta", "215,25,28"), (55.0, "Alta", "253,174,97"), (40.0, "Média", "255,255,140"),
           (15.0, "Baixa", "171,221,164")]
W_LITHO, W_OCC, W_CLAIM = 0.45, 0.40, 0.15
W_GEOQ, W_STRUCT = 0.15, 0.10


def _srs(epsg):
    s = osr.SpatialReference()
    s.ImportFromEPSG(int(epsg))
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


class _Tr:
    def __init__(self, epsg):
        self.geo, self.utm = _srs(4674), _srs(epsg)

    def u(self, g):
        g = g.Clone()
        src = g.GetSpatialReference() or self.geo
        src = src.Clone()
        src.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        g.AssignSpatialReference(src)
        g.TransformTo(self.utm)
        return g


def occ_weight(o):
    w = I.IMPORTANCE_W.get(I._plain(o.get("importancia")), 1.0) * I.STATUS_W.get(I._plain(o.get("status")), 1.0)
    return w * (0.8 if o.get("fonte") == "USGS MRDS" else 1.0)


def _grid(res, cell):
    tr = _Tr(res["utm_epsg"])
    buf = tr.u(res["buffer_geo"])
    minx, maxx, miny, maxy = buf.GetEnvelope()
    nx = max(int(math.ceil((maxx - minx) / cell)), 2)
    ny = max(int(math.ceil((maxy - miny) / cell)), 2)
    gt = (minx, cell, 0.0, maxy, 0.0, -cell)
    xs = minx + (np.arange(nx) + 0.5) * cell
    ys = maxy - (np.arange(ny) + 0.5) * cell
    return tr, buf, gt, nx, ny, xs, ys


def _rasterize(geoms_vals, gt, nx, ny, epsg, all_touched=False, mode="max"):
    """Queima valores de polígonos numa grade (o maior valor vence)."""
    drv = gdal.GetDriverByName("MEM")
    out = np.zeros((ny, nx))
    for g, v in sorted(geoms_vals, key=lambda gv: gv[1]):
        if v <= 0:
            continue
        ds = drv.Create("", nx, ny, 1, gdal.GDT_Byte)
        ds.SetGeoTransform(gt)
        ds.SetProjection(_srs(epsg).ExportToWkt())
        mem = ogr.GetDriverByName("Memory").CreateDataSource("r")
        lyr = mem.CreateLayer("r", _srs(epsg), ogr.wkbPolygon)
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetGeometry(g)
        lyr.CreateFeature(f)
        gdal.RasterizeLayer(ds, [1], lyr, burn_values=[1], options=["ALL_TOUCHED=TRUE"] if all_touched else [])
        m = ds.GetRasterBand(1).ReadAsArray().astype(bool)
        out = np.maximum(out, np.where(m, v, 0.0)) if mode == "max" else out + np.where(m, v, 0.0)
    return out


def _dist_to_geom(g, X, Y, cell, inside_mask=None, maxd=None):
    """Distância (m) de cada centro de célula até a geometria (pontos densificados da borda)."""
    pts = []
    gg = g.Clone()
    gg.Segmentize(max(cell, 25.0))
    b = gg.GetBoundary() if ogr.GT_Flatten(gg.GetGeometryType()) in (ogr.wkbPolygon, ogr.wkbMultiPolygon) else gg

    def collect(geom):
        n = geom.GetGeometryCount()
        if n:
            for i in range(n):
                collect(geom.GetGeometryRef(i))
        else:
            pts.extend(geom.GetPoints() or [])
    collect(b)
    if not pts:
        return np.full(X.shape, np.inf)
    P = np.asarray([p[:2] for p in pts])
    env = g.GetEnvelope()
    d = np.full(X.shape, np.inf)
    sel = np.ones(X.shape, bool)
    if maxd is not None:
        sel = (X >= env[0] - maxd) & (X <= env[1] + maxd) & (Y >= env[2] - maxd) & (Y <= env[3] + maxd)
    if sel.any():
        xs, ys = X[sel], Y[sel]
        best = np.full(xs.shape, np.inf)
        for i in range(0, len(P), 400):
            q = P[i:i + 400]
            dd = np.hypot(xs[:, None] - q[None, :, 0], ys[:, None] - q[None, :, 1]).min(axis=1)
            best = np.minimum(best, dd)
        d[sel] = best
    if inside_mask is not None:
        d[inside_mask] = 0.0
    return d


def favorability(res, bem, cell=None, out_tif=None):
    """Grade de favorabilidade (0–100) de um bem; None fora do raio. Retorna (array, gt, epsg, stats)."""
    pot = next((p for p in res["potential"] if p["bem"] == bem), None)
    nota = pot["nota"] if pot else 0.0
    area_km2 = res.get("buffer_km2") or 100.0
    if not cell:
        cell = max(50.0, round(math.sqrt(area_km2 * 1e6 / 90000.0) / 10.0) * 10.0)   # ~300×300 células
    tr, buf, gt, nx, ny, xs, ys = _grid(res, cell)
    epsg = res["utm_epsg"]
    X, Y = np.meshgrid(xs, ys)
    inside = _rasterize([(buf, 1.0)], gt, nx, ny, epsg) > 0
    # litologia
    lit_geoms = []
    for r in res.get("lithologies", []):
        aff = r.get("_aff") or _parse_aff(r.get("afinidade"))
        w = aff.get(bem, 0.0)
        if w > 0 and r.get("geom") is not None:
            lit_geoms.append((tr.u(r["geom"]), w))
    lit = np.minimum(_rasterize(lit_geoms, gt, nx, ny, epsg), 1.0)
    # ocorrências
    occ = np.zeros(X.shape)
    occ_pts = []
    for o in res.get("occurrences", []):
        if bem not in str(o.get("substancias", "")).split(", ") or o.get("geom") is None:
            continue
        g = tr.u(o["geom"])
        w = occ_weight(o)
        occ_pts.append((g.GetX(), g.GetY(), w))
        occ += w * np.exp(-np.hypot(X - g.GetX(), Y - g.GetY()) / 2000.0)
    # processos
    cl = np.zeros(X.shape)
    for c in res.get("claims", []):
        if bem not in str(c.get("substancia", "")).split(", ") or c.get("geom") is None:
            continue
        g = tr.u(c["geom"])
        m_in = _rasterize([(g, 1.0)], gt, nx, ny, epsg) > 0
        d = _dist_to_geom(g, X, Y, cell, m_in, maxd=3000.0)
        cl += np.where(d < 3000.0, I.mineral_weight(c.get("fase")) * np.exp(-d / 1000.0), 0.0)
    parts = [(W_LITHO, lit), (W_OCC, 1 - np.exp(-occ / 2.0)), (W_CLAIM, 1 - np.exp(-cl / 3.0))]
    xo = res.get("extra") or {}
    pos = [p for p in xo.get("positives", []) if p.get("bem") == bem and p.get("geom") is not None]
    if pos or xo.get("samples"):
        gq = np.zeros(X.shape)
        for p in pos:
            g = tr.u(p["geom"])
            gq += p.get("peso", 0.6) * np.exp(-np.hypot(X - g.GetX(), Y - g.GetY()) / 1200.0)
        parts.append((W_GEOQ, 1 - np.exp(-gq / 1.2)))
    from .evidence_extra import STRUCTURAL
    if xo.get("faults") and bem in STRUCTURAL:
        st = np.zeros(X.shape)
        for x in xo["faults"]:
            if x.get("peso", 0) < 0.7 or x.get("geom") is None:
                continue
            d = _dist_to_geom(tr.u(x["geom"]), X, Y, cell, None, maxd=6000.0)
            st = np.maximum(st, x["peso"] * np.exp(-d / 1500.0))
        parts.append((W_STRUCT, st))
    raw = sum(w * a for w, a in parts) / sum(w for w, _ in parts)
    score = 100.0 * raw * (0.55 + 0.45 * nota / 100.0)
    score = np.where(inside, score, -1.0)
    stats = {"bem": bem, "nota": nota, "cell": cell, "nx": nx, "ny": ny, "max": float(score[inside].max()) if inside.any() else 0.0,
             "classes": {lab: float((score >= lim).sum() * cell * cell / 1e4) for lim, lab, _ in CLASSES},
             "occ_pts": occ_pts}
    if out_tif:
        write(out_tif, score, gt, epsg, -1.0)
    return score, gt, epsg, stats


def best_of(res, bens, cell=None, out_tif=None):
    """Máximo entre vários bens (e o índice do bem vencedor numa 2ª banda)."""
    best = idx = gt = epsg = None
    for i, b in enumerate(bens):
        s, gt, epsg, _ = favorability(res, b, cell)
        if best is None:
            best, idx = s, np.where(s >= 0, i + 1, 0)
        else:
            win = s > best
            best = np.where(win, s, best)
            idx = np.where(win, i + 1, idx)
    if out_tif and best is not None:
        write(out_tif, best, gt, epsg, -1.0)
    return best, idx, gt, epsg


def kernel_density(res, bem=None, radius=2000.0, cell=None, out_tif=None):
    """Densidade de ocorrências (kernel quártico), ponderada pela importância (ocorr./km²)."""
    area_km2 = res.get("buffer_km2") or 100.0
    if not cell:
        cell = max(50.0, round(math.sqrt(area_km2 * 1e6 / 90000.0) / 10.0) * 10.0)
    tr, buf, gt, nx, ny, xs, ys = _grid(res, cell)
    X, Y = np.meshgrid(xs, ys)
    dens = np.zeros(X.shape)
    n = 0
    for o in res.get("occurrences", []):
        if o.get("geom") is None or (bem and bem not in str(o.get("substancias", "")).split(", ")):
            continue
        g = tr.u(o["geom"])
        d2 = ((X - g.GetX()) ** 2 + (Y - g.GetY()) ** 2) / radius ** 2
        dens += occ_weight(o) * np.where(d2 < 1, (1 - d2) ** 2, 0.0) * 3.0 / (math.pi * (radius / 1000.0) ** 2)
        n += 1
    inside = _rasterize([(buf, 1.0)], gt, nx, ny, res["utm_epsg"]) > 0
    dens = np.where(inside, dens, -1.0)
    if out_tif:
        write(out_tif, dens, gt, res["utm_epsg"], -1.0)
    return dens, n


def zones(score, gt, epsg, gpkg, name, bem, min_class="Alta"):
    """Polígonos das zonas de favorabilidade muito alta e alta, em SIRGAS 2000 (4674)."""
    lims = {lab: lim for lim, lab, _ in CLASSES}
    cls = np.zeros(score.shape, dtype="uint8")
    for k, (lim, lab, _) in enumerate(CLASSES[::-1], 1):
        cls[score >= lim] = k
    keep = {lab: len(CLASSES) - i for i, (_, lab, _) in enumerate(CLASSES)}
    floor = keep[min_class]
    cls[cls < floor] = 0
    ny, nx = score.shape
    mem = gdal.GetDriverByName("MEM").Create("", nx, ny, 1, gdal.GDT_Byte)
    mem.SetGeoTransform(gt)
    mem.SetProjection(_srs(epsg).ExportToWkt())
    b = mem.GetRasterBand(1)
    b.WriteArray(cls)
    b.SetNoDataValue(0)
    tmp = ogr.GetDriverByName("Memory").CreateDataSource("z")
    tl = tmp.CreateLayer("z", _srs(epsg), ogr.wkbPolygon)
    tl.CreateField(ogr.FieldDefn("k", ogr.OFTInteger))
    gdal.Polygonize(b, b.GetMaskBand(), tl, 0)
    ds = ogr.Open(gpkg, 1)
    if ds.GetLayerByName(name) is not None:
        ds.DeleteLayer(name)
    lyr = ds.CreateLayer(name, _srs(4674), ogr.wkbMultiPolygon, ["OVERWRITE=YES"])
    for fn, ft in (("bem", ogr.OFTString), ("classe", ogr.OFTString), ("nota_min", ogr.OFTReal),
                   ("area_ha", ogr.OFTReal)):
        lyr.CreateField(ogr.FieldDefn(fn, ft))
    inv = {v: k for k, v in keep.items()}
    cell_a = abs(gt[1] * gt[5])
    n = 0
    lyr.StartTransaction()
    for f in tl:
        g = f.GetGeometryRef()
        if g is None or g.GetArea() < 2 * cell_a:
            continue
        lab = inv[f.GetField("k")]
        area = g.GetArea() / 1e4
        g = g.SimplifyPreserveTopology(math.sqrt(cell_a) * 0.4)
        g.AssignSpatialReference(_srs(epsg))
        g.TransformTo(_srs(4674))
        o = ogr.Feature(lyr.GetLayerDefn())
        o.SetField("bem", bem)
        o.SetField("classe", lab)
        o.SetField("nota_min", lims[lab])
        o.SetField("area_ha", area)
        o.SetGeometry(ogr.ForceToMultiPolygon(g))
        lyr.CreateFeature(o)
        n += 1
    lyr.CommitTransaction()
    ds = None
    return n


def write(path, arr, gt, epsg, nodata):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    drv = gdal.GetDriverByName("GTiff")
    if os.path.exists(path):
        drv.Delete(path)
    ds = drv.Create(path, arr.shape[1], arr.shape[0], 1, gdal.GDT_Float32, ["COMPRESS=DEFLATE"])
    ds.SetGeoTransform(gt)
    ds.SetProjection(_srs(epsg).ExportToWkt())
    b = ds.GetRasterBand(1)
    b.SetNoDataValue(nodata)
    b.WriteArray(arr.astype("float32"))
    b.ComputeStatistics(False)
    ds = None


def _parse_aff(text):
    import re
    out = {}
    for part in str(text or "").split(", "):
        m = re.match(r"^(.*)\s([\d.]+)$", part.strip())
        if m:
            out[m.group(1)] = float(m.group(2))
    return out
