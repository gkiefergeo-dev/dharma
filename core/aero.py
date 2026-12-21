# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Aerolevantamentos geofísicos do SGB que cobrem a área do projeto (base baixada na aba Bases).

Lista título, métodos, ano, espaçamento, situação e o link público das imagens (pasta do SGB).
O download automático dos GeoTIFF foi retirado (o servidor de arquivos do SGB não respondeu de forma
confiável); o link abre a pasta oficial no navegador. Só usa GDAL/OGR.
"""
from osgeo import ogr, osr

ogr.UseExceptions()

AERO_IDS = ("sgb_aerogeofisica", "sgb_aerogeofisica_privados")


def _area(project_gpkg, buffer_m=0.0):
    ds = ogr.Open(project_gpkg)
    lyr = ds.GetLayerByName("project_area") if ds else None
    if lyr is None:
        return None
    u = None
    for f in lyr:
        g = f.GetGeometryRef()
        if g is not None:
            u = g.Clone() if u is None else u.Union(g)
    if u is None:
        return None
    s = lyr.GetSpatialRef()
    if s is not None:
        s = s.Clone()
        s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        u.AssignSpatialReference(s)
        if buffer_m and s.IsProjected():
            u = u.Buffer(buffer_m, 16)
            u.AssignSpatialReference(s)
    return u


def surveys(project_gpkg, aero_gpkgs, buffer_m=0.0):
    """[{id, titulo, metodos, ano, espacamento, situacao, link, cobertura_pct}] dos levantamentos sobre a área."""
    area = _area(project_gpkg, buffer_m)
    if area is None:
        return []
    out, seen = [], set()
    for path in aero_gpkgs:
        if not path:
            continue
        ds = ogr.Open(path)
        if ds is None:
            continue
        for li in range(ds.GetLayerCount()):
            lyr = ds.GetLayer(li)
            if lyr.GetName() == "layer_styles":
                continue
            ls = lyr.GetSpatialRef()
            a = area.Clone()
            if ls is not None and area.GetSpatialReference() is not None:
                ls = ls.Clone()
                ls.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
                a.TransformTo(ls)
            lyr.SetSpatialFilter(a)
            names = [lyr.GetLayerDefn().GetFieldDefn(i).GetName() for i in range(lyr.GetLayerDefn().GetFieldCount())]

            def get(f, k):
                return str(f.GetField(k)).strip() if k in names and f.GetField(k) is not None else ""
            for f in lyr:
                g = f.GetGeometryRef()
                if g is None or not g.Intersects(a):
                    continue
                key = get(f, "ID_PROJETO") or f"{path}:{f.GetFID()}"
                if key in seen:
                    continue
                seen.add(key)
                try:
                    cov = 100.0 * g.Intersection(a).GetArea() / max(a.GetArea(), 1e-12)
                except RuntimeError:
                    cov = None
                link = get(f, "IMAGENS")
                out.append({"id": get(f, "ID_PROJETO"), "titulo": get(f, "TITULO"), "metodos": get(f, "METODOS"),
                            "ano": get(f, "ANO_CONCLUSAO") or get(f, "ANO_PROJETO"),
                            "espacamento": get(f, "ESPACAMENTO_LV_M"), "situacao": get(f, "SITUACAO"),
                            "link": link if link.lower().startswith("http") else "",
                            "cobertura_pct": round(min(cov, 100.0), 1) if cov is not None else None})
    out.sort(key=lambda r: (not r["link"], -(r["cobertura_pct"] or 0)))
    return out
