# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Vínculo dos dados de exploração com o processo da ANM pelo SIGMINE.

Cada furo (collar), ponto de mapeamento, amostra geoquímica (solo, sedimento, rocha) e trincheira (ponto de
início) recebe no campo `anm_process` o processo cujo polígono o contém. A busca usa primeiro os processos já
gravados no projeto (`project_claims`) e depois o SIGMINE mais recente da pasta de bases, então um furo que cai
num processo fora da lista inicial também é reconhecido – e esse processo passa a fazer parte do projeto
(papel "dados de campo")."""
from .i18n import tr_
import os

from osgeo import ogr, osr

TABLES = {"collar": "furo(s)", "map_points": "ponto(s) de mapeamento", "geochem_samples": "amostra(s)",
          "trenches": "trincheira(s)"}
ROLE = "dados de campo"
FIELD = "anm_process"


def _srs(epsg):
    s = osr.SpatialReference()
    s.ImportFromEPSG(epsg)
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


def _layer_srs(lyr):
    s = lyr.GetSpatialRef()
    if s is not None:
        s = s.Clone()
        s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


def _points(ds, table, only_empty, auto_values):
    """[(fid, ogr point em 4674, valor atual)] da tabela."""
    lyr = ds.GetLayerByName(table)
    if lyr is None or lyr.GetGeomType() == ogr.wkbNone:
        return [], None
    defn = lyr.GetLayerDefn()
    if defn.GetFieldIndex(FIELD) < 0:
        lyr.CreateField(ogr.FieldDefn(FIELD, ogr.OFTString))
    src = _layer_srs(lyr)
    geo = _srs(4674)
    tr = osr.CoordinateTransformation(src, geo) if src is not None and not src.IsSame(geo) else None
    out = []
    lyr.ResetReading()
    for f in lyr:
        cur = (f.GetField(FIELD) or "").strip()
        if only_empty and cur and cur not in auto_values:
            continue
        g = f.GetGeometryRef()
        if g is None or g.IsEmpty():
            continue
        if g.GetGeometryType() in (ogr.wkbPoint, ogr.wkbPoint25D, ogr.wkbPointM, ogr.wkbPointZM):
            x, y = g.GetX(), g.GetY()
        else:                                     # trincheira: ponto de início da linha
            if g.GetGeometryCount():
                g = g.GetGeometryRef(0)
            if not g.GetPointCount():
                continue
            x, y = g.GetX(0), g.GetY(0)
        p = ogr.Geometry(ogr.wkbPoint)
        p.AddPoint_2D(x, y)
        if tr is not None:
            p.Transform(tr)
        out.append((f.GetFID(), p, cur))
    return out, lyr


def _claims_from_layer(lyr, bbox=None, papel=None):
    """[{processo, fase, titular, substancia, geom (4674)}] de uma camada de processos."""
    if lyr is None:
        return []
    from .project import CLAIM_FIELDS
    defn = lyr.GetLayerDefn()
    names = {defn.GetFieldDefn(i).GetName().upper(): defn.GetFieldDefn(i).GetName()
             for i in range(defn.GetFieldCount())}

    def fld(dst):
        if dst.upper() in names:
            return names[dst.upper()]
        for d, srcs in CLAIM_FIELDS:
            if d == dst:
                return next((names[s] for s in srcs if s in names), None)
        return None

    keys = {k: fld(k) for k in ("processo", "numero", "ano", "fase", "titular", "substancia", "ult_evento",
                                "area_ha", "uso", "uf")}
    src = _layer_srs(lyr)
    geo = _srs(4674)
    to_geo = osr.CoordinateTransformation(src, geo) if src is not None and not src.IsSame(geo) else None
    if bbox is not None:
        r = ogr.CreateGeometryFromWkt(
            f"POLYGON(({bbox[0]} {bbox[1]},{bbox[2]} {bbox[1]},{bbox[2]} {bbox[3]},{bbox[0]} {bbox[3]},"
            f"{bbox[0]} {bbox[1]}))")
        if to_geo is not None:
            r.Transform(osr.CoordinateTransformation(geo, src))
        lyr.SetSpatialFilter(r)
    out = []
    for f in lyr:
        g = f.GetGeometryRef()
        if g is None:
            continue
        g = g.Clone()
        if to_geo is not None:
            g.Transform(to_geo)
        rec = {k: (f.GetField(v) if v else None) for k, v in keys.items()}
        proc = str(rec.get("processo") or "").strip()
        if not proc and rec.get("numero") and rec.get("ano"):
            from .project import label
            proc = label(int(rec["numero"]), int(rec["ano"]))
        if not proc:
            continue
        rec["processo"] = proc
        rec["geom"] = g
        rec["papel"] = papel or (f.GetField("papel") if "PAPEL" in names else "")
        out.append(rec)
    lyr.SetSpatialFilter(None)
    return out


def assign(gpkg, tables=None, sigmine_path=None, only_empty=True, auto_values=(), add_to_project=True):
    """Preenche anm_process nas tabelas de dados pelo polígono do SIGMINE que contém cada ponto.
    Retorna {table: {"total", "linked", "outside", "by_proc": {proc: n}}, "added": [proc], "sigmine": path}."""
    tables = [t for t in (tables or list(TABLES)) if t in TABLES]
    auto_values = {v for v in auto_values if v}
    ds = ogr.Open(gpkg, 1)
    if ds is None:
        raise ValueError(tr_("não abriu {0}").format(gpkg))
    pts = {}
    for t in tables:
        p, _lyr = _points(ds, t, only_empty, auto_values)
        if p:
            pts[t] = p
    result = {"added": [], "sigmine": sigmine_path or ""}
    if not pts:
        ds = None
        return result
    allp = [p for v in pts.values() for _, p, _ in v]
    xs, ys = [p.GetX() for p in allp], [p.GetY() for p in allp]
    pad = 0.01
    bbox = (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)

    claims = _claims_from_layer(ds.GetLayerByName("project_claims"))
    in_project = {c["processo"] for c in claims}
    if sigmine_path and os.path.exists(sigmine_path):
        sds = ogr.Open(sigmine_path)
        if sds is not None:
            from .project import SIGMINE_LAYER
            slyr = sds.GetLayerByName(SIGMINE_LAYER) or sds.GetLayer(0)
            seen = set(in_project)
            for c in _claims_from_layer(slyr, bbox, papel=ROLE):
                if c["processo"] not in seen:
                    claims.append(c)
                    seen.add(c["processo"])
            sds = None

    new_claims = {}
    for t, plist in pts.items():
        lyr = ds.GetLayerByName(t)
        st = {"total": len(plist), "linked": 0, "outside": 0, "by_proc": {}}
        lyr.StartTransaction()
        for fid, p, cur in plist:
            hits = [c for c in claims if c["geom"].Intersects(p)]
            # processo do projeto primeiro; depois a fase mais avançada (lavra > pesquisa > disponibilidade)
            hits.sort(key=lambda c: (c["processo"] not in in_project, _phase_rank(c.get("fase"))))
            procs = list(dict.fromkeys(c["processo"] for c in hits))
            val = ", ".join(procs)[:250]
            f = lyr.GetFeature(fid)
            if f is None:
                continue
            if val != cur:
                f.SetField(FIELD, val if val else None)
                lyr.SetFeature(f)
            if procs:
                st["linked"] += 1
                for pr in procs:
                    st["by_proc"][pr] = st["by_proc"].get(pr, 0) + 1
                for c in hits:
                    if c["processo"] not in in_project:
                        new_claims.setdefault(c["processo"], c)
            else:
                st["outside"] += 1
        lyr.CommitTransaction()
        result[t] = st
    if add_to_project and new_claims:
        result["added"] = _add_claims(ds, list(new_claims.values()))
    ds = None
    return result


def _phase_rank(fase):
    f = str(fase or "").lower()
    for i, k in enumerate(("concess", "lavra garimpeira", "requerimento de lavra", "licenciamento",
                           "autoriza", "requerimento de pesquisa", "disponibilidade")):
        if k in f:
            return i
    return 9


def _add_claims(ds, claims):
    """Grava em project_claims os processos novos (papel 'dados de campo'). Retorna os números gravados."""
    lyr = ds.GetLayerByName("project_claims")
    if lyr is None:
        return []
    dst = _layer_srs(lyr)
    geo = _srs(4674)
    tr = osr.CoordinateTransformation(geo, dst) if dst is not None and not dst.IsSame(geo) else None
    defn = lyr.GetLayerDefn()
    have = {defn.GetFieldDefn(i).GetName().lower() for i in range(defn.GetFieldCount())}
    done = []
    lyr.StartTransaction()
    for c in claims:
        f = ogr.Feature(defn)
        g = c["geom"].Clone()
        if tr is not None:
            g.Transform(tr)
        f.SetGeometry(ogr.ForceToMultiPolygon(g))
        for k in ("processo", "numero", "ano", "area_ha", "fase", "ult_evento", "titular", "substancia", "uso",
                  "uf"):
            v = c.get(k)
            if v is not None and k in have:
                try:
                    f.SetField(k, int(v) if k in ("numero", "ano") else v)
                except (TypeError, ValueError):
                    pass
        if "papel" in have:
            f.SetField("papel", ROLE)
        if "consulta" in have:
            f.SetField("consulta", c["processo"])
        lyr.CreateFeature(f)
        done.append(c["processo"])
    lyr.CommitTransaction()
    return done


def summary(res):
    """Texto curto do resultado de assign()."""
    parts = []
    for t, word in TABLES.items():
        st = res.get(t)
        if not st:
            continue
        procs = ", ".join(f"{p} ({n})" for p, n in sorted(st["by_proc"].items(), key=lambda kv: -kv[1])[:6])
        s = tr_("{0} de {1} {2} em processo ANM").format(st['linked'], st['total'], word)
        if procs:
            s += f": {procs}"
        if st["outside"]:
            s += tr_("; {0} fora de processo (área livre no SIGMINE)").format(st['outside'])
        parts.append(s)
    if res.get("added"):
        parts.append(tr_("Processo(s) incluído(s) no projeto por terem dados de campo: ") + ", ".join(res["added"]))
    if not res.get("sigmine"):
        parts.append(tr_("SIGMINE da pasta de bases não encontrado: só os processos do projeto foram usados"))
    return ". ".join(parts) + ("." if parts else "")
