# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Geologia de detalhe do SGB (cartas 1:50.000, 1:100.000 e 1:250.000) baixada na hora, só para a área.

As folhas de semidetalhe do GeoSGB são servidas pelo geoportal do SGB (ArcGIS REST,
`geologia/litoestratigrafia_<escala>/MapServer/0`), com o mesmo esquema de campos (SIGLA, NOME,
HIERARQUIA, LITOTIPOS, LEGENDA, MAPA, ESCALA…). Baixar o Brasil inteiro não faz sentido; o Data
Intelligence pede só o retângulo do raio de análise e guarda no GeoPackage de cache do projeto
(reaproveitado por 30 dias se o retângulo couber no já baixado).

A rede passa pelo QgsBlockingNetworkRequest (usa o proxy configurado no QGIS – importante em redes
corporativas no Windows); sem QGIS, cai no urllib.
"""
from .i18n import tr_
import json
import os
import time
import urllib.parse

from osgeo import gdal, ogr, osr

ROOT = "https://geoportal.sgb.gov.br/server/rest/services/geologia"
# (chave, rótulo, escala, url) – do mais detalhado ao mais regional
SERVICES = [
    ("50k", "1:50.000", 50000, f"{ROOT}/litoestratigrafia_50000/MapServer/0"),
    ("100k", "1:100.000", 100000, f"{ROOT}/litoestratigrafia_100000/MapServer/0"),
    ("250k", "1:250.000", 250000, f"{ROOT}/litoestratigrafia_250000/MapServer/0"),
]
LABEL = {k: lab for k, lab, _s, _u in SERVICES}
SCALE = {k: sc for k, _l, sc, _u in SERVICES}
TEXT_FIELDS = ("LITOTIPOS", "NOME", "HIERARQUIA", "NOME_PAI", "LEGENDA")
MAX_AGE_DAYS = 30
PAGE = 2000
MAX_FEATURES = 20000
FIELDS = ("SIGLA", "NOME", "HIERARQUIA", "NOME_PAI", "LITOTIPOS", "LEGENDA", "MAPA", "ESCALA", "ERA_MAX",
          "SISTEMA_MAX", "EON_MAX")
SIMPLIFY_DEG = 0.0001          # ~10 m: generalização no servidor (as cartas vêm com milhares de vértices)
FULL_COVER = 0.97              # folha mais detalhada cobrindo ≥ 97% do retângulo: as escalas menores não são baixadas
TIME_BUDGET_S = 90


class FetchError(Exception):
    pass


def http_get(url, timeout=40):
    """GET → bytes. QgsBlockingNetworkRequest (proxy do QGIS) ou urllib."""
    try:
        from qgis.core import QgsBlockingNetworkRequest
        from qgis.PyQt.QtCore import QUrl
        from qgis.PyQt.QtNetwork import QNetworkRequest
        from qgis.core import QgsFeedback
        from qgis.PyQt.QtCore import QTimer
        req = QgsBlockingNetworkRequest()
        qr = QNetworkRequest(QUrl(url))
        try:
            qr.setTransferTimeout(int(timeout * 1000))
        except AttributeError:
            pass
        fb = QgsFeedback()
        timer = QTimer()                  # limite duro: proxy corporativo pode segurar a conexão sem responder
        timer.setSingleShot(True)
        timer.timeout.connect(fb.cancel)
        timer.start(int(timeout * 1000))
        try:
            err = req.get(qr, True, fb)
        finally:
            timer.stop()
        if fb.isCanceled():
            raise FetchError(tr_("sem resposta do servidor em {0:.0f} s").format(timeout))
        ok = getattr(getattr(QgsBlockingNetworkRequest, "ErrorCode", QgsBlockingNetworkRequest), "NoError")
        if err != ok:
            raise FetchError(req.errorMessage() or tr_("erro de rede {0}").format(err))
        return bytes(req.reply().content())
    except ImportError:
        import urllib.request
        with urllib.request.urlopen(url, timeout=timeout) as r:  # nosec B310 - URL https do catálogo
            return r.read()


def query_url(url, bbox, offset=0, count=PAGE, fields=FIELDS):
    xmin, ymin, xmax, ymax = bbox
    q = {"where": "1=1", "geometry": f"{xmin},{ymin},{xmax},{ymax}", "geometryType": "esriGeometryEnvelope",
         "inSR": "4326", "spatialRel": "esriSpatialRelIntersects", "outFields": ",".join(fields) if fields else "*",
         "returnGeometry": "true", "outSR": "4326", "f": "geojson", "resultOffset": str(offset),
         "resultRecordCount": str(count), "maxAllowableOffset": str(SIMPLIFY_DEG), "geometryPrecision": "6"}
    return url.rstrip("/") + "/query?" + urllib.parse.urlencode(q)


def query_bbox(url, bbox, get=http_get, say=None, max_features=MAX_FEATURES):
    """Feições GeoJSON que tocam o retângulo (lon/lat), paginando."""
    feats, offset, fields = [], 0, FIELDS
    while True:
        raw = get(query_url(url, bbox, offset, fields=fields))
        try:
            data = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError as e:
            raise FetchError(tr_("resposta não é JSON ({0})").format(e)) from e
        if isinstance(data, dict) and data.get("error"):
            if fields and offset == 0:            # algum campo não existe neste serviço: pede todos
                fields = None
                continue
            raise FetchError(str(data["error"].get("message") or data["error"]))
        page = (data or {}).get("features") or []
        feats += page
        more = data.get("exceededTransferLimit") or (data.get("properties") or {}).get("exceededTransferLimit")
        if not page or not more or len(feats) >= max_features:
            break
        offset += len(page)
        if say:
            say(tr_("  … {0} polígonos").format(len(feats)))
    return feats[:max_features]


def _meta(gpkg):
    if not os.path.exists(gpkg):
        return {}
    ds = ogr.Open(gpkg)
    if ds is None:
        return {}
    out = {}
    lyr = ds.GetLayerByName("geol_detalhe_meta")
    if lyr is not None:
        for f in lyr:
            d = lyr.GetLayerDefn()
            cov = f.GetField("cover") if d.GetFieldIndex("cover") >= 0 else None
            out[f.GetField("chave")] = {"bbox": json.loads(f.GetField("bbox") or "null"),
                                        "quando": f.GetField("quando") or 0, "n": f.GetField("n") or 0,
                                        "cover": cov or 0.0}
    ds = None
    return out


def _contains(outer, inner):
    return bool(outer) and outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and \
        outer[3] >= inner[3]


def _write(gpkg, name, feats):
    fc = json.dumps({"type": "FeatureCollection", "features": feats})
    mem = f"/vsimem/dharma_{name}_{os.getpid()}.geojson"
    gdal.FileFromMemBuffer(mem, fc.encode("utf-8"))
    try:
        src = ogr.Open(mem)
        if src is None:
            raise FetchError(tr_("GeoJSON inválido"))
        drv = ogr.GetDriverByName("GPKG")
        dst = ogr.Open(gpkg, 1) if os.path.exists(gpkg) else drv.CreateDataSource(gpkg)
        if dst.GetLayerByName(name) is not None:
            dst.DeleteLayer(name)
        dst.CopyLayer(src.GetLayer(0), name, ["OVERWRITE=YES"])
        dst = None
        src = None
    finally:
        gdal.Unlink(mem)


def _write_meta(gpkg, meta):
    ds = ogr.Open(gpkg, 1)
    if ds.GetLayerByName("geol_detalhe_meta") is not None:
        ds.DeleteLayer("geol_detalhe_meta")
    lyr = ds.CreateLayer("geol_detalhe_meta", geom_type=ogr.wkbNone)
    for n, t in (("chave", ogr.OFTString), ("bbox", ogr.OFTString), ("quando", ogr.OFTReal), ("n", ogr.OFTInteger),
                 ("cover", ogr.OFTReal)):
        lyr.CreateField(ogr.FieldDefn(n, t))
    for k, m in meta.items():
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField("chave", k)
        f.SetField("bbox", json.dumps(m["bbox"]))
        f.SetField("quando", float(m["quando"]))
        f.SetField("n", int(m["n"]))
        f.SetField("cover", float(m.get("cover") or 0.0))
        lyr.CreateFeature(f)
    ds = None


def fetch(bbox, gpkg, say=None, get=None, services=None, max_age_days=MAX_AGE_DAYS):
    """Garante no `gpkg` as camadas geol_50k / geol_100k / geol_250k do retângulo (lon/lat).

    Devolve {"layers": {chave: n_feições}, "notes": [...], "cache": [chaves reaproveitadas]}. Falha de um
    serviço vira nota (a análise segue com o que houver)."""
    say = say or (lambda *_: None)
    get = get or http_get
    services = services or SERVICES
    meta = _meta(gpkg)
    now = time.time()
    out = {"layers": {}, "notes": [], "cache": []}
    t0, cover = time.time(), 0.0
    for key, label, _sc, url in services:
        if cover >= FULL_COVER:
            out["notes"].append(tr_("geologia {0}: não precisou (a folha mais detalhada cobre a área)").format(label))
            continue
        if time.time() - t0 > TIME_BUDGET_S:
            out["notes"].append(tr_("geologia {0}: pulada (tempo de download esgotado – tente de novo depois)").format(label))
            continue
        m = meta.get(key)
        if m and _contains(m["bbox"], bbox) and now - m["quando"] < max_age_days * 86400:
            out["layers"][key] = m["n"]
            out["cache"].append(key)
            cover = max(cover, m.get("cover", 0.0))
            continue
        say(tr_("Geologia {0} do SGB (só a área)…").format(label))
        try:
            feats = query_bbox(url, bbox, get, say)
        except Exception as e:  # noqa: BLE001 – rede, proxy, serviço fora do ar: segue sem essa escala
            out["notes"].append(tr_("geologia {0}: não baixada ({1})").format(label, e))
            continue
        c = coverage(feats, bbox) if feats else 0.0
        meta[key] = {"bbox": list(bbox), "quando": now, "n": len(feats), "cover": c}
        cover = max(cover, c)
        if feats:
            _write(gpkg, f"geol_{key}", feats)
        out["layers"][key] = len(feats)
        if not feats:
            out["notes"].append(tr_("geologia {0}: sem folha mapeada nesta área").format(label))
    if meta and (os.path.exists(gpkg) or any(meta.values())):
        if not os.path.exists(gpkg):
            ogr.GetDriverByName("GPKG").CreateDataSource(gpkg)
        _write_meta(gpkg, meta)
    return out


def coverage(feats, bbox, n=120):
    """Fração do retângulo coberta pelas feições GeoJSON (rasterização rápida numa grade n × n)."""
    fc = json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": f.get("geometry")} for f in feats if f.get("geometry")]})
    mem = f"/vsimem/dharma_cov_{os.getpid()}.geojson"
    gdal.FileFromMemBuffer(mem, fc.encode("utf-8"))
    try:
        src = ogr.Open(mem)
        if src is None:
            return 0.0
        xmin, ymin, xmax, ymax = bbox
        r = gdal.GetDriverByName("MEM").Create("", n, n, 1, gdal.GDT_Byte)
        r.SetGeoTransform((xmin, (xmax - xmin) / n, 0, ymax, 0, -(ymax - ymin) / n))
        gdal.RasterizeLayer(r, [1], src.GetLayer(0), burn_values=[1], options=["ALL_TOUCHED=FALSE"])
        a = r.GetRasterBand(1).ReadAsArray()
        src = None
        return float(a.sum()) / float(n * n)
    except Exception:  # noqa: BLE001 – sem cobertura conhecida, baixa as outras escalas
        return 0.0
    finally:
        gdal.Unlink(mem)


def layers(gpkg):
    """[(chave, nome_da_camada)] presentes no cache, do mais detalhado ao mais regional."""
    if not gpkg or not os.path.exists(gpkg):
        return []
    ds = ogr.Open(gpkg)
    if ds is None:
        return []
    have = {ds.GetLayer(i).GetName() for i in range(ds.GetLayerCount())}
    ds = None
    return [(k, f"geol_{k}") for k, _l, _s, _u in SERVICES if f"geol_{k}" in have]


def bbox_of(center_lonlat, radius_m, area_geo=None, margin_m=1000.0):
    """Retângulo lon/lat que cobre o raio de análise (e a área do projeto)."""
    lon, lat = center_lonlat
    import math
    dlat = (radius_m + margin_m) / 111320.0
    dlon = (radius_m + margin_m) / (111320.0 * max(math.cos(math.radians(lat)), 0.1))
    xmin, ymin, xmax, ymax = lon - dlon, lat - dlat, lon + dlon, lat + dlat
    if area_geo is not None:
        g = area_geo.Clone()
        sr = g.GetSpatialReference()
        if sr is not None and not sr.IsGeographic():
            dst = osr.SpatialReference()
            dst.ImportFromEPSG(4674)
            dst.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
            g.Transform(osr.CoordinateTransformation(sr, dst))
        e = g.GetEnvelope()
        xmin, xmax = min(xmin, e[0] - 0.01), max(xmax, e[1] + 0.01)
        ymin, ymax = min(ymin, e[2] - 0.01), max(ymax, e[3] + 0.01)
    return [round(xmin, 5), round(ymin, 5), round(xmax, 5), round(ymax, 5)]
