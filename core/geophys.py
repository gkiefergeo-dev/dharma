# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Aerogeofísica do SGB (arquivos XYZ do Geosoft) recortada para a área e usada como evidência no
Data Intelligence.

1. **Quais levantamentos cobrem a área:** a base de aerolevantamentos (aba Bases) dá o ID do projeto;
   o índice `aerogeofisica_xyz.json` (125 projetos do GeoSGB) dá o endereço e o tamanho do ZIP com os XYZ.
2. **Download e recorte:** o ZIP é baixado uma vez para a pasta das bases; os .XYZ são lidos em
   fluxo (sem descompactar) e só os pontos do retângulo da área ficam, num GeoPackage do projeto
   (`aerogeofisica_<id>.gpkg`, camada `pontos`, com mag, K, eTh, eU e CT quando existirem).
3. **Evidências** (em células de 250 m, para não contar milhares de pontos da mesma anomalia; a célula só
   conta com ≥ 3 pontos anômalos e ≥ 40% dos pontos dela acima do limiar – ruído não forma célula):
   - **potássio anômalo com Th baixo** (K/eTh ≥ P90 e K ≥ P75 na janela) → alteração potássica/
     hidrotermal: ouro e cobre;
   - **urânio anômalo** (eU ≥ P97,5 e eU/eTh ≥ P90) → urânio;
   - **tório muito alto** (eTh ≥ P97,5) → terras raras (carbonatitos, alcalinas);
   - **campo magnético alto** (≥ P95) → magnetita: ferro (formações ferríferas) e, com peso menor,
     cobre/ouro do tipo IOCG.
   Os percentis são da própria janela (raio + 5 km): a evidência é relativa ao entorno.

O formato XYZ varia muito entre projetos (de 4 a 37 colunas, rótulos Line/LINE/LI/Tie, nulo "*", nomes de
coluna na última linha de comentário). O leitor reconhece coordenadas em graus (LONG/LAT) ou UTM (X/Y,
UTME/UTMN) com o fuso declarado no cabeçalho (MC= ou ZONA); quando não reconhece, recusa o arquivo com o
motivo – nunca adivinha coordenada.
"""
from .i18n import tr_
import io
import json
import math
import os
import re
import zipfile

from osgeo import ogr, osr

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(HERE, "aerogeofisica_xyz.json")
CELL_M = 250.0
MAX_POINTS = 400000
THIN_DEG = 0.00045          # ~50 m
MARGIN_KM = 20.0

RE_LINE = re.compile(r"^\s*(LINE|Line|line|LI|TIE|Tie|tie)\b")
RE_MC = re.compile(r"MC\s*=?\s*(-?\d{2})", re.I)
RE_ZONE = re.compile(r"(?:ZONA|ZONE|FUSO)\s*[:=]?\s*(\d{2})\s*([NS])?", re.I)

CHANNELS = {
    "mag": ("magigrf", "mag_igrf", "magcor", "mag_cor", "magniv", "mag_niv", "magmic", "mag_mic", "mag_res",
            "magres", "mag", "tmi", "igrf_mag", "campo_mag"),
    "k": ("kperc", "k_perc", "kcorr", "k_corr", "kc", "potassio", "k_pct", "k"),
    "eth": ("eth", "e_th", "thppm", "th_ppm", "thcorr", "th_corr", "thc", "th"),
    "eu": ("eu", "e_u", "uppm", "u_ppm", "ucorr", "u_corr", "uc", "u"),
    "ct": ("ctcor", "ct_cor", "ctexp", "ct_exp", "ctc", "ct"),
}
LON_NAMES = ("longitude", "long", "lon", "lng", "x_long", "longitud")
LAT_NAMES = ("latitude", "lat", "y_lat", "latitud")
X_NAMES = ("utme", "utm_e", "x", "easting", "east", "x_utm", "este")
Y_NAMES = ("utmn", "utm_n", "y", "northing", "north", "y_utm", "norte")


def load_index(path=INDEX):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh).get("projetos", {})
    except (OSError, ValueError):
        return {}


def index_entry(project_id, index=None):
    index = load_index() if index is None else index
    pid = re.sub(r"\D", "", str(project_id or ""))
    return index.get(pid) or index.get(pid.lstrip("0"))


def _n(name):
    return re.sub(r"[^a-z0-9_]", "", str(name).strip().lower().replace("-", "_").replace(" ", "_"))


def pick_columns(names):
    """{papel: índice} – coordenadas e canais pelo nome da coluna."""
    nn = [_n(x) for x in names]
    out = {}

    def find(cands, exclude=()):
        for c in cands:                       # nome exato primeiro, depois prefixo
            if c in nn and nn.index(c) not in exclude:
                return nn.index(c)
        for c in cands:
            if len(c) >= 3:
                for i, x in enumerate(nn):
                    if x.startswith(c) and i not in exclude and "alt" not in x:
                        return i
        return None
    for role, cands in (("lon", LON_NAMES), ("lat", LAT_NAMES), ("x", X_NAMES), ("y", Y_NAMES)):
        i = find(cands)
        if i is not None:
            out[role] = i
    used = set(out.values())
    for ch, cands in CHANNELS.items():
        i = find(cands, used)
        if i is not None:
            out[ch] = i
            used.add(i)
    return out


def _utm_srs(zone, south=True):
    s = osr.SpatialReference()
    s.ImportFromEPSG((31960 if south else 31954) + int(zone))     # SIRGAS 2000 / UTM (o datum antigo
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)       # difere ~60 m – irrelevante a 250 m)
    return s


def _geo():
    s = osr.SpatialReference()
    s.ImportFromEPSG(4674)
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


def zone_from_header(lines):
    for ln in lines:
        m = RE_ZONE.search(ln)
        if m:
            return int(m.group(1)), (m.group(2) or "S").upper() == "S"
        m = RE_MC.search(ln)
        if m:
            mc = int(m.group(1))
            return int((mc + 183) / 6), True
    return None


def read_xyz(stream, bbox, say=None, max_points=MAX_POINTS):
    """Pontos do retângulo (lon/lat) de um arquivo XYZ (fluxo de texto).
    Devolve (pontos, canais, nota). pontos = [(lon, lat, {canal: valor})]."""
    header, names, cols, tr, out, seen = [], None, None, None, [], set()
    xmin, ymin, xmax, ymax = bbox
    n_lines = 0
    for raw in stream:
        line = raw.strip()
        if not line:
            continue
        if line.startswith("/"):
            if cols is None:
                header.append(line)
            continue
        if RE_LINE.match(line):
            continue
        if cols is None:
            parts = line.split()
            # nomes: última linha de comentário "/" com o mesmo número de colunas
            for h in reversed(header):
                cand = h.lstrip("/").split()
                if len(cand) == len(parts) and not re.match(r"^-?\d", cand[0]):
                    names = cand
                    break
            if names is None:
                return [], [], tr_("colunas sem nome no cabeçalho – arquivo ignorado")
            cols = pick_columns(names)
            if "lon" in cols and "lat" in cols:
                pass
            elif "x" in cols and "y" in cols:
                z = zone_from_header(header)
                if z is None:
                    return [], [], tr_("coordenadas UTM sem fuso declarado (MC= ou ZONA) – arquivo ignorado")
                tr = osr.CoordinateTransformation(_utm_srs(*z), _geo())
            else:
                return [], [], tr_("colunas de coordenada não reconhecidas – arquivo ignorado")
            if not any(c in cols for c in CHANNELS):
                return [], [], tr_("nenhum canal de magnetometria ou gamaespectrometria reconhecido")
        parts = line.split()
        n_lines += 1
        try:
            if tr is None:
                lon, lat = float(parts[cols["lon"]]), float(parts[cols["lat"]])
            else:
                x, y = float(parts[cols["x"]]), float(parts[cols["y"]])
                lon, lat, _z = tr.TransformPoint(x, y)
        except (ValueError, IndexError):
            continue
        if not (xmin <= lon <= xmax and ymin <= lat <= ymax):
            continue
        key = (int(lon / THIN_DEG), int(lat / THIN_DEG))   # um ponto a cada ~50 m basta a 250 m
        if key in seen:
            continue
        vals = {}
        for ch in CHANNELS:
            i = cols.get(ch)
            if i is None or i >= len(parts) or parts[i] == "*":
                continue
            try:
                vals[ch] = float(parts[i])
            except ValueError:
                continue
        if vals:
            seen.add(key)
            out.append((lon, lat, vals))
            if len(out) >= max_points:
                break
        if say and n_lines % 500000 == 0:
            say(tr_("  … {0:,} linhas lidas, {1:,} na área").format(n_lines, len(out)).replace(",", "."))
    chans = [c for c in CHANNELS if c in (cols or {})]
    return out, chans, ""


def clip_zip(zip_path, bbox, out_gpkg, survey_id="", say=None):
    """Lê todos os .XYZ do ZIP e grava os pontos da área em out_gpkg (camada 'pontos')."""
    say = say or (lambda *_: None)
    pts, chans, notes = [], set(), []
    with zipfile.ZipFile(zip_path) as z:
        members = [m for m in z.namelist() if m.lower().endswith((".xyz", ".txt", ".dat"))]
        if not members:
            raise ValueError(tr_("o ZIP não tem arquivos .XYZ"))
        for m in members:
            say(f"Lendo {os.path.basename(m)}…")
            with z.open(m) as fh:
                txt = io.TextIOWrapper(fh, encoding="latin-1", errors="replace")
                p, c, note = read_xyz(txt, bbox, say)
            if note:
                notes.append(f"{os.path.basename(m)}: {note}")
            pts += p
            chans |= set(c)
    write_points(out_gpkg, pts, sorted(chans), survey_id)
    return {"pontos": len(pts), "canais": sorted(chans), "notas": notes, "gpkg": out_gpkg}


def project_bbox(project_gpkg, margin_km=MARGIN_KM):
    """Retângulo (lon/lat SIRGAS) da área do projeto + margem – o recorte cobre o raio usual da análise."""
    from . import aero
    a = aero._area(project_gpkg)
    if a is None:
        return None
    a = a.Clone()
    if a.GetSpatialReference() is not None:
        a.TransformTo(_geo())
    x0, x1, y0, y1 = a.GetEnvelope()
    dy = margin_km / 111.0
    dx = margin_km / (111.0 * max(0.2, math.cos(math.radians((y0 + y1) / 2))))
    return (x0 - dx, y0 - dy, x1 + dx, y1 + dy)


def output_path(project_gpkg, survey_id):
    return os.path.join(os.path.dirname(project_gpkg), f"aerogeofisica_{re.sub(r'[^0-9A-Za-z]', '', str(survey_id))}.gpkg")


def fetch_and_clip(entry, survey_id, bbox, zip_dir, out_gpkg, feedback, say=None):
    """Baixa os ZIPs do levantamento (uma vez, para zip_dir) e recorta para bbox."""
    from ..processing.common import download
    os.makedirs(zip_dir, exist_ok=True)
    total = {"pontos": 0, "canais": set(), "notas": [], "gpkg": out_gpkg}
    pts_all = []
    for a in entry.get("arquivos", []):
        dest = os.path.join(zip_dir, a.get("nome") or os.path.basename(a["url"]))
        if not (os.path.exists(dest) and zipfile.is_zipfile(dest)):
            if say:
                say(f"Baixando {os.path.basename(dest)} ({a.get('mb', '?')} MB)…")
            download(a["url"], dest, feedback, timeout=600)
        if feedback.isCanceled():
            break
        with zipfile.ZipFile(dest) as z:
            for m in [m for m in z.namelist() if m.lower().endswith((".xyz", ".txt", ".dat"))]:
                if say:
                    say(f"Lendo {os.path.basename(m)}…")
                with z.open(m) as fh:
                    p, c, note = read_xyz(io.TextIOWrapper(fh, encoding="latin-1", errors="replace"), bbox, say)
                if note:
                    total["notas"].append(f"{os.path.basename(m)}: {note}")
                pts_all += p
                total["canais"] |= set(c)
    write_points(out_gpkg, pts_all, sorted(total["canais"]), survey_id)
    total["pontos"], total["canais"] = len(pts_all), sorted(total["canais"])
    return total


def write_points(path, pts, chans, survey_id=""):
    drv = ogr.GetDriverByName("GPKG")
    ds = ogr.Open(path, 1) if os.path.exists(path) else drv.CreateDataSource(path)
    if ds.GetLayerByName("pontos") is not None:
        ds.DeleteLayer("pontos")
    lyr = ds.CreateLayer("pontos", _geo(), ogr.wkbPoint)
    lyr.CreateField(ogr.FieldDefn("levantamento", ogr.OFTString))
    for c in CHANNELS:
        lyr.CreateField(ogr.FieldDefn(c, ogr.OFTReal))
    lyr.StartTransaction()
    for lon, lat, vals in pts:
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField("levantamento", str(survey_id))
        for c, v in vals.items():
            f.SetField(c, v)
        g = ogr.Geometry(ogr.wkbPoint)
        g.AddPoint_2D(lon, lat)
        f.SetGeometry(g)
        lyr.CreateFeature(f)
    lyr.CommitTransaction()
    ds = None


def project_files(folder):
    """GeoPackages de aerogeofísica recortada na pasta do projeto."""
    if not folder or not os.path.isdir(folder):
        return []
    return sorted(os.path.join(folder, n) for n in os.listdir(folder)
                  if re.match(r"^aerogeofisica_.+\.gpkg$", n, re.I))


def _pct(vals, q):
    if not vals:
        return None
    v = sorted(vals)
    k = (len(v) - 1) * q / 100.0
    f, c = math.floor(k), math.ceil(k)
    return v[f] if f == c else v[f] + (v[c] - v[f]) * (k - f)


# (código, rótulo, bens e pesos) das evidências
RULES = [
    ("aero_k", "potássio anômalo com tório baixo (alteração potássica)", {"Ouro": 0.6, "Cobre": 0.6}),
    ("aero_u", "urânio anômalo", {"Urânio": 0.9}),
    ("aero_th", "tório muito alto", {"Terras raras": 0.5}),
    ("aero_mag", "campo magnético alto (magnetita)", {"Ferro": 0.7, "Cobre": 0.25, "Ouro": 0.15}),
    # produtos (core/geoproducts.py), só quando as grades foram geradas
    ("aero_kd", "potássio anômalo Kd alto (alteração hidrotermal)", {"Ouro": 0.7, "Cobre": 0.6, "Prata": 0.4}),
    ("aero_lin", "densidade alta de lineamentos magnéticos (estruturas)",
     {"Ouro": 0.5, "Cobre": 0.3, "Tungstênio": 0.4, "Estanho": 0.3, "Chumbo": 0.3, "Zinco": 0.3, "Fluorita": 0.3,
      "Urânio": 0.3, "Antimônio": 0.3}),
]
LABEL = {k: lab for k, lab, _b in RULES}


def evidence(paths, fr, say=None):
    """Lê os GeoPackages recortados na janela da análise (raio + 5 km) e devolve
    {"positives": [{bem, w, src, fonte, descr, _gu, geom}], "detectable": set, "cells": {src: n},
     "n_points": n, "channels": [...], "notes": [...]}."""
    out = {"positives": [], "detectable": set(), "cells": {}, "n_points": 0, "channels": set(), "notes": []}
    win = fr.buffer_utm.Buffer(5000.0, 8)
    pts = []
    for path in paths or []:
        ds = ogr.Open(path)
        lyr = ds.GetLayerByName("pontos") if ds else None
        if lyr is None:
            continue
        if say:
            say(tr_("Aerogeofísica: {0}…").format(os.path.basename(path)))
        names = [lyr.GetLayerDefn().GetFieldDefn(i).GetName() for i in range(lyr.GetLayerDefn().GetFieldCount())]
        for f, gu in fr.candidates(lyr):
            if not gu.Intersects(win):
                continue
            vals = {c: f.GetField(c) for c in CHANNELS if c in names and f.GetField(c) is not None}
            if vals:
                pts.append((gu.GetX(), gu.GetY(), vals))
        ds = None
    out["n_points"] = len(pts)
    if len(pts) < 30:
        if pts:
            out["notes"].append(tr_("aerogeofísica: só {0} pontos na janela – insuficiente").format(len(pts)))
        return out
    col = {c: [p[2][c] for p in pts if c in p[2]] for c in CHANNELS}
    out["channels"] = {c for c, v in col.items() if len(v) >= 30}
    thr = {}
    if {"k", "eth"} <= out["channels"]:
        kth = [p[2]["k"] / p[2]["eth"] for p in pts if "k" in p[2] and p[2].get("eth", 0) > 0]
        thr["kth"], thr["k75"] = _pct(kth, 90), _pct(col["k"], 75)
    if {"eu", "eth"} <= out["channels"]:
        uth = [p[2]["eu"] / p[2]["eth"] for p in pts if "eu" in p[2] and p[2].get("eth", 0) > 0]
        thr["uth"], thr["u975"] = _pct(uth, 90), _pct(col["eu"], 97.5)
    if "eth" in out["channels"]:
        thr["th975"] = _pct(col["eth"], 97.5)
    if "mag" in out["channels"]:
        thr["mag95"] = _pct(col["mag"], 95)

    def hits(v):
        h = []
        if "kth" in thr and "k" in v and v.get("eth", 0) > 0 and v["k"] / v["eth"] >= thr["kth"] and v["k"] >= thr["k75"]:
            h.append("aero_k")
        if "uth" in thr and "eu" in v and v.get("eth", 0) > 0 and v["eu"] >= thr["u975"] and \
                v["eu"] / v["eth"] >= thr["uth"]:
            h.append("aero_u")
        if "th975" in thr and v.get("eth") is not None and v["eth"] >= thr["th975"]:
            h.append("aero_th")
        if "mag95" in thr and v.get("mag") is not None and v["mag"] >= thr["mag95"]:
            h.append("aero_mag")
        return h
    cells, tot = {}, {}
    for x, y, v in pts:
        ij = (int(x // CELL_M), int(y // CELL_M))
        tot[ij] = tot.get(ij, 0) + 1
        for src in hits(v):
            k = (src, int(x // CELL_M), int(y // CELL_M))
            c = cells.setdefault(k, [0, 0.0, 0.0])
            c[0] += 1
            c[1] += x
            c[2] += y
    rules = {k: b for k, _l, b in RULES}
    for (src, i, j), (n, sx, sy) in cells.items():
        # anomalia de verdade ocupa a célula; pontos soltos acima do percentil são ruído estatístico
        if n < 3 or n < 0.4 * tot[(i, j)]:
            continue
        g = ogr.Geometry(ogr.wkbPoint)
        g.AddPoint_2D(sx / n, sy / n)
        if not g.Intersects(fr.buffer_utm.Buffer(3000.0, 8)):
            continue
        out["cells"][src] = out["cells"].get(src, 0) + 1
        for bem, w in rules[src].items():
            out["positives"].append({"bem": bem, "w": w * min(1.0, 0.5 + n / 10.0), "src": src,
                                     "fonte": tr_("Aerogeofísica (SGB)"), "desc": LABEL[src], "_gu": g,
                                     "geom": fr.to_geo(g)})
    folder = os.path.dirname(paths[0]) if paths else ""
    try:
        from . import geoproducts as PR
        for src, g, w in PR.evidence_cells(folder, fr):
            out["cells"][src] = out["cells"].get(src, 0) + 1
            for bem, wb in rules[src].items():
                out["positives"].append({"bem": bem, "w": wb * w, "src": src, "fonte": tr_("Aerogeofísica (produtos)"),
                                         "desc": LABEL[src], "_gu": g, "geom": fr.to_geo(g)})
    except Exception as e:                  # produto corrompido não derruba a análise
        out["notes"].append(tr_("produtos aerogeofísicos ignorados: {0}").format(e))
    for src, b in rules.items():
        if src in ("aero_kd", "aero_lin") and src not in out["cells"]:
            continue
        if NEEDS[src] <= out["channels"]:
            out["detectable"] |= set(b)
    return out


def phrase(cells):
    return ", ".join(tr_("{0} célula(s) com {1}").format(n, LABEL.get(k, k)) for k, n in sorted(cells.items(), key=lambda kv: -kv[1]))


# ----------------------------------------------------------------------
# Métodos aerogeofísicos por grupo de substância (ranking e fundo do mapa)
# ----------------------------------------------------------------------
NEEDS = {"aero_k": {"k", "eth"}, "aero_u": {"eu", "eth"}, "aero_th": {"eth"}, "aero_mag": {"mag"},
         "aero_kd": {"k", "eth"}, "aero_lin": {"mag"}}
BACKGROUNDS = [("mag", "Magnético (campo anômalo)"), ("kth", "Razão K/eTh (alteração potássica)"),
               ("k", "Potássio (K)"), ("eth", "Tório (eTh)"), ("eu", "Urânio (eU)"), ("ct", "Contagem total")]
# (grupo, bens, {evidência: relevância}, fundo sugerido, por quê)
METHODS = [
    ("Ouro e prata", ("Ouro", "Prata"), {"aero_k": 1.0, "aero_kd": 1.0, "aero_mag": 0.5, "aero_lin": 0.6}, "kth",
     "gamaespectrometria: K/eTh alto marca alteração potássica e sericítica; magnetometria: estruturas, contatos e "
     "zonas desmagnetizadas"),
    ("Cobre, molibdênio e cobalto (pórfiro, IOCG)", ("Cobre", "Molibdênio", "Cobalto"),
     {"aero_mag": 1.0, "aero_k": 0.8, "aero_kd": 0.8, "aero_lin": 0.4}, "mag",
     "magnetometria: corpos de magnetita (IOCG) e halos de pórfiro; gama: núcleo potássico"),
    ("Ferro, titânio e vanádio", ("Ferro", "Titânio", "Vanádio"), {"aero_mag": 1.0}, "mag",
     "magnetometria: formações ferríferas e corpos de magnetita/titanomagnetita"),
    ("Níquel, cromo e platinoides (máficas-ultramáficas)", ("Níquel", "Cromo", "Platina", "Platinoides", "Paládio"),
     {"aero_mag": 1.0}, "mag", "magnetometria: intrusões máficas-ultramáficas e serpentinitos"),
    ("Urânio", ("Urânio",), {"aero_u": 1.0}, "eu", "gamaespectrometria: eU e razão eU/eTh altos"),
    ("Terras raras, nióbio e fosfato (carbonatitos e alcalinas)", ("Terras raras", "Nióbio", "Fosfato"),
     {"aero_th": 1.0, "aero_mag": 0.6}, "eth",
     "gama: tório muito alto; magnetometria: anomalias circulares das intrusões"),
    ("Lítio, estanho, tântalo, tungstênio, berílio e gemas (granitos e pegmatitos)",
     ("Lítio", "Estanho", "Tântalo", "Tungstênio", "Berílio", "Gemas"),
     {"aero_k": 0.6, "aero_th": 0.5, "aero_u": 0.5, "aero_lin": 0.4}, "ct",
     "gamaespectrometria: granitos especializados e pegmatitos (K, eU e eTh altos)"),
    ("Diamante (kimberlitos)", ("Diamante",), {"aero_mag": 1.0}, "mag",
     "magnetometria: anomalias pontuais (dipolos) dos kimberlitos"),
]
NOT_AIRBORNE = ("grafita (eletromagnético), manganês, bauxita, calcário e materiais de construção não respondem bem a "
                "magnetometria e gamaespectrometria – o critério fica fora da conta")


def methods_for(bem):
    """(grupo, {evidência: relevância}, fundo, por quê) do bem, ou None."""
    for grp, bens, rel, bg, why in METHODS:
        if bem in bens:
            return grp, rel, bg, why
    return None


def covered(rel, channels):
    return any(NEEDS[s] <= set(channels) for s in rel)


def background(paths, channel, bbox, out_tif, epsg, cell=100.0, radius=700.0):
    """Grade (GeoTIFF, CRS métrico epsg) do canal no retângulo bbox (lon/lat), a partir dos pontos recortados.
    channel: mag, k, eth, eu, ct ou kth (razão K/eTh)."""
    from . import geochem as G
    dst = osr.SpatialReference()
    dst.ImportFromEPSG(int(epsg))
    dst.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    tr = osr.CoordinateTransformation(_geo(), dst)
    xmin, ymin, xmax, ymax = bbox
    pts = []
    for path in paths or []:
        ds = ogr.Open(path)
        lyr = ds.GetLayerByName("pontos") if ds else None
        if lyr is None:
            continue
        lyr.SetSpatialFilterRect(xmin, ymin, xmax, ymax)
        for f in lyr:
            if channel == "kth":
                k, th = f.GetField("k"), f.GetField("eth")
                v = (k / th) if k is not None and th not in (None, 0) and th > 0 else None
            else:
                v = f.GetField(channel)
            if v is None:
                continue
            g = f.GetGeometryRef()
            x, y, _z = tr.TransformPoint(g.GetX(), g.GetY())
            pts.append((x, y, float(v)))
        ds = None
    if len(pts) < 30:
        raise ValueError(tr_("poucos pontos de {0} na área ({1})").format(channel, len(pts)))
    # média por célula (as linhas de voo têm ponto a cada ~50 m): poucos pontos e grade rápida
    acc, binsz = {}, max(cell * 2.5, 250.0)       # 250 m: suaviza o ruído ao longo da linha sem apagar a anomalia
    for x, y, v in pts:
        k = (int(x // binsz), int(y // binsz))
        a = acc.setdefault(k, [0.0, 0.0, 0.0, 0])
        a[0] += x
        a[1] += y
        a[2] += v
        a[3] += 1
    pts = [(sx / n, sy / n, sv / n) for sx, sy, sv, n in acc.values()]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    x0, y1 = math.floor(min(xs) / cell) * cell, math.ceil(max(ys) / cell) * cell
    nx = max(int(math.ceil((max(xs) - x0) / cell)) + 1, 2)
    ny = max(int(math.ceil((y1 - min(ys)) / cell)) + 1, 2)
    if nx * ny > 9_000_000:
        raise ValueError(tr_("área grande demais para o fundo aerogeofísico; aumente a célula"))
    from osgeo import gdal
    mem = gdal.GetDriverByName("Memory").Create("", 0, 0, 0, gdal.GDT_Unknown)
    ml = mem.CreateLayer("p", dst, ogr.wkbPoint)
    ml.CreateField(ogr.FieldDefn("v", ogr.OFTReal))
    for x, y, v in pts:
        f = ogr.Feature(ml.GetLayerDefn())
        f.SetField("v", v)
        f.SetGeometry(ogr.CreateGeometryFromWkt(f"POINT ({x} {y})"))
        ml.CreateFeature(f)
    nod = -9999.0
    tmp = gdal.Grid("/vsimem/dharma_aero.tif", mem, format="GTiff", outputBounds=[x0, y1, x0 + nx * cell, y1 - ny * cell],
                    width=nx, height=ny, outputType=gdal.GDT_Float32, zfield="v", outputSRS=dst,
                    algorithm=f"invdistnn:power=2:smoothing={binsz / 2}:radius={max(radius, 2.5 * binsz)}:max_points=16:"
                              f"min_points=2:nodata={nod}")
    arr = tmp.GetRasterBand(1).ReadAsArray()
    gt = tmp.GetGeoTransform()
    tmp = None
    gdal.Unlink("/vsimem/dharma_aero.tif")
    G.write_tif(out_tif, arr, gt, int(epsg), nod)
    vals = sorted(float(v) for v in arr[arr != nod].ravel())
    return {"path": out_tif, "n_pts": len(pts), "p2": _pct(vals, 2), "p98": _pct(vals, 98), "cell": cell}
