# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Produtos aerogeofísicos a partir dos pontos XYZ recortados no projeto (aerogeofisica_*.gpkg).

Grades (GeoTIFF, CRS métrico do projeto) em `<pasta do projeto>/aerogeofisica_produtos/`:

Magnetometria (campo anômalo, IGRF já removido no dado do SGB):
- **mag** – campo magnético anômalo (nT);
- **dz** – 1ª derivada vertical (FFT, multiplicação por |k|), depois de continuar o campo 1 célula para cima;
- **thdr** – amplitude do gradiente horizontal √(dx²+dy²): realça contatos;
- **asa** – amplitude do sinal analítico √(dx²+dy²+dz²): corpos magnéticos sem depender da direção do campo
  (no Brasil, perto do equador magnético, a redução ao polo é instável – por isso não é calculada);
- **tilt** – derivada tilt atan(dz/thdr) em graus: bordas dos corpos no zero, independe da profundidade.

Gamaespectrometria:
- **k, eth, eu, ct** – canais; **k_eth** – razão K/eTh;
- **kd** – potássio anômalo (Saunders et al. 1987, Pires 1995): Kd = (K − Ki)/Ki, com
  Ki = (K̄/eTh̄)·eTh – alteração potássica onde Kd > 0 e alto;
- **fator_f** – F = K·eU/eTh (Efimov 1978): alteração hidrotermal;
- **ternario** – composição RGB K-eTh-eU (3 bandas, 8 bits, P2–P98).

Lineamentos magnéticos: zero da derivada tilt (bordas de fontes magnéticas) onde o gradiente horizontal passa
do P70 e do ruído (mediana + 3 desvios absolutos), só trechos com 5 células ou mais, na camada `lineamentos_mag` do GeoPackage de produtos, e a **densidade de lineamentos**
(km de linha por km², janela de 1 km) – usada como evidência estrutural no potencial e no ranking.
"""
from .i18n import tr_
import math
import os

import numpy as np
from osgeo import gdal, ogr, osr

from . import geochem as G
from . import geophys as GP

OUT_DIR = "aerogeofisica_produtos"
PRODUCTS_GPKG = "aerogeofisica_produtos.gpkg"
NOD = -9999.0
UPWARD_CELLS = 1.0          # continuação para cima (em células) antes das derivadas: atenua o ruído de linha
LIN_THDR_PCT = 70.0         # lineamento só onde o gradiente horizontal passa deste percentil
LIN_MIN_CELLS = 5
LABELS = {
    "mag": "Campo magnético anômalo (nT)", "thdr": "Amplitude do gradiente horizontal (mag)",
    "asa": "Amplitude do sinal analítico (mag)", "tilt": "Derivada tilt (graus)", "dz": "1ª derivada vertical (mag)",
    "k": "Potássio K (%)", "eth": "Tório eTh (ppm)", "eu": "Urânio eU (ppm)", "ct": "Contagem total",
    "k_eth": "Razão K/eTh", "kd": "Potássio anômalo Kd", "fator_f": "Fator F (K·eU/eTh)",
    "ternario": "Ternário K-eTh-eU (RGB)", "lin_dens": "Densidade de lineamentos magnéticos (km/km²)",
}


def out_dir(project_gpkg):
    return os.path.join(os.path.dirname(project_gpkg), OUT_DIR)


def _read(path):
    ds = gdal.Open(path)
    b = ds.GetRasterBand(1)
    a = b.ReadAsArray().astype("float64")
    nod = b.GetNoDataValue()
    m = (a == nod) | ~np.isfinite(a)
    gt = ds.GetGeoTransform()
    return a, m, gt


def _fill(a, m):
    """Preenche buracos com a média dos vizinhos (iterativo) – só para as derivadas não explodirem na borda."""
    a = a.copy()
    if not m.any():
        return a
    good = ~m
    a[m] = a[good].mean() if good.any() else 0.0
    for _ in range(25):
        p = np.pad(a, 1, mode="edge")
        nb = (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:]) / 4.0
        a[m] = nb[m]
    return a


def _vertical_derivative(a, cell, up=0.0):
    """1ª derivada vertical por FFT; up > 0 continua para cima (m) antes, para atenuar o ruído de linha."""
    ny, nx = a.shape
    py, px = ny // 2, nx // 2                       # espelha para reduzir o efeito de borda da FFT
    b = np.pad(a - a.mean(), ((py, py), (px, px)), mode="reflect")
    ky = np.fft.fftfreq(b.shape[0], d=cell) * 2 * math.pi
    kx = np.fft.fftfreq(b.shape[1], d=cell) * 2 * math.pi
    K = np.sqrt(kx[None, :] ** 2 + ky[:, None] ** 2)
    F = np.fft.fft2(b) * np.exp(-K * up)
    dz = np.real(np.fft.ifft2(F * K))
    sm = np.real(np.fft.ifft2(F)) + a.mean()
    return dz[py:py + ny, px:px + nx], sm[py:py + ny, px:px + nx]


def _write(path, a, m, gt, epsg):
    o = a.astype("float32").copy()
    o[m] = NOD
    G.write_tif(path, o, gt, epsg, NOD)
    return path


def _pct(a, m, q):
    v = a[~m]
    return float(np.percentile(v, q)) if v.size else 0.0


def _ternary(k, th, u, m, gt, epsg, path):
    drv = gdal.GetDriverByName("GTiff")
    if os.path.exists(path):
        drv.Delete(path)
    ds = drv.Create(path, k.shape[1], k.shape[0], 4, gdal.GDT_Byte, ["COMPRESS=DEFLATE", "PHOTOMETRIC=RGB",
                                                                       "ALPHA=YES"])
    ds.SetGeoTransform(gt)
    s = osr.SpatialReference()
    s.ImportFromEPSG(int(epsg))
    ds.SetProjection(s.ExportToWkt())
    for i, a in enumerate((k, th, u), 1):
        lo, hi = _pct(a, m, 2), _pct(a, m, 98)
        v = np.clip((a - lo) / max(hi - lo, 1e-9), 0, 1) * 255
        v[m] = 0
        ds.GetRasterBand(i).WriteArray(v.astype("uint8"))
    ds.GetRasterBand(4).WriteArray(np.where(m, 0, 255).astype("uint8"))
    ds = None
    return path


def lineaments(tilt_path, gpkg, epsg, cell, min_cells=LIN_MIN_CELLS):
    """Zero da derivada tilt em linhas (camada lineamentos_mag)."""
    if not os.path.exists(gpkg):
        ogr.GetDriverByName("GPKG").CreateDataSource(gpkg)
    src = gdal.Open(tilt_path)
    band = src.GetRasterBand(1)
    ds, lyr = G._new_layer(gpkg, "lineamentos_mag", epsg, ogr.wkbLineString,
                           [("id", ogr.OFTInteger), ("tilt", ogr.OFTReal), ("comp_m", ogr.OFTReal)])
    tmp = ogr.GetDriverByName("Memory").CreateDataSource("t")
    s = osr.SpatialReference()
    s.ImportFromEPSG(int(epsg))
    tl = tmp.CreateLayer("c", s, ogr.wkbLineString)
    tl.CreateField(ogr.FieldDefn("id", ogr.OFTInteger))
    tl.CreateField(ogr.FieldDefn("tilt", ogr.OFTReal))
    gdal.ContourGenerate(band, 0.0, 0.0, [0.0], 1, NOD, tl, 0, 1)
    n = 0
    lyr.StartTransaction()
    for f in tl:
        g = f.GetGeometryRef()
        L = g.Length()
        if L < min_cells * cell:
            continue
        o = ogr.Feature(lyr.GetLayerDefn())
        o.SetField("id", n)
        o.SetField("tilt", 0.0)
        o.SetField("comp_m", L)
        o.SetGeometry(g.SimplifyPreserveTopology(cell * 0.5))
        lyr.CreateFeature(o)
        n += 1
    lyr.CommitTransaction()
    del ds, src, tmp
    return n


def lineament_density(gpkg, ref_tif, out_tif, epsg, window_m=1000.0):
    """km de lineamento por km² numa janela móvel de window_m."""
    a, m, gt = _read(ref_tif)
    cell = gt[1]
    drv = gdal.GetDriverByName("MEM")
    r = drv.Create("", a.shape[1], a.shape[0], 1, gdal.GDT_Float32)
    r.SetGeoTransform(gt)
    s = osr.SpatialReference()
    s.ImportFromEPSG(int(epsg))
    r.SetProjection(s.ExportToWkt())
    src = ogr.Open(gpkg)
    lyr = src.GetLayerByName("lineamentos_mag")
    gdal.RasterizeLayer(r, [1], lyr, burn_values=[1], options=["ALL_TOUCHED=TRUE"])
    hit = r.GetRasterBand(1).ReadAsArray().astype("float64")     # células cruzadas ≈ comprimento/cell
    w = max(1, int(round(window_m / cell / 2)))
    c = np.cumsum(np.cumsum(np.pad(hit, ((w + 1, w), (w + 1, w))), 0), 1)
    tot = c[2 * w + 1:, 2 * w + 1:] - c[:-2 * w - 1, 2 * w + 1:] - c[2 * w + 1:, :-2 * w - 1] + c[:-2 * w - 1, :-2 * w - 1]
    area_km2 = ((2 * w + 1) * cell / 1000.0) ** 2
    dens = tot * (cell / 1000.0) / area_km2
    del src
    return _write(out_tif, dens, m, gt, epsg)


def build(project_gpkg, epsg, bbox=None, cell=100.0, say=None):
    """Gera todas as grades e os lineamentos. Devolve {produto: caminho} e avisos."""
    say = say or (lambda *_: None)
    files = GP.project_files(os.path.dirname(project_gpkg))
    if not files:
        raise ValueError(tr_("o projeto não tem aerogeofísica recortada (aba Projeto › Aerolevantamentos › Baixar XYZ)"))
    bbox = bbox or GP.project_bbox(project_gpkg)
    od = out_dir(project_gpkg)
    os.makedirs(od, exist_ok=True)
    gpkg = os.path.join(od, PRODUCTS_GPKG)
    out, notes, grids = {}, [], {}
    for ch in ("mag", "k", "eth", "eu", "ct"):
        say(tr_("Grade de {0}…").format(LABELS[ch].lower()))
        p = os.path.join(od, f"{ch}.tif")
        try:
            GP.background(files, ch, bbox, p, epsg, cell=cell)
        except ValueError:
            continue
        out[ch] = p
        grids[ch] = _read(p)
    if "mag" in grids:
        say(tr_("Derivadas magnéticas…"))
        a, m, gt = grids["mag"]
        f = _fill(a, m)
        dz, fs = _vertical_derivative(f, gt[1], up=UPWARD_CELLS * gt[1])
        dy, dx = np.gradient(fs, abs(gt[5]), gt[1])
        dy = -dy if gt[5] < 0 else dy                 # linha cresce para o sul
        thdr = np.hypot(dx, dy)
        asa = np.sqrt(dx ** 2 + dy ** 2 + dz ** 2)
        tilt = np.degrees(np.arctan2(dz, thdr))
        for k, v in (("dz", dz), ("thdr", thdr), ("asa", asa), ("tilt", tilt)):
            out[k] = _write(os.path.join(od, f"{k}.tif"), v, m, gt, epsg)
        say(tr_("Lineamentos magnéticos…"))
        # lineamento = borda de fonte: tilt = 0 onde o gradiente horizontal é forte (> P70)
        v = thdr[~m]
        med = float(np.median(v)) if v.size else 0.0
        mad = float(np.median(np.abs(v - med))) * 1.4826 if v.size else 0.0
        edge = m | (thdr < max(_pct(thdr, m, LIN_THDR_PCT), med + 3.0 * mad))   # ruído de linha não vira lineamento
        tmask = _write(os.path.join(od, "_tilt_bordas.tif"), tilt, edge, gt, epsg)
        n = lineaments(tmask, gpkg, epsg, gt[1])
        try:
            gdal.GetDriverByName("GTiff").Delete(tmask)
        except RuntimeError:
            pass
        if n:
            out["lineamentos"] = gpkg
            out["lin_dens"] = lineament_density(gpkg, out["tilt"], os.path.join(od, "lin_dens.tif"), epsg)
        notes.append(tr_("{0} lineamento(s) magnético(s)").format(n))
    if {"k", "eth"} <= set(grids):
        say(tr_("Razões e potássio anômalo…"))
        k, mk, gt = grids["k"]
        th, mt, _ = grids["eth"]
        m = mk | mt | (th <= 0)
        thp = np.where(th > 0, th, np.nan)
        out["k_eth"] = _write(os.path.join(od, "k_eth.tif"), np.nan_to_num(k / thp), m, gt, epsg)
        kbar, tbar = k[~m].mean(), th[~m].mean()
        ki = (kbar / tbar) * thp if tbar else thp
        out["kd"] = _write(os.path.join(od, "kd.tif"), np.nan_to_num((k - ki) / ki), m | (ki <= 0), gt, epsg)
        if "eu" in grids:
            u, mu, _ = grids["eu"]
            mm = m | mu
            out["fator_f"] = _write(os.path.join(od, "fator_f.tif"), np.nan_to_num(k * u / thp), mm, gt, epsg)
            out["ternario"] = _ternary(k, th, u, mm, gt, epsg, os.path.join(od, "ternario.tif"))
    return out, notes


def existing(project_gpkg):
    od = out_dir(project_gpkg)
    if not os.path.isdir(od):
        return {}
    out = {}
    for k in LABELS:
        p = os.path.join(od, f"{k}.tif")
        if os.path.exists(p):
            out[k] = p
    g = os.path.join(od, PRODUCTS_GPKG)
    if os.path.exists(g):
        out["lineamentos"] = g
    return out


# ----------------------------------------------------------------------
# Evidência para o potencial e o ranking
# ----------------------------------------------------------------------
EVID = (("aero_kd", "kd.tif", 90.0, 0.15), ("aero_lin", "lin_dens.tif", 95.0, 0.3))   # (fonte, grade, percentil, piso)
BLOCK_M = 250.0


def evidence_cells(folder, fr):
    """Blocos de 250 m com Kd acima do P90 ou densidade de lineamentos acima do P95 da janela (raio + 3 km).
    Devolve [(fonte, ponto no UTM da análise, peso 0.5–1)]."""
    od = os.path.join(folder or "", OUT_DIR)
    if not os.path.isdir(od):
        return []
    win = fr.buffer_utm.Buffer(3000.0, 8)
    out = []
    for src, name, q, floor in EVID:
        p = os.path.join(od, name)
        if not os.path.exists(p):
            continue
        ds = gdal.Open(p)
        a, m, gt = _read(p)
        s = osr.SpatialReference(wkt=ds.GetProjection())
        s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        fu = fr.utm.Clone()
        fu.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        ct = osr.CoordinateTransformation(s, fu)
        ds = None
        env = win.GetEnvelope()                       # (minx, maxx, miny, maxy) no UTM da análise
        inv = osr.CoordinateTransformation(fu, s)
        cx, cy = [], []
        for x in (env[0], env[1]):
            for y in (env[2], env[3]):
                X, Y, _ = inv.TransformPoint(x, y)
                cx.append(X)
                cy.append(Y)
        ny, nx = a.shape
        j0 = max(0, int((min(cx) - gt[0]) / gt[1]) - 2)
        j1 = min(nx, int((max(cx) - gt[0]) / gt[1]) + 3)
        i0 = max(0, int((max(cy) - gt[3]) / gt[5]) - 2)
        i1 = min(ny, int((min(cy) - gt[3]) / gt[5]) + 3)
        if j1 <= j0 or i1 <= i0:
            continue
        ii, jj = np.nonzero(~m[i0:i1, j0:j1])
        ii, jj = ii + i0, jj + j0
        if ii.size == 0:
            continue
        src_xy = np.column_stack([gt[0] + (jj + 0.5) * gt[1], gt[3] + (ii + 0.5) * gt[5]])
        txy = np.array(ct.TransformPoints(src_xy.tolist()))[:, :2]
        ok = (txy[:, 0] >= env[0]) & (txy[:, 0] <= env[1]) & (txy[:, 1] >= env[2]) & (txy[:, 1] <= env[3])
        ii, jj, txy = ii[ok], jj[ok], txy[ok]
        inwin = np.zeros_like(m)
        inwin[ii, jj] = True
        pts = {(int(i), int(j)): (float(x), float(y)) for i, j, (x, y) in zip(ii, jj, txy)}
        v = a[inwin]
        if v.size < 30:
            continue
        thr = float(np.percentile(v, q))
        thr = max(thr, floor)
        blocks, tot = {}, {}
        for (i, j), (x, y) in pts.items():
            k = (int(x // BLOCK_M), int(y // BLOCK_M))
            tot[k] = tot.get(k, 0) + 1
            if a[i, j] >= thr:
                b = blocks.setdefault(k, [0, 0.0, 0.0, 0.0])
                b[0] += 1
                b[1] += x
                b[2] += y
                b[3] = max(b[3], a[i, j])
        vmax = float(v.max()) or 1.0
        for k, (n, sx, sy, mx) in blocks.items():
            if n < 2 or n < 0.4 * tot[k]:
                continue
            g = ogr.Geometry(ogr.wkbPoint)
            g.AddPoint_2D(sx / n, sy / n)
            if not g.Intersects(win):
                continue
            w = 0.5 + 0.5 * min(1.0, (mx - thr) / max(vmax - thr, 1e-9))
            out.append((src, g, w))
    return out
