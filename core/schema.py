# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Schema do banco de sondagem DHARMA em GeoPackage (padrão OGC).

Diferença em relação à v0.5 (DARMA): as tabelas são criadas pelo GDAL/OGR
e registradas no GeoPackage. O collar é uma camada de PONTOS de verdade,
num único CRS do projeto; survey/litho/assays/picklists são tabelas de
atributos. Assim o QGIS (Windows ou macOS) abre tudo sem truques.
"""
from .i18n import tr_
import os
import sqlite3

from osgeo import ogr, osr

from .crs import DATUMS_GLOBAL, all_utm_zones, utm_epsg

ogr.UseExceptions()
osr.UseExceptions()

SCHEMA_VERSION = "0.6"

# (nome, tipo) — tipos: str, real, int
TABLES = {
    "collar": [
        ("hole_id", "str"), ("hole_type", "str"), ("x", "real"), ("y", "real"), ("z", "real"),
        ("azimuth", "real"), ("dip", "real"), ("length", "real"),
        ("start_date", "str"), ("end_date", "str"),
        ("datum", "str"), ("utm_zone", "str"), ("lat", "real"), ("lon", "real"),
        ("project_name", "str"), ("deposit_name", "str"),
        ("permit_id", "str"), ("anm_process", "str"), ("comments", "str"),
    ],
    "survey": [
        ("hole_id", "str"), ("depth", "real"), ("azimuth", "real"), ("dip", "real"),
    ],
    "litho": [
        ("hole_id", "str"), ("from_m", "real"), ("to_m", "real"),
        ("unit", "str"), ("primary_rock", "str"), ("alteration", "str"),
        ("mineralization_style", "str"), ("mag_sus", "real"),
        ("mag_sus_device", "str"), ("descr", "str"),
    ],
    "assays": [
        ("hole_id", "str"), ("sample_id", "str"), ("from_m", "real"), ("to_m", "real"),
        ("element", "str"), ("grade", "real"), ("units", "str"), ("jobid", "str"),
    ],
    "picklists": [("picklist_name", "str"), ("value", "str")],
    "dharma_meta": [("key", "str"), ("value", "str")],
}
DATA_TABLES = ["collar", "survey", "litho", "assays"]

# tipos de sondagem (código gravado, rótulo, cor no mapa)
HOLE_TYPES = [("DDH", "DDH – diamantada (testemunho)", "29,78,137"),
              ("RC", "RC – circulação reversa", "214,96,24"),
              ("AUGER", "Auger – trado mecanizado", "120,150,40"),
              ("TRADO", "Trado manual", "160,120,60"),
              ("RAB", "RAB – rotary air blast", "140,80,160"),
              ("AC", "Aircore", "90,150,170")]
_HT_ALIASES = [("DDH", ("ddh", "dd", "diamond", "diamantada", "rotativa", "testemunho", "core")),
               ("RC", ("rc", "reverse", "circulacao reversa", "circulação reversa")),
               ("AUGER", ("auger", "trado mecanizado", "trado motorizado", "power auger")),
               ("TRADO", ("trado", "hand auger", "trado manual")),
               ("RAB", ("rab", "rotary air blast")),
               ("AC", ("ac", "aircore", "air core"))]


def hole_type(text):
    """'diamantada' / 'DD' / 'Reverse circulation' → 'DDH' / 'RC'. Vazio → None; desconhecido → em maiúsculas."""
    t = str(text or "").strip()
    if not t:
        return None
    low = t.lower()
    for code, al in _HT_ALIASES:
        if low == code.lower() or low in al or any(low.startswith(a) for a in al if len(a) > 3):
            return code
    return t.upper()

_OGR_TYPES = {"str": ogr.OFTString, "real": ogr.OFTReal, "int": ogr.OFTInteger}

DEFAULT_PICKLISTS = {
    "primary_rock": [
        "granite", "granodiorite", "tonalite", "diorite", "gabbro", "peridotite",
        "rhyolite", "dacite", "andesite", "basalt", "komatiite",
        "sandstone", "siltstone", "shale", "conglomerate", "limestone", "dolomite",
        "banded iron formation", "itabirite", "chert",
        "schist", "phyllite", "gneiss", "quartzite", "marble", "amphibolite",
        "graphite schist", "pegmatite", "laterite", "saprolite", "soil",
    ],
    "alteration": [
        "none", "silicification", "sericitization", "chloritization",
        "carbonatization", "potassic", "propylitic", "argillic", "albitization",
        "hematitization", "epidotization", "weathered",
    ],
    "mineralization_style": [
        "none", "disseminated", "stockwork", "vein", "massive", "semi-massive",
        "banded", "breccia", "supergene", "flake (graphite)",
    ],
}


class SchemaError(Exception):
    pass


# ----------------------------------------------------------------------
# Inspeção
# ----------------------------------------------------------------------
def inspect(path):
    """Diz o que há no arquivo.

    status: 'missing' | 'empty' | 'dharma' | 'legacy' | 'foreign'
      legacy  = banco criado pelo DARMA v0.5 (tabelas sqlite fora do padrão)
      foreign = GeoPackage válido sem tabelas de sondagem
    """
    if not os.path.exists(path):
        return {"status": "missing"}
    if os.path.getsize(path) == 0:
        return {"status": "empty"}
    con = sqlite3.connect(path)
    try:
        cur = con.cursor()
        tables = {r[0] for r in cur.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        registered = set()
        geom_tables = set()
        if "gpkg_contents" in tables:
            registered = {r[0] for r in cur.execute("SELECT table_name FROM gpkg_contents")}
        if "gpkg_geometry_columns" in tables:
            geom_tables = {r[0] for r in cur.execute(
                "SELECT table_name FROM gpkg_geometry_columns")}
        meta = {}
        if "dharma_meta" in tables:
            meta = dict(cur.execute("SELECT key, value FROM dharma_meta"))
    except sqlite3.DatabaseError as e:
        raise SchemaError(tr_("O arquivo não é um GeoPackage/SQLite válido: {0}").format(e))
    finally:
        con.close()

    if "collar" in geom_tables and "dharma_meta" in registered:
        return {"status": "dharma", "meta": meta, "tables": tables}
    if "collar" in tables and "collar" not in geom_tables:
        return {"status": "legacy", "tables": tables}
    if "gpkg_contents" in tables:
        return {"status": "foreign", "tables": tables}
    return {"status": "legacy" if tables & set(DATA_TABLES) else "empty", "tables": tables}


def project_epsg(path):
    meta = inspect(path).get("meta", {})
    crs = meta.get("project_crs", "")
    return int(crs.split(":")[1]) if crs.upper().startswith("EPSG:") else None


# ----------------------------------------------------------------------
# Criação / atualização
# ----------------------------------------------------------------------
def _srs(epsg):
    s = osr.SpatialReference()
    s.ImportFromEPSG(int(epsg))
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


def _open_or_create(path):
    drv = ogr.GetDriverByName("GPKG")
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return drv.Open(path, 1)
    if os.path.exists(path):          # arquivo vazio (0 bytes)
        os.remove(path)
    return drv.CreateDataSource(path)


def _ensure_layer(ds, name, epsg=None):
    lyr = ds.GetLayerByName(name)
    if lyr is None:
        if name == "collar":
            lyr = ds.CreateLayer(name, _srs(epsg), ogr.wkbPoint25D,
                                 options=["GEOMETRY_NAME=geom", "FID=fid"])
        else:
            lyr = ds.CreateLayer(name, None, ogr.wkbNone, options=["FID=fid"])
    existing = {lyr.GetLayerDefn().GetFieldDefn(i).GetName().lower()
                for i in range(lyr.GetLayerDefn().GetFieldCount())}
    for fname, ftype in TABLES[name]:
        if fname not in existing:
            lyr.CreateField(ogr.FieldDefn(fname, _OGR_TYPES[ftype]))
    return lyr


def ensure_schema(path, epsg=None):
    """Cria (ou completa) o banco DHARMA. `epsg` é obrigatório para banco novo."""
    info = inspect(path)
    if info["status"] == "legacy":
        raise SchemaError(tr_("Banco no formato DARMA v0.5: use migrate_legacy()."))
    if info["status"] == "dharma":
        epsg = project_epsg(path) or epsg
    if epsg is None:
        raise SchemaError(tr_("Defina o CRS do projeto (EPSG) para criar o banco."))

    ds = _open_or_create(path)
    for name in TABLES:
        _ensure_layer(ds, name, epsg)

    meta = ds.GetLayerByName("dharma_meta")
    have = {f.GetField("key"): f for f in meta}
    defaults = {"project_crs": f"EPSG:{epsg}", "schema_version": SCHEMA_VERSION,
                "created_by": "DHARMA"}
    for k, v in defaults.items():
        if k not in have:
            f = ogr.Feature(meta.GetLayerDefn())
            f.SetField("key", k)
            f.SetField("value", v)
            meta.CreateFeature(f)
        elif k == "schema_version" and have[k].GetField("value") != SCHEMA_VERSION:
            have[k].SetField("value", SCHEMA_VERSION)
            meta.SetFeature(have[k])

    pk = ds.GetLayerByName("picklists")
    present = {(f.GetField("picklist_name"), f.GetField("value")) for f in pk}
    names_present = {n for n, _ in present}
    seeds = dict(DEFAULT_PICKLISTS)
    seeds["datum"] = DATUMS_GLOBAL
    seeds["utm_zone"] = all_utm_zones()
    for pname, values in seeds.items():
        if pname in names_present:
            continue            # não mexe em listas que o usuário já editou
        for v in values:
            f = ogr.Feature(pk.GetLayerDefn())
            f.SetField("picklist_name", pname)
            f.SetField("value", v)
            pk.CreateFeature(f)

    for sql in (
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_collar_hole_id ON collar(hole_id)",
        "CREATE INDEX IF NOT EXISTS ix_survey_hole ON survey(hole_id)",
        "CREATE INDEX IF NOT EXISTS ix_litho_hole ON litho(hole_id)",
        "CREATE INDEX IF NOT EXISTS ix_assays_hole ON assays(hole_id)",
    ):
        ds.ExecuteSQL(sql)
    ds = None
    return epsg


# ----------------------------------------------------------------------
# Transformação de coordenadas (OGR/PROJ)
# ----------------------------------------------------------------------
class CoordConverter:
    """Converte X/Y de (datum, zona) para o CRS do projeto e para lat/lon WGS84."""

    def __init__(self, project_epsg):
        self.project_epsg = int(project_epsg)
        self._dst = _srs(self.project_epsg)
        self._wgs = _srs(4326)
        self._cache = {}

    def _tr(self, src_epsg):
        if src_epsg not in self._cache:
            src = _srs(src_epsg)
            self._cache[src_epsg] = (
                osr.CoordinateTransformation(src, self._dst),
                osr.CoordinateTransformation(src, self._wgs),
            )
        return self._cache[src_epsg]

    def convert(self, x, y, datum, zone):
        """-> dict(px, py, lat, lon, src_epsg, exact)."""
        src_epsg, exact = utm_epsg(datum, zone)
        to_proj, to_wgs = self._tr(src_epsg)
        px, py, _ = to_proj.TransformPoint(float(x), float(y))
        lon, lat, _ = to_wgs.TransformPoint(float(x), float(y))
        return {"px": px, "py": py, "lat": lat, "lon": lon,
                "src_epsg": src_epsg, "exact": exact}


# ----------------------------------------------------------------------
# Escrita
# ----------------------------------------------------------------------
def existing_holes(path):
    con = sqlite3.connect(path)
    try:
        rows = con.execute("SELECT hole_id, length FROM collar").fetchall()
    finally:
        con.close()
    return {str(h).strip(): l for h, l in rows if h is not None}


def insert_rows(path, table, rows, converter=None):
    """Insere dicts já validados. Collar precisa de `converter`.

    Tudo numa transação: se uma linha falhar, nada é gravado.
    """
    ds = ogr.Open(path, 1)
    lyr = ds.GetLayerByName(table)
    names = [n for n, _ in TABLES[table]]
    warnings = []
    lyr.StartTransaction()
    try:
        for row in rows:
            f = ogr.Feature(lyr.GetLayerDefn())
            values = dict(row)
            if table == "collar":
                c = converter.convert(values["x"], values["y"],
                                      values["datum"], values["utm_zone"])
                values["lat"], values["lon"] = round(c["lat"], 8), round(c["lon"], 8)
                if not c["exact"]:
                    warnings.append(
                        f"{values['hole_id']}: datum '{values['datum']}' sem tabela EPSG; "
                        f"usado WGS84 UTM (EPSG:{c['src_epsg']}) como aproximação.")
                g = ogr.Geometry(ogr.wkbPoint25D)
                g.AddPoint(c["px"], c["py"], float(values.get("z") or 0.0))
                f.SetGeometry(g)
            for n in names:
                v = values.get(n)
                if v is not None and v != "":
                    f.SetField(n, v)
            lyr.CreateFeature(f)
        lyr.CommitTransaction()
    except Exception:
        lyr.RollbackTransaction()
        raise
    finally:
        ds = None
    return warnings


# ----------------------------------------------------------------------
# Migração DARMA v0.5 -> DHARMA
# ----------------------------------------------------------------------
def migrate_legacy(old_path, new_path, project_epsg_code):
    """Copia um banco DARMA v0.5 para um NOVO arquivo DHARMA.

    O arquivo antigo não é alterado. Retorna um relatório (dict).
    """
    if os.path.exists(new_path):
        raise SchemaError(tr_("Já existe: {0}").format(new_path))
    con = sqlite3.connect(f"file:{old_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    old = {}
    try:
        tables = {r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        for t in DATA_TABLES + ["picklists"]:
            if t in tables:
                old[t] = [dict(r) for r in con.execute(f"SELECT * FROM {t}")]  # nosec B608 - nomes de tabela/coluna internos; valores via parâmetros
    finally:
        con.close()

    ensure_schema(new_path, project_epsg_code)
    conv = CoordConverter(project_epsg_code)
    report = {"copied": {}, "skipped": [], "warnings": []}

    for t in DATA_TABLES:
        rows = []
        for r in old.get(t, []):
            r = {k.lower(): v for k, v in r.items()}
            if "date_start" in r and not r.get("start_date"):
                r["start_date"] = r.pop("date_start")
            if "date_end" in r and not r.get("end_date"):
                r["end_date"] = r.pop("date_end")
            if t == "collar":
                if r.get("x") is None or r.get("y") is None:
                    report["skipped"].append(tr_("collar {0}: sem X/Y").format(r.get('hole_id')))
                    continue
                r["datum"] = r.get("datum") or "SIRGAS2000"
                r["utm_zone"] = r.get("utm_zone") or "23S"
            rows.append({n: r.get(n) for n, _ in TABLES[t]})
        report["warnings"] += insert_rows(new_path, t, rows, conv if t == "collar" else None)
        report["copied"][t] = len(rows)

    # picklists do usuário (substituem as padrão de mesmo nome)
    user_pk = old.get("picklists", [])
    if user_pk:
        names = {r["picklist_name"] for r in user_pk}
        ds = ogr.Open(new_path, 1)
        lyr = ds.GetLayerByName("picklists")
        for f in list(lyr):
            if f.GetField("picklist_name") in names:
                lyr.DeleteFeature(f.GetFID())
        ds = None
        insert_rows(new_path, "picklists",
                    [{"picklist_name": r["picklist_name"], "value": r["value"]} for r in user_pk])
    return report
