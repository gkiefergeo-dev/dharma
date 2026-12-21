# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Gera e carrega os produtos aerogeofísicos (core/geoproducts.py) num grupo do mapa."""
from .core.i18n import tr_
import os

from qgis.core import (QgsColorRampShader, QgsLineSymbol, QgsMultiBandColorRenderer, QgsProject, QgsRasterLayer,
                       QgsRasterShader, QgsSingleBandPseudoColorRenderer, QgsVectorLayer)
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import QApplication, QMessageBox, QProgressDialog

from .core import geoproducts as PR
from .core import schema

GROUP = tr_("DHARMA – Aerogeofísica (produtos)")
# ordem no grupo (de cima para baixo) e quais ficam ligadas
ORDER = [("lineamentos", True), ("lin_dens", False), ("kd", False), ("fator_f", False), ("k_eth", False),
         ("ternario", True), ("tilt", False), ("asa", False), ("thdr", False), ("dz", False), ("mag", False),
         ("k", False), ("eth", False), ("eu", False), ("ct", False)]
RAMPS = {
    "default": [(43, 131, 186), (171, 221, 164), (255, 255, 191), (253, 174, 97), (215, 25, 28)],
    "tilt": [(49, 54, 149), (116, 173, 209), (255, 255, 191), (244, 109, 67), (165, 0, 38)],
    "lin_dens": [(255, 255, 229), (254, 227, 145), (254, 153, 41), (204, 76, 2), (102, 37, 6)],
}


def _pseudo(rl, key):
    st = rl.dataProvider().bandStatistics(1)
    import numpy as np
    from osgeo import gdal
    ds = gdal.Open(rl.source())
    a = ds.GetRasterBand(1).ReadAsArray().astype("float64")
    ds = None
    v = a[(a != PR.NOD) & np.isfinite(a)]
    lo, hi = (float(np.percentile(v, 2)), float(np.percentile(v, 98))) if v.size else (st.minimumValue, st.maximumValue)
    if key == "tilt":
        lo, hi = -90.0, 90.0
    if hi <= lo:
        hi = lo + 1.0
    ramp = QgsColorRampShader(lo, hi)
    try:
        ramp.setColorRampType(QgsColorRampShader.Type.Interpolated)
    except AttributeError:
        ramp.setColorRampType(QgsColorRampShader.Interpolated)
    cols = RAMPS.get(key, RAMPS["default"])
    ramp.setColorRampItemList([QgsColorRampShader.ColorRampItem(lo + (hi - lo) * i / 4, QColor(*c),
                                                                 f"{lo + (hi - lo) * i / 4:.3g}")
                               for i, c in enumerate(cols)])
    sh = QgsRasterShader()
    sh.setRasterShaderFunction(ramp)
    rl.setRenderer(QgsSingleBandPseudoColorRenderer(rl.dataProvider(), 1, sh))


def load(project_gpkg, products=None):
    """Carrega no mapa o que existir. Devolve o nº de camadas."""
    products = products or PR.existing(project_gpkg)
    prj = QgsProject.instance()
    root = prj.layerTreeRoot()
    old = root.findGroup(GROUP)
    if old is not None:
        for lt in old.findLayers():
            prj.removeMapLayer(lt.layerId())
        root.removeChildNode(old)
    group = root.addGroup(GROUP)
    n = 0
    for key, visible in ORDER:
        path = products.get(key)
        if not path:
            continue
        name = tr_("Lineamentos magnéticos (tilt = 0)") if key == "lineamentos" else PR.LABELS.get(key, key)
        if key == "lineamentos":
            lyr = QgsVectorLayer(f"{path}|layername=lineamentos_mag", name, "ogr")
            if not lyr.isValid():
                continue
            lyr.setRenderer(lyr.renderer().clone())
            lyr.renderer().setSymbol(QgsLineSymbol.createSimple({"color": "20,20,20", "width": "0.35"}))
        else:
            lyr = QgsRasterLayer(path, name)
            if not lyr.isValid():
                continue
            if key == "ternario":
                ren = QgsMultiBandColorRenderer(lyr.dataProvider(), 1, 2, 3)
                lyr.setRenderer(ren)
            else:
                _pseudo(lyr, key)
        prj.addMapLayer(lyr, False)
        node = group.addLayer(lyr)
        node.setItemVisibilityChecked(visible)
        node.setExpanded(False)
        n += 1
    group.setExpanded(True)
    return n


def run(parent, project_gpkg):
    dlg = QProgressDialog("Preparando…", None, 0, 0, parent)
    dlg.setWindowTitle(tr_("Produtos aerogeofísicos"))
    dlg.setMinimumDuration(0)

    def say(m):
        dlg.setLabelText(m)
        QApplication.processEvents()
    try:
        out, notes = PR.build(project_gpkg, schema.project_epsg(project_gpkg), say=say)
    except Exception as e:  # noqa: BLE001 – dado incompleto, disco: mostra e segue
        dlg.close()
        QMessageBox.warning(parent, tr_("Produtos aerogeofísicos"), tr_("Não foi possível gerar: {0}").format(e))
        return None
    dlg.close()
    n = load(project_gpkg, out)
    QMessageBox.information(
        parent, tr_("Produtos aerogeofísicos"),
        tr_("{0} camada(s) no grupo “{1}”.\nPasta: {2}\n").format(n, GROUP, PR.out_dir(project_gpkg))
        + ("\n".join(notes) + "\n" if notes else "")
        + tr_("\nO potencial (Data Intelligence) e o ranking passam a usar o potássio anômalo (Kd) e a densidade de "
          "lineamentos magnéticos como evidência. Rode a análise de novo para atualizar."))
    return out


def has_products(project_gpkg):
    return bool(project_gpkg) and os.path.isdir(PR.out_dir(project_gpkg))
