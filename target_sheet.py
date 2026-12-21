# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Ficha do alvo em PDF: uma página por alvo do ranking, com mapa, nota e critérios, justificativa,
processos vizinhos, método aerogeofísico do bem e aviso de uso."""
from .core.i18n import tr_
import datetime
import html
import os

from qgis.core import (
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsFillSymbol, QgsGeometry,
    QgsMapRendererSequentialJob, QgsMapSettings, QgsProject, QgsRectangle, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QSize
from qgis.PyQt.QtGui import QColor

from .core import geophys as GP
from .core import intel as I
from .core import targeting as TG
import logging
_LOG = logging.getLogger("dharma")

GEO = "EPSG:4674"


def _fmt_ha(v):
    return I._n(v)


def map_image(geom_geo, path, size=(1100, 760), layers=None, crs=None):
    """PNG do mapa em volta do alvo com as camadas visíveis do projeto e o contorno do alvo em destaque."""
    prj = QgsProject.instance()
    crs = crs or prj.crs()
    if not crs.isValid():
        crs = QgsCoordinateReferenceSystem(GEO)
    g = QgsGeometry.fromWkt(geom_geo.ExportToWkt())
    g.transform(QgsCoordinateTransform(QgsCoordinateReferenceSystem(GEO), crs, prj))
    ext = g.boundingBox()
    min_half = 0.02 if crs.isGeographic() else 2000.0
    c = ext.center()
    half = max(ext.width(), ext.height()) * 0.9
    half = max(half, min_half)
    ext = QgsRectangle(c.x() - half * 1.45, c.y() - half, c.x() + half * 1.45, c.y() + half)
    mem = QgsVectorLayer(f"Polygon?crs={crs.authid()}", "alvo", "memory")
    f = QgsFeature()
    f.setGeometry(g)
    mem.dataProvider().addFeatures([f])
    mem.renderer().setSymbol(QgsFillSymbol.createSimple(
        {"color": "255,220,0,40", "outline_color": "255,170,0", "outline_width": "1.2"}))
    if layers is None:
        root = prj.layerTreeRoot()
        layers = [n.layer() for n in root.findLayers() if n.isVisible() and n.layer() is not None]
    ms = QgsMapSettings()
    ms.setLayers([mem] + layers)
    ms.setDestinationCrs(crs)
    ms.setExtent(ext)
    ms.setOutputSize(QSize(*size))
    ms.setBackgroundColor(QColor(255, 255, 255))
    job = QgsMapRendererSequentialJob(ms)
    job.start()
    job.waitForFinished()
    job.renderedImage().save(path, "PNG")
    return ext, crs


def neighbours(result_intel, geom_geo, max_km=3.0, limit=12):
    """Processos do SIGMINE a até max_km do alvo (da análise da vizinhança)."""
    out = []
    if not result_intel:
        return out
    c = geom_geo.Centroid()
    for cl in result_intel.get("claims", []):
        g = cl.get("geom")
        if g is None:
            continue
        try:
            if g.Intersects(geom_geo):
                d = 0.0
            else:
                d = g.Distance(c) * 111.0
        except Exception as exc:  # noqa: BLE001
            _LOG.debug("target_sheet.py:81: %r", exc)
            continue
        if d <= max_km:
            out.append((d, cl))
    out.sort(key=lambda t: t[0])
    return [cl for _d, cl in out[:limit]]


def sheet_html(r, result, intel_res, img_path, ext, crs, project_name, credit):
    e = html.escape
    W = result["weights"]
    c = r["geom"].Centroid()
    rows_c = []
    for k in TG.CRIT_KEYS:
        v = r.get(f"c_{k}")
        rows_c.append(f"<tr><td>{e(TG.CRIT_LABEL[k])}</td><td align=right>{'' if v is None else f'{v * 100:.0f}'}"
                      f"</td><td align=right>{W[k] * 100:.0f}%</td></tr>")
    crit = "".join(rows_c)
    nb = neighbours(intel_res, r["geom"])
    nbt = (tr_("<table border=1 cellspacing=0 cellpadding=2><tr><th>Processo</th><th>Fase</th><th>Substância</th>"
           "<th>Titular</th><th>ha</th></tr>") + "".join(
               f"<tr><td>{e(str(x['processo']))}</td><td>{e(str(x['fase']))}</td><td>{e(str(x['substancia']))}</td>"
               f"<td>{e(str(x['titular']))}</td><td align=right>{_fmt_ha(x['area_ha'])}</td></tr>" for x in nb)
           + "</table>") if nb else tr_("<p>Nenhum processo do SIGMINE a até 3 km na análise.</p>")
    m = GP.methods_for(r["bem"])
    aero = (tr_("<p><b>Aerogeofísica para {0}</b> ({1}): {2}.</p>").format(e(tr_(r['bem'])), e(m[0]), e(m[3])) if m else "")
    proc = (tr_("<p><b>Processo:</b> {0} · {1}{2}</p>").format(e(r['processo']), e(r['situacao']), (' · último titular: ' + e(r['titular_anterior'])) if r.get('titular_anterior') else '')
            if r["tipo"] != "Área livre" else "")
    alert = tr_("<p style='color:#c0392b'><b>Atenção:</b> {0}</p>").format(e(r['alertas'])) if r.get("alertas") else ""
    scale = (f"Mapa: {e(crs.authid())} · janela {ext.width() / 1000:.1f} × {ext.height() / 1000:.1f} km"
             if not crs.isGeographic() else f"Mapa: {e(crs.authid())}")
    return tr_("\n<h1>Ficha do alvo #{0} · {1}</h1>\n<p>{2} · {3:%d/%m/%Y} · {4} · {5} ha ·\ncentro {6:.5f}, {7:.5f} (SIRGAS 2000)</p>\n<p style='font-size:13pt'>Nota de prospectividade <b>{8:.0f}</b>/100 · confiança {9}</p>\n{10}{11}\n<p><img src='{12}' width='640'></p>\n<p style='color:#666;font-size:8pt'>{13}. Contorno amarelo = alvo; demais camadas = as visíveis no projeto.</p>\n<h2>Por que este alvo</h2><p>{14}.</p>\n<h2>Critérios (0–100) e pesos</h2>\n<table border=1 cellspacing=0 cellpadding=2><tr><th>Critério</th><th>Nota</th><th>Peso</th></tr>{15}</table>\n{16}\n<h2>Processos minerários vizinhos (até 3 km)</h2>{17}\n<p style='color:#666;font-size:8pt'>{18}<br>{19}</p>").format(r['rank'], e(tr_(r['bem'])), e(project_name), datetime.datetime.now(), e(tr_(r['tipo'])), _fmt_ha(r['area_ha']), c.GetY(), c.GetX(), r['nota'], e(tr_(r['confianca'].lower())), proc, alert, img_path, scale, e(r['motivos']), crit, aero, nbt, e(TG.DISCLAIMER), e(credit))


def export(rows, result, intel_res, pdf_path, project_name, credit):
    """Uma ficha por alvo, em páginas separadas, num único PDF. Devolve o caminho e a pasta dos mapas."""
    from qgis.PyQt.QtCore import QUrl
    from .report_pdf import html_to_pdf
    img_dir = os.path.splitext(pdf_path)[0] + "_mapas"
    os.makedirs(img_dir, exist_ok=True)
    parts = []
    for r in rows:
        png = os.path.join(img_dir, f"alvo_{r['rank']:02d}.png")
        ext, crs = map_image(r["geom"], png)
        parts.append(sheet_html(r, result, intel_res, QUrl.fromLocalFile(png).toString(), ext, crs, project_name,
                                credit))
    body = "<div style='page-break-after:always'></div>".join(parts)
    html_to_pdf("<html><body>" + body + "</body></html>", pdf_path, tr_("Fichas de alvos – DHARMA"))
    return pdf_path, img_dir
