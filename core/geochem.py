# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tratamento de dados geoquímicos de superfície (solo, sedimento de corrente, sedimento, rocha).

Produtos usuais da prospecção geoquímica:
  * estatística descritiva por elemento e por tipo de amostra (nunca mistura populações), com
    controles QAQC fora do cálculo e valores <LD contados à parte;
  * limiares de anomalia por vários métodos, lado a lado:
      - percentis (P50, P75, P90, P95, P98);
      - boxplot de Tukey em log (cerca interna Q3 + 1,5·IQR) – Tukey (1977), recomendado por
        Reimann et al. (2005);
      - mediana + 2 MAD em log (robusto) – Reimann et al. (2005);
      - média + 2 DP em log (clássico, Hawkes & Webb 1962; tende a dar limiares arbitrários);
      - concentração–área fractal (C–A) – Cheng et al. (1994), quebras no gráfico log–log;
  * nivelamento opcional por litologia/unidade/bacia (limiar de cada grupo);
  * grade interpolada (IDW, triangulação ou média móvel), sempre sobre log10 do teor;
  * isolinhas de isoteor nos limiares e zonas anômalas (polígonos);
  * bacias de captação das amostras de sedimento de corrente a partir de um MDE (não se
    interpola sedimento de corrente: a amostra representa a bacia a montante);
  * multielementar: correlação de Spearman, índice aditivo de z-scores e PCA sobre clr.

Só usa GDAL/OGR e numpy (testável fora do QGIS).
"""
from .i18n import tr_
import heapq
import math
import os
import re
import sqlite3

import numpy as np
from osgeo import gdal, ogr, osr

gdal.UseExceptions()
ogr.UseExceptions()

ORIGINAL_QC = {"", "original", "orig", "amostra", "normal", "regular"}
METHODS = [("pct", "Percentis (P50 · P75 · P90 · P95 · P98)"),
           ("tukey", "Boxplot de Tukey em log (cerca interna)"),
           ("mad", "Mediana + 2 MAD em log (robusto)"),
           ("msd", "Média + 2 DP em log (clássico)"),
           ("ca", "Concentração–área fractal (C–A)")]
METHOD_NAMES = dict(METHODS)
INTERP = [("idw", "IDW (inverso da distância²)"), ("linear", "Triangulação linear"),
          ("average", "Média móvel")]

# cores das classes (da mais baixa à mais alta); a última é sempre a anomalia forte
CLASS_COLORS = {
    6: ["189,189,189", "43,131,186", "171,221,164", "255,255,100", "253,174,97", "215,25,28"],
    5: ["189,189,189", "43,131,186", "171,221,164", "253,174,97", "215,25,28"],
    4: ["189,189,189", "171,221,164", "253,174,97", "215,25,28"],
    3: ["189,189,189", "253,174,97", "215,25,28"],
    2: ["189,189,189", "215,25,28"],
}


def _safe_col(col):
    if not re.match(r"^[A-Za-z][A-Za-z0-9_]*$", col or ""):
        raise ValueError(tr_("nome de coluna inválido: {0}").format(col))
    return col


def unit_of(col):
    u = col.split("_", 1)[1] if "_" in col else ""
    return {"pct": "%", "gt": "g/t"}.get(u, u)


# ----------------------------------------------------------------------
# Leitura
# ----------------------------------------------------------------------
def latest_results(gpkg, col):
    """{sample_id: valor} – última análise de cada amostra (ordem de importação)."""
    col = _safe_col(col)
    con = sqlite3.connect(gpkg)
    try:
        rows = con.execute(f'SELECT sample_id, "{col}" FROM lab_results WHERE "{col}" IS NOT NULL '  # nosec B608 - coluna validada
                           'ORDER BY fid').fetchall()
    finally:
        con.close()
    return {str(s): float(v) for s, v in rows if s is not None}


def censored(gpkg, col):
    """{sample_id: 'lt'|'gt'} – valores informados como <LD / >LS no certificado."""
    con = sqlite3.connect(gpkg)
    try:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'lab_censored'").fetchone():
            return {}
        rows = con.execute("SELECT sample_id, flag FROM lab_censored WHERE element = ? ORDER BY fid", (col,)).fetchall()
    finally:
        con.close()
    return {str(s): f for s, f in rows}


def detection_limit(gpkg, col):
    """LD informado no certificado (menor valor '<x'), ou None."""
    con = sqlite3.connect(gpkg)
    try:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'lab_censored'").fetchone():
            return None
        r = con.execute("SELECT min(limit_value) FROM lab_censored WHERE element = ? AND flag = 'lt'", (col,)).fetchone()
    finally:
        con.close()
    return float(r[0]) if r and r[0] is not None else None


def samples(gpkg, col, sample_type=None, group_field=None, include_qc=False):
    """Amostras de campo com resultado: [{'sample_id','x','y','v','grupo','cens'}] no CRS do projeto.

    Controles de QAQC (duplicatas, padrões, brancos) ficam fora, salvo include_qc."""
    vals = latest_results(gpkg, col)
    cens = censored(gpkg, col)
    ds = ogr.Open(gpkg)
    lyr = ds.GetLayerByName("geochem_samples")
    if lyr is None:
        return [], None
    srs = lyr.GetSpatialRef()
    epsg = None
    if srs is not None:
        srs = srs.Clone()
        srs.AutoIdentifyEPSG()
        epsg = srs.GetAuthorityCode(None)
    defn = lyr.GetLayerDefn()
    names = {defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())}
    out = []
    for f in lyr:
        sid = str(f.GetField("sample_id") or "")
        if sid not in vals:
            continue
        if sample_type and (f.GetField("sample_type") or "") != sample_type:
            continue
        qc = (f.GetField("qc_type") or "").strip().lower() if "qc_type" in names else ""
        if not include_qc and qc not in ORIGINAL_QC:
            continue
        g = f.GetGeometryRef()
        if g is None:
            continue
        grp = ""
        if group_field and group_field in names:
            grp = str(f.GetField(group_field) or "").strip() or tr_("(sem informação)")
        out.append({"sample_id": sid, "x": g.GetX(), "y": g.GetY(), "v": vals[sid], "grupo": grp,
                    "cens": cens.get(sid, "")})
    ds = None
    return out, (int(epsg) if epsg else None)


# ----------------------------------------------------------------------
# Estatística
# ----------------------------------------------------------------------
def _pct(sorted_v, p):
    k = (len(sorted_v) - 1) * p / 100.0
    lo, hi = int(math.floor(k)), int(math.ceil(k))
    return sorted_v[lo] + (sorted_v[hi] - sorted_v[lo]) * (k - lo)


def describe(values, n_cens=0):
    v = np.asarray([x for x in values if x is not None], float)
    if v.size == 0:
        return None
    s = sorted(v.tolist())
    pos = v[v > 0]
    lg = np.log10(pos) if pos.size else np.array([0.0])
    sd = float(v.std(ddof=1)) if v.size > 1 else 0.0
    mean = float(v.mean())
    skew = float(((v - mean) ** 3).mean() / (sd ** 3)) if sd > 0 else 0.0
    med = float(np.median(v))
    return {"n": int(v.size), "n_cens": int(n_cens), "pct_cens": 100.0 * n_cens / v.size,
            "min": s[0], "max": s[-1], "mean": mean, "sd": sd, "cv": 100.0 * sd / mean if mean else 0.0,
            "median": med, "mad": float(np.median(np.abs(v - med))),
            "gmean": float(10 ** lg.mean()), "log_sd": float(lg.std(ddof=1)) if lg.size > 1 else 0.0,
            "skew": skew,
            **{f"p{p}": _pct(s, p) for p in (5, 25, 50, 75, 90, 95, 98, 99)}}


def _log(values):
    v = np.asarray([x for x in values if x is not None and x > 0], float)
    return np.log10(v)


def _breaks_log(lg, kind):
    if lg.size < 3:
        return None
    if kind == "tukey":
        q1, med, q3 = np.percentile(lg, [25, 50, 75])
        iqr = q3 - q1
        return ([med, q3, q3 + 1.5 * iqr, q3 + 3.0 * iqr],
                ["< mediana", "mediana – Q3", "Q3 – cerca interna (background alto)",
                 tr_("cerca interna – externa · anômalo"), tr_("≥ cerca externa · fortemente anômalo")], 2)
    if kind == "mad":
        med = float(np.median(lg))
        mad = 1.4826 * float(np.median(np.abs(lg - med)))
        return ([med, med + mad, med + 2 * mad, med + 3 * mad],
                ["< mediana", "mediana – +1 MAD", "+1 – +2 MAD (background alto)", tr_("+2 – +3 MAD · anômalo"),
                 tr_("≥ +3 MAD · fortemente anômalo")], 2)
    if kind == "msd":
        m, s = float(lg.mean()), float(lg.std(ddof=1))
        return ([m, m + s, m + 2 * s, m + 3 * s],
                [tr_("< média"), tr_("média – +1 DP"), "+1 – +2 DP (background alto)", tr_("+2 – +3 DP · anômalo"),
                 tr_("≥ +3 DP · fortemente anômalo")], 2)
    return None


def ca_fractal(values, cell_area=1.0, nsteps=60, min_seg=4):
    """Concentração–área (Cheng et al. 1994): log A(≥c) × log c em 3 segmentos retos.

    values: teores das células da grade (ou das amostras – número–tamanho). Retorna
    {'c': [...], 'a': [...], 'breaks': [t1, t2], 'fit': [(x0,x1,a,b) ...]} ou None."""
    v = np.asarray([x for x in values if x is not None and x > 0], float)
    if v.size < 30:
        return None
    lo, hi = np.percentile(v, 1), v.max()
    if hi <= lo:
        return None
    cs = np.logspace(math.log10(lo), math.log10(hi), nsteps)
    sv = np.sort(v)
    counts = sv.size - np.searchsorted(sv, cs, side="left")
    ok = counts > 0
    cs, counts = cs[ok], counts[ok]
    x = np.log10(cs)
    y = np.log10(counts * cell_area)
    n = x.size
    if n < 3 * min_seg:
        return None

    def sse(i, j):
        xx, yy = x[i:j], y[i:j]
        A = np.vstack([xx, np.ones_like(xx)]).T
        coef, res, *_ = np.linalg.lstsq(A, yy, rcond=None)
        r = float(res[0]) if res.size else float(((A @ coef - yy) ** 2).sum())
        return r, coef
    best = None
    for i in range(min_seg, n - 2 * min_seg + 1):
        e1, c1 = sse(0, i)
        for j in range(i + min_seg, n - min_seg + 1):
            e2, c2 = sse(i, j)
            e3, c3 = sse(j, n)
            tot = e1 + e2 + e3
            if best is None or tot < best[0]:
                best = (tot, i, j, c1, c2, c3)
    if best is None:
        return None
    _, i, j, c1, c2, c3 = best
    return {"c": cs.tolist(), "a": (counts * cell_area).tolist(), "breaks": [float(cs[i]), float(cs[j])],
            "fit": [(x[0], x[i - 1], *c1), (x[i], x[j - 1], *c2), (x[j], x[-1], *c3)]}


def class_breaks(values, method="pct", ca_values=None, cell_area=1.0):
    """Limiares de classe em unidades do teor.

    Retorna {'method','breaks':[...], 'labels':[len(breaks)+1], 'anomaly': índice da 1ª classe
    anômala, 'threshold': limiar de anomalia, 'ca': dados do C–A (se for o caso)}."""
    v = [x for x in values if x is not None]
    if len(v) < 5:
        return None
    s = sorted(v)
    out = None
    if method == "pct":
        b = [_pct(s, p) for p in (50, 75, 90, 95, 98)]
        out = {"breaks": b, "labels": ["< P50", "P50 – P75", "P75 – P90", tr_("P90 – P95 · anômalo"), "P95 – P98",
                                       tr_("≥ P98 · fortemente anômalo")], "anomaly": 3}
    elif method in ("tukey", "mad", "msd"):
        r = _breaks_log(_log(v), method)
        if r:
            out = {"breaks": [10 ** x for x in r[0]], "labels": r[1], "anomaly": r[2] + 1}
    elif method == "ca":
        ca = ca_fractal(ca_values if ca_values is not None else v, cell_area)
        if ca:
            out = {"breaks": [_pct(s, 50)] + ca["breaks"],
                   "labels": ["< mediana", "mediana – limiar 1 (background)", tr_("limiar 1 – limiar 2 · anômalo"),
                              tr_("≥ limiar 2 · fortemente anômalo")], "anomaly": 2, "ca": ca}
    if out is None:
        return None
    # limpa: crescente, dentro dos dados
    pairs = [(b, lab) for b, lab in zip(out["breaks"], out["labels"][1:])]
    clean, labels = [], [out["labels"][0]]
    for b, lab in pairs:
        if (not clean or b > clean[-1] * (1 + 1e-9)) and b < s[-1]:
            clean.append(b)
            labels.append(lab)
    anomaly = min(out["anomaly"], len(clean))
    out.update({"method": method, "breaks": clean, "labels": labels, "anomaly": anomaly,
                "threshold": clean[anomaly - 1] if clean else None})
    return out


def compare_methods(values):
    """Limiar de anomalia de cada método (para a tabela do relatório)."""
    out = []
    for m, name in METHODS:
        cb = class_breaks(values, m)
        out.append({"method": m, "name": name, "threshold": cb["threshold"] if cb else None,
                    "strong": cb["breaks"][-1] if cb and cb["breaks"] else None,
                    "n_anom": sum(1 for x in values if cb and cb["threshold"] is not None and x >= cb["threshold"])})
    return out


def classify(value, breaks):
    k = 0
    for b in breaks:
        if value >= b:
            k += 1
    return k


def classify_samples(rows, method, by_group=False, min_group=15, ca_values=None, cell_area=1.0):
    """Classe de cada amostra; com by_group, limiar de cada grupo (litologia/unidade/bacia)
    quando o grupo tem pelo menos min_group amostras (senão usa o limiar geral)."""
    allv = [r["v"] for r in rows]
    general = class_breaks(allv, method, ca_values, cell_area)
    if general is None:
        return None, {}
    per = {}
    if by_group and method == "ca":
        by_group = False          # C–A precisa da grade inteira; por grupo ficaria instável
    if by_group:
        groups = {}
        for r in rows:
            groups.setdefault(r["grupo"], []).append(r["v"])
        for g, vals in groups.items():
            cb = class_breaks(vals, method) if len(vals) >= min_group else None
            per[g] = cb if (cb and cb["breaks"]) else None
    for r in rows:
        cb = per.get(r["grupo"]) if by_group else None
        cb = cb or general
        r["classe"] = classify(r["v"], cb["breaks"])
        r["faixa"] = cb["labels"][r["classe"]]
        r["anomalo"] = int(r["classe"] >= cb["anomaly"])
        r["limiar"] = cb["threshold"]
        r["z"] = (math.log10(r["v"]) - math.log10(cb["threshold"])) if r["v"] > 0 and cb["threshold"] else None
    return general, per


# ----------------------------------------------------------------------
# Espaçamento e interpolação
# ----------------------------------------------------------------------
def nn_spacing(xy):
    """Mediana da distância ao vizinho mais próximo (m)."""
    a = np.asarray(xy, float)
    n = len(a)
    if n < 2:
        return 100.0
    best = np.full(n, np.inf)
    step = 2000
    for i in range(0, n, step):
        d = np.hypot(a[i:i + step, None, 0] - a[None, :, 0], a[i:i + step, None, 1] - a[None, :, 1])
        idx = np.arange(i, min(i + step, n))
        d[np.arange(len(idx)), idx] = np.inf
        best[i:i + step] = d.min(axis=1)
    return float(np.median(best[np.isfinite(best)])) if np.isfinite(best).any() else 100.0


def suggest_cell(xy):
    s = nn_spacing(xy)
    cell = max(s / 4.0, 2.0)
    mag = 10 ** math.floor(math.log10(cell))
    for m in (1, 2, 2.5, 5, 10):
        if cell <= m * mag:
            return float(m * mag), s
    return float(cell), s


def _srs(epsg):
    s = osr.SpatialReference()
    s.ImportFromEPSG(int(epsg))
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


def interpolate(points, out_tif, epsg, cell, method="idw", radius=None, power=2.0, max_points=12,
                use_log=True, margin=None):
    """Grade a partir de [(x, y, v)]. Interpola log10(v) e volta para teor (use_log).

    O raio de busca limita a extrapolação: células sem amostra no raio ficam sem dado."""
    pts = [(x, y, v) for x, y, v in points if v is not None and (v > 0 or not use_log)]
    if len(pts) < 3:
        raise ValueError(tr_("poucas amostras para interpolar (mínimo 3)"))
    xy = [(x, y) for x, y, _ in pts]
    spacing = nn_spacing(xy)
    radius = float(radius or 2.5 * spacing)
    margin = spacing if margin is None else margin
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    minx, maxx = min(xs) - margin, max(xs) + margin
    miny, maxy = min(ys) - margin, max(ys) + margin
    nx = max(int(math.ceil((maxx - minx) / cell)), 2)
    ny = max(int(math.ceil((maxy - miny) / cell)), 2)
    if nx * ny > 16_000_000:
        raise ValueError(tr_("grade grande demais ({0}×{1}); aumente o tamanho da célula").format(nx, ny))
    maxx, miny = minx + nx * cell, maxy - ny * cell
    mem = gdal.GetDriverByName("Memory").Create("", 0, 0, 0, gdal.GDT_Unknown)   # gdal.Grid pede um gdal.Dataset
    lyr = mem.CreateLayer("pts", _srs(epsg), ogr.wkbPoint)
    lyr.CreateField(ogr.FieldDefn("v", ogr.OFTReal))
    for x, y, v in pts:
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField("v", math.log10(v) if use_log else v)
        f.SetGeometry(ogr.CreateGeometryFromWkt(f"POINT ({x} {y})"))
        lyr.CreateFeature(f)
    nodata = -9999.0
    if method == "linear":
        alg = f"linear:radius={radius}:nodata={nodata}"
    elif method == "average":
        alg = f"average:radius1={radius}:radius2={radius}:min_points=1:nodata={nodata}"
    else:
        alg = f"invdistnn:power={power}:radius={radius}:max_points={int(max_points)}:min_points=1:nodata={nodata}"
    tmp = gdal.Grid("/vsimem/dharma_grid.tif", mem, format="GTiff", outputBounds=[minx, maxy, maxx, miny],
                    width=nx, height=ny, outputType=gdal.GDT_Float32, algorithm=alg, zfield="v",
                    outputSRS=_srs(epsg))
    arr = tmp.GetRasterBand(1).ReadAsArray().astype("float64")
    gt = tmp.GetGeoTransform()
    tmp = None
    gdal.Unlink("/vsimem/dharma_grid.tif")
    valid = arr != nodata
    if use_log:
        arr = np.where(valid, 10 ** arr, nodata)
    write_tif(out_tif, arr, gt, epsg, nodata)
    return {"path": out_tif, "cell": cell, "radius": radius, "spacing": spacing, "nx": nx, "ny": ny,
            "values": arr[valid].tolist(), "cell_area": cell * cell}


def write_tif(path, arr, gt, epsg, nodata, dtype=gdal.GDT_Float32):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    drv = gdal.GetDriverByName("GTiff")
    if os.path.exists(path):
        drv.Delete(path)
    ds = drv.Create(path, arr.shape[1], arr.shape[0], 1, dtype, ["COMPRESS=DEFLATE", "TILED=YES"])
    ds.SetGeoTransform(gt)
    ds.SetProjection(_srs(epsg).ExportToWkt())
    b = ds.GetRasterBand(1)
    b.SetNoDataValue(nodata)
    b.WriteArray(arr)
    b.ComputeStatistics(False)
    ds = None


# ----------------------------------------------------------------------
# Saídas vetoriais (GeoPackage do projeto)
# ----------------------------------------------------------------------
def _new_layer(gpkg, name, epsg, gtype, fields):
    ds = ogr.Open(gpkg, 1)
    if ds.GetLayerByName(name) is not None:
        ds.DeleteLayer(name)
    lyr = ds.CreateLayer(name, _srs(epsg), gtype, ["OVERWRITE=YES"])
    for fname, ftype in fields:
        lyr.CreateField(ogr.FieldDefn(fname, ftype))
    return ds, lyr


def layer_name(prefix, col, sample_type):
    st = {"stream_sediment": "sc", "soil": "solo", "sediment": "sed", "rock": "rocha"}.get(sample_type or "", "todas")
    return re.sub(r"[^A-Za-z0-9_]", "_", f"geoq_{col}_{st}_{prefix}").lower()


def contours(grid_tif, gpkg, name, levels, epsg):
    """Isolinhas de isoteor nos níveis dados (unidades do teor)."""
    src = gdal.Open(grid_tif)
    band = src.GetRasterBand(1)
    ds, lyr = _new_layer(gpkg, name, epsg, ogr.wkbLineString, [("id", ogr.OFTInteger), ("teor", ogr.OFTReal)])
    lv = sorted({float(x) for x in levels if x is not None})
    if lv:
        lyr.StartTransaction()
        gdal.ContourGenerate(band, 0.0, 0.0, lv, 1, band.GetNoDataValue(), lyr, 0, 1)
        lyr.CommitTransaction()
    n = lyr.GetFeatureCount()
    del ds, src
    return n


def zones(grid_tif, gpkg, name, breaks, labels, anomaly, epsg, only_anomalous=False):
    """Zonas por classe de teor (polígonos), a partir da grade. Retorna nº de polígonos."""
    src = gdal.Open(grid_tif)
    b = src.GetRasterBand(1)
    arr = b.ReadAsArray().astype("float64")
    nod = b.GetNoDataValue()
    valid = arr != nod
    cls = np.zeros(arr.shape, dtype="uint8")
    for br in breaks:
        cls += (arr >= br).astype("uint8")
    cls[~valid] = 255
    if only_anomalous:
        cls[(cls < anomaly) & valid] = 255
    mem = gdal.GetDriverByName("MEM").Create("", arr.shape[1], arr.shape[0], 1, gdal.GDT_Byte)
    mem.SetGeoTransform(src.GetGeoTransform())
    mem.SetProjection(src.GetProjection())
    mb = mem.GetRasterBand(1)
    mb.WriteArray(cls)
    mb.SetNoDataValue(255)
    tmp = ogr.GetDriverByName("Memory").CreateDataSource("z")
    tl = tmp.CreateLayer("z", _srs(epsg), ogr.wkbPolygon)
    tl.CreateField(ogr.FieldDefn("classe", ogr.OFTInteger))
    gdal.Polygonize(mb, mb.GetMaskBand(), tl, 0)
    cell_area = abs(src.GetGeoTransform()[1] * src.GetGeoTransform()[5])
    ds, lyr = _new_layer(gpkg, name, epsg, ogr.wkbMultiPolygon,
                         [("classe", ogr.OFTInteger), ("faixa", ogr.OFTString), ("anomalo", ogr.OFTInteger),
                          ("teor_min", ogr.OFTReal), ("area_ha", ogr.OFTReal)])
    n = 0
    lyr.StartTransaction()
    for f in tl:
        k = f.GetField("classe")
        g = f.GetGeometryRef()
        if g is None or g.GetArea() < cell_area * 1.5:
            continue
        g = g.SimplifyPreserveTopology(math.sqrt(cell_area) * 0.5)
        o = ogr.Feature(lyr.GetLayerDefn())
        o.SetField("classe", int(k))
        o.SetField("faixa", labels[k] if k < len(labels) else "")
        o.SetField("anomalo", int(k >= anomaly))
        o.SetField("teor_min", float(breaks[k - 1]) if k >= 1 else 0.0)
        o.SetField("area_ha", g.GetArea() / 10000.0)
        o.SetGeometry(ogr.ForceToMultiPolygon(g))
        lyr.CreateFeature(o)
        n += 1
    lyr.CommitTransaction()
    del ds, src, mem
    return n


def save_points(gpkg, name, rows, epsg, extra=()):
    """Camada de pontos com a classe de cada amostra (e campos extras, ex. z-scores)."""
    fields = [("sample_id", ogr.OFTString), ("valor", ogr.OFTReal), ("classe", ogr.OFTInteger),
              ("faixa", ogr.OFTString), ("anomalo", ogr.OFTInteger), ("grupo", ogr.OFTString),
              ("limiar", ogr.OFTReal), ("cens", ogr.OFTString)] + [(e, ogr.OFTReal) for e in extra]
    ds, lyr = _new_layer(gpkg, name, epsg, ogr.wkbPoint, fields)
    lyr.StartTransaction()
    for r in rows:
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField("sample_id", r["sample_id"])
        for k, fk in (("v", "valor"), ("classe", "classe"), ("faixa", "faixa"), ("anomalo", "anomalo"),
                      ("grupo", "grupo"), ("limiar", "limiar"), ("cens", "cens")):
            if r.get(k) is not None:
                f.SetField(fk, r[k])
        for e in extra:
            if r.get(e) is not None and math.isfinite(r[e]):
                f.SetField(e, float(r[e]))
        f.SetGeometry(ogr.CreateGeometryFromWkt(f"POINT ({r['x']} {r['y']})"))
        lyr.CreateFeature(f)
    lyr.CommitTransaction()
    del lyr, ds


# ----------------------------------------------------------------------
# Bacias de captação (sedimento de corrente) a partir de um MDE
# ----------------------------------------------------------------------
_D8 = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def _fill(z, valid):
    """Priority-flood com epsilon (Barnes et al. 2014): remove depressões e dá caimento às planícies."""
    ny, nx = z.shape
    zf = z.copy()
    done = ~valid.copy()
    heap = []
    for r in range(ny):
        for c in range(nx):
            if not valid[r, c]:
                continue
            edge = r in (0, ny - 1) or c in (0, nx - 1)
            if not edge:
                edge = not valid[r - 1:r + 2, c - 1:c + 2].all()
            if edge:
                heapq.heappush(heap, (zf[r, c], r, c))
                done[r, c] = True
    eps = 1e-3
    while heap:
        e, r, c = heapq.heappop(heap)
        for dr, dc in _D8:
            rr, cc = r + dr, c + dc
            if 0 <= rr < ny and 0 <= cc < nx and not done[rr, cc]:
                done[rr, cc] = True
                if zf[rr, cc] <= e:
                    zf[rr, cc] = e + eps
                heapq.heappush(heap, (zf[rr, cc], rr, cc))
    return zf


def _receivers(zf, valid, cx, cy):
    ny, nx = zf.shape
    idx = np.arange(ny * nx).reshape(ny, nx)
    best = np.zeros((ny, nx))
    rcv = idx.copy()
    big = np.where(valid, zf, np.inf)
    pad = np.pad(big, 1, constant_values=np.inf)
    pidx = np.pad(idx, 1, constant_values=-1)
    for dr, dc in _D8:
        nb = pad[1 + dr:1 + dr + ny, 1 + dc:1 + dc + nx]
        ni = pidx[1 + dr:1 + dr + ny, 1 + dc:1 + dc + nx]
        dist = math.hypot(dr * cy, dc * cx)
        with np.errstate(invalid="ignore"):
            slope = (big - nb) / dist
        better = (slope > best) & np.isfinite(slope) & valid
        best = np.where(better, slope, best)
        rcv = np.where(better, ni, rcv)
    return rcv.ravel()


def catchments(dem_path, pts, epsg, gpkg, name, snap_m=None, max_cells=2_500_000, pad_km=5.0,
               stream_tif=None, feedback=None):
    """Bacia de captação exclusiva de cada amostra (a área entre ela e as amostras a montante).

    pts: [{'sample_id','x','y', ...}] no CRS do projeto (epsg). Grava polígonos em `name`
    (campos sample_id + os campos de pts) e, opcionalmente, a rede de drenagem em stream_tif."""
    def say(m):
        if feedback:
            feedback(m)
    xs, ys = [p["x"] for p in pts], [p["y"] for p in pts]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    pad = max(pad_km * 1000.0, 0.5 * max(w, h))
    bounds = (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)
    src = gdal.Open(dem_path)
    gt0 = src.GetGeoTransform()
    s_srs = osr.SpatialReference(wkt=src.GetProjection())
    native = abs(gt0[1])
    if s_srs.IsGeographic():
        native *= 111320.0
    res = max(native, math.sqrt((bounds[2] - bounds[0]) * (bounds[3] - bounds[1]) / max_cells))
    say("Recortando o MDE…")
    wds = gdal.Warp("/vsimem/dharma_dem.tif", src, dstSRS=_srs(epsg).ExportToWkt(), outputBounds=bounds,
                    xRes=res, yRes=res, resampleAlg="bilinear", dstNodata=-32768, outputType=gdal.GDT_Float32)
    z = wds.GetRasterBand(1).ReadAsArray().astype("float64")
    gt = wds.GetGeoTransform()
    wds = src = None
    gdal.Unlink("/vsimem/dharma_dem.tif")
    valid = z > -32000
    if valid.sum() < 100:
        raise ValueError(tr_("o MDE não cobre as amostras"))
    ny, nx = z.shape
    say(tr_("Preenchendo depressões ({0}×{1} células)…").format(nx, ny))
    zf = _fill(z, valid)
    rcv = _receivers(zf, valid, abs(gt[1]), abs(gt[5]))
    say(tr_("Acumulação de fluxo…"))
    order = np.argsort(-np.where(valid, zf, -np.inf).ravel(), kind="stable")
    acc = np.where(valid.ravel(), 1.0, 0.0)
    rl = rcv.tolist()
    al = acc.tolist()
    for i in order.tolist():
        j = rl[i]
        if j != i:
            al[j] += al[i]
    acc = np.asarray(al)
    cell = abs(gt[1])
    snap = snap_m if snap_m else max(2.0 * cell, 60.0)
    lab = np.zeros(ny * nx, dtype=np.int64)
    snapped = []
    for k, p in enumerate(pts, 1):
        c = int((p["x"] - gt[0]) / gt[1])
        r = int((p["y"] - gt[3]) / gt[5])
        rad = max(int(round(snap / cell)), 1)
        r0, r1, c0, c1 = max(r - rad, 0), min(r + rad + 1, ny), max(c - rad, 0), min(c + rad + 1, nx)
        if r0 >= r1 or c0 >= c1:
            snapped.append(None)
            continue
        win = acc.reshape(ny, nx)[r0:r1, c0:c1]
        rr, cc = np.unravel_index(int(np.argmax(win)), win.shape)
        i = (r0 + rr) * nx + (c0 + cc)
        if lab[i] == 0:
            lab[i] = k
        snapped.append(i)
    say(tr_("Delimitando as bacias…"))
    L, P = lab.copy(), rcv.copy()
    for _ in range(64):
        need = L == 0
        if not need.any():
            break
        newL = np.where(need, L[P], L)
        newP = P[P]
        if np.array_equal(newL, L) and np.array_equal(newP, P):
            break
        L, P = newL, newP
    L = L.reshape(ny, nx)
    L[~valid] = 0
    mem = gdal.GetDriverByName("MEM").Create("", nx, ny, 1, gdal.GDT_Int32)
    mem.SetGeoTransform(gt)
    mem.SetProjection(_srs(epsg).ExportToWkt())
    mb = mem.GetRasterBand(1)
    mb.WriteArray(L.astype("int32"))
    mb.SetNoDataValue(0)
    tmp = ogr.GetDriverByName("Memory").CreateDataSource("c")
    tl = tmp.CreateLayer("c", _srs(epsg), ogr.wkbPolygon)
    tl.CreateField(ogr.FieldDefn("k", ogr.OFTInteger))
    gdal.Polygonize(mb, mb.GetMaskBand(), tl, 0)
    geoms = {}
    for f in tl:
        k = f.GetField("k")
        g = f.GetGeometryRef().Clone()
        geoms[k] = g if k not in geoms else geoms[k].Union(g)
    extra = [k for k in pts[0] if k not in ("x", "y", "sample_id") and isinstance(pts[0][k], (int, float, str))]
    ftypes = []
    for k in extra:
        v = pts[0][k]
        ftypes.append((k, ogr.OFTInteger if isinstance(v, bool) or isinstance(v, int) else
                       ogr.OFTReal if isinstance(v, float) else ogr.OFTString))
    ds, lyr = _new_layer(gpkg, name, epsg, ogr.wkbMultiPolygon,
                         [("sample_id", ogr.OFTString), ("area_km2", ogr.OFTReal)] + ftypes)
    n = 0
    lyr.StartTransaction()
    for k, g in geoms.items():
        p = pts[k - 1]
        g = g.SimplifyPreserveTopology(cell * 0.5)
        o = ogr.Feature(lyr.GetLayerDefn())
        o.SetField("sample_id", p["sample_id"])
        o.SetField("area_km2", g.GetArea() / 1e6)
        for fk, ft in ftypes:
            v = p.get(fk)
            if v is None or (isinstance(v, float) and not math.isfinite(v)):
                continue
            o.SetField(fk, int(v) if ft == ogr.OFTInteger else float(v) if ft == ogr.OFTReal else str(v))
        o.SetGeometry(ogr.ForceToMultiPolygon(g))
        lyr.CreateFeature(o)
        n += 1
    lyr.CommitTransaction()
    del ds, mem
    if stream_tif:
        thr = max(0.25e6 / (cell * cell), 20)          # ~0,25 km² de área de contribuição
        streams = np.where((acc.reshape(ny, nx) >= thr) & valid, 1, 0).astype("uint8")
        write_tif(stream_tif, streams, gt, epsg, 0, gdal.GDT_Byte)
    missing = [pts[i]["sample_id"] for i, s in enumerate(snapped) if s is None]
    return {"n": n, "cell": cell, "missing": missing}


# ----------------------------------------------------------------------
# Multielementar
# ----------------------------------------------------------------------
def matrix(gpkg, cols, sample_type=None):
    """Amostras de campo com todos os elementos: (ids, xy, X n×m)."""
    base, epsg = samples(gpkg, cols[0], sample_type)
    others = {c: latest_results(gpkg, c) for c in cols[1:]}
    ids, xy, X = [], [], []
    for r in base:
        row = [r["v"]]
        ok = r["v"] > 0
        for c in cols[1:]:
            v = others[c].get(r["sample_id"])
            if v is None or v <= 0:
                ok = False
                break
            row.append(v)
        if ok:
            ids.append(r["sample_id"])
            xy.append((r["x"], r["y"]))
            X.append(row)
    return ids, xy, np.asarray(X, float), epsg


def _rank(a):
    order = a.argsort()
    r = np.empty(len(a))
    r[order] = np.arange(len(a), dtype=float)
    # empates: posto médio
    vals, inv, cnt = np.unique(a, return_inverse=True, return_counts=True)
    sums = np.bincount(inv, weights=r)
    return (sums / cnt)[inv]


def spearman(X):
    R = np.column_stack([_rank(X[:, j]) for j in range(X.shape[1])])
    return np.corrcoef(R, rowvar=False)


def zscore_index(X):
    """Índice aditivo: média dos z-scores de log10 de cada elemento."""
    L = np.log10(X)
    Z = (L - L.mean(axis=0)) / np.where(L.std(axis=0, ddof=1) > 0, L.std(axis=0, ddof=1), 1.0)
    return Z.mean(axis=1), Z


def pca_clr(X, k=3):
    """PCA sobre a transformação log-razão centrada (clr) – dado composicional."""
    lg = np.log(X)
    clr = lg - lg.mean(axis=1, keepdims=True)
    C = clr - clr.mean(axis=0)
    U, S, Vt = np.linalg.svd(C, full_matrices=False)
    var = S ** 2 / max(len(X) - 1, 1)
    k = min(k, Vt.shape[0])
    return {"scores": (U[:, :k] * S[:k]), "loadings": Vt[:k].T, "explained": (var / var.sum())[:k] * 100.0}
