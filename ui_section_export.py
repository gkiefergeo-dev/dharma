# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exportação das seções em PDF e JPG com prancha pronta e em escala: título, dados da seção, mapa na escala
escolhida (ou ajustada à folha), barra de escala, escala horizontal/vertical, legenda e rodapé com o crédito."""
from .core.i18n import tr_
import datetime
import os

from qgis.core import (
    QgsLayoutExporter, QgsLayoutItemLabel, QgsLayoutItemLegend, QgsLayoutItemMap, QgsLayoutItemScaleBar,
    QgsLayoutItemShape, QgsLayoutPoint, QgsLayoutSize, QgsPrintLayout, QgsProject, QgsRectangle, QgsUnitTypes,
)
from qgis.PyQt.QtCore import QSize, Qt
from qgis.PyQt.QtGui import QColor, QFont
from qgis.PyQt.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
    QLineEdit, QMessageBox, QPushButton, QSpinBox, QVBoxLayout,
)

from . import ui_theme as T
from .ui_about import CREDIT, metadata_value
import logging
_LOG = logging.getLogger("dharma")

PAGES = {"A4": (297, 210), "A3": (420, 297), "A2": (594, 420), "A1": (841, 594), "A0": (1189, 841)}
SCALES = [200, 250, 500, 750, 1000, 1500, 2000, 2500, 3000, 4000, 5000, 7500, 10000, 15000, 20000, 25000,
          50000, 100000]
MARGIN, SIDE, HEAD, FOOT = 10.0, 62.0, 22.0, 9.0
LEGEND_LAYERS = ("sec_litho", "sec_assays", "sec_interp", "sec_interp_poly", "sec_geology", "sec_trenches",
                 "sec_mapping")


def _mm(v):
    return QgsUnitTypes.LayoutUnit.LayoutMillimeters if hasattr(QgsUnitTypes, "LayoutUnit") else \
        QgsUnitTypes.LayoutMillimeters


def _label(layout, text, x, y, w, h, size=9, bold=False, color="#222222", align_right=False, html=False):
    lb = QgsLayoutItemLabel(layout)
    lb.setText(text)
    f = QFont("Arial", 1)
    f.setPointSizeF(size)
    f.setBold(bold)
    try:
        from qgis.core import QgsTextFormat
        fmt = QgsTextFormat()
        fmt.setFont(f)
        fmt.setSize(size)
        fmt.setColor(QColor(color))
        lb.setTextFormat(fmt)
    except (ImportError, AttributeError):
        lb.setFont(f)
        lb.setFontColor(QColor(color))
    if html:
        lb.setMode(QgsLayoutItemLabel.Mode.ModeHtml if hasattr(QgsLayoutItemLabel, "Mode")
                   else QgsLayoutItemLabel.ModeHtml)
    if align_right:
        lb.setHAlign(Qt.AlignmentFlag.AlignRight)
    lb.setVAlign(Qt.AlignmentFlag.AlignVCenter)
    layout.addLayoutItem(lb)
    lb.attemptMove(QgsLayoutPoint(x, y, _mm(0)))
    lb.attemptResize(QgsLayoutSize(w, h, _mm(0)))
    return lb


def nice_scale(width_m, height_m, map_w_mm, map_h_mm):
    need = max(width_m / map_w_mm, height_m / map_h_mm) * 1000.0
    return next((s for s in SCALES if s >= need), int(round(need, -3)) or 1000)


def build_layout(viewer, page="A3", landscape=True, scale=None, project_name=""):
    """Prancha da seção aberta no visualizador. Retorna (layout, escala usada)."""
    sec, layers = viewer.sec, viewer.layers
    grid = layers.get("sec_grid")
    if sec is None or grid is None:
        raise ValueError(tr_("abra uma seção no visualizador primeiro"))
    pw, ph = PAGES[page]
    if not landscape:
        pw, ph = ph, pw
    prj = QgsProject.instance()
    lay = QgsPrintLayout(prj)
    lay.initializeDefaults()
    lay.setName(tr_("DHARMA seção {0}").format(viewer.sid))
    pg = lay.pageCollection().page(0)
    pg.setPageSize(QgsLayoutSize(pw, ph, _mm(0)))

    mx, my = MARGIN, MARGIN + HEAD
    mw, mh = pw - 2 * MARGIN - SIDE - 4, ph - 2 * MARGIN - HEAD - FOOT
    ext = QgsRectangle(grid.extent())
    ext.grow(max(ext.width(), ext.height()) * 0.03)
    sc = scale or nice_scale(ext.width(), ext.height(), mw, mh)

    m = QgsLayoutItemMap(lay)
    m.setFrameEnabled(True)
    m.setFrameStrokeColor(QColor("#444444"))
    order = ["sec_labels", "sec_interp", "sec_collars", "sec_pierce", "sec_mapping", "sec_mapping_dip",
             "sec_interp_poly", "sec_assays", "sec_litho", "sec_traces", "sec_trenches", "sec_topo",
             "sec_geology", "sec_grid"]
    m.setLayers([layers[t] for t in order if t in layers])
    m.setKeepLayerSet(True)
    m.setCrs(grid.crs())
    lay.addLayoutItem(m)
    m.attemptMove(QgsLayoutPoint(mx, my, _mm(0)))
    m.attemptResize(QgsLayoutSize(mw, mh, _mm(0)))
    c = ext.center()
    half_w, half_h = mw * sc / 2000.0, mh * sc / 2000.0
    m.zoomToExtent(QgsRectangle(c.x() - half_w, c.y() - half_h, c.x() + half_w, c.y() + half_h))
    m.setScale(sc)

    # cabeçalho
    name = sec.sid if sec.name in ("", sec.sid) else f"{sec.sid} – {sec.name}"
    _label(lay, tr_("Seção {0}").format(name), MARGIN, MARGIN, pw - 2 * MARGIN - 70, 10, size=16, bold=True, color="#0b3c5d")
    sub = (tr_("Azimute do traço {0:05.1f}° · olhando para {1:03.0f}° · comprimento {2:,.0f} m · janela +{3:g}/−{4:g} m").format(sec.az, sec.look, sec.length, sec.front, sec.back).replace(",", "."))
    _label(lay, sub, MARGIN, MARGIN + 10, pw - 2 * MARGIN - 70, 7, size=9, color="#444444")
    _label(lay, project_name or "", pw - MARGIN - 70, MARGIN, 70, 10, size=11, bold=True, align_right=True)
    _label(lay, datetime.date.today().strftime("%d/%m/%Y"), pw - MARGIN - 70, MARGIN + 10, 70, 7, size=9,
           color="#444444", align_right=True)
    line = QgsLayoutItemShape(lay)
    line.setShapeType(QgsLayoutItemShape.Shape.Rectangle if hasattr(QgsLayoutItemShape, "Shape")
                      else QgsLayoutItemShape.Rectangle)
    lay.addLayoutItem(line)
    line.attemptMove(QgsLayoutPoint(MARGIN, MARGIN + HEAD - 3, _mm(0)))
    line.attemptResize(QgsLayoutSize(pw - 2 * MARGIN, 0.6, _mm(0)))
    try:
        from qgis.core import QgsFillSymbol
        line.setSymbol(QgsFillSymbol.createSimple({"color": "15,155,189", "outline_style": "no"}))
    except Exception as exc:  # noqa: BLE001
        _LOG.debug("ui_section_export.py:127: %r", exc)

    # coluna lateral: escala, legenda
    sx = pw - MARGIN - SIDE
    vs = sc / (sec.ve or 1.0)
    _label(lay, "ESCALA", sx, my, SIDE, 5, size=8, bold=True, color="#0b3c5d")
    _label(lay, f"Horizontal 1:{sc:,.0f}".replace(",", "."), sx, my + 5, SIDE, 5, size=9)
    _label(lay, f"Vertical 1:{vs:,.0f}".replace(",", ".") + (f" (exagero {sec.ve:g}×)" if sec.ve != 1 else ""),
           sx, my + 10, SIDE, 5, size=9)
    bar = QgsLayoutItemScaleBar(lay)
    bar.setStyle("Single Box")
    bar.setLinkedMap(m)
    bar.setUnits(QgsUnitTypes.DistanceUnit.DistanceMeters if hasattr(QgsUnitTypes, "DistanceUnit")
                 else QgsUnitTypes.DistanceMeters)
    bar.setUnitLabel("m")
    seg = next((v for v in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000)
                if v * 1000.0 / sc >= (SIDE - 8) / 4.5), 5000)
    bar.setUnitsPerSegment(seg)
    bar.setNumberOfSegments(4)
    bar.setNumberOfSegmentsLeft(0)
    bar.setHeight(2.5)
    try:
        tf = bar.textFormat()
        tf.setSize(7)
        bar.setTextFormat(tf)
    except AttributeError:
        pass
    lay.addLayoutItem(bar)
    bar.attemptMove(QgsLayoutPoint(sx, my + 16, _mm(0)))

    leg = QgsLayoutItemLegend(lay)
    leg.setTitle("LEGENDA")
    leg.setLinkedMap(m)
    leg.setAutoUpdateModel(False)
    root = leg.model().rootGroup()
    root.removeAllChildren()
    for t in LEGEND_LAYERS:
        lyr = layers.get(t)
        if lyr is not None and lyr.featureCount():
            node = root.addLayer(lyr)
            node.setName({"sec_litho": "Litologia (grupos)" if "CASE" in str(getattr(lyr.renderer(), "classAttribute",
                                                                                     lambda: "")()) else "Litologia", "sec_assays": "Teores", "sec_interp": tr_("Interpretação"),
                          "sec_interp_poly": "Corpos / unidades", "sec_geology": tr_("Geologia de superfície"),
                          "sec_collars": tr_("Furos"), "sec_trenches": "Trincheiras",
                          "sec_mapping": tr_("Pontos de mapeamento")}[t])
    leg.setResizeToContents(False)
    leg.setWrapString("")
    for style_key, size, bold in (("Title", 9, True), ("Group", 8, True), ("Subgroup", 8, True),
                                  ("SymbolLabel", 7, False)):
        try:
            from qgis.core import QgsLegendStyle
            st = leg.style(getattr(QgsLegendStyle.Style, style_key) if hasattr(QgsLegendStyle, "Style")
                           else getattr(QgsLegendStyle, style_key))
            if hasattr(st, "textFormat"):              # QGIS ≥ 3.30
                tf = st.textFormat()
                f = tf.font()
                f.setBold(bold)
                tf.setFont(f)
                tf.setSize(size)
                st.setTextFormat(tf)
            else:
                f = st.font()
                f.setPointSizeF(size)
                f.setBold(bold)
                st.setFont(f)
            leg.setStyle(getattr(QgsLegendStyle.Style, style_key) if hasattr(QgsLegendStyle, "Style")
                         else getattr(QgsLegendStyle, style_key), st)
        except Exception as exc:  # noqa: BLE001 – estilo da legenda é cosmético
            _LOG.debug("ui_section_export.py:195: %r", exc)
    leg.setSymbolWidth(6)
    leg.setSymbolHeight(3)
    lay.addLayoutItem(leg)
    leg.attemptMove(QgsLayoutPoint(sx, my + 28, _mm(0)))
    leg.attemptResize(QgsLayoutSize(SIDE, mh - 28 - 16, _mm(0)))
    _label(lay, tr_("Coordenadas: distância ao longo do traço (m) e cota (m). Projeção dos furos dentro da janela "
                "da seção."), sx, my + mh - 14, SIDE, 14, size=6.5, color="#555555")

    # rodapé
    _label(lay, f"DHARMA v{metadata_value('version')} · {CREDIT}", MARGIN, ph - MARGIN - FOOT + 2,
           pw - 2 * MARGIN, FOOT - 2, size=7, color="#666666")
    return lay, sc


def export(layout, base_path, pdf=True, jpg=True, dpi=300):
    """Grava <base>.pdf e/ou <base>.jpg. Retorna os caminhos gravados."""
    ex = QgsLayoutExporter(layout)
    out = []
    ok = QgsLayoutExporter.ExportResult.Success if hasattr(QgsLayoutExporter, "ExportResult") \
        else QgsLayoutExporter.Success
    if pdf:
        st = QgsLayoutExporter.PdfExportSettings()
        st.dpi = dpi
        st.rasterizeWholeImage = False
        r = ex.exportToPdf(base_path + ".pdf", st)
        if r != ok:
            raise IOError(tr_("falha ao gravar o PDF ({0})").format(ex.errorFile() or r))
        out.append(base_path + ".pdf")
    if jpg:
        # renderPageToImage + QImage.save: mais estável que exportToImage em execuções sem janela
        img = ex.renderPageToImage(0, QSize(), dpi)
        if img.isNull() or not img.save(base_path + ".jpg", "JPG", 92):
            raise IOError(tr_("falha ao gravar o JPG"))
        out.append(base_path + ".jpg")
    return out


class SectionExportDialog(QDialog):
    """Opções da prancha (folha, orientação, escala, formatos) e exportação de uma ou de todas as seções."""

    def __init__(self, viewer):
        super().__init__(viewer)
        self.viewer = viewer
        self.setWindowTitle(tr_("DHARMA · Exportar seção (PDF / JPG)"))
        lay = QVBoxLayout(self)
        lay.addWidget(T.hint(
            tr_("Gera a prancha pronta da seção: título, dados do traço, mapa <b>em escala</b>, barra de escala, "
            "escala horizontal e vertical (com o exagero), legenda e rodapé. Em <i>Ajustar à folha</i>, o DHARMA "
            "escolhe a escala padrão que cabe na folha.")))
        f = QFormLayout()
        self.cbPage = QComboBox()
        self.cbPage.addItems(list(PAGES))
        self.cbPage.setCurrentText("A3")
        f.addRow("Folha", self.cbPage)
        self.cbOri = QComboBox()
        self.cbOri.addItem("Paisagem", True)
        self.cbOri.addItem("Retrato", False)
        f.addRow(tr_("Orientação"), self.cbOri)
        self.cbScale = QComboBox()
        self.cbScale.addItem(tr_("Ajustar à folha"), None)
        for s in SCALES:
            self.cbScale.addItem(f"1:{s:,}".replace(",", "."), s)
        f.addRow("Escala horizontal", self.cbScale)
        row = QHBoxLayout()
        self.ckPdf, self.ckJpg = QCheckBox("PDF"), QCheckBox("JPG")
        self.ckPdf.setChecked(True)
        self.ckJpg.setChecked(True)
        row.addWidget(self.ckPdf)
        row.addWidget(self.ckJpg)
        self.spDpi = QSpinBox()
        self.spDpi.setRange(72, 600)
        self.spDpi.setValue(300)
        self.spDpi.setSuffix(" dpi")
        row.addWidget(self.spDpi)
        row.addStretch(1)
        f.addRow("Formatos", row)
        self.ckAll = QCheckBox(tr_("Todas as seções do projeto (uma prancha por seção)"))
        f.addRow(self.ckAll)
        row2 = QHBoxLayout()
        gp = viewer.gpkg or ""
        self.edFolder = QLineEdit(os.path.join(os.path.dirname(gp), "DHARMA_secoes") if gp else "")
        row2.addWidget(self.edFolder, 1)
        b = QPushButton("…")
        b.clicked.connect(self._folder)
        row2.addWidget(b)
        f.addRow(tr_("Pasta"), row2)
        lay.addLayout(f)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText(tr_("Exportar"))
        bb.accepted.connect(self.run)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.written = []

    def _folder(self):
        d = QFileDialog.getExistingDirectory(self, tr_("Pasta das pranchas"), self.edFolder.text())
        if d:
            self.edFolder.setText(d)

    def run(self):
        if not (self.ckPdf.isChecked() or self.ckJpg.isChecked()):
            QMessageBox.warning(self, "DHARMA", tr_("Marque PDF, JPG ou os dois."))
            return
        folder = self.edFolder.text().strip()
        if not folder:
            QMessageBox.warning(self, "DHARMA", tr_("Escolha a pasta."))
            return
        os.makedirs(folder, exist_ok=True)
        v = self.viewer
        sids = [v.cbSec.itemData(i) for i in range(v.cbSec.count())] if self.ckAll.isChecked() else [v.sid]
        current = v.sid
        prj_name = ""
        try:
            from .core import project as P
            prj_name = (P.project_meta(v.gpkg) or {}).get("project_name", "")
        except Exception as exc:  # noqa: BLE001
            _LOG.debug("ui_section_export.py:312: %r", exc)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        errs = []
        try:
            for sid in sids:
                if sid != v.sid:
                    v.load(sid)
                try:
                    lay, sc = build_layout(v, self.cbPage.currentText(), self.cbOri.currentData(),
                                           self.cbScale.currentData(), prj_name)
                    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(sid))
                    self.written += export(lay, os.path.join(folder, f"secao_{safe}"), self.ckPdf.isChecked(),
                                           self.ckJpg.isChecked(), self.spDpi.value())
                except Exception as e:  # noqa: BLE001 – uma seção com problema não para as outras
                    errs.append(f"{sid}: {e}")
            if current and current != v.sid:
                v.load(current)
        finally:
            QApplication.restoreOverrideCursor()
        msg = tr_("{0} arquivo(s) gravado(s) em:\n{1}").format(len(self.written), folder)
        if errs:
            msg += tr_("\n\nCom problema:\n") + "\n".join(errs[:8])
        QMessageBox.information(self, "DHARMA", msg)
        if self.written:
            self.accept()
