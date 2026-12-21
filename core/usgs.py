# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Depósitos minerais do USGS (Mineral Resources Data System – MRDS).

O MRDS é a base mundial de minas, depósitos e ocorrências do USGS (sem atualização sistemática desde
2011). O arquivo distribuído (mrds-csv.zip) traz as 44 colunas mais usadas, com vários valores
separados por vírgula ou ponto e vírgula. Aqui ele é recortado para um país (Brasil por padrão), as
substâncias são traduzidas para os nomes usados no DHARMA e o resultado vira um GeoPackage de pontos.

Só usa GDAL/OGR e a biblioteca padrão (testável fora do QGIS).
"""
from .i18n import tr_
import csv
import io
import os
import re
import zipfile

from osgeo import ogr, osr

from . import intel as I

ogr.UseExceptions()

LAYER = "usgs_depositos"
SOURCE_URL = "https://mrdata.usgs.gov/mrds/mrds-csv.zip"
CITATION = ("U.S. Geological Survey, 2005, Mineral Resources Data System: U.S. Geological Survey, "
            "Reston, Virginia (mrdata.usgs.gov/mrds).")

# termo em inglês (minúsculo) → bem mineral do DHARMA; mais específico primeiro
EN_ALIASES = [
    ("rare earth", "Terras raras"), ("ree", "Terras raras"), ("lanthanide", "Terras raras"), ("cerium", "Terras raras"),
    ("lanthan", "Terras raras"), ("yttrium", "Terras raras"), ("monazite", "Terras raras"),
    ("xenotime", "Terras raras"),
    ("platinum", "EGP (platinoides)"), ("palladium", "EGP (platinoides)"), ("pge", "EGP (platinoides)"),
    ("gold", "Ouro"), ("silver", "Prata"),
    ("iron", "Ferro"), ("hematite", "Ferro"), ("magnetite", "Ferro"),
    ("manganese", "Manganês"), ("copper", "Cobre"), ("nickel", "Níquel"), ("cobalt", "Cobalto"),
    ("graphite", "Grafita"), ("lithium", "Lítio"), ("spodumene", "Lítio"),
    ("tantalum", "Tântalo"), ("niobium", "Nióbio"), ("columbium", "Nióbio"),
    ("tin", "Estanho"), ("cassiterite", "Estanho"),
    ("tungsten", "Tungstênio"), ("beryl", "Berílio"),
    ("bauxite", "Alumínio (bauxita)"), ("aluminum", "Alumínio (bauxita)"), ("aluminium", "Alumínio (bauxita)"),
    ("chromium", "Cromo"), ("chromite", "Cromo"),
    ("vanadium", "Vanádio"), ("titanium", "Titânio"), ("ilmenite", "Titânio"), ("rutile", "Titânio"),
    ("diamond", "Diamante"),
    ("phosphat", "Fosfato"), ("phosphorus", "Fosfato"), ("apatite", "Fosfato"),
    ("potash", "Potássio"), ("potassium", "Potássio"),
    ("zinc", "Zinco"), ("lead", "Chumbo"),
    ("fluor", "Fluorita"), ("barite", "Barita"), ("barium", "Barita"),
    ("gypsum", "Gipsita"), ("magnesite", "Magnesita"), ("magnesium", "Magnesita"),
    ("talc", "Talco"), ("kaolin", "Caulim"), ("feldspar", "Feldspato"),
    ("vermiculite", "Vermiculita"), ("mica", "Mica"), ("diatomite", "Diatomito"),
    ("emerald", "Gemas"), ("tourmaline", "Gemas"), ("aquamarine", "Gemas"), ("amethyst", "Gemas"),
    ("topaz", "Gemas"), ("opal", "Gemas"), ("agate", "Gemas"), ("garnet", "Gemas"), ("gemstone", "Gemas"),
    ("quartz", "Quartzo"), ("silica", "Quartzo"),
    ("limestone", "Calcário"), ("dolomite", "Calcário"), ("cement", "Calcário"), ("lime", "Calcário"),
    ("marble", "Mármore"), ("slate", "Ardósia"), ("quartzite", "Quartzito"),
    ("dimension stone", "Rochas ornamentais"), ("granite", "Granito"),
    ("crushed stone", "Brita"), ("sand", "Areia"), ("gravel", "Cascalho"), ("clay", "Argila"),
    ("coal", "Carvão"), ("peat", "Turfa"), ("uranium", "Urânio"), ("thorium", "Tório"),
    ("zircon", "Zircônio"), ("molybdenum", "Molibdênio"), ("bismuth", "Bismuto"),
    ("antimony", "Antimônio"), ("arsenic", "Arsênio"), ("salt", "Sal-gema"), ("sulfur", "Enxofre"),
    ("asbestos", "Amianto"), ("mercury", "Mercúrio"), ("selenium", "Selênio"),
    ("cadmium", "Cádmio"), ("gallium", "Gálio"), ("germanium", "Germânio"), ("indium", "Índio"),
    ("hafnium", "Háfnio"), ("rhenium", "Rênio"), ("tellurium", "Telúrio"),
]

# situação de desenvolvimento (dev_stat) → (importância, status) na convenção do Geobank
DEV_STAT = {
    "producer": ("Depósito", "Mina"),
    "past producer": ("Depósito", "Mina"),
    "prospect": ("Ocorrência", "Não explotado"),
    "occurrence": ("Indício", "Não explotado"),
    "plant": (None, None),                  # usina/beneficiamento: não é evidência geológica
}

# colunas aceitas (o MRDS mudou de nome de colunas entre versões; outras bases do USGS também servem)
COLS = {
    "id": ("dep_id", "mrds_id", "rec_id", "id", "deposit_id", "objectid", "gid"),
    "name": ("site_name", "name", "depname", "dep_name", "deposit_name", "deposit_na", "fac_name", "feature_name", "site"),
    "lat": ("latitude", "lat", "lat_dd", "y"),
    "lon": ("longitude", "lon", "long", "long_dd", "x"),
    "country": ("country", "ctry", "cntry", "location"),
    "state": ("state", "province", "state_prov", "stprov", "loc_detail"),
    "commod": ("commod1", "commodity", "commodities", "commod", "maincomm", "commods", "critical_mineral", "critical_m", "critical_mi", "mineral"),
    "commod2": ("commod2",),
    "commod3": ("commod3",),
    "dev_stat": ("dev_stat", "status", "devstat", "dev_status"),
    "fac_type": ("fac_type", "facility_type"),
    "size": ("prod_size", "size", "dep_size"),
    "dep_type": ("dep_type", "deptype", "deposit_type", "deposit_ty"),
    "model": ("model", "dep_model", "model_name", "type_detail"),
    "ore": ("ore", "ore_minerals"),
    "host": ("hrock_type", "host_rock", "hostrock"),
    "url": ("url",),
    "ref": ("ref", "reference", "citation"),
}

# bases de pontos do USGS aceitas pelo processador (mesmo esquema de saída, camada usgs_depositos)
PRESETS = {
    "mrds": {"fonte": "USGS MRDS", "imp": None,
             "citacao": CITATION},
    "mmd": {"fonte": "USGS Major Deposits", "imp": ("Depósito", ""),
            "citacao": "Schulz, K.J., and Briskey, J.A., eds., 2005, Major mineral deposits of the world: "
                       "U.S. Geological Survey Open-File Report 2005-1294."},
    "pp1802": {"fonte": "USGS Minerais críticos", "imp": ("Depósito", ""),
               "citacao": "Labay, K., and others, 2017, Global distribution of selected mines, deposits, and "
                          "districts of critical minerals: U.S. Geological Survey data release "
                          "(doi:10.5066/F7GH9GQR); Professional Paper 1802."},
    "minfac": {"fonte": "USGS Instalações minerais", "imp": ("Depósito", "Mina"),
               "citacao": "U.S. Geological Survey, Mineral facilities of the world (minas e usinas fora dos EUA), "
                          "mrdata.usgs.gov."},
    "vms": {"fonte": "USGS Sulfetos maciços (VMS)", "imp": ("Depósito", ""), "commod": "Copper; Zinc; Lead",
            "citacao": "Mosier, D.L., Berger, V.I., and Singer, D.A., 2009, Volcanogenic massive sulfide deposits "
                       "of the world – database and grade and tonnage models: USGS Open-File Report 2009-1034."},
}
# caixa do Brasil (lon/lat) usada quando a base não tem a coluna de país
COUNTRY_BBOX = {"brazil": (-74.5, -34.5, -28.0, 6.0), "brasil": (-74.5, -34.5, -28.0, 6.0)}


# nomes de commodity do USGS que contêm vírgula ("Stone, Crushed/Broken") – unidos antes de separar
_COMPOUND = [
    (r"stone\s*,\s*crushed(\s*/\s*broken)?", "crushed stone"),
    (r"stone\s*,\s*dimension", "dimension stone"),
    (r"sand and gravel\s*,\s*\w+", "sand; gravel"),
    (r"rare[- ]earth(s)?( elements?)?\s*,\s*(light|heavy)", "rare earth"),
    (r"(clay|diamond|garnet|mica|silica|quartz|feldspar|graphite|gemstone)s?\s*,\s*"
     r"(industrial|gem|crystal|common|refractory|fire|ball|bentonite|kaolin|flake|amorphous|natural|"
     r"sheet|scrap|high[- ]purity|crude)", r"\1"),
]
# qualificadores soltos que não são substância
_QUALIFIERS = {"construction", "industrial", "crushed", "broken", "dimension", "light", "heavy", "gem",
               "general", "common", "refractory", "crude", "natural", "stone", "unknown", "none", "n/a",
               "other", "undifferentiated", "elements", "element"}


def substances_en(*texts):
    """'Gold, Silver; Copper' → ['Ouro', 'Prata', 'Cobre'] (sem repetição, na ordem)."""
    out = []
    for text in texts:
        t = str(text or "").lower().replace("-", " ")
        for pat, rep in _COMPOUND:
            t = re.sub(pat, rep, t)
        for part in re.split(r"[,;/]| and ", t):
            p = re.sub(r"\s+", " ", part.strip())
            if not p or p in _QUALIFIERS:
                continue
            name = None
            for key, canon in EN_ALIASES:
                pat = r"\b" + re.escape(key) + (r"\b" if len(key) <= 4 else "")
                if re.search(pat, p):
                    name = canon
                    break
            if name is None:
                name = I.canonical(p)          # aceita também nomes em português
            if name and name not in out:
                out.append(name)
    return out


def classify(dev_stat, size=""):
    """(importância, status) do registro; (None, None) quando não é evidência geológica."""
    imp, st = DEV_STAT.get(I._plain(dev_stat), ("Indício", "Não explotado"))
    if imp and str(size or "").strip().upper() in ("L", "M", "LARGE", "MEDIUM"):
        imp = tr_("Depósito")
    return imp, st


def _pick(header):
    low = {h.strip().lower(): h for h in header}
    return {k: next((low[a] for a in alts if a in low), None) for k, alts in COLS.items()}


def _open_csv(path):
    """Abre o CSV (solto ou dentro de um .zip); devolve um objeto de texto."""
    if path.lower().endswith(".zip"):
        zf = zipfile.ZipFile(path)
        names = [n for n in zf.namelist() if n.lower().endswith((".csv", ".txt"))]
        if not names:
            raise OSError(tr_("nenhum CSV dentro do ZIP"))
        name = max(names, key=lambda n: zf.getinfo(n).file_size)
        raw = zf.read(name)
    else:
        with open(path, "rb") as fh:
            raw = fh.read()
    for enc in ("utf-8-sig", "latin-1"):
        try:
            return io.StringIO(raw.decode(enc))
        except UnicodeDecodeError:
            continue
    return io.StringIO(raw.decode("latin-1", "replace"))


FIELDS = [("fonte", ogr.OFTString), ("dep_id", ogr.OFTString), ("nome", ogr.OFTString),
          ("substancias", ogr.OFTString), ("substancia", ogr.OFTString), ("commodities_en", ogr.OFTString),
          ("importancia", ogr.OFTString), ("status", ogr.OFTString), ("dev_stat", ogr.OFTString),
          ("porte", ogr.OFTString), ("tipo_deposito", ogr.OFTString), ("modelo", ogr.OFTString),
          ("minerio", ogr.OFTString), ("hospedeira", ogr.OFTString), ("estado", ogr.OFTString),
          ("url", ogr.OFTString), ("referencia", ogr.OFTString)]


def _rows_csv(path):
    reader = csv.reader(_open_csv(path))
    header = [h.strip() for h in next(reader)]
    low = [h.lower() for h in header]
    for row in reader:
        if row:
            yield {k: (row[i].strip() if i < len(row) else "") for i, k in enumerate(low)}


def _rows_ogr(path):
    """Linhas de qualquer fonte vetorial do GDAL (GPKG, SHP, GDB); a geometria vira lon/lat WGS 84."""
    ds = ogr.Open(path)
    if ds is None:
        raise OSError(tr_("não abriu {0}").format(path))
    wgs = osr.SpatialReference()
    wgs.ImportFromEPSG(4326)
    wgs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    for li in range(ds.GetLayerCount()):
        lyr = ds.GetLayer(li)
        if lyr.GetName() == "layer_styles" or lyr.GetGeomType() == ogr.wkbNone and not lyr.GetLayerDefn().GetFieldCount():
            continue
        defn = lyr.GetLayerDefn()
        names = [defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())]
        srs = lyr.GetSpatialRef()
        tr = None
        if srs is not None:
            srs = srs.Clone()
            srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
            if not srs.IsSame(wgs):
                tr = osr.CoordinateTransformation(srs, wgs)
        for f in lyr:
            d = {n.lower(): ("" if f.GetField(n) is None else str(f.GetField(n)).strip()) for n in names}
            g = f.GetGeometryRef()
            if g is not None and not g.IsEmpty():
                c = g.Centroid() if g.GetGeometryType() not in (ogr.wkbPoint, ogr.wkbPoint25D) else g.Clone()
                if tr is not None:
                    c.Transform(tr)
                d["_lon"], d["_lat"] = c.GetX(), c.GetY()
            yield d
    ds = None


def _rows(src, tmpdir=None):
    """Lê CSV, ZIP (com CSV, SHP, GPKG ou GDB) ou qualquer arquivo vetorial; devolve dicts em minúsculas."""
    low = src.lower()
    if low.endswith(".zip"):
        zf = zipfile.ZipFile(src)
        names = zf.namelist()
        vec = [n for n in names if n.lower().endswith((".shp", ".gpkg")) or ".gdb/" in n.lower()]
        if vec:
            import tempfile
            out = tmpdir or tempfile.mkdtemp(prefix="dharma_usgs_")
            for n in names:
                target = os.path.realpath(os.path.join(out, n))
                if not target.startswith(os.path.realpath(out) + os.sep):
                    continue                           # caminho suspeito dentro do ZIP
                zf.extract(n, out)
            pts = [n for n in vec if "pts" in n.lower() or "point" in n.lower()] or vec
            first = pts[0]
            if ".gdb/" in first.lower():
                first = first[:first.lower().index(".gdb/") + 4]
            return _rows_ogr(os.path.join(out, first))
        return _rows_csv(src)
    if low.endswith((".csv", ".txt")):
        return _rows_csv(src)
    return _rows_ogr(src)


def prepare(src, out_gpkg, country="Brazil", feedback=None, preset="mrds", tmpdir=None, stats=False):
    """Lê uma base de pontos do USGS (MRDS, Major Deposits, minerais críticos – CSV, ZIP ou camada vetorial),
    recorta o país e grava o GeoPackage padronizado. Retorna o número de registros (ou, com stats=True, um dict
    com as contagens: lidos, fora_pais, sem_coord, instalacao, sem_subst, gravados)."""
    def say(m):
        if feedback:
            feedback(m)

    cfg = PRESETS.get(preset, PRESETS["mrds"])
    rows = _rows(src, tmpdir)
    first = next(rows, None)
    if first is None:
        raise ValueError(tr_("arquivo vazio"))
    col = _pick([k for k in first if not k.startswith("_")])
    has_xy = (col["lat"] and col["lon"]) or "_lon" in first
    if not (has_xy and (col["commod"] or cfg.get("commod"))):
        raise ValueError(tr_("o arquivo não tem as colunas de coordenadas e de substância esperadas para o USGS"))
    want = I._plain(country) if country else None
    bbox = COUNTRY_BBOX.get(want) if want and not col["country"] else None

    if os.path.exists(out_gpkg):
        os.remove(out_gpkg)
    drv = ogr.GetDriverByName("GPKG")
    ds = drv.CreateDataSource(out_gpkg)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)                    # o USGS publica em graus decimais (WGS 84)
    lyr = ds.CreateLayer(LAYER, srs, ogr.wkbPoint)
    for n, t in FIELDS:
        lyr.CreateField(ogr.FieldDefn(n, t))
    defn = lyr.GetLayerDefn()

    def get(row, key):
        c = col.get(key)
        return str(row.get(c.lower(), "") or "").strip() if c else ""

    n = 0
    ct = {"lidos": 0, "fora_pais": 0, "sem_coord": 0, "instalacao": 0, "sem_subst": 0}
    lyr.StartTransaction()
    import itertools
    for row in itertools.chain([first], rows):
        ct["lidos"] += 1
        if ct["lidos"] % 50000 == 0:
            say(f"  {ct['lidos']} registros lidos…")
        if want and col["country"]:
            cv = I._plain(get(row, "country"))
            if cv != want and want not in cv:
                ct["fora_pais"] += 1
                continue
        try:
            if col["lat"] and col["lon"] and get(row, "lat") and get(row, "lon"):
                lat, lon = float(get(row, "lat").replace(",", ".")), float(get(row, "lon").replace(",", "."))
            else:
                lat, lon = float(row["_lat"]), float(row["_lon"])
        except (KeyError, ValueError, TypeError):
            ct["sem_coord"] += 1
            continue
        if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
            ct["sem_coord"] += 1
            continue
        if bbox and not (bbox[0] <= lon <= bbox[2] and bbox[1] <= lat <= bbox[3]):
            ct["fora_pais"] += 1
            continue
        subs = substances_en(get(row, "commod") or cfg.get("commod", ""), get(row, "commod2"), get(row, "commod3"))
        ft = I._plain(get(row, "fac_type"))
        if ft and not any(k in ft for k in ("mine", "quarry", "pit", "dredge", "placer", "well")):
            ct["instalacao"] += 1                           # usina, refinaria, fundição: não é evidência geológica
            continue
        if preset == "minfac":
            imp, st = cfg["imp"]
        elif cfg["imp"] and not get(row, "dev_stat"):
            imp, st = cfg["imp"]
        else:
            imp, st = classify(get(row, "dev_stat"), get(row, "size"))
        if not subs or imp is None:
            ct["sem_subst"] += 1
            continue
        f = ogr.Feature(defn)
        vals = {
            "fonte": cfg["fonte"], "dep_id": get(row, "id"), "nome": get(row, "name"),
            "substancias": ", ".join(subs), "substancia": subs[0],
            "commodities_en": "; ".join(x for x in (get(row, "commod") or cfg.get("commod", ""), get(row, "commod2"),
                                                    get(row, "commod3")) if x),
            "importancia": imp, "status": st, "dev_stat": get(row, "dev_stat") or get(row, "fac_type"),
            "porte": get(row, "size"),
            "tipo_deposito": get(row, "dep_type"), "modelo": get(row, "model"), "minerio": get(row, "ore"),
            "hospedeira": get(row, "host"), "estado": get(row, "state"),
            "url": get(row, "url") if get(row, "url").startswith("http") else "",
            "referencia": (get(row, "ref") or cfg["citacao"])[:250],
        }
        for k, v in vals.items():
            if v:
                f.SetField(k, v)
        g = ogr.Geometry(ogr.wkbPoint)
        g.AddPoint_2D(lon, lat)
        f.SetGeometry(g)
        lyr.CreateFeature(f)
        n += 1
    lyr.CommitTransaction()
    ds = None
    ct["gravados"] = n
    if not stats:
        for line in stats_lines(ct, country):
            say(line)
        return n
    return ct


def stats_lines(ct, country="Brazil"):
    """Resumo legível das contagens de prepare(stats=True)."""
    out = [tr_("Registros lidos na fonte: {0}").format(ct['lidos'])]
    if ct["fora_pais"]:
        out.append(tr_("Fora de {0} (descartados): {1}").format(country, ct['fora_pais']))
    if ct["sem_coord"]:
        out.append(tr_("Sem coordenada válida (descartados): {0}").format(ct['sem_coord']))
    if ct["instalacao"]:
        out.append(tr_("Usinas, refinarias e outras instalações que não são mina (descartadas): {0}").format(ct['instalacao']))
    if ct["sem_subst"]:
        out.append(tr_("Sem substância reconhecida ou situação útil (descartados): {0}").format(ct['sem_subst']))
    out.append(tr_("Gravados para {0}: {1}").format(country, ct['gravados']))
    return out
