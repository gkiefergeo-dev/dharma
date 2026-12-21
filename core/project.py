# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Projetos DHARMA: localizar processos no SIGMINE e criar o GeoPackage do projeto.

Três formas de definir a área do projeto:
  1) um processo minerário      -> área = polígono do processo
  2) lista de processos         -> área = união dos polígonos
  3) coordenada central         -> área = processo(s) que contêm o ponto;
                                   se nenhum, um círculo de raio R km
O GeoPackage do projeto é o mesmo banco de sondagem (collar, survey...).
"""
from .i18n import tr_
import os
import re
from datetime import datetime

from osgeo import ogr, osr

from . import io_tables, schema
from .crs import sirgas_utm_epsg_from_lonlat

ogr.UseExceptions()
osr.UseExceptions()

SIGMINE_LAYER = "processos_minerarios"
CLAIM_FIELDS = [  # (campo DHARMA, nomes possíveis no SIGMINE)
    ("processo", ["PROCESSO"]), ("numero", ["NUMERO"]), ("ano", ["ANO"]),
    ("area_ha", ["AREA_HA"]), ("fase", ["FASE"]), ("ult_evento", ["ULT_EVENTO"]),
    ("titular", ["NOME"]), ("substancia", ["SUBS"]), ("uso", ["USO"]), ("uf", ["UF"]),
]


# ----------------------------------------------------------------------
# Números de processo
# ----------------------------------------------------------------------
def parse_process(text):
    """'999.123/2015', '999123/2015', '999123-2015' ou '9991232015' -> (999123, 2015)."""
    t = str(text or "").strip()
    m = re.match(r"^\s*([\d\.\s]+)\s*[/\-]\s*(\d{4})\s*$", t)
    if m:
        num, ano = int(re.sub(r"\D", "", m.group(1))), int(m.group(2))
    else:
        d = re.sub(r"\D", "", t)
        if len(d) < 7:
            raise ValueError(tr_("processo inválido: '{0}' (use 999.123/2015)").format(text))
        num, ano = int(d[:-4]), int(d[-4:])
    if not 1900 <= ano <= 2100:
        raise ValueError(tr_("ano do processo inválido em '{0}'").format(text))
    return num, ano


def label(num, ano):
    s = f"{num:06d}"
    return f"{s[:-3]}.{s[-3:]}/{ano}"


def parse_process_list(text):
    """Texto livre (uma por linha, ou separados por ; , espaço) -> ([(n, a)], erros)."""
    items, errors = [], []
    pattern = re.compile(r"\d[\d\.]*\s*[/\-]\s*\d{4}(?!\d)|\d{7,}")
    for line in re.split(r"[\n;,\t]+", text or ""):
        found = pattern.findall(line)
        rest = pattern.sub("", line)
        if re.search(r"\d", rest):
            errors.append(tr_("trecho não reconhecido: '{0}'").format(rest.strip()))
        for tok in found:
            try:
                p = parse_process(tok)
                if p not in items:
                    items.append(p)
            except ValueError as e:
                errors.append(str(e))
    return items, errors


def processes_from_table(path, sheet=None):
    """Lê processos de CSV/Excel: coluna PROCESSO (ou NUMERO+ANO); senão a 1ª coluna."""
    headers, rows = io_tables.read_table(path, sheet)
    norm = {io_tables.norm(h): h for h in headers}
    col = next((norm[k] for k in ("processo", "processo_anm", "processos", "num_processo",
                                  "dnpm", "anm") if k in norm), None)
    text = []
    if col:
        text = [r.get(col, "") for r in rows]
    elif "numero" in norm and "ano" in norm:
        text = [f"{r.get(norm['numero'])}/{r.get(norm['ano'])}" for r in rows]
    elif headers:
        # sem cabeçalho reconhecido: o próprio cabeçalho pode ser um processo
        text = [headers[0]] + [r.get(headers[0], "") for r in rows]
    return parse_process_list("\n".join(t for t in text if t))


# ----------------------------------------------------------------------
# SIGMINE
# ----------------------------------------------------------------------
class Sigmine:
    """Consulta rápida ao SIGMINE (GeoPackage ou shapefile) via OGR."""

    def __init__(self, path, layer_name=None):
        self.path = path
        self.ds = ogr.Open(path)
        if self.ds is None:
            raise ValueError(tr_("Não foi possível abrir o SIGMINE: {0}").format(path))
        self.layer = (self.ds.GetLayerByName(layer_name or SIGMINE_LAYER)
                      or self.ds.GetLayer(0))
        defn = self.layer.GetLayerDefn()
        self.fields = {defn.GetFieldDefn(i).GetName().upper(): defn.GetFieldDefn(i)
                       for i in range(defn.GetFieldCount())}
        self.srs = self.layer.GetSpatialRef()
        if self.srs is not None:
            self.srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        if "PROCESSO" not in self.fields and not {"NUMERO", "ANO"} <= set(self.fields):
            raise ValueError(tr_("A camada escolhida não parece ser o SIGMINE (sem campo PROCESSO)."))

    def _real(self, upper):
        return self.fields[upper].GetName()

    def _value(self, upper, v):
        f = self.fields[upper]
        return str(v) if f.GetType() in (ogr.OFTInteger, ogr.OFTInteger64, ogr.OFTReal) else f"'{v}'"

    def _record(self, feat, papel):
        rec = {"papel": papel}
        for dst, names in CLAIM_FIELDS:
            src = next((n for n in names if n in self.fields), None)
            rec[dst] = feat.GetField(self._real(src)) if src else None
        g = feat.GetGeometryRef()
        rec["geom"] = g.Clone() if g is not None else None
        return rec

    def find(self, processes, papel="alvo"):
        """[(n, a)] -> (encontrados, não_encontrados)."""
        found, missing = [], []
        lyr = self.layer
        for num, ano in processes:
            hits = []
            if {"NUMERO", "ANO"} <= set(self.fields):
                lyr.SetAttributeFilter(f"{self._real('NUMERO')} = {self._value('NUMERO', num)} "
                                       f"AND {self._real('ANO')} = {self._value('ANO', ano)}")
                hits = [self._record(f, papel) for f in lyr]
            if not hits and "PROCESSO" in self.fields:
                # campo texto: filtra pelo ano e compara só os dígitos
                lyr.SetAttributeFilter(f"{self._real('PROCESSO')} LIKE '%{ano}'")
                want = f"{num}{ano}"
                for f in lyr:
                    if re.sub(r"\D", "", str(f.GetField(self._real("PROCESSO")) or "")).lstrip("0") == want.lstrip("0"):
                        hits.append(self._record(f, papel))
            lyr.SetAttributeFilter(None)
            for h in hits:
                h["consulta"] = label(num, ano)
            (found.extend(hits) if hits else missing.append(label(num, ano)))
        return found, missing

    def at_point(self, lon, lat, radius_km=0.0):
        """Processos que contêm o ponto (papel 'no ponto') e, se radius_km>0,
        os que tocam o círculo (papel 'vizinho')."""
        wgs = osr.SpatialReference()
        wgs.ImportFromEPSG(4674)
        wgs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        pt = ogr.Geometry(ogr.wkbPoint)
        pt.AddPoint_2D(lon, lat)
        pt.AssignSpatialReference(wgs)
        if self.srs is not None and not self.srs.IsSame(wgs):
            pt.TransformTo(self.srs)
        circle = None
        if radius_km > 0:
            circle = buffer_km(lon, lat, radius_km)
            if self.srs is not None:
                circle.TransformTo(self.srs)
        lyr = self.layer
        lyr.SetSpatialFilter(circle if circle is not None else pt)
        inside, near = [], []
        for f in lyr:
            g = f.GetGeometryRef()
            if g is None:
                continue
            if g.Contains(pt) or g.Intersects(pt):
                inside.append(self._record(f, tr_("no ponto")))
            elif circle is not None and g.Intersects(circle):
                near.append(self._record(f, "vizinho"))
        lyr.SetSpatialFilter(None)
        return inside, near


# ----------------------------------------------------------------------
# Geometria
# ----------------------------------------------------------------------
def _srs(epsg):
    s = osr.SpatialReference()
    s.ImportFromEPSG(int(epsg))
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


def buffer_km(lon, lat, km):
    """Círculo de `km` em volta de (lon, lat), devolvido em SIRGAS 2000 geográfico."""
    epsg, _ = sirgas_utm_epsg_from_lonlat(lon, lat)
    geo, utm = _srs(4674), _srs(epsg)
    p = ogr.Geometry(ogr.wkbPoint)
    p.AddPoint_2D(lon, lat)
    p.AssignSpatialReference(geo)
    p.TransformTo(utm)
    c = p.Buffer(km * 1000.0, 64)
    c.AssignSpatialReference(utm)
    c.TransformTo(geo)
    return c


def to_geographic(geom, src_srs):
    g = geom.Clone()
    if src_srs is not None:
        g.AssignSpatialReference(src_srs)
        g.TransformTo(_srs(4674))
    return g


def union(geoms):
    coll = ogr.Geometry(ogr.wkbMultiPolygon)
    for g in geoms:
        g = g.Buffer(0) if not g.IsValid() else g
        if g.GetGeometryType() in (ogr.wkbPolygon, ogr.wkbPolygon25D):
            coll.AddGeometry(g)
        else:
            for i in range(g.GetGeometryCount()):
                coll.AddGeometry(g.GetGeometryRef(i))
    return coll.UnionCascaded()


def centroid_lonlat(geom_geo):
    c = geom_geo.Centroid()
    return c.GetX(), c.GetY()


def define_area(sigmine, method, processes=None, point=None, radius_km=5.0):
    """Monta a área do projeto.

    Retorna dict: area (geom SIRGAS geográfico), center (lon, lat), claims (lista),
    missing (processos não achados), note (texto explicativo).
    """
    src = sigmine.srs
    if method in ("processo", "lista"):
        claims, missing = sigmine.find(processes or [])
        if not claims:
            raise ValueError(tr_("Nenhum dos processos foi encontrado no SIGMINE: ") + ", ".join(missing))
        area = union([to_geographic(c["geom"], src) for c in claims])
        lon, lat = centroid_lonlat(area)
        note = tr_("Área = {0} do SIGMINE.").format('processo' if len(claims) == 1 else 'união de ' + str(len(claims)) + ' polígonos')
        return {"area": area, "center": (lon, lat), "claims": claims, "missing": missing, "note": note}

    if method == "ponto":
        lon, lat = point
        inside, near = sigmine.at_point(lon, lat, radius_km)
        if inside:
            area = union([to_geographic(c["geom"], src) for c in inside])
            note = (tr_("O ponto está dentro de {0} processo(s); a área do projeto é esse(s) processo(s). {1} vizinho(s) num raio de {2:g} km.").format(len(inside), len(near), radius_km))
        else:
            area = buffer_km(lon, lat, radius_km)
            note = (tr_("Nenhum processo contém o ponto; área = círculo de {0:g} km. {1} processo(s) tocam o círculo.").format(radius_km, len(near)))
        return {"area": area, "center": (lon, lat), "claims": inside + near, "missing": [], "note": note}

    raise ValueError(tr_("método desconhecido: {0}").format(method))


# ----------------------------------------------------------------------
# Criação do GeoPackage do projeto
# ----------------------------------------------------------------------
PROJECT_LAYERS = ("project_area", "project_claims", "project_center")


def create_project_gpkg(gpkg_path, name, epsg, result, method, sigmine_path):
    """Cria o banco do projeto (sondagem + área + processos + centro)."""
    if os.path.exists(gpkg_path):
        raise ValueError(tr_("Já existe: {0}").format(gpkg_path))
    schema.ensure_schema(gpkg_path, epsg)
    dst = _srs(epsg)
    geo = _srs(4674)
    ds = ogr.Open(gpkg_path, 1)

    def to_dst(g, src):
        g = g.Clone()
        g.AssignSpatialReference(src)
        g.TransformTo(dst)
        return g

    # área
    lyr = ds.CreateLayer("project_area", dst, ogr.wkbMultiPolygon, options=["FID=fid"])
    for fname, ftype in (("name", ogr.OFTString), ("method", ogr.OFTString),
                         ("area_ha", ogr.OFTReal), ("note", ogr.OFTString),
                         ("created", ogr.OFTString)):
        lyr.CreateField(ogr.FieldDefn(fname, ftype))
    g = ogr.ForceToMultiPolygon(to_dst(result["area"], geo))
    f = ogr.Feature(lyr.GetLayerDefn())
    f.SetGeometry(g)
    f.SetField("name", name)
    f.SetField("method", method)
    f.SetField("area_ha", round(g.GetArea() / 10000.0, 2))
    f.SetField("note", result.get("note", ""))
    f.SetField("created", datetime.now().strftime("%Y-%m-%d %H:%M"))
    lyr.CreateFeature(f)

    # processos
    lyr = ds.CreateLayer("project_claims", dst, ogr.wkbMultiPolygon, options=["FID=fid"])
    for fname, _ in CLAIM_FIELDS:
        t = ogr.OFTReal if fname == "area_ha" else (ogr.OFTInteger if fname in ("numero", "ano") else ogr.OFTString)
        lyr.CreateField(ogr.FieldDefn(fname, t))
    lyr.CreateField(ogr.FieldDefn("papel", ogr.OFTString))
    lyr.CreateField(ogr.FieldDefn("consulta", ogr.OFTString))
    lyr.StartTransaction()
    for c in result["claims"]:
        if c.get("geom") is None:
            continue
        f = ogr.Feature(lyr.GetLayerDefn())
        src = c["geom"].GetSpatialReference()
        g = c["geom"].Clone()
        if src is None:
            g.AssignSpatialReference(result.get("sigmine_srs") or geo)
        g.TransformTo(dst)
        f.SetGeometry(ogr.ForceToMultiPolygon(g))
        for fname, _ in CLAIM_FIELDS:
            v = c.get(fname)
            if v is not None:
                try:
                    f.SetField(fname, int(v) if fname in ("numero", "ano") else v)
                except (TypeError, ValueError):
                    pass
        f.SetField("papel", c.get("papel", ""))
        f.SetField("consulta", c.get("consulta", ""))
        lyr.CreateFeature(f)
    lyr.CommitTransaction()

    # centro
    lyr = ds.CreateLayer("project_center", dst, ogr.wkbPoint, options=["FID=fid"])
    for fname in ("name", "lon", "lat"):
        lyr.CreateField(ogr.FieldDefn(fname, ogr.OFTString if fname == "name" else ogr.OFTReal))
    lon, lat = result["center"]
    p = ogr.Geometry(ogr.wkbPoint)
    p.AddPoint_2D(lon, lat)
    f = ogr.Feature(lyr.GetLayerDefn())
    f.SetGeometry(to_dst(p, geo))
    f.SetField("name", name)
    f.SetField("lon", round(lon, 7))
    f.SetField("lat", round(lat, 7))
    lyr.CreateFeature(f)

    meta = ds.GetLayerByName("dharma_meta")
    for k, v in (("project_name", name), ("project_method", method),
                 ("project_created", datetime.now().strftime("%Y-%m-%d %H:%M")),
                 ("sigmine_source", os.path.basename(sigmine_path or ""))):
        f = ogr.Feature(meta.GetLayerDefn())
        f.SetField("key", k)
        f.SetField("value", v)
        meta.CreateFeature(f)
    ds = None
    return gpkg_path


def project_meta(gpkg_path):
    info = schema.inspect(gpkg_path)
    return info.get("meta", {})


def suggested_epsg(result):
    lon, lat = result["center"]
    return sirgas_utm_epsg_from_lonlat(lon, lat)[0]
