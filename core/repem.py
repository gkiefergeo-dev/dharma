# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Poligonal para requerimento de pesquisa no REPEM (ANM) a partir de uma área livre.

Regras (Res. ANM 119/2022 e Guia Fácil REPEM): uma única poligonal; vértices em coordenadas
geodésicas SIRGAS 2000; lados só N–S ou L–O verdadeiros; sem cruzamentos; o ponto de amarração é
o 1º vértice; área máxima por requerimento (2.000 ha em geral; 10.000 ha na Amazônia Legal; 1.000
ha para algumas substâncias – confira a regra da sua substância).

Método: a área livre é discretizada numa grade alinhada a meridianos e paralelos, com células de
tamanho inteiro em segundos de arco; só entram células inteiramente dentro da área livre (nunca
sobrepõe processo vizinho). A maior região contínua vira uma poligonal ortogonal; enclaves e
contatos só por um canto são eliminados; acima do limite de área, a região é dividida em faixas
N–S. Os vértices caem em múltiplos exatos da célula, então graus/minutos/segundos/milésimos
fecham sem erro de arredondamento.

Arquivo CSV no formato de "coordenadas em lote" do REPEM: separador ';', uma coluna de sinal e
colunas separadas de graus (3 dígitos), minutos (2), segundos (2) e milésimos (3), primeiro a
latitude e depois a longitude, um vértice por linha, sem repetir o primeiro no fim.
"""
from .i18n import tr_
import math

import numpy as np
from osgeo import gdal, ogr, osr

gdal.UseExceptions()
ogr.UseExceptions()

LIMITS = [(2000.0, "2.000 ha (regra geral)"), (10000.0, "10.000 ha (Amazônia Legal)"),
          (1000.0, "1.000 ha"), (50.0, "50 ha")]


def _srs(epsg):
    s = osr.SpatialReference()
    s.ImportFromEPSG(int(epsg))
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


# Elipsoide GRS80 (SIRGAS 2000)
_A = 6378137.0
_F = 1 / 298.257222101
_E2 = _F * (2 - _F)
_E = math.sqrt(_E2)
_B2 = (_A * (1 - _F)) ** 2


def _q(lat_deg):
    s = math.sin(math.radians(lat_deg))
    return s / (1 - _E2 * s * s) + math.log((1 + _E * s) / (1 - _E * s)) / (2 * _E)


def faixa_m2(lat1, lat2, dlon_deg):
    """Área exata (m², elipsoide GRS80) de um quadrilátero entre dois paralelos e dois meridianos."""
    return abs(_B2 / 2 * math.radians(dlon_deg) * (_q(lat2) - _q(lat1)))


def meridiano_m(lat1, lat2):
    """Comprimento do arco de meridiano (m, GRS80) entre duas latitudes."""
    a, b = sorted((lat1, lat2))
    n = 8
    h = (b - a) / n
    f = [_A * (1 - _E2) / (1 - _E2 * math.sin(math.radians(a + i * h)) ** 2) ** 1.5 for i in range(n + 1)]
    return math.radians(h) / 3 * (f[0] + f[-1] + 4 * sum(f[1:-1:2]) + 2 * sum(f[2:-1:2]))


def paralelo_m(lat, dlon_deg):
    """Comprimento do arco de paralelo (m, GRS80)."""
    s = math.sin(math.radians(lat))
    return abs(math.radians(dlon_deg)) * _A * math.cos(math.radians(lat)) / math.sqrt(1 - _E2 * s * s)


def area_ha(geom_geo):
    """Área em ha no elipsoide GRS80 (SIRGAS 2000). Exata para lados N–S/L–O (soma de faixas entre paralelos);
    para outros lados, aproximação muito boa em áreas pequenas."""
    tot = 0.0
    g = geom_geo
    polys = [g] if g.GetGeometryType() in (ogr.wkbPolygon, ogr.wkbPolygon25D) else [g.GetGeometryRef(i) for i in range(g.GetGeometryCount())]
    for p in polys:
        for k in range(p.GetGeometryCount()):
            r = p.GetGeometryRef(k)
            n = r.GetPointCount()
            acc = 0.0
            for i in range(n - 1):
                x1, y1, x2, y2 = r.GetX(i), r.GetY(i), r.GetX(i + 1), r.GetY(i + 1)
                acc += math.radians(x2 - x1) * (_q(y1) + _q(y2)) / 2
            acc = abs(acc) * _B2 / 2
            tot += acc if k == 0 else -acc
    return tot / 1e4


def _label(mask):
    """Componentes 4-conexos (BFS em Python; grades pequenas)."""
    ny, nx = mask.shape
    lab = np.zeros(mask.shape, dtype=np.int32)
    k = 0
    for r0 in range(ny):
        for c0 in range(nx):
            if mask[r0, c0] and not lab[r0, c0]:
                k += 1
                stack = [(r0, c0)]
                lab[r0, c0] = k
                while stack:
                    r, c = stack.pop()
                    for rr, cc in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)):
                        if 0 <= rr < ny and 0 <= cc < nx and mask[rr, cc] and not lab[rr, cc]:
                            lab[rr, cc] = k
                            stack.append((rr, cc))
    return lab, k


def _no_pinch(m):
    """Remove contatos só por um canto (deixariam a poligonal tocando a si mesma)."""
    m = m.copy()
    for _ in range(50):
        a, b, c, d = m[:-1, :-1], m[:-1, 1:], m[1:, :-1], m[1:, 1:]
        p1 = a & d & ~b & ~c
        p2 = b & c & ~a & ~d
        if not (p1.any() or p2.any()):
            break
        rs, cs = np.nonzero(p1)
        for r, c in zip(rs, cs):
            m[r, c] = False
        rs, cs = np.nonzero(p2)
        for r, c in zip(rs, cs):
            m[r, c + 1] = False
    return m


def _open(m, k=1):
    """Abertura morfológica (erosão + dilatação, cruz 3×3): tira saliências e reentrâncias de 1 célula
    (menos vértices) sem nunca acrescentar área fora da região original."""
    e = m.copy()
    for _ in range(k):
        p = np.pad(e, 1)
        e = p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]
    d = e.copy()
    for _ in range(k):
        p = np.pad(d, 1)
        d = p[1:-1, 1:-1] | p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:]
    return d & m


def _holes(m):
    outside = ~m
    ny, nx = m.shape
    reach = np.zeros(m.shape, bool)
    stack = [(r, c) for r in range(ny) for c in (0, nx - 1) if outside[r, c]]
    stack += [(r, c) for c in range(nx) for r in (0, ny - 1) if outside[r, c]]
    for r, c in stack:
        reach[r, c] = True
    while stack:
        r, c = stack.pop()
        for rr, cc in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)):
            if 0 <= rr < ny and 0 <= cc < nx and outside[rr, cc] and not reach[rr, cc]:
                reach[rr, cc] = True
                stack.append((rr, cc))
    return outside & ~reach


def _split_area(m, cell_ha_row, max_ha):
    """Divide a região em faixas N–S (colunas) com área ≤ max_ha."""
    parts = []
    cur = np.zeros(m.shape, bool)
    acc = 0.0
    for c in range(m.shape[1]):
        col_ha = float((m[:, c] * cell_ha_row[:, c]).sum())
        if col_ha == 0:
            continue
        if acc + col_ha > max_ha and cur.any():
            parts.append(cur)
            cur = np.zeros(m.shape, bool)
            acc = 0.0
        cur[:, c] = m[:, c]
        acc += col_ha
    if cur.any():
        parts.append(cur)
    return parts


def orthogonal_parts(free_geo, cell_s=3.0, max_ha=2000.0, min_ha=5.0, smooth=1):
    """Poligonais ortogonais (EPSG 4674) inscritas na área livre. Retorna lista de dicts
    {'geom','area_ha','vertices'} ordenada pela área."""
    g = free_geo.Clone()
    g.AssignSpatialReference(_srs(4674))
    cell_ms = int(round(cell_s * 1000))
    deg = cell_ms / 3.6e6
    minx, maxx, miny, maxy = g.GetEnvelope()
    # a grade começa num múltiplo da célula: os vértices caem exatamente em múltiplos dela (sem arredondar depois)
    x0 = (math.floor(minx * 3.6e6 / cell_ms) - 1) * cell_ms / 3.6e6
    y0 = (math.ceil(maxy * 3.6e6 / cell_ms) + 1) * cell_ms / 3.6e6
    nx = int(math.ceil((maxx - x0) / deg)) + 2
    ny = int(math.ceil((y0 - miny) / deg)) + 2
    if nx * ny > 6_000_000:
        raise ValueError(tr_("área grande demais para a célula escolhida; aumente a célula"))
    gt = (x0, deg, 0.0, y0, 0.0, -deg)
    drv = gdal.GetDriverByName("MEM")
    mem = ogr.GetDriverByName("Memory").CreateDataSource("p")
    lyr = mem.CreateLayer("p", _srs(4674), ogr.wkbUnknown)
    f = ogr.Feature(lyr.GetLayerDefn())
    f.SetGeometry(g)
    lyr.CreateFeature(f)

    def burn(layer, touched):
        ds = drv.Create("", nx, ny, 1, gdal.GDT_Byte)
        ds.SetGeoTransform(gt)
        ds.SetProjection(_srs(4674).ExportToWkt())
        gdal.RasterizeLayer(ds, [1], layer, burn_values=[1], options=["ALL_TOUCHED=TRUE"] if touched else [])
        return ds.GetRasterBand(1).ReadAsArray().astype(bool)
    inside = burn(lyr, False)
    blyr = mem.CreateLayer("b", _srs(4674), ogr.wkbUnknown)
    bf = ogr.Feature(blyr.GetLayerDefn())
    bf.SetGeometry(g.GetBoundary())
    blyr.CreateFeature(bf)
    edge = burn(blyr, True)
    m = inside & ~edge                     # só células inteiramente dentro
    if smooth:
        m = _open(m, smooth)
    m = _no_pinch(m)
    lat = y0 - (np.arange(ny) + 0.5) * deg
    cell_ha_row = np.array([faixa_m2(la - deg / 2, la + deg / 2, deg) / 1e4 for la in lat])[:, None] * np.ones((1, nx))
    regions = []
    lab, k = _label(m)
    for i in range(1, k + 1):
        regions.append(lab == i)
    out = []
    guard = 0
    while regions and guard < 500:
        guard += 1
        r = regions.pop()
        ha = float((r * cell_ha_row).sum())
        if ha < min_ha:
            continue
        h = _holes(r)
        if h.any():                        # enclave: corta a região numa linha que passa pelo enclave
            rr = int(np.nonzero(h)[0][0])
            r2 = r.copy()
            r2[rr, :] = False
            r2 = _no_pinch(r2)
            lb, kk = _label(r2)
            regions += [lb == j for j in range(1, kk + 1)]
            continue
        if ha > max_ha:
            for p in _split_area(r, cell_ha_row, max_ha * 0.98):
                p = _no_pinch(p)
                lb, kk = _label(p)
                regions += [lb == j for j in range(1, kk + 1)]
            continue
        poly = _polygon(r, gt)
        if poly is None:
            continue
        out.append({"geom": poly, "area_ha": area_ha(poly), "vertices": vertices(poly, cell_ms)})
    out.sort(key=lambda d: -d["area_ha"])
    return out


def _polygon(mask, gt):
    ny, nx = mask.shape
    ds = gdal.GetDriverByName("MEM").Create("", nx, ny, 1, gdal.GDT_Byte)
    ds.SetGeoTransform(gt)
    ds.SetProjection(_srs(4674).ExportToWkt())
    b = ds.GetRasterBand(1)
    b.WriteArray(mask.astype("uint8"))
    b.SetNoDataValue(0)
    mem = ogr.GetDriverByName("Memory").CreateDataSource("o")
    lyr = mem.CreateLayer("o", _srs(4674), ogr.wkbPolygon)
    lyr.CreateField(ogr.FieldDefn("v", ogr.OFTInteger))
    gdal.Polygonize(b, b.GetMaskBand(), lyr, 0)
    polys = [f.GetGeometryRef().Clone() for f in lyr]
    if len(polys) != 1:
        return None
    return polys[0]


def vertices(poly, cell_ms):
    """Vértices (lat_ms, lon_ms) inteiros em milissegundos de arco, a partir do mais a noroeste,
    sentido horário, sem vértices colineares e sem repetir o primeiro."""
    ring = poly.GetGeometryRef(0)
    pts = []
    for i in range(ring.GetPointCount()):
        x, y = ring.GetX(i), ring.GetY(i)
        lon = int(round(x * 3.6e6 / cell_ms)) * cell_ms
        lat = int(round(y * 3.6e6 / cell_ms)) * cell_ms
        if not pts or pts[-1] != (lat, lon):
            pts.append((lat, lon))
    if pts[0] == pts[-1]:
        pts.pop()
    # tira colineares
    changed = True
    while changed and len(pts) > 4:
        changed = False
        for i in range(len(pts)):
            a, b, c = pts[i - 1], pts[i], pts[(i + 1) % len(pts)]
            if (a[0] == b[0] == c[0]) or (a[1] == b[1] == c[1]):
                pts.pop(i)
                changed = True
                break
    # horário (área com sinal em lon/lat; y para cima): negativo = horário
    s = sum(pts[i][1] * pts[(i + 1) % len(pts)][0] - pts[(i + 1) % len(pts)][1] * pts[i][0] for i in range(len(pts)))
    if s > 0:
        pts.reverse()
    start = max(range(len(pts)), key=lambda i: (pts[i][0], -pts[i][1]))   # mais ao norte, depois mais a oeste
    return pts[start:] + pts[:start]


def dms(ms):
    """Milissegundos de arco → (sinal, 'ddd', 'mm', 'ss', 'mmm')."""
    sign = "-" if ms < 0 else "+"
    ms = abs(int(ms))
    d, r = divmod(ms, 3_600_000)
    m, r = divmod(r, 60_000)
    s, f = divmod(r, 1000)
    return sign, f"{d:03d}", f"{m:02d}", f"{s:02d}", f"{f:03d}"


def fmt_dms(ms):
    sign, d, m, s, f = dms(ms)
    return f"{sign}{d}°{m}'{s}.{f}\""


def csv_lines(verts):
    """Linhas do CSV de coordenadas em lote (latitude; longitude)."""
    return [";".join(dms(lat) + dms(lon)) for lat, lon in verts]


def memorial(verts):
    """[(n, lat, lon, rumo até o próximo, distância m)] – lados só N–S/L–O."""
    out = []
    n = len(verts)
    for i, (lat, lon) in enumerate(verts):
        la2, lo2 = verts[(i + 1) % n]
        if lat == la2:
            rumo = "Leste" if lo2 > lon else "Oeste"
            dist = paralelo_m(lat / 3.6e6, (lo2 - lon) / 3.6e6)
        else:
            rumo = "Norte" if la2 > lat else "Sul"
            dist = meridiano_m(lat / 3.6e6, la2 / 3.6e6)
        out.append((i + 1, fmt_dms(lat), fmt_dms(lon), rumo, dist))
    return out


def check(verts):
    """Confere as regras: lados N–S/L–O, sem cruzamentos. Retorna lista de problemas."""
    probs = []
    n = len(verts)
    for i in range(n):
        a, b = verts[i], verts[(i + 1) % n]
        if a[0] != b[0] and a[1] != b[1]:
            probs.append(tr_("lado {0}–{1} não é N–S nem L–O").format(i + 1, (i + 1) % n + 1))
    ring = ogr.Geometry(ogr.wkbLinearRing)
    for lat, lon in verts + [verts[0]]:
        ring.AddPoint_2D(lon / 3.6e6, lat / 3.6e6)
    p = ogr.Geometry(ogr.wkbPolygon)
    p.AddGeometry(ring)
    if not p.IsValid():
        probs.append(tr_("poligonal inválida (cruzamento ou toque)"))
    return probs
