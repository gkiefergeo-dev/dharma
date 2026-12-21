# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""HTML → PDF com os recursos do próprio Qt (sem navegador nem bibliotecas extras).

Os gráficos SVG embutidos no HTML viram PNG (QSvgRenderer) numa pasta ao lado do PDF, porque o motor de
texto do Qt não desenha SVG em linha; o mesmo PNG serve para colar em relatórios e apresentações."""
import os
import re

from qgis.PyQt.QtCore import QMarginsF, QSizeF, Qt, QUrl
from qgis.PyQt.QtGui import QImage, QPageLayout, QPageSize, QPainter, QPdfWriter, QTextDocument

SVG_RE = re.compile(r"<svg\b.*?</svg>", re.S | re.I)


def svg_to_png(svg, path, scale=2.0):
    from qgis.PyQt.QtCore import QByteArray
    from qgis.PyQt.QtSvg import QSvgRenderer
    r = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    size = r.defaultSize()
    w, h = max(1, int(size.width() * scale)), max(1, int(size.height() * scale))
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.white)
    p = QPainter(img)
    r.render(p)
    p.end()
    img.save(path, "PNG")
    return size.width(), size.height()


def svgs_to_imgs(html_text, img_dir, prefix="graf", max_w=640):
    """Troca cada <svg> por <img src=PNG>. Devolve (html, [png])."""
    os.makedirs(img_dir, exist_ok=True)
    pngs = []

    def rep(m):
        k = len(pngs) + 1
        path = os.path.join(img_dir, f"{prefix}_{k:02d}.png")
        try:
            w, h = svg_to_png(m.group(0), path)
        except Exception:  # noqa: BLE001 – gráfico que não renderiza some do PDF, mas o texto fica
            return ""
        pngs.append(path)
        ww = min(max_w, w)
        return f"<p><img src='{QUrl.fromLocalFile(path).toString()}' width='{ww}'></p>"
    return SVG_RE.sub(rep, html_text), pngs


def html_to_pdf(html_text, pdf_path, title="DHARMA"):
    w = QPdfWriter(pdf_path)
    w.setTitle(title)
    w.setCreator("DHARMA (QGIS)")
    w.setResolution(150)
    w.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait,
                                QMarginsF(15, 15, 15, 15), QPageLayout.Unit.Millimeter))
    doc = QTextDocument()
    doc.setDefaultStyleSheet("body{font-family:sans-serif;font-size:9pt} h1{font-size:16pt;color:#0b4f6c} "
                             "h2{font-size:12pt;color:#0b4f6c} th{background:#e6eef3} td,th{padding:2px 4px}")
    doc.setHtml(html_text)
    r = w.pageLayout().paintRectPixels(w.resolution())
    doc.setPageSize(QSizeF(r.width(), r.height()))
    try:
        doc.print(w)
    except AttributeError:
        doc.print_(w)
    return pdf_path
