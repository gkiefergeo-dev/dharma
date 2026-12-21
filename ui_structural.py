# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Mapping · Structural: estereogramas, rosetas, atitude média, eixo β e símbolos de atitude no mapa."""
from .core.i18n import tr_
import datetime
import os

from qgis.core import (
    QgsMarkerSymbol, QgsPalLayerSettings, QgsProject, QgsProperty, QgsRuleBasedRenderer, QgsSymbolLayer,
    QgsTextBufferSettings, QgsTextFormat, QgsVectorLayer, QgsVectorLayerSimpleLabeling,
)
from qgis.PyQt.QtCore import QByteArray, Qt
from qgis.PyQt.QtWidgets import (
    QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QVBoxLayout,
)

from . import ui_theme as T
from .core import structural as S
from .ui_about import CREDIT, metadata_value
from .ui_field import FieldBase

TITLE = "DHARMA"
GROUP = "DHARMA – Estrutural"


class StructuralBox(FieldBase):
    def __init__(self, dock):
        super().__init__(dock)
        lay = QVBoxLayout(self)
        lay.addWidget(T.hint(
            tr_("Trata as medidas estruturais do Mapping: estereograma de Schmidt (hemisfério inferior) com polos, "
            "grandes círculos e densidade de Kamb, roseta, atitude média, eixo construído β/π (dobra cilíndrica) e "
            "parâmetros de Woodcock. Planos em azimute do mergulho/mergulho.")))
        lay.addWidget(self.banner())
        g = QGroupBox(tr_("Seleção"))
        f = QFormLayout(g)
        self.cbKind = QComboBox()
        for k, lab in S.KINDS:
            self.cbKind.addItem(lab, k)
        self.cbKind.currentIndexChanged.connect(self.preview)
        f.addRow("Medidas", self.cbKind)
        self.lstTypes = QListWidget()
        self.lstTypes.setMaximumHeight(130)
        self.lstTypes.itemChanged.connect(self.preview)
        f.addRow(tr_("Tipos de estrutura"), self.lstTypes)
        self.cbUnit = QComboBox()
        self.cbUnit.currentIndexChanged.connect(self.preview)
        f.addRow(tr_("Unidade / formação"), self.cbUnit)
        lay.addWidget(g)
        self.svg = None
        try:
            from qgis.PyQt.QtSvg import QSvgWidget
            self.svg = QSvgWidget()
            self.svg.setFixedSize(330, 357)
            row = QHBoxLayout()
            row.addStretch(1)
            row.addWidget(self.svg)
            row.addStretch(1)
            lay.addLayout(row)
        except ImportError:   # QtSvg ausente: só o relatório
            pass
        self.lbl = T.hint("")
        lay.addWidget(self.lbl)
        row = QHBoxLayout()
        b = T.style_button(QPushButton(tr_("Relatório estrutural (HTML)")), "mActionFileSave.svg", "primary", min_h=34)
        b.clicked.connect(self.report)
        row.addWidget(b)
        b = T.style_button(QPushButton(tr_("Símbolos de atitude no mapa")), "mActionRotatePointSymbols.svg", min_h=34)
        b.clicked.connect(self.map_symbols)
        row.addWidget(b)
        lay.addLayout(row)
        lay.addStretch(1)

    def on_db(self):
        self.update_banner()
        self.lstTypes.blockSignals(True)
        self.lstTypes.clear()
        self.cbUnit.blockSignals(True)
        self.cbUnit.clear()
        self.cbUnit.addItem(tr_("Todas"), None)
        if self.gpkg and os.path.exists(self.gpkg):
            for t, n in S.types_available(self.gpkg):
                it = QListWidgetItem(f"{t}  ({n})")
                it.setData(Qt.ItemDataRole.UserRole, t)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked)
                self.lstTypes.addItem(it)
            from .core import fieldwork as F
            for (u,) in F.query(self.gpkg, "SELECT DISTINCT unit FROM map_points WHERE unit IS NOT NULL AND unit <> '' "
                                           "ORDER BY unit"):
                self.cbUnit.addItem(u, u)
        self.lstTypes.blockSignals(False)
        self.cbUnit.blockSignals(False)
        self.preview()

    def _types(self):
        return [self.lstTypes.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.lstTypes.count())
                if self.lstTypes.item(i).checkState() == Qt.CheckState.Checked]

    def _rows(self):
        if not self.gpkg or not os.path.exists(self.gpkg):
            return []
        return S.read(self.gpkg, self.cbKind.currentData(), self._types() or None, self.cbUnit.currentData())

    def preview(self, *_a):
        rows = self._rows()
        kind = self.cbKind.currentData()
        if len(rows) < 3:
            self.lbl.setText(tr_("{0} medida(s) – são necessárias pelo menos 3.").format(len(rows)))
            if self.svg is not None:
                self.svg.load(QByteArray(S.stereonet_svg([], [], "", 330).encode()))
            return
        if kind == "planes":
            a = S.analyze_planes(rows)
            t = a["tensor"]
            extra_p = [(*a["mean_plane"], "#d7191c", tr_("médio"))]
            extra_l = [(*a["beta"], "#1a9641", "β")] if t["K"] < 1 else []
            svg = S.stereonet_svg([], a["poles"], "Polos – Kamb", 330, circles=False, extra_planes=extra_p,
                                  extra_lines=extra_l)
            txt = (tr_("<b>{0}</b> planos · plano médio <b>{1:03.0f}/{2:02.0f}</b> · eixo β <b>{3}</b> · K {4:.2f}, C {5:.2f}: {6}.").format(t['n'], a['mean_plane'][0], a['mean_plane'][1], S._fmt_line(a['beta']), t['K'], t['C'], S.describe_fabric(t)))
        else:
            lines = [(r["a"], r["b"]) for r in rows]
            t = S.orientation_tensor(lines)
            svg = S.stereonet_svg([], lines, tr_("Lineações – Kamb"), 330, circles=False,
                                  extra_lines=[(*t["v1"], "#d7191c", tr_("média"))])
            txt = tr_("<b>{0}</b> lineações · média <b>{1}</b> · {2}.").format(t['n'], S._fmt_line(t['v1']), S.describe_fabric(t))
        self.lbl.setText(txt)
        if self.svg is not None:
            self.svg.load(QByteArray(svg.encode()))

    def report(self):
        if not self.need_db():
            return
        types = self._types()
        unit = self.cbUnit.currentData()
        sections = []
        kinds = [self.cbKind.currentData()]
        for kind in kinds:
            allrows = S.read(self.gpkg, kind, types or None, unit)
            groups = {}
            for r in allrows:
                groups.setdefault(r["type"], []).append(r)
            if len(groups) > 1 and len(allrows) >= 3:
                sec, _ = S.report_section(tr_("Todas as medidas selecionadas"), allrows, kind)
                sections.append(sec)
            for t, rows in sorted(groups.items(), key=lambda kv: -len(kv[1])):
                if len(rows) >= 3:
                    sec, _ = S.report_section(t, rows, kind)
                    sections.append(sec)
        if not sections:
            QMessageBox.warning(self, TITLE, tr_("Pelo menos 3 medidas por tipo são necessárias."))
            return
        path, _ = QFileDialog.getSaveFileName(self, tr_("Salvar relatório estrutural"), os.path.join(
            os.path.dirname(self.gpkg), "dharma_estrutural.html"), "HTML (*.html)")
        if not path:
            return
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(S.page(tr_("Análise estrutural"), f"{os.path.basename(self.gpkg)} · "
                            f"{'unidade ' + unit + ' · ' if unit else ''}{datetime.datetime.now():%d/%m/%Y %H:%M}",
                            sections, tr_("Gerado pelo plugin DHARMA v{0} para QGIS · {1}.").format(metadata_value('version'), CREDIT)))
        QMessageBox.information(self, TITLE, tr_("Relatório salvo em:\n{0}").format(path))

    def map_symbols(self):
        """Camada dos pontos do Mapping com símbolo de atitude (direção + mergulho) e lineação."""
        if not self.need_db():
            return
        prj = QgsProject.instance()
        for lyr in list(prj.mapLayers().values()):
            if lyr.name() == "Atitudes estruturais":
                prj.removeMapLayer(lyr.id())
        lyr = QgsVectorLayer(f"{self.gpkg}|layername=map_points", "Atitudes estruturais", "ogr")
        if not lyr.isValid():
            return
        root = QgsRuleBasedRenderer.Rule(None)

        def strike_symbol(color):
            sym = QgsMarkerSymbol.createSimple({"name": "line", "color": color, "outline_color": color,
                                                "outline_width": "0.5", "size": "5"})
            sym.symbolLayer(0).setDataDefinedProperty(QgsSymbolLayer.PropertyAngle if hasattr(
                QgsSymbolLayer, "PropertyAngle") else QgsSymbolLayer.Property.Angle,
                QgsProperty.fromExpression('"dip_dir" - 90'))
            tsym = QgsMarkerSymbol.createSimple({"name": "line", "color": color, "outline_color": color,
                                                 "outline_width": "0.5", "size": "1.8", "offset": "0,-0.9"})
            tick = tsym.symbolLayer(0).clone()
            tick.setDataDefinedProperty(QgsSymbolLayer.PropertyAngle if hasattr(QgsSymbolLayer, "PropertyAngle")
                                        else QgsSymbolLayer.Property.Angle, QgsProperty.fromExpression('"dip_dir"'))
            sym.appendSymbolLayer(tick)
            return sym
        prev = []
        for label, expr, color in (("Acamamento (S0)", "\"structure_type\" LIKE 'S0%'", "30,90,160"),
                                   (tr_("Foliação / xistosidade"), "\"structure_type\" LIKE 'S%'", "120,40,140"),
                                   (tr_("Fraturas, juntas, veios e diques"), "\"structure_type\" IN ('fratura','junta','veio','dique')", "200,90,20"),
                                   (tr_("Falhas e zonas de cisalhamento"), tr_("\"structure_type\" IN ('falha','zona de cisalhamento')"), "200,20,20"),
                                   ("Outros planos", "TRUE", "60,60,60")):
            excl = "".join(f" AND NOT coalesce({e}, FALSE)" for e in prev)
            r = QgsRuleBasedRenderer.Rule(strike_symbol(color), filterExp=f"\"dip\" IS NOT NULL AND ({expr}){excl}",
                                          label=label)
            root.appendChild(r)
            prev.append(expr)
        lin = QgsMarkerSymbol.createSimple({"name": "arrowhead", "color": "0,120,60", "outline_color": "0,120,60",
                                            "outline_width": "0.6", "size": "3"})
        lin.symbolLayer(0).setDataDefinedProperty(QgsSymbolLayer.PropertyAngle if hasattr(QgsSymbolLayer, "PropertyAngle")
                                                  else QgsSymbolLayer.Property.Angle,
                                                  QgsProperty.fromExpression('"lin_trend" - 90'))
        root.appendChild(QgsRuleBasedRenderer.Rule(lin, filterExp="\"lin_trend\" IS NOT NULL", label=tr_("Lineação (rumo)")))
        lyr.setRenderer(QgsRuleBasedRenderer(root))
        s = QgsPalLayerSettings()
        s.fieldName = "coalesce(format_number(\"dip\",0),'') || if(\"lin_plunge\" IS NOT NULL, ' → ' || format_number(\"lin_plunge\",0), '')"
        s.isExpression = True
        fmt = QgsTextFormat()
        fmt.setSize(7)
        buf = QgsTextBufferSettings()
        buf.setEnabled(True)
        buf.setSize(0.7)
        fmt.setBuffer(buf)
        s.setFormat(fmt)
        lyr.setLabeling(QgsVectorLayerSimpleLabeling(s))
        lyr.setLabelsEnabled(True)
        prj.addMapLayer(lyr, False)
        g = prj.layerTreeRoot().findGroup(GROUP) or prj.layerTreeRoot().insertGroup(0, GROUP)
        g.insertLayer(0, lyr)
        self.lbl.setText(self.lbl.text() + tr_("<br>Camada <b>Atitudes estruturais</b> no mapa (traço = direção, "
                         "tique = sentido do mergulho, número = mergulho)."))
