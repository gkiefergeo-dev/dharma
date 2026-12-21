# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Seções verticais (cross sections): geometria, desurvey dos furos, montagem do conteúdo
em "espaço de seção" e volta das interpretações para coordenadas 3D reais.

Espaço de seção: X = distância ao longo do traço (m, 0 no início), Y = cota × exagero vertical.
Todas as seções compartilham esse espaço; cada feição leva o campo section_id.

Tipos de seção (como nos softwares de modelagem):
  - típica: um segmento reto;
  - série: seções paralelas a uma base, com espaçamento fixo;
  - cerca (fence): polilinha com vários vértices; os furos são projetados no segmento mais
    próximo.

Recorte (clipping): larguras independentes à frente e atrás do plano (no sentido de visada).

Convenção de mergulho dos furos: inclinação abaixo da horizontal = |dip| (−60 e 60 são o
mesmo furo para baixo), salvo up_holes=True para furos ascendentes (subsolo).

Só usa GDAL/OGR (testável fora do QGIS).
"""
from .i18n import tr_
import datetime
import math
import os
import sqlite3

from osgeo import gdal, ogr, osr
import logging
_LOG = logging.getLogger("dharma")

ogr.UseExceptions()
gdal.UseExceptions()

# CRS "local" do espaço de seção: Transversa de Mercator em (0, 0), em metros, sem deformação
# relevante na faixa usada. Serve só para o QGIS desenhar sem reprojetar.
SECTION_PROJ = ("+proj=tmerc +lat_0=0 +lon_0=0 +k=1 +x_0=0 +y_0=0 +ellps=WGS84 "
                "+towgs84=0,0,0,0,0,0,0 +units=m +no_defs")


def section_srs():
    s = osr.SpatialReference()
    s.ImportFromProj4(SECTION_PROJ)
    s.SetProjCS("DHARMA section space (distance, elevation x VE)")
    return s


# ----------------------------------------------------------------------
# Geometria básica
# ----------------------------------------------------------------------
def azimuth(x0, y0, x1, y1):
    return math.degrees(math.atan2(x1 - x0, y1 - y0)) % 360.0


def direction(az, dip, up_holes=False):
    """Vetor unitário (dx, dy, dz) de um furo com azimute e dip."""
    inc = abs(dip) if not up_holes else -dip
    a, i = math.radians(az), math.radians(inc)
    return math.cos(i) * math.sin(a), math.cos(i) * math.cos(a), -math.sin(i)


def look_azimuth(line_az):
    """Sentido de visada de quem vê a seção com o traço indo da esquerda para a direita."""
    return (line_az - 90.0) % 360.0


def auto_orientation(vertices):
    """Escolhe o sentido do traço para olhar para N/NW/W/NE (convenção usual). Retorna vértices."""
    az = azimuth(*vertices[0], *vertices[-1])
    look = look_azimuth(az)
    score = math.cos(math.radians(look - 337.5))
    if score < 0:
        return list(reversed(vertices))
    return list(vertices)


def compass(az):
    names = ["N", "NNE", "NE", "ENE", "E", "ESE", tr_("SE"), "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    return names[int((az % 360) / 22.5 + 0.5) % 16]


class Section:
    """Traço em planta (polilinha) com as conversões mundo ⇄ seção."""

    def __init__(self, vertices, sid="S-01", name="", front=25.0, back=25.0, ve=1.0):
        if len(vertices) < 2:
            raise ValueError(tr_("a seção precisa de pelo menos 2 vértices"))
        self.v = [(float(x), float(y)) for x, y in vertices]
        self.sid, self.name = sid, name or sid
        self.front, self.back, self.ve = float(front), float(back), float(ve or 1.0)
        self.cum = [0.0]
        for (x0, y0), (x1, y1) in zip(self.v, self.v[1:]):
            self.cum.append(self.cum[-1] + math.hypot(x1 - x0, y1 - y0))
        self.length = self.cum[-1]
        if self.length <= 0:
            raise ValueError(tr_("traço de comprimento zero"))
        self.az = azimuth(*self.v[0], *self.v[-1])
        self.look = look_azimuth(self.az)

    # ---- mundo → seção
    def project(self, x, y):
        """(distância ao longo, afastamento). Afastamento > 0 = à frente (lado do observador)."""
        best = None
        for i, ((x0, y0), (x1, y1)) in enumerate(zip(self.v, self.v[1:])):
            sx, sy = x1 - x0, y1 - y0
            seg = math.hypot(sx, sy)
            ux, uy = sx / seg, sy / seg
            t = (x - x0) * ux + (y - y0) * uy
            tc = min(max(t, 0.0), seg)
            px, py = x0 + ux * tc, y0 + uy * tc
            dist = math.hypot(x - px, y - py)
            # observador olha para look_az = az − 90, logo fica do lado az + 90: à direita de quem
            # anda no sentido do traço. Afastamento positivo = à direita = frente.
            off = (x - x0) * uy - (y - y0) * ux
            # extensão além das pontas: usa a coordenada t sem recorte nas extremidades
            if i == 0 and t < 0:
                d = t
            elif i == len(self.v) - 2 and t > seg:
                d = self.cum[i] + t
            else:
                d = self.cum[i] + tc
            if best is None or dist < best[0] - 1e-9:
                best = (dist, d, off)
        return best[1], best[2]

    def in_window(self, off):
        """off > 0 = lado do observador (frente)."""
        return -self.back <= off <= self.front

    # ---- seção → mundo
    def world_xy(self, d):
        if d <= 0:
            (x0, y0), (x1, y1) = self.v[0], self.v[1]
            seg = self.cum[1]
            return x0 + (x1 - x0) * d / seg, y0 + (y1 - y0) * d / seg
        for i in range(len(self.v) - 1):
            if d <= self.cum[i + 1] or i == len(self.v) - 2:
                (x0, y0), (x1, y1) = self.v[i], self.v[i + 1]
                seg = self.cum[i + 1] - self.cum[i]
                t = (d - self.cum[i]) / seg
                return x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
        return self.v[-1]

    def to_world(self, sx, sy):
        """Ponto do espaço de seção → (x, y, z) reais."""
        x, y = self.world_xy(sx)
        return x, y, sy / self.ve

    def sxy(self, d, z):
        return d, z * self.ve

    def corridor(self):
        """Polígono (planta) da janela de recorte."""
        left, right = [], []
        n = len(self.v)
        for i, (x, y) in enumerate(self.v):
            if i == 0:
                az = azimuth(*self.v[0], *self.v[1])
            elif i == n - 1:
                az = azimuth(*self.v[-2], *self.v[-1])
            else:
                a1 = math.radians(azimuth(*self.v[i - 1], *self.v[i]))
                a2 = math.radians(azimuth(*self.v[i], *self.v[i + 1]))
                az = math.degrees(math.atan2(math.sin(a1) + math.sin(a2), math.cos(a1) + math.cos(a2)))
            r = math.radians(az + 90.0)       # lado da frente (observador)
            left.append((x + math.sin(r) * self.front, y + math.cos(r) * self.front))
            right.append((x - math.sin(r) * self.back, y - math.cos(r) * self.back))
        ring = ogr.Geometry(ogr.wkbLinearRing)
        for px, py in left + list(reversed(right)) + [left[0]]:
            ring.AddPoint_2D(px, py)
        poly = ogr.Geometry(ogr.wkbPolygon)
        poly.AddGeometry(ring)
        return poly

    def title(self):
        name = self.sid if self.name in ("", self.sid) else f"{self.sid} – {self.name}"
        return (tr_("{0} · azimute {1:05.1f}° · olhando para {2} ({3:03.0f}°) · janela +{4:g}/−{5:g} m · EV {6:g}×").format(name, self.az, compass(self.look), self.look, self.front, self.back, self.ve))


def parallel_series(vertices, spacing, n_before, n_after, prefix="S"):
    """Série de seções paralelas a uma base reta. Retorna [(id, vértices, deslocamento)]."""
    (x0, y0), (x1, y1) = vertices[0], vertices[-1]
    az = math.radians(azimuth(x0, y0, x1, y1) + 90.0)     # deslocamento para a frente
    out = []
    k = 1
    for i in range(-int(n_before), int(n_after) + 1):
        dx, dy = math.sin(az) * spacing * i, math.cos(az) * spacing * i
        out.append((f"{prefix}-{k:02d}", [(x + dx, y + dy) for x, y in vertices], spacing * i))
        k += 1
    return out


def by_point_azimuth(x, y, az, length):
    a = math.radians(az)
    h = length / 2.0
    return [(x - math.sin(a) * h, y - math.cos(a) * h), (x + math.sin(a) * h, y + math.cos(a) * h)]


# ----------------------------------------------------------------------
# Furos: desurvey
# ----------------------------------------------------------------------
class Hole:
    def __init__(self, hole_id, x, y, z, length, stations, up_holes=False, step=2.0):
        """stations: [(depth, az, dip)] já incluindo o collar (0)."""
        self.id, self.length = hole_id, float(length or 0)
        st = sorted(stations, key=lambda s: s[0])
        if not st or st[0][0] > 0:
            st.insert(0, (0.0, st[0][1], st[0][2]) if st else (0.0, 0.0, -90.0))
        if self.length <= 0:
            self.length = st[-1][0]
        self.md = [0.0]
        self.pts = [(float(x), float(y), float(z))]
        depth = 0.0
        while depth < self.length - 1e-6:
            nxt = min(self.length, depth + step)
            mid = (depth + nxt) / 2.0
            az, dip = self._angles(st, mid)
            dx, dy, dz = direction(az, dip, up_holes)
            px, py, pz = self.pts[-1]
            h = nxt - depth
            self.pts.append((px + dx * h, py + dy * h, pz + dz * h))
            self.md.append(nxt)
            depth = nxt

    @staticmethod
    def _angles(st, depth):
        """Interpola azimute (pelo caminho mais curto) e dip entre as leituras."""
        if depth <= st[0][0]:
            return st[0][1], st[0][2]
        for (d0, a0, i0), (d1, a1, i1) in zip(st, st[1:]):
            if d0 <= depth <= d1:
                t = (depth - d0) / (d1 - d0) if d1 > d0 else 0.0
                da = ((a1 - a0 + 180) % 360) - 180
                return (a0 + da * t) % 360, i0 + (i1 - i0) * t
        return st[-1][1], st[-1][2]

    def at(self, depth):
        depth = min(max(depth, 0.0), self.md[-1])
        for i in range(1, len(self.md)):
            if depth <= self.md[i]:
                t = (depth - self.md[i - 1]) / (self.md[i] - self.md[i - 1])
                a, b = self.pts[i - 1], self.pts[i]
                return tuple(a[k] + (b[k] - a[k]) * t for k in range(3))
        return self.pts[-1]

    def path(self, d0, d1, step=2.0):
        """Pontos 3D entre as profundidades d0 e d1."""
        out = [self.at(d0)]
        out += [p for m, p in zip(self.md, self.pts) if d0 < m < d1]
        out.append(self.at(d1))
        return out


def load_holes(gpkg, up_holes=False):
    con = sqlite3.connect(gpkg)
    try:
        surveys = {}
        for h, d, a, i in con.execute("SELECT hole_id, depth, azimuth, dip FROM survey "
                                      "WHERE depth IS NOT NULL ORDER BY hole_id, depth"):
            if a is None or i is None:
                continue
            surveys.setdefault(h, []).append((float(d), float(a), float(i)))
        holes = {}
        # collar no CRS do projeto: usa a geometria (x/y digitados podem estar em outro datum)
        rows = con.execute("SELECT hole_id, azimuth, dip, length, z FROM collar").fetchall()
    finally:
        con.close()
    ds = ogr.Open(gpkg)
    lyr = ds.GetLayerByName("collar")
    geo = {}
    for f in lyr:
        g = f.GetGeometryRef()
        if g is not None:
            geo[f.GetField("hole_id")] = (g.GetX(), g.GetY(), g.GetZ() if g.GetCoordinateDimension() == 3 else None)
    ds = None
    for h, az, dip, ln, z in rows:
        if h not in geo:
            continue
        gx, gy, gz = geo[h]
        zz = gz if gz not in (None, 0.0) or z is None else z
        st = surveys.get(h, [])
        if not st or st[0][0] > 0:
            st = [(0.0, float(az if az is not None else 0.0), float(dip if dip is not None else -90.0))] + st
        ln = ln or (st[-1][0] if st else 0)
        if not ln:
            continue
        holes[h] = Hole(h, gx, gy, zz or 0.0, ln, st, up_holes)
    return holes


# ----------------------------------------------------------------------
# Montagem do conteúdo de uma seção
# ----------------------------------------------------------------------
def _clip_path(sec, pts, margin):
    """Divide um caminho 3D em trechos dentro da janela. Retorna listas de (d, z, off)."""
    runs, cur = [], []
    for x, y, z in pts:
        d, off = sec.project(x, y)
        ok = sec.in_window(off) and -margin <= d <= sec.length + margin
        if ok:
            cur.append((d, z, off))
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    return [r for r in runs if len(r) >= 2]


def _line(coords):
    g = ogr.Geometry(ogr.wkbLineString)
    for x, y in coords:
        g.AddPoint_2D(x, y)
    return g


def _poly(coords):
    ring = ogr.Geometry(ogr.wkbLinearRing)
    for x, y in list(coords) + [coords[0]]:
        ring.AddPoint_2D(x, y)
    g = ogr.Geometry(ogr.wkbPolygon)
    g.AddGeometry(ring)
    return g


def _pt(x, y):
    g = ogr.Geometry(ogr.wkbPoint)
    g.AddPoint_2D(x, y)
    return g


def sample_dem(dem_path, sec, step, epsg):
    """Perfil topográfico (d, z) a partir de um raster de elevação (qualquer CRS)."""
    ds = gdal.Open(dem_path)
    band = ds.GetRasterBand(1)
    nod = band.GetNoDataValue()
    gt = ds.GetGeoTransform()
    rs = osr.SpatialReference(wkt=ds.GetProjection())
    rs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    ps = osr.SpatialReference()
    ps.ImportFromEPSG(int(epsg))
    ps.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    tr = osr.CoordinateTransformation(ps, rs)
    inv = gdal.InvGeoTransform(gt)
    out = []
    n = max(2, int(sec.length / step) + 1)
    for k in range(n):
        d = sec.length * k / (n - 1)
        x, y = sec.world_xy(d)
        rx, ry, _ = tr.TransformPoint(x, y)
        px, py = gdal.ApplyGeoTransform(inv, rx, ry)
        px, py = int(px), int(py)
        if 0 <= px < ds.RasterXSize and 0 <= py < ds.RasterYSize:
            v = float(band.ReadAsArray(px, py, 1, 1)[0][0])
            if nod is None or abs(v - nod) > 1e-6:
                out.append((d, v))
    ds = None
    return out


def topo_from_collars(sec, holes, margin):
    pts = []
    for h in holes.values():
        x, y, z = h.pts[0]
        d, off = sec.project(x, y)
        if abs(off) <= max(sec.front, sec.back) * 4 and -margin <= d <= sec.length + margin:
            pts.append((d, z))
    pts.sort()
    if not pts:
        return []
    if len(pts) == 1:
        return [(0.0, pts[0][1]), (sec.length, pts[0][1])]
    out = [(0.0, pts[0][1])] + pts + [(sec.length, pts[-1][1])]
    return out


def _topo_at(topo, d):
    if not topo:
        return None
    if d <= topo[0][0]:
        return topo[0][1]
    for (d0, z0), (d1, z1) in zip(topo, topo[1:]):
        if d0 <= d <= d1:
            return z0 + (z1 - z0) * ((d - d0) / (d1 - d0) if d1 > d0 else 0)
    return topo[-1][1]


def apparent_dip(true_dip, dip_dir, sec_az):
    """Mergulho aparente (graus, sinal: + mergulha para a direita da seção)."""
    theta = math.radians(dip_dir - sec_az)
    app = math.degrees(math.atan(math.tan(math.radians(true_dip)) * math.cos(theta)))
    return app


def nice_step(span):
    for s in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000):
        if span / s <= 12:
            return s
    return 10000


def build(sec, holes, litho=None, assays=None, element=None, topo=None, geology=None, mapping=None,
          trenches=None, margin=None, grade_scale=None, assays2=None, element2=None, bar_pct=3.0):
    """Monta as feições de uma seção. Retorna dict camada → lista de (geometria, atributos).

    litho:   {hole: [(from, to, rock, unit, alteration, mineralization)]}
    assays:  {hole: [(from, to, grade)]}  (já filtrado pelo elemento) – barras à direita do traço
    assays2: idem para um 2º elemento (element2) – barras à esquerda; a litologia fica no próprio traço
    bar_pct: largura máxima das barras, em % do comprimento da seção
    topo:    [(d, z)]
    geology: [(d0, d1, sigla, nome)]  intersecções do traço com o mapa geológico
    mapping: [(x, y, z|None, point_id, lithology, dip, dip_dir)]
    trenches:[(trench_id, [(x, y, z)])]
    """
    if margin is None:
        margin = max(sec.front, sec.back)
    ve = sec.ve
    out = {k: [] for k in ("traces", "litho", "assays", "collars", "topo", "geology", "mapping",
                           "mapping_dip", "trenches", "grid", "labels", "pierce")}
    sid = sec.sid
    zs = []
    used = []

    # ---- furos
    for h in holes.values():
        runs = _clip_path(sec, h.pts, margin)
        if not runs:
            continue
        used.append(h.id)
        for r in runs:
            out["traces"].append((_line([(d, z * ve) for d, z, _ in r]),
                                  {"section_id": sid, "hole_id": h.id, "off_m": round(sum(o for *_, o in r) / len(r), 1)}))
            zs += [z for _, z, _ in r]
        x, y, z = h.pts[0]
        d, off = sec.project(x, y)
        if sec.in_window(off) and -margin <= d <= sec.length + margin:
            out["collars"].append((_pt(d, z * ve), {"section_id": sid, "hole_id": h.id, "label": h.id,
                                                   "off_m": round(off, 1), "kind": "collar"}))
        else:   # collar fora da janela: identifica o furo no topo do trecho projetado
            d0, z0, o0 = runs[0][0]
            out["collars"].append((_pt(d0, z0 * ve), {"section_id": sid, "hole_id": h.id,
                                                     "label": f"{h.id} (proj.)", "off_m": round(o0, 1),
                                                     "kind": "partial"}))
        x, y, z = h.pts[-1]
        d, off = sec.project(x, y)
        if sec.in_window(off) and -margin <= d <= sec.length + margin:
            out["collars"].append((_pt(d, z * ve), {"section_id": sid, "hole_id": h.id,
                                                   "label": f"EOH {h.md[-1]:.0f} m", "off_m": round(off, 1),
                                                   "kind": "eoh"}))
        # ponto onde o furo cruza o plano
        prev = None
        for (x, y, z) in h.pts:
            d, off = sec.project(x, y)
            if prev is not None and (prev[1] <= 0 < off or off <= 0 < prev[1]):
                t = prev[1] / (prev[1] - off)
                out["pierce"].append((_pt(prev[0] + (d - prev[0]) * t, (prev[2] + (z - prev[2]) * t) * ve),
                                      {"section_id": sid, "hole_id": h.id}))
            prev = (d, off, z)
        for fr, to, rock, unit, alt, mine in (litho or {}).get(h.id, []):
            for r in _clip_path(sec, h.path(fr, to), margin):
                out["litho"].append((_line([(d, z * ve) for d, z, _ in r]),
                                     {"section_id": sid, "hole_id": h.id, "from_m": fr, "to_m": to,
                                      "rock": rock or "", "unit": unit or "", "alteration": alt or "",
                                      "mineralization": mine or ""}))
        for side, src, el in ((1, assays, element), (-1, assays2 if element2 != element else None, element2)):
            for fr, to, g in (src or {}).get(h.id, []):
                if g is None:
                    continue
                for r in _clip_path(sec, h.path(fr, to), margin):
                    out["assays"].append(((r, g, side), {"section_id": sid, "hole_id": h.id, "from_m": fr,
                                                         "to_m": to, "grade": g, "element": el or ""}))

    # ---- barras de teor (histograma ao lado do traço)
    if out["assays"]:
        gmax = {}
        for (_r, g, side), _a in out["assays"]:
            gmax[side] = max(gmax.get(side, 0.0), g)
        width = grade_scale or max(sec.length * (bar_pct or 3.0) / 100.0, 4.0)
        gap = width * 0.04                         # folga para o traço (litologia) continuar visível
        bars = []
        for (r, g, side), a in out["assays"]:
            w = width * min(g / (gmax[side] or 1.0), 1.0)
            pts = [(d + side * gap, z * ve) for d, z, _ in r]
            poly = pts + [(d + side * w, y) for d, y in reversed(pts)]
            if w > gap and len(poly) >= 3:
                bars.append((_poly(poly), a))
        out["assays"] = bars

    # ---- topografia
    if topo:
        out["topo"].append((_line([(d, z * ve) for d, z in topo]), {"section_id": sid, "kind": "topo"}))
        zs += [z for _, z in topo]

    # ---- geologia de superfície (faixa logo abaixo da topografia)
    if geology and topo:
        zr = (max(zs) - min(zs)) if zs else 100.0
        band = max(zr * 0.02, 2.0)
        for d0, d1, sigla, nome in geology:
            n = max(2, int((d1 - d0) / max(sec.length / 200.0, 1.0)))
            top = [(d0 + (d1 - d0) * k / n, _topo_at(topo, d0 + (d1 - d0) * k / n)) for k in range(n + 1)]
            if any(z is None for _, z in top):
                continue
            poly = [(d, z * ve) for d, z in top] + [(d, (z - band) * ve) for d, z in reversed(top)]
            out["geology"].append((_poly(poly), {"section_id": sid, "sigla": sigla, "nome": nome}))

    # ---- pontos de mapeamento (com mergulho aparente)
    for x, y, z, pid, lith, dip, ddir in (mapping or []):
        d, off = sec.project(x, y)
        if not (sec.in_window(off) and 0 <= d <= sec.length):
            continue
        zz = z if z not in (None, 0) else _topo_at(topo, d)
        if zz is None:
            continue
        app = None
        if dip is not None and ddir is not None:
            app = apparent_dip(dip, ddir, sec.az)
        out["mapping"].append((_pt(d, zz * ve), {"section_id": sid, "point_id": pid, "lithology": lith or "",
                                                 "dip": dip, "app_dip": None if app is None else round(app, 1)}))
        if app is not None:
            ln = max(sec.length * 0.02, 10.0)
            a = math.radians(app)
            out["mapping_dip"].append((_line([(d, zz * ve), (d + math.cos(a) * ln, (zz - math.sin(a) * ln) * ve)]),
                                   {"section_id": sid, "point_id": pid, "lithology": lith or "", "dip": dip,
                                    "app_dip": round(app, 1)}))

    # ---- trincheiras
    for tid, pts in (trenches or []):
        for r in _clip_path(sec, pts, margin):
            prof = [(d, _topo_at(topo, d) if topo else z) for d, z, _ in r]
            out["trenches"].append((_line([(d, (z or 0) * ve) for d, z in prof]), {"section_id": sid, "trench_id": tid}))

    # ---- grade, moldura e rótulos
    if not zs:
        zs = [0.0, 100.0]
    zmin, zmax = min(zs), max(zs)
    pad = max((zmax - zmin) * 0.08, 10.0)
    zmin, zmax = zmin - pad, zmax + pad
    zstep = nice_step(zmax - zmin)
    dstep = nice_step(sec.length)
    z0 = math.floor(zmin / zstep) * zstep
    z1 = math.ceil(zmax / zstep) * zstep
    x0, x1 = 0.0, sec.length
    z = z0
    while z <= z1 + 1e-6:
        out["grid"].append((_line([(x0, z * ve), (x1, z * ve)]), {"section_id": sid, "kind": "elev", "value": z}))
        out["labels"].append((_pt(x0, z * ve), {"section_id": sid, "kind": "elev_l", "label": f"{z:g}"}))
        out["labels"].append((_pt(x1, z * ve), {"section_id": sid, "kind": "elev_r", "label": f"{z:g}"}))
        z += zstep
    d = 0.0
    while d <= sec.length + 1e-6:
        out["grid"].append((_line([(d, z0 * ve), (d, z1 * ve)]), {"section_id": sid, "kind": "dist", "value": d}))
        out["labels"].append((_pt(d, z0 * ve), {"section_id": sid, "kind": "dist", "label": f"{d:g}"}))
        d += dstep
    out["grid"].append((_line([(x0, z0 * ve), (x1, z0 * ve), (x1, z1 * ve), (x0, z1 * ve), (x0, z0 * ve)]),
                        {"section_id": sid, "kind": "frame", "value": None}))
    ends = [(0.0, "start"), (sec.length, "end")]
    for dd, kind in ends:
        x, y = sec.world_xy(dd)
        out["labels"].append((_pt(dd, z1 * ve), {"section_id": sid, "kind": kind,
                                                 "label": f"{sec.sid}{'' if kind == 'start' else chr(39)}\n"
                                                          f"E {x:,.0f}\nN {y:,.0f}".replace(",", ".")}))
    title = sec.title() + (f" · teores: {element}" if element and out["assays"] else "")
    out["labels"].append((_pt((x0 + x1) / 2.0, z1 * ve), {"section_id": sid, "kind": "title", "label": title}))
    return out, {"holes": used, "zmin": z0, "zmax": z1}


# ----------------------------------------------------------------------
# Litologia, teores, geologia, mapeamento a partir do GeoPackage do projeto
# ----------------------------------------------------------------------
def load_litho(gpkg):
    out = {}
    try:
        con = sqlite3.connect(gpkg)
        for h, a, b, rock, unit, alt, mine in con.execute(
                "SELECT hole_id, from_m, to_m, primary_rock, unit, alteration, mineralization_style FROM litho "
                "WHERE from_m IS NOT NULL AND to_m IS NOT NULL ORDER BY hole_id, from_m"):
            out.setdefault(h, []).append((a, b, rock, unit, alt, mine))
        con.close()
    except sqlite3.OperationalError:
        pass
    return out


def assay_elements(gpkg):
    try:
        con = sqlite3.connect(gpkg)
        rows = con.execute("SELECT element, units, count(*) FROM assays WHERE grade IS NOT NULL "
                           "GROUP BY element, units ORDER BY count(*) DESC").fetchall()
        con.close()
        return [(e, u) for e, u, _ in rows if e]
    except sqlite3.OperationalError:
        return []


def load_assays(gpkg, element):
    out = {}
    try:
        con = sqlite3.connect(gpkg)
        for h, a, b, g in con.execute("SELECT hole_id, from_m, to_m, grade FROM assays WHERE element = ? "
                                      "AND grade IS NOT NULL ORDER BY hole_id, from_m", (element,)):
            out.setdefault(h, []).append((a, b, g))
        con.close()
    except sqlite3.OperationalError:
        pass
    return out


def load_mapping(gpkg):
    out = []
    try:
        ds = ogr.Open(gpkg)
        lyr = ds.GetLayerByName("map_points")
        if lyr is None:
            return out
        for f in lyr:
            g = f.GetGeometryRef()
            if g is None:
                continue
            z = g.GetZ() if g.GetCoordinateDimension() == 3 else None
            out.append((g.GetX(), g.GetY(), z, f.GetField("point_id"), f.GetField("lithology"),
                        f.GetField("dip"), f.GetField("dip_dir")))
        ds = None
    except Exception as exc:  # noqa: BLE001 – banco antigo sem a tabela
        _LOG.debug("core/sections.py:623: %r", exc)
    return out


def load_trenches(gpkg):
    out = []
    try:
        ds = ogr.Open(gpkg)
        lyr = ds.GetLayerByName("trenches")
        if lyr is None:
            return out
        for f in lyr:
            g = f.GetGeometryRef()
            if g is None or g.GetPointCount() < 2:
                continue
            pts = [g.GetPoint(i) for i in range(g.GetPointCount())]
            # adensa para o recorte funcionar em trincheiras longas
            dense = []
            for (x0, y0, z0), (x1, y1, z1) in zip(pts, pts[1:]):
                n = max(1, int(math.hypot(x1 - x0, y1 - y0) / 2.0))
                dense += [(x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n, z0 + (z1 - z0) * k / n) for k in range(n)]
            dense.append(pts[-1])
            out.append((f.GetField("trench_id"), dense))
        ds = None
    except Exception as exc:  # noqa: BLE001
        _LOG.debug("core/sections.py:648: %r", exc)
    return out


def geology_along(geol_path, sec, epsg, layer="brasil_geologico_integrado"):
    """Intervalos (d0, d1, sigla, nome) onde o traço cruza cada unidade do mapa geológico."""
    if not geol_path:
        return []
    ds = ogr.Open(geol_path)
    lyr = ds.GetLayerByName(layer) or ds.GetLayer(0)
    ps = osr.SpatialReference()
    ps.ImportFromEPSG(int(epsg))
    ps.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    ls = lyr.GetSpatialRef().Clone()
    ls.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    to_l = osr.CoordinateTransformation(ps, ls)
    to_p = osr.CoordinateTransformation(ls, ps)
    line = _line(sec.v)
    ll = line.Clone()
    ll.Transform(to_l)
    lyr.SetSpatialFilter(ll)
    names = {lyr.GetLayerDefn().GetFieldDefn(i).GetName().upper(): lyr.GetLayerDefn().GetFieldDefn(i).GetName()
             for i in range(lyr.GetLayerDefn().GetFieldCount())}
    fs, fn = names.get("SIGLA_UNID") or names.get("SIGLA"), names.get("NOME_UNIDA") or names.get("NOME")
    out = []
    for f in lyr:
        g = f.GetGeometryRef().Clone()
        g.Transform(to_p)
        inter = g.Intersection(line)
        if inter is None or inter.IsEmpty():
            continue
        parts = [inter] if ogr.GT_Flatten(inter.GetGeometryType()) == ogr.wkbLineString else \
            [inter.GetGeometryRef(i) for i in range(inter.GetGeometryCount())]
        for p in parts:
            if ogr.GT_Flatten(p.GetGeometryType()) != ogr.wkbLineString or p.GetPointCount() < 2:
                continue
            da = sec.project(*p.GetPoint_2D(0))[0]
            db = sec.project(*p.GetPoint_2D(p.GetPointCount() - 1))[0]
            out.append((min(da, db), max(da, db), f.GetField(fs) if fs else "", f.GetField(fn) if fn else ""))
    ds = None
    return sorted(out)


# ----------------------------------------------------------------------
# Exportação das interpretações para 3D
# ----------------------------------------------------------------------
def to_world_geometry(sec, geom, step=None):
    """Geometria do espaço de seção → LineStringZ / PolygonZ no CRS do projeto.
    Em seções em cerca, os vértices ganham pontos extras nas dobras do traço."""
    t = ogr.GT_Flatten(geom.GetGeometryType())

    def conv_ring(pts):
        out = []
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            out.append(sec.to_world(x0, y0))
            for c in sec.cum[1:-1]:          # dobras da cerca entre os dois vértices
                if min(x0, x1) < c < max(x0, x1):
                    yy = y0 + (y1 - y0) * (c - x0) / (x1 - x0)
                    out.append(sec.to_world(c, yy))
        out.append(sec.to_world(*pts[-1]))
        return out

    if t == ogr.wkbLineString:
        pts = [geom.GetPoint_2D(i) for i in range(geom.GetPointCount())]
        g = ogr.Geometry(ogr.wkbLineString25D)
        for x, y, z in conv_ring(pts):
            g.AddPoint(x, y, z)
        return g
    if t == ogr.wkbPolygon:
        g = ogr.Geometry(ogr.wkbPolygon25D)
        for i in range(geom.GetGeometryCount()):
            r = geom.GetGeometryRef(i)
            pts = [r.GetPoint_2D(k) for k in range(r.GetPointCount())]
            ring = ogr.Geometry(ogr.wkbLinearRing)
            for x, y, z in conv_ring(pts):
                ring.AddPoint(x, y, z)
            g.AddGeometry(ring)
        return g
    if t in (ogr.wkbMultiLineString, ogr.wkbMultiPolygon):
        coll = ogr.Geometry(ogr.wkbMultiLineString25D if t == ogr.wkbMultiLineString else ogr.wkbMultiPolygon25D)
        for i in range(geom.GetGeometryCount()):
            coll.AddGeometry(to_world_geometry(sec, geom.GetGeometryRef(i)))
        return coll
    if t == ogr.wkbPoint:
        x, y, z = sec.to_world(geom.GetX(), geom.GetY())
        g = ogr.Geometry(ogr.wkbPoint25D)
        g.AddPoint(x, y, z)
        return g
    raise ValueError(tr_("geometria não suportada: {0}").format(ogr.GeometryTypeToName(t)))


# ----------------------------------------------------------------------
# Armazenamento no GeoPackage do projeto
# ----------------------------------------------------------------------
S, R, I = ogr.OFTString, ogr.OFTReal, ogr.OFTInteger
PLAN_TABLES = {
    "sections": (ogr.wkbLineString, [("section_id", S), ("name", S), ("kind", S), ("azimuth", R), ("look_az", R),
                                     ("front_m", R), ("back_m", R), ("ve", R), ("length_m", R), ("n_holes", I),
                                     ("holes", S), ("zmin", R), ("zmax", R), ("created", S)]),
    "section_corridors": (ogr.wkbPolygon, [("section_id", S)]),
}
SEC_TABLES = {
    "sec_traces": (ogr.wkbLineString, [("section_id", S), ("hole_id", S), ("off_m", R)]),
    "sec_litho": (ogr.wkbLineString, [("section_id", S), ("hole_id", S), ("from_m", R), ("to_m", R), ("rock", S),
                                      ("unit", S), ("alteration", S), ("mineralization", S)]),
    "sec_assays": (ogr.wkbPolygon, [("section_id", S), ("hole_id", S), ("from_m", R), ("to_m", R), ("grade", R),
                                    ("element", S)]),
    "sec_collars": (ogr.wkbPoint, [("section_id", S), ("hole_id", S), ("label", S), ("off_m", R), ("kind", S)]),
    "sec_pierce": (ogr.wkbPoint, [("section_id", S), ("hole_id", S)]),
    "sec_topo": (ogr.wkbLineString, [("section_id", S), ("kind", S)]),
    "sec_geology": (ogr.wkbPolygon, [("section_id", S), ("sigla", S), ("nome", S)]),
    "sec_mapping": (ogr.wkbPoint, [("section_id", S), ("point_id", S), ("lithology", S), ("dip", R), ("app_dip", R)]),
    "sec_mapping_dip": (ogr.wkbLineString, [("section_id", S), ("point_id", S), ("lithology", S), ("dip", R),
                                            ("app_dip", R)]),
    "sec_trenches": (ogr.wkbLineString, [("section_id", S), ("trench_id", S)]),
    "sec_grid": (ogr.wkbLineString, [("section_id", S), ("kind", S), ("value", R)]),
    "sec_labels": (ogr.wkbPoint, [("section_id", S), ("kind", S), ("label", S)]),
}
INTERP_TABLES = {
    "sec_interp": (ogr.wkbLineString, [("section_id", S), ("kind", S), ("unit", S), ("name", S), ("note", S)]),
    "sec_interp_poly": (ogr.wkbPolygon, [("section_id", S), ("kind", S), ("unit", S), ("name", S), ("note", S)]),
}
CONTENT_KEYS = {"traces": "sec_traces", "litho": "sec_litho", "assays": "sec_assays", "collars": "sec_collars",
                "pierce": "sec_pierce", "topo": "sec_topo", "geology": "sec_geology", "mapping": "sec_mapping",
                "mapping_dip": "sec_mapping_dip", "trenches": "sec_trenches", "grid": "sec_grid",
                "labels": "sec_labels"}
INTERP_KINDS = ["contato", "falha", "corpo mineralizado", "topo da rocha fresca", "base do intemperismo",
                "veio / zona de cisalhamento", "dique", "outro"]


def ensure_tables(gpkg, epsg):
    ds = ogr.Open(gpkg, 1)
    plan = osr.SpatialReference()
    plan.ImportFromEPSG(int(epsg))
    sp = section_srs()
    for group, srs in ((PLAN_TABLES, plan), (SEC_TABLES, sp), (INTERP_TABLES, sp)):
        for name, (gt, fields) in group.items():
            lyr = ds.GetLayerByName(name)
            if lyr is None:
                lyr = ds.CreateLayer(name, srs, gt, options=["FID=fid", "GEOMETRY_NAME=geom"])
            have = {lyr.GetLayerDefn().GetFieldDefn(i).GetName() for i in range(lyr.GetLayerDefn().GetFieldCount())}
            for fname, ftype in fields:
                if fname not in have:
                    lyr.CreateField(ogr.FieldDefn(fname, ftype))
    for t in list(SEC_TABLES) + list(INTERP_TABLES) + ["sections", "section_corridors"]:
        ds.ExecuteSQL(f'CREATE INDEX IF NOT EXISTS ix_{t}_sid ON "{t}"(section_id)')  # nosec B608 - nome interno
    ds = None


def _delete_sid(con, table, sid):
    con.execute(f'DELETE FROM "{table}" WHERE section_id = ?', (sid,))  # nosec B608 - nome interno


def section_row(gpkg, sid):
    ds = ogr.Open(gpkg)
    lyr = ds.GetLayerByName("sections")
    lyr.SetAttributeFilter(f"section_id = '{sid.replace(chr(39), chr(39) * 2)}'")
    f = lyr.GetNextFeature()
    out = None
    if f is not None:
        g = f.GetGeometryRef()
        out = {"vertices": [g.GetPoint_2D(i) for i in range(g.GetPointCount())],
               **{lyr.GetLayerDefn().GetFieldDefn(i).GetName(): f.GetField(i)
                  for i in range(lyr.GetLayerDefn().GetFieldCount())}}
    ds = None
    return out


def load_section(gpkg, sid):
    r = section_row(gpkg, sid)
    if r is None:
        return None
    return Section(r["vertices"], sid, r.get("name") or sid, r.get("front_m") or 25, r.get("back_m") or 25,
                   r.get("ve") or 1)


def list_sections(gpkg):
    try:
        con = sqlite3.connect(gpkg)
        rows = con.execute("SELECT s.section_id, s.name, s.kind, s.azimuth, s.look_az, s.length_m, s.n_holes, "
                           "s.ve, (SELECT count(*) FROM sec_interp i WHERE i.section_id = s.section_id) + "
                           "(SELECT count(*) FROM sec_interp_poly p WHERE p.section_id = s.section_id) "
                           "FROM sections s ORDER BY s.section_id").fetchall()
        con.close()
        return rows
    except sqlite3.OperationalError:
        return []


def save(gpkg, sec, content, info, kind=tr_("típica"), created=""):
    """Grava/atualiza a seção (planta + conteúdo). Preserva as interpretações; se o exagero
    vertical mudou, reescala as interpretações dessa seção."""
    old = section_row(gpkg, sec.sid)
    con = sqlite3.connect(gpkg)
    try:
        for t in list(CONTENT_KEYS.values()) + ["sections", "section_corridors"]:
            _delete_sid(con, t, sec.sid)
        con.commit()
    finally:
        con.close()
    ds = ogr.Open(gpkg, 1)
    if old and old.get("ve") and abs(old["ve"] - sec.ve) > 1e-9:
        k = sec.ve / old["ve"]
        for t in INTERP_TABLES:
            lyr = ds.GetLayerByName(t)
            lyr.SetAttributeFilter(f"section_id = '{sec.sid.replace(chr(39), chr(39) * 2)}'")
            for f in list(lyr):
                g = f.GetGeometryRef().Clone()
                _scale_y(g, k)
                f.SetGeometry(g)
                lyr.SetFeature(f)
            lyr.SetAttributeFilter(None)
    lyr = ds.GetLayerByName("sections")
    f = ogr.Feature(lyr.GetLayerDefn())
    f.SetGeometry(_line(sec.v))
    vals = {"section_id": sec.sid, "name": sec.name, "kind": kind, "azimuth": round(sec.az, 2),
            "look_az": round(sec.look, 2), "front_m": sec.front, "back_m": sec.back, "ve": sec.ve,
            "length_m": round(sec.length, 2), "n_holes": len(info["holes"]), "holes": ", ".join(info["holes"]),
            "zmin": info["zmin"], "zmax": info["zmax"], "created": created}
    for k, v in vals.items():
        if v is not None:
            f.SetField(k, v)
    lyr.CreateFeature(f)
    lyr = ds.GetLayerByName("section_corridors")
    f = ogr.Feature(lyr.GetLayerDefn())
    f.SetGeometry(sec.corridor())
    f.SetField("section_id", sec.sid)
    lyr.CreateFeature(f)
    for key, table in CONTENT_KEYS.items():
        lyr = ds.GetLayerByName(table)
        names = {lyr.GetLayerDefn().GetFieldDefn(i).GetName() for i in range(lyr.GetLayerDefn().GetFieldCount())}
        lyr.StartTransaction()
        for g, attrs in content.get(key, []):
            f = ogr.Feature(lyr.GetLayerDefn())
            f.SetGeometry(g)
            for k, v in attrs.items():
                if k in names and v is not None:
                    f.SetField(k, v)
            lyr.CreateFeature(f)
        lyr.CommitTransaction()
    ds = None


def _scale_y(g, k):
    if g.GetGeometryCount():
        for i in range(g.GetGeometryCount()):
            _scale_y(g.GetGeometryRef(i), k)
        return
    for i in range(g.GetPointCount()):
        x, y = g.GetPoint_2D(i)
        g.SetPoint_2D(i, x, y * k)


def delete_section(gpkg, sid, keep_interp=False):
    con = sqlite3.connect(gpkg)
    try:
        tables = list(CONTENT_KEYS.values()) + ["sections", "section_corridors"]
        if not keep_interp:
            tables += list(INTERP_TABLES)
        for t in tables:
            _delete_sid(con, t, sid)
        con.commit()
    finally:
        con.close()


def free_path(path):
    """Apaga o arquivo antigo para gravar por cima. No Windows, se ele estiver aberto (no QGIS, Excel…),
    não dá para apagar: devolve um nome ao lado com a hora, em vez de falhar."""
    if not os.path.exists(path):
        return path
    try:
        os.remove(path)
        return path
    except OSError:
        root, ext = os.path.splitext(path)
        return f"{root}_{datetime.datetime.now():%H%M%S}{ext}"


def export_3d(gpkg, sids, out_path, fmt, include_holes=True, include_planes=True, epsg=None):
    """Exporta interpretações (e opcionalmente furos e planos das seções) em 3D.

    fmt: 'gpkg' (LineStringZ/PolygonZ no CRS do projeto), 'dxf' (polilinhas 3D, camada DXF =
    tipo/unidade) ou 'csv' (vértices x, y, z). Retorna contagem por tipo."""
    secs = {sid: load_section(gpkg, sid) for sid in sids}
    secs = {k: v for k, v in secs.items() if v is not None}
    feats = []                     # (kind_layer, geometry3d, attrs)
    ds = ogr.Open(gpkg)
    for table in INTERP_TABLES:
        lyr = ds.GetLayerByName(table)
        if lyr is None:
            continue
        for f in lyr:
            sid = f.GetField("section_id")
            if sid not in secs or f.GetGeometryRef() is None:
                continue
            g3 = to_world_geometry(secs[sid], f.GetGeometryRef())
            kind = f.GetField("kind") or "outro"
            unit = f.GetField("unit") or ""
            feats.append(("interp_polygons" if table.endswith("poly") else "interp_lines", g3,
                          {"section_id": sid, "kind": kind, "unit": unit, "name": f.GetField("name") or "",
                           "layer": "_".join(x for x in (kind, unit) if x).replace(" ", "_")[:60] or "interp"}))
    ds = None
    if include_holes:
        for h in load_holes(gpkg).values():
            g = ogr.Geometry(ogr.wkbLineString25D)
            for x, y, z in h.pts:
                g.AddPoint(x, y, z)
            feats.append(("drillholes", g, {"section_id": "", "kind": "furo", "unit": "", "name": h.id,
                                            "layer": "furos"}))
    if include_planes:
        for sid, sec in secs.items():
            r = section_row(gpkg, sid)
            z0, z1 = r.get("zmin") or 0, r.get("zmax") or 0
            ring = ogr.Geometry(ogr.wkbLinearRing)
            pts = [(x, y, z1) for x, y in sec.v] + [(x, y, z0) for x, y in reversed(sec.v)]
            for x, y, z in pts + [pts[0]]:
                ring.AddPoint(x, y, z)
            g = ogr.Geometry(ogr.wkbPolygon25D)
            g.AddGeometry(ring)
            feats.append(("section_planes", g, {"section_id": sid, "kind": tr_("plano da seção"), "unit": "",
                                                "name": sec.name, "layer": "secoes"}))
    counts = {}
    for k, *_ in feats:
        counts[k] = counts.get(k, 0) + 1
    srs = osr.SpatialReference()
    if epsg:
        srs.ImportFromEPSG(int(epsg))
    out_path = free_path(out_path)
    counts["_path"] = out_path
    if fmt == "csv":
        import csv
        with open(out_path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["object", "section_id", "kind", "unit", "name", "part", "vertex", "x", "y", "z"])
            n = 0
            for layer, g, a in feats:
                n += 1
                for part, coords in enumerate(_parts3d(g)):
                    for v, (x, y, z) in enumerate(coords):
                        w.writerow([f"{layer}_{n}", a["section_id"], a["kind"], a["unit"], a["name"], part, v,
                                    f"{x:.3f}", f"{y:.3f}", f"{z:.3f}"])
        return counts
    if fmt == "dxf":
        drv = ogr.GetDriverByName("DXF")
        out = drv.CreateDataSource(out_path)
        lyr = out.CreateLayer("entities", srs if epsg else None, ogr.wkbUnknown)
        for _layer, g, a in feats:
            for coords in _parts3d(g):
                pl = ogr.Geometry(ogr.wkbLineString25D)
                for x, y, z in coords:
                    pl.AddPoint(x, y, z)
                f = ogr.Feature(lyr.GetLayerDefn())
                f.SetField("Layer", a["layer"])
                f.SetGeometry(pl)
                lyr.CreateFeature(f)
        out = None
        return counts
    # gpkg
    out = ogr.GetDriverByName("GPKG").CreateDataSource(out_path)
    layers = {}
    for layer, g, a in feats:
        if layer not in layers:
            gt = {"interp_lines": ogr.wkbLineString25D, "drillholes": ogr.wkbLineString25D}.get(
                layer, ogr.wkbPolygon25D)
            lyr = out.CreateLayer(layer, srs if epsg else None, gt)
            for fname in ("section_id", "kind", "unit", "name"):
                lyr.CreateField(ogr.FieldDefn(fname, S))
            layers[layer] = lyr
        lyr = layers[layer]
        f = ogr.Feature(lyr.GetLayerDefn())
        for fname in ("section_id", "kind", "unit", "name"):
            f.SetField(fname, a[fname])
        f.SetGeometry(g)
        lyr.CreateFeature(f)
    out = None
    return counts


def _parts3d(g):
    t = ogr.GT_Flatten(g.GetGeometryType())
    if t == ogr.wkbLineString:
        return [[g.GetPoint(i) for i in range(g.GetPointCount())]]
    if t == ogr.wkbPolygon:
        out = []
        for i in range(g.GetGeometryCount()):
            r = g.GetGeometryRef(i)
            out.append([r.GetPoint(k) for k in range(r.GetPointCount())])
        return out
    out = []
    for i in range(g.GetGeometryCount()):
        out += _parts3d(g.GetGeometryRef(i))
    return out
