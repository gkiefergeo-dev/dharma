# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Data Intelligence · Mapa de calor: favorabilidade contínua por bem mineral (core/heatmap.py)."""
from .core.i18n import tr_
import os

from qgis.core import (
    QgsCategorizedSymbolRenderer, QgsColorRampShader, QgsFillSymbol, QgsProcessingUtils, QgsProject,
    QgsRasterLayer, QgsRasterShader, QgsRendererCategory, QgsSingleBandPseudoColorRenderer, QgsVectorLayer,
)
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox, QMessageBox, QPushButton,
    QVBoxLayout, QWidget,
)

from . import ui_theme as T
from .core import heatmap as H

TITLE = "DHARMA"
BEST = "__best__"


def _discrete():
    ramp = QgsColorRampShader()
    try:
        ramp.setColorRampType(QgsColorRampShader.Type.Discrete)
    except AttributeError:
        ramp.setColorRampType(QgsColorRampShader.Discrete)
    return ramp


def style_favor(rl):
    ramp = _discrete()
    items = [QgsColorRampShader.ColorRampItem(15.0, QColor(0, 0, 0, 0), tr_("< 15 (sem destaque)"))]
    for lim_hi, (lim, lab, rgb) in zip([40.0, 55.0, 70.0, float("inf")], H.CLASSES[::-1]):
        r, g, b = (int(x) for x in rgb.split(","))
        items.append(QgsColorRampShader.ColorRampItem(lim_hi, QColor(r, g, b, 200), f"{lab} · ≥ {lim:g}"))
    ramp.setColorRampItemList(items)
    sh = QgsRasterShader()
    sh.setRasterShaderFunction(ramp)
    rl.setRenderer(QgsSingleBandPseudoColorRenderer(rl.dataProvider(), 1, sh))


def style_kde(rl, vmax):
    ramp = QgsColorRampShader(0.0, max(vmax, 1e-6))
    try:
        ramp.setColorRampType(QgsColorRampShader.Type.Interpolated)
    except AttributeError:
        ramp.setColorRampType(QgsColorRampShader.Interpolated)
    stops = [(0.0, (255, 255, 255, 0)), (0.05, (255, 245, 200, 90)), (0.3, (254, 178, 76, 160)),
             (0.6, (240, 59, 32, 200)), (1.0, (128, 0, 38, 230))]
    ramp.setColorRampItemList([QgsColorRampShader.ColorRampItem(f * vmax, QColor(*c), "") for f, c in stops])
    sh = QgsRasterShader()
    sh.setRasterShaderFunction(ramp)
    rl.setRenderer(QgsSingleBandPseudoColorRenderer(rl.dataProvider(), 1, sh))


class HeatPanel(QWidget):
    def __init__(self, tab):
        super().__init__()
        self.tab = tab
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(T.tip_box(
            tr_("Mapa de calor de favorabilidade"),
            tr_("Superfície contínua (0–100) por bem mineral, célula a célula, só com critérios geológicos: afinidade "
            "litológica (45%), ocorrências e depósitos do bem com decaimento de 2 km (40%) e lavras do bem a até "
            "3 km (15%), ponderadas pelo potencial regional do bem."),
            [tr_("Raster de favorabilidade no mapa (muito alta ≥ 70, alta ≥ 55, média ≥ 40, baixa ≥ 15)"),
             tr_("Opcional: <b>melhor bem</b> em cada célula, densidade de ocorrências e zonas favoráveis em polígono"),
             tr_("GeoTIFF na pasta DHARMA_intel ao lado do projeto")]))
        g = QGroupBox(tr_("Parâmetros"))
        f = QFormLayout(g)
        self.cbBem = QComboBox()
        f.addRow("Bem mineral", self.cbBem)
        self.spCell = QDoubleSpinBox()
        self.spCell.setRange(0, 5000)
        self.spCell.setSuffix(" m")
        self.spCell.setSpecialValueText(tr_("auto (~300 × 300 células)"))
        f.addRow(tr_("Célula"), self.spCell)
        self.ckKde = QCheckBox(tr_("Densidade de ocorrências (kernel, raio 2 km)"))
        self.ckKde.setChecked(True)
        self.ckZones = QCheckBox(tr_("Zonas de favorabilidade alta e muito alta como polígonos"))
        self.ckZones.setChecked(True)
        f.addRow(self.ckKde)
        f.addRow(self.ckZones)
        b = T.style_button(QPushButton(tr_("Gerar mapa de calor")), "mIconRaster.svg", "primary", min_h=34)
        b.clicked.connect(self.run)
        f.addRow(b)
        lay.addWidget(g)
        self.lbl = T.hint("")
        lay.addWidget(self.lbl)

    def on_result(self):
        res = self.tab.res
        self.cbBem.clear()
        if not res:
            return
        bens = [p["bem"] for p in res["potential"] if not p.get("construcao")][:12]
        if len(bens) > 1:
            self.cbBem.addItem(tr_("Melhor bem em cada célula ({0})").format(', '.join(tr_(b) for b in bens[:5])), BEST)
        for b in bens:
            self.cbBem.addItem(tr_(b), b)
        if len(bens) > 1:
            self.cbBem.setCurrentIndex(1)

    def _dir(self):
        base = self.tab._default_dir() if self.tab.gpkg_out else QgsProcessingUtils.tempFolder()
        d = os.path.join(base, "DHARMA_intel")
        if not os.access(base, os.W_OK):
            d = os.path.join(QgsProcessingUtils.tempFolder(), "DHARMA_intel")
        os.makedirs(d, exist_ok=True)
        return d

    def _group(self):
        root = QgsProject.instance().layerTreeRoot()
        g = root.findGroup(self.tab.GROUP) or root.insertGroup(0, self.tab.GROUP)
        sub = g.findGroup("Mapas de calor") or g.insertGroup(0, "Mapas de calor")
        return sub

    @staticmethod
    def _drop(path_part):
        prj = QgsProject.instance()
        for lyr in list(prj.mapLayers().values()):
            if path_part in lyr.source():
                prj.removeMapLayer(lyr.id())

    def run(self):
        res = self.tab.res
        if not res:
            return
        key = self.cbBem.currentData()
        if not key:
            return
        bens = [p["bem"] for p in res["potential"] if not p.get("construcao")][:5]
        cell = self.spCell.value() or None
        tag = "melhor" if key == BEST else "".join(c for c in key.lower() if c.isalnum())
        tif = os.path.join(self._dir(), f"favorabilidade_{tag}.tif")
        self._drop(os.path.basename(tif))
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if key == BEST:
                score, _idx, gt, epsg = H.best_of(res, bens, cell, tif)
                name = "Favorabilidade – melhor bem"
                st = None
            else:
                score, gt, epsg, st = H.favorability(res, key, cell, tif)
                name = f"Favorabilidade – {key}"
            grp = self._group()
            rl = QgsRasterLayer(tif, name)
            style_favor(rl)
            rl.setOpacity(0.8)
            QgsProject.instance().addMapLayer(rl, False)
            grp.insertLayer(0, rl)
            msg = [tr_("<b>{0}</b>: máximo {1:.0f}").format(name, score.max())]
            inside = score >= 0
            cell_ha = abs(gt[1] * gt[5]) / 1e4
            for lim, lab, _ in H.CLASSES[:2]:
                msg.append(f"{lab.lower()}: {((score >= lim) & inside).sum() * cell_ha:,.0f} ha".replace(",", "."))
            if self.ckZones.isChecked() and self.tab.gpkg_out:
                zname = f"intel_favor_{tag}"
                self._drop(f"layername={zname}")
                nz = H.zones(score, gt, epsg, self.tab.gpkg_out, zname, key if key != BEST else "melhor bem")
                if nz:
                    zl = QgsVectorLayer(f"{self.tab.gpkg_out}|layername={zname}", tr_("Zonas favoráveis – {0}").format(key if key != BEST else 'melhor bem'), "ogr")
                    cats = []
                    for lim, lab, rgb in H.CLASSES[:2]:
                        cats.append(QgsRendererCategory(lab, QgsFillSymbol.createSimple(
                            {"color": "0,0,0,0", "outline_color": rgb, "outline_width": "0.8"}), f"favorabilidade {lab.lower()}"))
                    zl.setRenderer(QgsCategorizedSymbolRenderer("classe", cats))
                    QgsProject.instance().addMapLayer(zl, False)
                    grp.insertLayer(0, zl)
                    msg.append(tr_("{0} zona(s) favorável(is) em polígono").format(nz))
            if self.ckKde.isChecked():
                ktif = os.path.join(self._dir(), f"densidade_ocorrencias_{tag}.tif")
                self._drop(os.path.basename(ktif))
                dens, n = H.kernel_density(res, None if key == BEST else key, 2000.0, cell, ktif)
                if n:
                    kl = QgsRasterLayer(ktif, tr_("Densidade de ocorrências – {0}").format(key if key != BEST else 'todas'))
                    style_kde(kl, float(dens.max()))
                    QgsProject.instance().addMapLayer(kl, False)
                    grp.addLayer(kl)
                    QgsProject.instance().layerTreeRoot().findLayer(kl.id()).setItemVisibilityChecked(False)
                    msg.append(tr_("densidade de {0} ocorrência(s) (camada desligada)").format(n))
        except Exception as e:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, TITLE, tr_("Falha no mapa de calor:\n{0}").format(e))
            return
        QApplication.restoreOverrideCursor()
        self.lbl.setText(" · ".join(msg))
        self.tab.iface.mapCanvas().refresh()
