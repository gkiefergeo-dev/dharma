# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Aba Cross Sections e visualizador de seção (interpretação e exportação 3D)."""
from .core.i18n import tr_
import datetime
import hashlib
import os

from osgeo import ogr
from qgis.core import (
    QgsCategorizedSymbolRenderer, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature,
    QgsFillSymbol, QgsGeometry, QgsLineSymbol, QgsMapLayerProxyModel,
    QgsMarkerSymbol, QgsPalLayerSettings, QgsPointXY, QgsProject, QgsRectangle, QgsRendererCategory,
    QgsRuleBasedLabeling, QgsRuleBasedRenderer, QgsTextBufferSettings, QgsTextFormat,
    QgsSettings, QgsVectorLayer, QgsVectorLayerSimpleLabeling, QgsWkbTypes,
)
from qgis.gui import QgsLayerTreeView, QgsMapCanvas, QgsMapLayerComboBox, QgsMapTool, QgsMapToolPan, QgsRubberBand
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDockWidget, QDoubleSpinBox, QFileDialog, QFormLayout,
    QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
    QSpinBox, QSplitter, QStackedWidget, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from . import styles
from . import ui_theme as T
from .core import catalog
from .core import sections as S
from .ui_bases import bases_folder
import logging
_LOG = logging.getLogger("dharma")

TITLE = "DHARMA"
METHODS = [("draw", tr_("Desenhar no mapa")), ("layer", tr_("Importar de camada ou arquivo de linhas")),
           ("point", tr_("Ponto central + azimute + comprimento")), ("hole", tr_("Pelo furo (azimute do furo)"))]
ROCK_RGB = {"itabirit": (140, 30, 30), "hematit": (110, 20, 30), "bif": (140, 30, 30), "jaspil": (150, 40, 40),
            "filit": (120, 140, 110), "xist": (90, 150, 90), "quartzit": (235, 215, 120), "granit": (240, 150, 170),
            "gnaiss": (210, 120, 150), "saprol": (240, 170, 90), "laterit": (150, 80, 40), "canga": (130, 70, 40),
            "solo": (200, 160, 110), "colúvi": (190, 160, 120), "aluvi": (230, 220, 160), "basalt": (60, 80, 60),
            "gabro": (40, 90, 60), "dolomit": (120, 180, 220), "mármore": (150, 200, 230), "calcári": (130, 190, 230),
            "pegmat": (250, 120, 200), "veio": (250, 250, 250), "anfibol": (40, 110, 70), "metabas": (70, 120, 80),
            "grafit": (60, 60, 60), "diabás": (50, 70, 50), "carbonat": (100, 160, 220)}
INTERP_STYLE = {"contato": ("0,0,0", "0.6", "solid"), "falha": ("200,0,0", "0.8", "dash"),
                "corpo mineralizado": ("180,0,120", "0.7", "solid"),
                "topo da rocha fresca": ("0,90,200", "0.6", "dash"),
                "base do intemperismo": ("0,150,220", "0.5", "dot"),
                "veio / zona de cisalhamento": ("230,120,0", "0.6", "dash dot"), "dique": ("60,60,60", "0.7", "solid"),
                "outro": ("120,120,120", "0.5", "solid")}


# campos do intervalo de litologia que podem colorir o traço do furo (seções e 3D)
LITHO_FIELDS = [("group", tr_("Grupo litológico")), ("rock", "Litologia (rocha)"), ("unit", tr_("Unidade geológica")),
                ("alteration", tr_("Alteração")), ("mineralization", tr_("Mineralização"))]


def litho_renderer(lyr, gpkg, mode="group"):
    """Renderizador dos intervalos de litologia: por grupo litológico (expressão rock → grupo) ou pelo campo
    escolhido (rocha, unidade, alteração, mineralização)."""
    if mode in ("unit", "alteration", "mineralization"):
        names = lyr.fields().names()
        if mode in names:
            vals = sorted({str(f[mode]) for f in lyr.getFeatures() if f[mode] not in (None, "")})
            cats = []
            for v in vals:
                sym = QgsLineSymbol.createSimple({"line_color": "%d,%d,%d" % rock_rgb(v), "line_width": "2.6",
                                                  "capstyle": "flat"})
                cats.append(QgsRendererCategory(v, sym, v))
            sym = QgsLineSymbol.createSimple({"line_color": "190,190,190", "line_width": "2.0", "capstyle": "flat"})
            cats.append(QgsRendererCategory(None, sym, tr_("(sem informação)")))
            return QgsCategorizedSymbolRenderer(mode, cats)
        mode = "rock"
    rocks_ = sorted({f["rock"] or "" for f in lyr.getFeatures()})
    if mode == "group" and gpkg:
        from .core import lithgroups as LG
        try:
            mp = LG.load(gpkg)
        except Exception:  # noqa: BLE001 – banco antigo: usa a sugestão
            mp = {}
        groups = {}
        for r in rocks_:
            g, c = LG.group_of(mp, r) if r else (LG.NO_GROUP, LG.NO_GROUP_RGB)
            groups.setdefault(g, [c, []])[1].append(r)
        if len(groups) >= 1:
            whens = " ".join("WHEN \"rock\" IN ({}) THEN '{}'".format(
                ", ".join("'" + r.replace("'", "''") + "'" for r in rs), g.replace("'", "''"))
                for g, (_c, rs) in groups.items() if rs)
            expr = f"CASE {whens} ELSE '{LG.NO_GROUP}' END"
            cats = []
            for g, (c, rs) in sorted(groups.items(), key=lambda kv: kv[0] == LG.NO_GROUP):
                sym = QgsLineSymbol.createSimple({"line_color": QColor(c).name(), "line_width": "2.6",
                                                  "capstyle": "flat"})
                cats.append(QgsRendererCategory(g, sym, f"{g} ({', '.join(x or '—' for x in rs[:4])}"
                                                + ("…" if len(rs) > 4 else "") + ")"))
            return QgsCategorizedSymbolRenderer(expr, cats)
    cats = []
    for rock in rocks_:
        sym = QgsLineSymbol.createSimple({"line_color": "%d,%d,%d" % rock_rgb(rock), "line_width": "2.6",
                                          "capstyle": "flat"})
        cats.append(QgsRendererCategory(rock, sym, rock or tr_("(sem litologia)")))
    return QgsCategorizedSymbolRenderer("rock", cats)


def rock_rgb(name):
    n = (name or "").lower()
    for k, rgb in ROCK_RGB.items():
        if k in n:
            return rgb
    d = hashlib.sha256(n.encode()).digest()  # só varia a cor
    return 80 + d[0] % 150, 80 + d[1] % 150, 80 + d[2] % 150


GRADE_RAMPS = (["49,130,189", "116,196,118", "255,237,111", "253,141,60", "215,25,28"],    # teor 1 (direita)
               ["222,214,235", "188,170,214", "150,120,190", "117,75,160", "74,20,134"])     # teor 2 (esquerda)


def assay_renderer(lyr, el2=""):
    """Barras de teor: classes por percentil (P50, P75, P90, P97) de cada elemento, com paleta própria para o
    2º elemento (barras do lado esquerdo do traço)."""
    by = {}
    for f in lyr.getFeatures():
        if f["grade"] is not None:
            by.setdefault(f["element"] or "", []).append(f["grade"])
    root = QgsRuleBasedRenderer.Rule(None)
    for el in sorted(by, key=lambda e: (e == el2, e)):
        vals = sorted(by[el])
        qs = [vals[int((len(vals) - 1) * q)] for q in (0, .5, .75, .9, .97, 1.0)]
        cols = GRADE_RAMPS[1 if el and el == el2 else 0]
        side = " (esquerda)" if el and el == el2 else ""
        grp = QgsRuleBasedRenderer.Rule(None, 0, 0, "\"element\" = '" + el.replace("'", "''") + "'",
                                        tr_("Teor de {0}{1}").format(el or '?', side))
        for i in range(5):
            lo, hi = qs[i], qs[i + 1]
            sym = QgsFillSymbol.createSimple({"color": cols[i], "outline_color": "90,90,90", "outline_width": "0.05"})
            flt = f"\"grade\" >= {lo!r}" + (f" AND \"grade\" < {hi!r}" if i < 4 else "")
            grp.appendChild(QgsRuleBasedRenderer.Rule(sym, 0, 0, flt, f"{lo:.3g} – {hi:.3g}"))
        root.appendChild(grp)
    return QgsRuleBasedRenderer(root)


def _enum(cls, scoped, name):
    """Enum compatível com Qt5/Qt6 e versões do QGIS."""
    try:
        return getattr(getattr(cls, scoped), name)
    except AttributeError:
        return getattr(cls, name)


def _text(size=8.0, rgb=(30, 30, 30), bold=False, buffer=True):
    fmt = QgsTextFormat()
    fmt.setSize(size)
    fmt.setColor(QColor(*rgb))
    if bold:
        f = fmt.font()
        f.setBold(True)
        fmt.setFont(f)
    if buffer:
        b = QgsTextBufferSettings()
        b.setEnabled(True)
        b.setSize(0.8)
        b.setColor(QColor(255, 255, 255))
        fmt.setBuffer(b)
    return fmt


def _label_rule(expr_field, flt, quad, size=8.0, bold=False, rgb=(30, 30, 30), is_expr=False):
    pal = QgsPalLayerSettings()
    pal.fieldName = expr_field
    pal.isExpression = is_expr
    pal.setFormat(_text(size, rgb, bold))
    try:
        from qgis.core import Qgis
        pal.placement = Qgis.LabelPlacement.OverPoint
        pal.quadOffset = getattr(Qgis.LabelQuadrantPosition, quad)
    except AttributeError:
        pal.placement = QgsPalLayerSettings.OverPoint
        pal.quadOffset = getattr(QgsPalLayerSettings, f"Quadrant{quad}")
    pal.dist = 1.0
    pal.displayAll = True          # moldura e títulos nunca somem por colisão
    rule = QgsRuleBasedLabeling.Rule(pal)
    rule.setFilterExpression(flt)
    return rule


# ----------------------------------------------------------------------
# Ferramentas de mapa
# ----------------------------------------------------------------------
class PolylineTool(QgsMapTool):
    """Cliques adicionam vértices; botão direito ou duplo clique termina; Backspace desfaz; Esc cancela.
    Com snap_points, o cursor gruda no vértice mais próximo (contatos dos furos, interpretações)."""
    finished = pyqtSignal(list)

    def __init__(self, canvas, polygon=False, rgb=(15, 155, 189), snap_points=None):
        super().__init__(canvas)
        self.canvas_ = canvas
        self.polygon = polygon
        self.points = []
        self.snap_points = snap_points or []
        gt = QgsWkbTypes.GeometryType.PolygonGeometry if polygon else QgsWkbTypes.GeometryType.LineGeometry \
            if hasattr(QgsWkbTypes, "GeometryType") else (QgsWkbTypes.PolygonGeometry if polygon else QgsWkbTypes.LineGeometry)
        self.rb = QgsRubberBand(canvas, gt)
        self.rb.setColor(QColor(*rgb, 200))
        self.rb.setFillColor(QColor(*rgb, 50))
        self.rb.setWidth(2)
        self.snap_rb = QgsRubberBand(canvas, QgsWkbTypes.GeometryType.PointGeometry
                                     if hasattr(QgsWkbTypes, "GeometryType") else QgsWkbTypes.PointGeometry)
        self.snap_rb.setColor(QColor(255, 0, 200))
        self.snap_rb.setWidth(3)
        self.snap_rb.setIconSize(10)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def _snap(self, pt):
        if not self.snap_points:
            return pt, False
        tol = self.canvas_.mapUnitsPerPixel() * 12
        best, bd = None, tol
        for x, y in self.snap_points:
            d = ((x - pt.x()) ** 2 + (y - pt.y()) ** 2) ** 0.5
            if d < bd:
                best, bd = (x, y), d
        return (QgsPointXY(*best), True) if best else (pt, False)

    def _redraw(self, extra=None):
        pts = self.points + ([extra] if extra is not None else [])
        gtype = QgsWkbTypes.GeometryType.PolygonGeometry if self.polygon else QgsWkbTypes.GeometryType.LineGeometry \
            if hasattr(QgsWkbTypes, "GeometryType") else None
        if gtype is None:
            gtype = QgsWkbTypes.PolygonGeometry if self.polygon else QgsWkbTypes.LineGeometry
        self.rb.reset(gtype)
        for p in pts:
            self.rb.addPoint(p, False)
        self.rb.show()
        self.rb.updatePosition()
        self.canvas_.refresh()

    def canvasMoveEvent(self, e):
        p, snapped = self._snap(self.toMapCoordinates(e.pos()))
        self.snap_rb.reset(QgsWkbTypes.GeometryType.PointGeometry if hasattr(QgsWkbTypes, "GeometryType")
                           else QgsWkbTypes.PointGeometry)
        if snapped:
            self.snap_rb.addPoint(p)
        if self.points:
            self._redraw(p)

    def canvasReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.RightButton:
            self._finish()
            return
        p, _ = self._snap(self.toMapCoordinates(e.pos()))
        self.points.append(p)
        self._redraw()

    def canvasDoubleClickEvent(self, e):
        self._finish()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.points = []
            self._redraw()
        elif e.key() == Qt.Key.Key_Backspace and self.points:
            self.points.pop()
            self._redraw()
        elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._finish()

    def _finish(self):
        # duplo clique gera dois cliques iguais no fim: remove duplicados seguidos
        pts = []
        for p in self.points:
            if not pts or (abs(p.x() - pts[-1].x()) > 1e-6 or abs(p.y() - pts[-1].y()) > 1e-6):
                pts.append(p)
        need = 3 if self.polygon else 2
        self.points = []
        self._redraw()
        if len(pts) >= need:
            self.finished.emit([(p.x(), p.y()) for p in pts])

    def deactivate(self):
        self.rb.reset()
        self.snap_rb.reset()
        super().deactivate()


class PickTool(QgsMapTool):
    picked = pyqtSignal(float, float)

    def __init__(self, canvas):
        super().__init__(canvas)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def canvasReleaseEvent(self, e):
        p = self.toMapCoordinates(e.pos())
        self.picked.emit(p.x(), p.y())


# ----------------------------------------------------------------------
# Visualizador de seção
# ----------------------------------------------------------------------
class SectionViewer(QDockWidget):
    """Janela da seção: dados projetados, ferramentas de interpretação e navegação entre seções."""

    def __init__(self, tab):
        super().__init__(tr_("DHARMA – Seção"))
        self.setObjectName("DharmaSectionViewer")
        self.tab = tab
        self.iface = tab.iface
        self.gpkg = None
        self.sid = None
        self.layers = {}
        self.selected = None
        self.undo = []
        root = QWidget()
        lay = QVBoxLayout(root)
        lay.setContentsMargins(4, 4, 4, 4)
        bar = QHBoxLayout()
        self.cbSec = QComboBox()
        self.cbSec.setMinimumWidth(140)
        self.cbSec.currentIndexChanged.connect(self._sec_changed)
        bprev = T.style_button(QToolButton(), "mActionArrowLeft.svg", tooltip=tr_("Seção anterior"))
        bnext = T.style_button(QToolButton(), "mActionArrowRight.svg", tooltip=tr_("Próxima seção"))
        bprev.clicked.connect(lambda: self.cbSec.setCurrentIndex(max(0, self.cbSec.currentIndex() - 1)))
        bnext.clicked.connect(lambda: self.cbSec.setCurrentIndex(min(self.cbSec.count() - 1,
                                                                     self.cbSec.currentIndex() + 1)))
        bar.addWidget(bprev)
        bar.addWidget(self.cbSec)
        bar.addWidget(bnext)
        bar.addSpacing(10)
        self.tools = {}
        for key, text, ic, tip in (
                ("pan", "Mover", "mActionPan.svg", tr_("Arrastar / roda do mouse para zoom")),
                ("contato", "Contato", "mActionCaptureLine.svg", tr_("Traçar contato (clique; botão direito termina)")),
                ("falha", "Falha", "mActionCaptureLine.svg", tr_("Traçar falha")),
                ("corpo", "Corpo", "mActionCapturePolygon.svg", tr_("Traçar corpo mineralizado / unidade (polígono)")),
                ("linha", "Outra", "mActionCaptureLine.svg", tr_("Traçar linha do tipo escolhido ao lado")),
                ("select", "Selecionar", "mActionSelectRectangle.svg", tr_("Clicar numa interpretação para selecionar"))):
            b = T.style_button(QToolButton(), ic, tooltip=tip)
            b.setText(text)
            b.setCheckable(True)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            b.clicked.connect(lambda _=False, k=key: self.set_tool(k))
            self.tools[key] = b
            bar.addWidget(b)
        self.cbKind = QComboBox()
        self.cbKind.addItems(S.INTERP_KINDS)
        self.cbKind.setToolTip(tr_("Tipo para a ferramenta 'Outra'"))
        bar.addWidget(self.cbKind)
        bar.addWidget(QLabel("Unidade"))
        self.cbUnit = QComboBox()
        self.cbUnit.setEditable(True)
        self.cbUnit.setMinimumWidth(110)
        self.cbUnit.setToolTip(tr_("Unidade / litologia gravada na interpretação"))
        bar.addWidget(self.cbUnit)
        self.ckSnap = QCheckBox("Atrair aos contatos")
        self.ckSnap.setChecked(True)
        self.ckSnap.setToolTip(tr_("O cursor gruda nos contatos dos furos e nos vértices já traçados"))
        bar.addWidget(self.ckSnap)
        for text, ic, fn, tip in (("", "mActionDeleteSelected.svg", self.delete_selected, "Excluir a selecionada"),
                                  ("", "mActionUndo.svg", self.undo_last, tr_("Desfazer a última interpretação")),
                                  ("", "mActionZoomFullExtent.svg", self.zoom_full, tr_("Ver a seção inteira")),
                                  ("", "mActionSaveMapAsImage.svg", self.save_image, tr_("Salvar imagem da tela (PNG)")),
                                  ("PDF/JPG", "mActionSaveAsPDF.svg", self.export_layout,
                                   tr_("Exportar a prancha da seção em escala (PDF e JPG), com legenda e escala"))):
            b = T.style_button(QToolButton(), ic, tooltip=tip)
            if text:
                b.setText(text)
                b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            b.clicked.connect(fn)
            bar.addWidget(b)
        bar.addStretch(1)
        lay.addLayout(bar)
        # furos: campo da litologia e elemento dos teores (litologia de um lado do traço, teores do outro)
        bar2 = QHBoxLayout()
        bar2.addWidget(QLabel(tr_("Furo · litologia por")))
        self.cbField = QComboBox()
        for key, lab in LITHO_FIELDS:
            self.cbField.addItem(lab, key)
        self.cbField.setToolTip(tr_("Campo do intervalo de litologia que colore o traço do furo"))
        self.cbField.currentIndexChanged.connect(self._field_changed)
        bar2.addWidget(self.cbField)
        bar2.addSpacing(8)
        bar2.addWidget(QLabel("teor"))
        self.cbGrade = QComboBox()
        self.cbGrade.setToolTip(tr_("Elemento das barras de teor ao lado do traço (refaz esta seção)"))
        self.cbGrade.activated.connect(self._grade_changed)
        bar2.addWidget(self.cbGrade)
        bar2.addWidget(QLabel(tr_("teor 2 (esquerda)")))
        self.cbGrade2 = QComboBox()
        self.cbGrade2.setToolTip(tr_("Segundo elemento, em barras do outro lado do traço (refaz esta seção)"))
        self.cbGrade2.activated.connect(self._grade_changed)
        bar2.addWidget(self.cbGrade2)
        bar2.addWidget(QLabel("barras"))
        self.spBarW = QSpinBox()
        self.spBarW.setRange(1, 15)
        self.spBarW.setSuffix(" %")
        self.spBarW.setToolTip(tr_("Largura máxima das barras, em % do comprimento da seção (refaz esta seção)"))
        self.spBarW.setValue(int(getattr(self.tab, "bar_pct", 3)))
        self.spBarW.editingFinished.connect(self._grade_changed)
        bar2.addWidget(self.spBarW)
        self.ckLabels = QCheckBox("valores")
        self.ckLabels.setChecked(True)
        self.ckLabels.setToolTip(tr_("Escrever o teor de cada intervalo na ponta da barra"))
        self.ckLabels.toggled.connect(self._grade_labels)
        bar2.addWidget(self.ckLabels)
        bar2.addSpacing(8)
        self.ckLegend = QCheckBox("Legenda")
        self.ckLegend.setChecked(True)
        bar2.addWidget(self.ckLegend)
        bar2.addStretch(1)
        lay.addLayout(bar2)
        self.canvas = QgsMapCanvas()
        self.canvas.setCanvasColor(QColor(255, 255, 255))
        self.canvas.enableAntiAliasing(True)
        self.canvas.xyCoordinates.connect(self._coords)
        from qgis.core import QgsLayerTree, QgsLayerTreeModel
        self.legend_root = QgsLayerTree()
        self.legend_model = QgsLayerTreeModel(self.legend_root)
        self.legend = QgsLayerTreeView()
        self.legend.setModel(self.legend_model)
        self.legend.setMinimumWidth(170)
        self.legend.setHeaderHidden(True)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.canvas)
        split.addWidget(self.legend)
        split.setStretchFactor(0, 1)
        split.setSizes([900, 230])
        self.ckLegend.toggled.connect(self.legend.setVisible)
        lay.addWidget(split, 1)
        self.lblStatus = T.hint("")
        lay.addWidget(self.lblStatus)
        self.setWidget(root)
        self._pan = QgsMapToolPan(self.canvas)
        self._tool = None

    # ---- carga
    def open(self, gpkg, sid):
        self.gpkg = gpkg
        self.cbSec.blockSignals(True)
        self.cbSec.clear()
        for r in S.list_sections(gpkg):
            self.cbSec.addItem(f"{r[0]} – {r[1]}" if r[1] and r[1] != r[0] else r[0], r[0])
        i = self.cbSec.findData(sid)
        self.cbSec.setCurrentIndex(max(i, 0))
        self.cbSec.blockSignals(False)
        units = set(self.tab.picklist_units())
        self.cbUnit.clear()
        self.cbUnit.addItem("")
        self.cbUnit.addItems(sorted(u for u in units if u))
        self.load(self.cbSec.currentData())
        self.show()
        self.raise_()

    def _sec_changed(self):
        sid = self.cbSec.currentData()
        if sid and sid != self.sid:
            self.load(sid)

    def _uri(self, table):
        sid = self.sid.replace("'", "''")
        return f"{self.gpkg}|layername={table}|subset=\"section_id\" = '{sid}'"

    def load(self, sid):
        self.sid = sid
        self.sec = S.load_section(self.gpkg, sid)
        if self.sec is None:
            return
        self.setWindowTitle(tr_("DHARMA – Seção {0}").format(sid))
        prj = QgsProject.instance()
        for lyr in self.layers.values():
            if prj.mapLayer(lyr.id()):
                prj.removeMapLayer(lyr.id())
        self.layers = {}
        order = ["sec_labels", "sec_interp", "sec_collars", "sec_pierce", "sec_mapping", "sec_mapping_dip",
                 "sec_interp_poly", "sec_assays", "sec_litho", "sec_traces", "sec_trenches", "sec_topo",
                 "sec_geology", "sec_grid"]
        for t in order:
            lyr = QgsVectorLayer(self._uri(t), f"{sid} · {t[4:]}", "ogr")
            if not lyr.isValid():
                continue
            self._style(t, lyr)
            prj.addMapLayer(lyr, False)
            self.layers[t] = lyr
        crs = self.layers["sec_grid"].crs() if "sec_grid" in self.layers else QgsCoordinateReferenceSystem()
        self.canvas.setDestinationCrs(crs)
        self.canvas.setLayers([self.layers[t] for t in order if t in self.layers])
        self._sync_controls()
        self._grade_labels(self.ckLabels.isChecked())
        self._fill_legend()
        self._snap_points()
        self.zoom_full()
        r = S.section_row(self.gpkg, sid) or {}
        self.lblStatus.setText(tr_("{0} · {1} furo(s): {2}").format(self.sec.title(), r.get('n_holes') or 0, r.get('holes') or '—'))
        if self._tool is None:
            self.set_tool("pan")

    LEGEND = [("sec_litho", "Litologia"), ("sec_assays", "Teores"), ("sec_interp_poly", "Corpos / unidades"),
              ("sec_interp", tr_("Interpretação")), ("sec_geology", tr_("Geologia de superfície")),
              ("sec_trenches", "Trincheiras"), ("sec_mapping", tr_("Pontos de mapeamento")), ("sec_collars", tr_("Furos")),
              ("sec_topo", "Topografia")]

    def _fill_legend(self):
        self.legend_root.removeAllChildren()
        for t, name in self.LEGEND:
            lyr = self.layers.get(t)
            if lyr is None or not lyr.featureCount():
                continue
            if t == "sec_litho":
                name = dict(LITHO_FIELDS).get(self.cbField.currentData(), name)
            elif t == "sec_assays":
                els = sorted({f["element"] for f in lyr.getFeatures() if f["element"]})
                name = ("Teores (" + " · ".join(els) + ")") if els else name
            node = self.legend_root.addLayer(lyr)
            node.setName(name)
            node.setExpanded(t in ("sec_litho", "sec_assays", "sec_interp_poly", "sec_interp"))

    def _sync_controls(self):
        self.cbField.blockSignals(True)
        i = self.cbField.findData(self.tab.lith_color_mode())
        self.cbField.setCurrentIndex(max(i, 0))
        self.cbField.blockSignals(False)
        self.cbGrade.blockSignals(True)
        self.cbGrade.clear()
        for k in range(self.tab.cbEl.count()):
            self.cbGrade.addItem(self.tab.cbEl.itemText(k), self.tab.cbEl.itemData(k))
        lyr = self.layers.get("sec_assays")
        cur = next((f["element"] for f in lyr.getFeatures() if f["element"]), None) if lyr is not None else None
        j = self.cbGrade.findData(cur) if cur else 0
        self.cbGrade.setCurrentIndex(max(j, 0))
        self.cbGrade.blockSignals(False)
        self.cbGrade2.blockSignals(True)
        self.cbGrade2.clear()
        self.cbGrade2.addItem("—", "")
        for k in range(self.tab.cbEl.count()):
            if self.tab.cbEl.itemData(k):
                self.cbGrade2.addItem(self.tab.cbEl.itemText(k), self.tab.cbEl.itemData(k))
        self.cbGrade2.setCurrentIndex(max(self.cbGrade2.findData(getattr(self.tab, "el2", "") or ""), 0))
        self.cbGrade2.blockSignals(False)

    def _field_changed(self, *_):
        i = self.tab.cbLithColor.findData(self.cbField.currentData())
        if i >= 0 and i != self.tab.cbLithColor.currentIndex():
            self.tab.cbLithColor.setCurrentIndex(i)      # restyle pelo próprio tab
        else:
            lyr = self.layers.get("sec_litho")
            if lyr is not None:
                self._style("sec_litho", lyr)
                lyr.triggerRepaint()
        self._fill_legend()

    def _grade_changed(self, *_):
        el = self.cbGrade.currentData()
        self.tab.cbEl.setCurrentIndex(max(self.tab.cbEl.findData(el), 0))
        self.tab.el2 = self.cbGrade2.currentData() or ""
        self.tab.bar_pct = self.spBarW.value()
        QgsSettings().setValue("DHARMA/sec_el2", self.tab.el2)
        QgsSettings().setValue("DHARMA/sec_bar_pct", self.tab.bar_pct)
        try:
            self.tab.rebuild_section(self.sid)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, TITLE, tr_("Não foi possível refazer a seção: {0}").format(e))
            return
        ext = self.canvas.extent()
        self.load(self.sid)
        self.canvas.setExtent(ext)
        self.canvas.refresh()

    def _grade_labels(self, on):
        lyr = self.layers.get("sec_assays")
        if lyr is None:
            return
        if on:
            el2 = (getattr(self.tab, "el2", "") or "").replace("'", "''")
            ps = QgsPalLayerSettings()
            ps.fieldName = ("CASE WHEN abs(\"grade\") >= 100 THEN format_number(\"grade\", 0) "
                            "WHEN abs(\"grade\") >= 1 THEN format_number(\"grade\", 2) "
                            "ELSE format_number(\"grade\", 3) END")
            ps.isExpression = True
            ps.setFormat(_text(6.5, (40, 40, 40)))
            try:   # rótulo na ponta da barra: à direita (teor 1) ou à esquerda (teor 2)
                ps.placement = _enum(QgsPalLayerSettings, "Placement", "OverPoint")
                ps.geometryGeneratorEnabled = True
                ps.geometryGeneratorType = _enum(QgsWkbTypes, "GeometryType", "PointGeometry")
                ps.geometryGenerator = (
                    f"CASE WHEN \"element\" = '{el2}' THEN make_point(x_min($geometry), y(centroid($geometry))) "
                    "ELSE make_point(x_max($geometry), y(centroid($geometry))) END")
                from qgis.core import QgsProperty, QgsPropertyCollection
                pc = QgsPropertyCollection()
                pc.setProperty(QgsPalLayerSettings.Property.OffsetQuad if hasattr(QgsPalLayerSettings, "Property")
                               else QgsPalLayerSettings.OffsetQuad,
                               QgsProperty.fromExpression(f"CASE WHEN \"element\" = '{el2}' THEN 3 ELSE 5 END"))
                ps.setDataDefinedProperties(pc)
            except Exception:  # noqa: BLE001 # nosec B110 - versões antigas: rótulo no centro da barra
                pass
            lyr.setLabeling(QgsVectorLayerSimpleLabeling(ps))
        lyr.setLabelsEnabled(bool(on))
        lyr.triggerRepaint()

    def _snap_points(self):
        pts = []
        ds = ogr.Open(self.gpkg)
        for t in ("sec_litho", "sec_interp", "sec_interp_poly", "sec_collars", "sec_topo"):
            lyr = ds.GetLayerByName(t)
            if lyr is None:
                continue
            lyr.SetAttributeFilter(f"section_id = '{self.sid.replace(chr(39), chr(39) * 2)}'")
            for f in lyr:
                g = f.GetGeometryRef()
                if g is None:
                    continue
                gt = ogr.GT_Flatten(g.GetGeometryType())
                if gt == ogr.wkbPoint:
                    pts.append((g.GetX(), g.GetY()))
                elif gt == ogr.wkbLineString:
                    n = g.GetPointCount()
                    if t in ("sec_litho",):
                        pts += [g.GetPoint_2D(0), g.GetPoint_2D(n - 1)]       # contatos (topo/base)
                    elif t != "sec_topo":
                        pts += [g.GetPoint_2D(i) for i in range(n)]
                elif gt == ogr.wkbPolygon:
                    r = g.GetGeometryRef(0)
                    pts += [r.GetPoint_2D(i) for i in range(r.GetPointCount())]
        ds = None
        self.snaps = pts

    def zoom_full(self):
        lyr = self.layers.get("sec_grid")
        if lyr is None:
            return
        ext = QgsRectangle(lyr.extent())
        ext.grow(max(ext.width(), ext.height()) * 0.06)
        self.canvas.setExtent(ext)
        self.canvas.refresh()

    def _coords(self, p):
        if not getattr(self, "sec", None):
            return
        x, y, z = self.sec.to_world(p.x(), p.y())
        self.lblStatus.setText(tr_("Distância {0:,.1f} m · Cota {1:,.1f} m · E {2:,.1f} · N {3:,.1f}").format(p.x(), z, x, y)
                               .replace(",", "X").replace(".", ",").replace("X", "."))

    # ---- estilos
    def _style(self, t, lyr):
        if t == "sec_traces":
            lyr.renderer().setSymbol(QgsLineSymbol.createSimple({"line_color": "40,40,40", "line_width": "0.45"}))
        elif t == "sec_litho":
            lyr.setRenderer(litho_renderer(lyr, self.gpkg, getattr(self.tab, "lith_color_mode", lambda: "group")()))
        elif t == "sec_assays":
            lyr.setRenderer(assay_renderer(lyr, getattr(self.tab, "el2", "")))
        elif t == "sec_collars":
            root = QgsRuleBasedRenderer.Rule(None)
            for flt, sym in (("\"kind\" = 'collar'", QgsMarkerSymbol.createSimple(
                    {"name": "triangle", "color": "20,20,20", "size": "2.2", "angle": "180"})),
                             ("\"kind\" = 'eoh'", QgsMarkerSymbol.createSimple(
                                 {"name": "line", "color": "20,20,20", "size": "2.0", "angle": "90"})),
                             ("\"kind\" = 'partial'", QgsMarkerSymbol.createSimple(
                                 {"name": "circle", "color": "255,255,255", "outline_color": "90,90,90",
                                  "size": "1.4"}))):
                root.appendChild(QgsRuleBasedRenderer.Rule(sym, 0, 0, flt))
            lyr.setRenderer(QgsRuleBasedRenderer(root))
            lroot = QgsRuleBasedLabeling.Rule(None)
            lroot.appendChild(_label_rule("label", "\"kind\" = 'collar'", "Above", 8.5, True))
            lroot.appendChild(_label_rule("label", "\"kind\" = 'eoh'", "Below", 7.0, False, (90, 90, 90)))
            lroot.appendChild(_label_rule("label", "\"kind\" = 'partial'", "Above", 7.5, False, (90, 90, 90)))
            lyr.setLabeling(QgsRuleBasedLabeling(lroot))
            lyr.setLabelsEnabled(True)
        elif t == "sec_pierce":
            lyr.renderer().setSymbol(QgsMarkerSymbol.createSimple({"name": "cross2", "color": "220,0,0",
                                                                   "size": "2.6", "outline_width": "0.5"}))
        elif t == "sec_topo":
            lyr.renderer().setSymbol(QgsLineSymbol.createSimple({"line_color": "120,80,40", "line_width": "0.7"}))
        elif t == "sec_geology":
            styles.style_geology(lyr)
        elif t == "sec_mapping":
            lyr.renderer().setSymbol(QgsMarkerSymbol.createSimple({"name": "star", "color": "30,30,30", "size": "2.6"}))
            lroot = QgsRuleBasedLabeling.Rule(None)
            lroot.appendChild(_label_rule("\"point_id\" || coalesce(' ' || round(\"app_dip\") || '°', '')", "",
                                          "AboveRight", 7.5, False, (30, 30, 30), True))
            lyr.setLabeling(QgsRuleBasedLabeling(lroot))
            lyr.setLabelsEnabled(True)
        elif t == "sec_mapping_dip":
            lyr.renderer().setSymbol(QgsLineSymbol.createSimple({"line_color": "30,30,30", "line_width": "0.5"}))
        elif t == "sec_trenches":
            lyr.renderer().setSymbol(QgsLineSymbol.createSimple({"line_color": "230,120,20", "line_width": "1.6",
                                                                 "capstyle": "flat"}))
        elif t == "sec_grid":
            root = QgsRuleBasedRenderer.Rule(None)
            root.appendChild(QgsRuleBasedRenderer.Rule(QgsLineSymbol.createSimple(
                {"line_color": "0,0,0", "line_width": "0.4"}), 0, 0, "\"kind\" = 'frame'"))
            root.appendChild(QgsRuleBasedRenderer.Rule(QgsLineSymbol.createSimple(
                {"line_color": "190,190,190", "line_width": "0.15", "line_style": "dash"}), 0, 0,
                "\"kind\" <> 'frame'"))
            lyr.setRenderer(QgsRuleBasedRenderer(root))
        elif t == "sec_labels":
            sym = QgsMarkerSymbol.createSimple({"name": "circle", "size": "0"})
            sym.setOpacity(0)
            lyr.renderer().setSymbol(sym)
            lroot = QgsRuleBasedLabeling.Rule(None)
            for flt, quad, size, bold in (("\"kind\" = 'elev_l'", "Left", 7.5, False),
                                          ("\"kind\" = 'elev_r'", "Right", 7.5, False),
                                          ("\"kind\" = 'dist'", "Below", 7.5, False),
                                          ("\"kind\" = 'title'", "Above", 9.5, True),
                                          ("\"kind\" in ('start', 'end')", "Above", 8.5, True)):
                lroot.appendChild(_label_rule("label", flt, quad, size, bold))
            lyr.setLabeling(QgsRuleBasedLabeling(lroot))
            lyr.setLabelsEnabled(True)
        elif t in ("sec_interp", "sec_interp_poly"):
            cats = []
            for kind in S.INTERP_KINDS:
                col, w, style = INTERP_STYLE.get(kind, INTERP_STYLE["outro"])
                if t == "sec_interp":
                    sym = QgsLineSymbol.createSimple({"line_color": col, "line_width": w, "line_style": style})
                else:
                    r, g, b = (int(c) for c in col.split(","))
                    sym = QgsFillSymbol.createSimple({"color": f"{r},{g},{b},70", "outline_color": col,
                                                      "outline_width": w})
                cats.append(QgsRendererCategory(kind, sym, kind))
            lyr.setRenderer(QgsCategorizedSymbolRenderer("kind", cats))
            pal = QgsPalLayerSettings()
            pal.fieldName = "coalesce(\"unit\", '')"
            pal.isExpression = True
            pal.setFormat(_text(8, (60, 0, 60), True))
            try:
                from qgis.core import Qgis
                pal.placement = Qgis.LabelPlacement.Line if t == "sec_interp" else Qgis.LabelPlacement.OverPoint
            except AttributeError:
                pal.placement = QgsPalLayerSettings.Line if t == "sec_interp" else QgsPalLayerSettings.OverPoint
            lyr.setLabeling(QgsVectorLayerSimpleLabeling(pal))
            lyr.setLabelsEnabled(True)

    # ---- ferramentas
    def set_tool(self, key):
        for k, b in self.tools.items():
            b.setChecked(k == key)
        if key == "pan":
            self._tool = self._pan
        elif key == "select":
            self._tool = PickTool(self.canvas)
            self._tool.picked.connect(self._select_at)
        else:
            poly = key == "corpo"
            kind = {"contato": "contato", "falha": "falha", "corpo": "corpo mineralizado"}.get(
                key, self.cbKind.currentText())
            rgb = tuple(int(c) for c in INTERP_STYLE.get(kind, INTERP_STYLE["outro"])[0].split(","))
            self._tool = PolylineTool(self.canvas, polygon=poly, rgb=rgb,
                                      snap_points=self.snaps if self.ckSnap.isChecked() else None)
            self._tool.finished.connect(lambda pts, k=key, p=poly: self._add(pts, k, p))
        self.canvas.setMapTool(self._tool)

    def _add(self, pts, key, poly):
        kind = {"contato": "contato", "falha": "falha", "corpo": "corpo mineralizado"}.get(key, self.cbKind.currentText())
        t = "sec_interp_poly" if poly else "sec_interp"
        lyr = self.layers.get(t)
        if lyr is None:
            return
        f = QgsFeature(lyr.fields())
        if poly:
            f.setGeometry(QgsGeometry.fromPolygonXY([[QgsPointXY(x, y) for x, y in pts + [pts[0]]]]))
        else:
            f.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(x, y) for x, y in pts]))
        f["section_id"] = self.sid
        f["kind"] = kind
        f["unit"] = self.cbUnit.currentText().strip()
        ok, added = lyr.dataProvider().addFeatures([f])
        if ok and added:
            self.undo.append((t, added[0].id()))
        lyr.triggerRepaint()
        self._snap_points()
        if isinstance(self._tool, PolylineTool):
            self._tool.snap_points = self.snaps if self.ckSnap.isChecked() else None
        self.tab.refresh_list()

    def _select_at(self, x, y):
        tol = self.canvas.mapUnitsPerPixel() * 8
        p = QgsGeometry.fromPointXY(QgsPointXY(x, y))
        best = None
        for t in ("sec_interp", "sec_interp_poly"):
            lyr = self.layers.get(t)
            if lyr is None:
                continue
            lyr.removeSelection()
            for f in lyr.getFeatures():
                g = f.geometry()
                d = g.distance(p) if t == "sec_interp" else (0 if g.contains(p) else g.distance(p))
                if d <= tol and (best is None or d < best[0]):
                    best = (d, t, f.id(), f["kind"], f["unit"])
        self.selected = None
        if best:
            _, t, fid, kind, unit = best
            self.layers[t].selectByIds([fid])
            self.selected = (t, fid)
            self.lblStatus.setText(tr_("Selecionado: {0}{1} (Excluir para apagar)").format(kind, ' – ' + unit if unit else ''))
        self.canvas.refresh()

    def delete_selected(self):
        if not self.selected:
            QMessageBox.information(self, TITLE, tr_("Use a ferramenta Selecionar e clique numa interpretação."))
            return
        t, fid = self.selected
        if QMessageBox.question(self, TITLE, tr_("Excluir a interpretação selecionada?")) != QMessageBox.StandardButton.Yes:
            return
        self.layers[t].dataProvider().deleteFeatures([fid])
        self.layers[t].triggerRepaint()
        self.undo = [u for u in self.undo if u != (t, fid)]
        self.selected = None
        self._snap_points()
        self.tab.refresh_list()

    def undo_last(self):
        if not self.undo:
            return
        t, fid = self.undo.pop()
        lyr = self.layers.get(t)
        if lyr is not None:
            lyr.dataProvider().deleteFeatures([fid])
            lyr.triggerRepaint()
        self._snap_points()
        self.tab.refresh_list()

    def export_layout(self):
        if not getattr(self, "sec", None):
            return
        from .ui_section_export import SectionExportDialog
        dlg = SectionExportDialog(self)
        dlg.exec() if hasattr(dlg, "exec") else dlg.exec_()

    def save_image(self):
        path, _ = QFileDialog.getSaveFileName(self, tr_("Salvar imagem da seção"), os.path.join(
            os.path.dirname(self.gpkg or ""), f"secao_{self.sid}.png"), "PNG (*.png)")
        if path:
            self.canvas.saveAsImage(path)
            QMessageBox.information(self, TITLE, tr_("Imagem salva em:\n{0}").format(path))

    def closeEvent(self, e):
        prj = QgsProject.instance()
        for lyr in self.layers.values():
            if prj.mapLayer(lyr.id()):
                prj.removeMapLayer(lyr.id())
        self.layers = {}
        super().closeEvent(e)


# ----------------------------------------------------------------------
# Aba 9 · Cross Sections
# ----------------------------------------------------------------------
class SectionsTab(QWidget):

    def __init__(self, dock):
        super().__init__()
        self.dock = dock
        self.iface = dock.iface
        self.trace = None            # vértices do traço em planta (CRS do projeto)
        self._tool = None
        self._prev = None
        self.viewer = None
        self.el2 = QgsSettings().value("DHARMA/sec_el2", "") or ""       # 2º elemento (barras à esquerda)
        self.bar_pct = int(QgsSettings().value("DHARMA/sec_bar_pct", 3) or 3)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.addWidget(T.hint(
            tr_("Seções verticais a partir de traços em planta: furos com litologia e teores, topografia, geologia "
            "de superfície, pontos de mapeamento (mergulho aparente) e trincheiras. Interprete no visualizador e "
            "exporte as linhas em 3D para modelagem (Leapfrog, Datamine, Micromine, Surpac…).")))
        self.lblDb = T.hint("")
        lay.addWidget(self.lblDb)

        # ---- passo 1: traço
        g = QGroupBox(tr_("Passo 1 · Traço em planta"))
        gl = QVBoxLayout(g)
        self.cbMethod = QComboBox()
        for _k, t in METHODS:
            self.cbMethod.addItem(t)
        gl.addWidget(self.cbMethod)
        self.stack = QStackedWidget()
        # desenhar
        w = QWidget()
        wl = QHBoxLayout(w)
        wl.setContentsMargins(0, 0, 0, 0)
        b = T.style_button(QPushButton(tr_("Desenhar traço no mapa")), "mActionCaptureLine.svg", min_h=30)
        b.setToolTip(tr_("Clique os vértices no mapa; botão direito ou duplo clique termina. Com mais de 2 "
                     "vértices vira seção em cerca (fence)."))
        b.clicked.connect(self.draw_trace)
        wl.addWidget(b)
        self.stack.addWidget(w)
        # camada
        w = QWidget()
        wl = QFormLayout(w)
        wl.setContentsMargins(0, 0, 0, 0)
        self.cbLayer = QgsMapLayerComboBox()
        self.cbLayer.setFilters(QgsMapLayerProxyModel.Filter.LineLayer if hasattr(QgsMapLayerProxyModel, "Filter")
                                else QgsMapLayerProxyModel.LineLayer)
        self.cbLayer.setAllowEmptyLayer(True)
        row = QHBoxLayout()
        row.addWidget(self.cbLayer, 1)
        bf = T.style_button(QToolButton(), "mActionFileOpen.svg", tooltip=tr_("Abrir shapefile/GeoPackage/KML de linhas"))
        bf.clicked.connect(self.open_line_file)
        row.addWidget(bf)
        wl.addRow(tr_("Camada"), row)
        self.edNameField = QLineEdit()
        self.edNameField.setPlaceholderText(tr_("campo com o nome (opcional)"))
        wl.addRow(tr_("Nome"), self.edNameField)
        self.ckSelOnly = QCheckBox(tr_("Só as feições selecionadas"))
        wl.addRow(self.ckSelOnly)
        self.stack.addWidget(w)
        # ponto + azimute
        w = QWidget()
        wl = QFormLayout(w)
        wl.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.edX, self.edY = QLineEdit(), QLineEdit()
        self.edX.setPlaceholderText("E (X)")
        self.edY.setPlaceholderText("N (Y)")
        row.addWidget(self.edX)
        row.addWidget(self.edY)
        bp = T.style_button(QToolButton(), "mActionCapturePoint.svg", tooltip=tr_("Pegar o centro no mapa"))
        bp.clicked.connect(self.pick_center)
        row.addWidget(bp)
        wl.addRow(tr_("Centro (CRS do projeto)"), row)
        self.spAz = QDoubleSpinBox()
        self.spAz.setRange(0, 360)
        self.spAz.setDecimals(1)
        self.spAz.setSuffix("°")
        self.spAz.setValue(90)
        self.spLen = QDoubleSpinBox()
        self.spLen.setRange(10, 100000)
        self.spLen.setDecimals(0)
        self.spLen.setSuffix(" m")
        self.spLen.setValue(1000)
        wl.addRow(tr_("Azimute do traço"), self.spAz)
        wl.addRow("Comprimento", self.spLen)
        self.stack.addWidget(w)
        # furo
        w = QWidget()
        wl = QFormLayout(w)
        wl.setContentsMargins(0, 0, 0, 0)
        self.cbHole = QComboBox()
        wl.addRow(tr_("Furo"), self.cbHole)
        self.spHoleLen = QDoubleSpinBox()
        self.spHoleLen.setRange(10, 100000)
        self.spHoleLen.setDecimals(0)
        self.spHoleLen.setSuffix(" m")
        self.spHoleLen.setValue(600)
        wl.addRow("Comprimento", self.spHoleLen)
        self.stack.addWidget(w)
        gl.addWidget(self.stack)
        self.lblTrace = T.hint(tr_("Nenhum traço definido."))
        gl.addWidget(self.lblTrace)
        row = QHBoxLayout()
        row.addWidget(QLabel("ID / prefixo"))
        self.edPrefix = QLineEdit("S")
        self.edPrefix.setMaximumWidth(80)
        row.addWidget(self.edPrefix)
        row.addWidget(QLabel(tr_("Nome")))
        self.edName = QLineEdit()
        self.edName.setPlaceholderText(tr_("opcional (ex.: Seção A – alvo norte)"))
        row.addWidget(self.edName, 1)
        gl.addLayout(row)
        lay.addWidget(g)

        # ---- passo 2: orientação e janela
        g = QGroupBox(tr_("Passo 2 · Orientação, janela e série"))
        f = QFormLayout(g)
        self.cbLook = QComboBox()
        self.cbLook.addItems([tr_("Automático (olhando para N, NW ou W)"), tr_("Inverter o sentido de visada"),
                              tr_("Como desenhado (início à esquerda)")])
        self.cbLook.currentIndexChanged.connect(self._update_trace_label)
        f.addRow("Visada", self.cbLook)
        row = QHBoxLayout()
        self.spFront = QDoubleSpinBox()
        self.spBack = QDoubleSpinBox()
        for sp in (self.spFront, self.spBack):
            sp.setRange(0, 10000)
            sp.setDecimals(0)
            sp.setSuffix(" m")
            sp.setValue(25)
        self.ckSym = QCheckBox(tr_("simétrica"))
        self.ckSym.setChecked(True)
        self.spFront.valueChanged.connect(lambda v: self.ckSym.isChecked() and self.spBack.setValue(v))
        row.addWidget(QLabel("frente"))
        row.addWidget(self.spFront)
        row.addWidget(QLabel(tr_("trás")))
        row.addWidget(self.spBack)
        row.addWidget(self.ckSym)
        f.addRow("Janela (buffer)", row)
        self.spVE = QDoubleSpinBox()
        self.spVE.setRange(0.1, 20)
        self.spVE.setDecimals(1)
        self.spVE.setValue(1.0)
        self.spVE.setSuffix("×")
        f.addRow("Exagero vertical", self.spVE)
        self.ckSeries = QCheckBox(tr_("Gerar série de seções paralelas"))
        f.addRow(self.ckSeries)
        row = QHBoxLayout()
        self.spSpacing = QDoubleSpinBox()
        self.spSpacing.setRange(1, 100000)
        self.spSpacing.setDecimals(0)
        self.spSpacing.setSuffix(" m")
        self.spSpacing.setValue(100)
        self.spBefore, self.spAfter = QSpinBox(), QSpinBox()
        for sp in (self.spBefore, self.spAfter):
            sp.setRange(0, 100)
            sp.setValue(2)
        row.addWidget(QLabel(tr_("espaçamento")))
        row.addWidget(self.spSpacing)
        row.addWidget(QLabel(tr_("atrás")))
        row.addWidget(self.spBefore)
        row.addWidget(QLabel(tr_("à frente")))
        row.addWidget(self.spAfter)
        f.addRow(row)
        lay.addWidget(g)

        # ---- passo 3: conteúdo
        g = QGroupBox(tr_("Passo 3 · Conteúdo"))
        f = QFormLayout(g)
        self.cbEl = QComboBox()
        f.addRow("Teores (barras)", self.cbEl)
        self.cbLithColor = QComboBox()
        for key, lab in LITHO_FIELDS:
            self.cbLithColor.addItem(lab + (tr_(" (sugerido ou definido em Drilling)") if key == "group" else ""), key)
        self.cbLithColor.setToolTip(tr_("Grupos juntam as litologias (SAP, BIF, XIS…) em poucas cores; ajuste em "
                                    "Drilling → Grupos litológicos"))
        self.cbLithColor.currentIndexChanged.connect(self._restyle_open)
        f.addRow(tr_("Furos coloridos por"), self.cbLithColor)
        self.cbDem = QgsMapLayerComboBox()
        self.cbDem.setFilters(QgsMapLayerProxyModel.Filter.RasterLayer if hasattr(QgsMapLayerProxyModel, "Filter")
                              else QgsMapLayerProxyModel.RasterLayer)
        self.cbDem.setAllowEmptyLayer(True)
        self.cbDem.setToolTip(tr_("Modelo digital de elevação (qualquer CRS). Sem MDE, a topografia liga as cotas dos collars."))
        f.addRow("Topografia (MDE)", self.cbDem)
        self.ckGeo = QCheckBox(tr_("Geologia 1:1M na superfície"))
        self.ckGeo.setChecked(True)
        self.ckMap = QCheckBox(tr_("Pontos de mapeamento (mergulho aparente)"))
        self.ckMap.setChecked(True)
        self.ckTr = QCheckBox("Trincheiras")
        self.ckTr.setChecked(True)
        f.addRow(self.ckGeo)
        f.addRow(self.ckMap)
        f.addRow(self.ckTr)
        lay.addWidget(g)
        self.btnCreate = T.style_button(QPushButton(tr_("Criar seção(ões)")), "mActionNewMap.svg", "primary", min_h=36)
        self.btnCreate.clicked.connect(self.create)
        lay.addWidget(self.btnCreate)

        # ---- passo 4: seções
        g = QGroupBox(tr_("Passo 4 · Seções do projeto e interpretação"))
        gl = QVBoxLayout(g)
        self.tbl = QTableWidget(0, 7)
        self.tbl.setHorizontalHeaderLabels(["ID", tr_("Nome"), "Azimute", "Olhando", "Compr. (m)", tr_("Furos"), "Interpr."])
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        self.tbl.setMinimumHeight(170)
        self.tbl.cellDoubleClicked.connect(lambda r, c: self.open_viewer())
        gl.addWidget(self.tbl)
        grid = QGridLayout()
        for k, (text, ic, fn, role) in enumerate((
                (tr_("Abrir e interpretar"), "mActionZoomToLayer.svg", self.open_viewer, "accent"),
                ("Recalcular", "mActionRefresh.svg", self.rebuild, None),
                (tr_("Mostrar traços no mapa"), "mActionShowAllLayers.svg", self.show_plan, None),
                (tr_("Exportar PDF / JPG em escala…"), "mActionSaveAsPDF.svg", self.export_layouts, None),
                ("Excluir", "mActionDeleteSelected.svg", self.delete, None))):
            b = T.style_button(QPushButton(text), ic, role)
            b.clicked.connect(fn)
            grid.addWidget(b, k // 2, k % 2)
        gl.addLayout(grid)
        gl.addWidget(T.hint(tr_("No visualizador: Contato, Falha e Corpo traçam com cliques (botão direito termina, "
                            "Backspace desfaz o último vértice, Esc cancela). O cursor gruda nos contatos dos furos. "
                            "Recalcular mantém as interpretações; se o exagero vertical mudar, elas são reescaladas.")))
        lay.addWidget(g)

        # ---- passo 5: exportar
        g = QGroupBox(tr_("Passo 5 · Exportar para modelagem 3D"))
        f = QFormLayout(g)
        self.cbScope = QComboBox()
        self.cbScope.addItems([tr_("Seções selecionadas na lista"), tr_("Todas as seções")])
        f.addRow("Seções", self.cbScope)
        row = QHBoxLayout()
        self.ckGpkg, self.ckDxf, self.ckCsv = QCheckBox("GeoPackage 3D"), QCheckBox("DXF 3D"), QCheckBox("CSV x,y,z")
        for c in (self.ckGpkg, self.ckDxf, self.ckCsv):
            c.setChecked(True)
            row.addWidget(c)
        f.addRow("Formatos", row)
        self.ckHoles = QCheckBox(tr_("Incluir traços 3D dos furos"))
        self.ckHoles.setChecked(True)
        self.ckPlanes = QCheckBox(tr_("Incluir os planos das seções"))
        self.ckPlanes.setChecked(True)
        f.addRow(self.ckHoles)
        f.addRow(self.ckPlanes)
        b = T.style_button(QPushButton(tr_("Exportar interpretações em 3D…")), "mActionSharingExport.svg", "primary",
                           min_h=34)
        b.clicked.connect(self.export3d)
        f.addRow(b)
        f.addRow(T.hint(tr_("Linhas e polígonos voltam para as coordenadas reais (X, Y, Z no CRS do projeto). DXF: uma "
                        "camada por tipo/unidade, pronto para importar como polilinhas 3D.")))
        lay.addWidget(g)
        lay.addStretch(1)
        self.cbMethod.currentIndexChanged.connect(self._method_changed)
        self._method_changed(0)
        self.cbLayer.layerChanged.connect(self._from_layer)


    def lith_color_mode(self):
        cb = getattr(self, "cbLithColor", None)
        return cb.currentData() if cb is not None else "group"

    def _restyle_open(self):
        v = getattr(self, "viewer", None)
        lyr = v.layers.get("sec_litho") if v is not None else None
        if lyr is not None:
            v._style("sec_litho", lyr)
            lyr.triggerRepaint()
            v._sync_controls()
            v._fill_legend()
    def _method_changed(self, i):
        from qgis.PyQt.QtWidgets import QSizePolicy
        self.stack.setCurrentIndex(i)
        for k in range(self.stack.count()):
            pol = QSizePolicy.Policy.Preferred if k == i else QSizePolicy.Policy.Ignored
            self.stack.widget(k).setSizePolicy(pol, pol)
        self.stack.adjustSize()

    # ------------------------------------------------------------------ banco
    @property
    def gpkg(self):
        return getattr(self.dock, "gpkg_path", None)

    @property
    def epsg(self):
        return getattr(self.dock, "project_epsg", None)

    def on_db(self):
        if self.gpkg and self.epsg:
            try:
                S.ensure_tables(self.gpkg, self.epsg)
            except Exception as e:  # noqa: BLE001
                QMessageBox.warning(self, TITLE, tr_("Não foi possível preparar as tabelas de seção:\n{0}").format(e))
            self.lblDb.setText(tr_("Banco: <b>{0}</b> · CRS EPSG:{1}").format(os.path.basename(self.gpkg), self.epsg))
            self.cbHole.clear()
            holes = sorted(S.load_holes(self.gpkg))
            self.cbHole.addItems(holes)
            self.cbEl.clear()
            self.cbEl.addItem(tr_("(sem teores)"), None)
            for el, un in S.assay_elements(self.gpkg):
                self.cbEl.addItem(f"{el} ({un})" if un else el, el)
            if self.cbEl.count() > 1:
                self.cbEl.setCurrentIndex(1)
        else:
            self.lblDb.setText(tr_("<b>Nenhum projeto conectado</b> – abra ou crie um na aba 2 · Projeto."))
        self.refresh_list()

    def need_db(self):
        if not self.gpkg or not self.epsg:
            QMessageBox.warning(self, TITLE, tr_("Abra ou crie um projeto (aba 2 · Projeto) ou conecte o banco na aba "
                                             "7 · Drilling."))
            return False
        return True

    def picklist_units(self):
        out = []
        if self.gpkg:
            import sqlite3
            con = sqlite3.connect(self.gpkg)
            try:
                for sql in ("SELECT DISTINCT primary_rock FROM litho", "SELECT DISTINCT unit FROM litho",
                            "SELECT DISTINCT unit FROM sec_interp", "SELECT DISTINCT unit FROM sec_interp_poly"):
                    try:
                        out += [r[0] for r in con.execute(sql) if r[0]]
                    except sqlite3.OperationalError:
                        pass
            finally:
                con.close()
        return out

    # ------------------------------------------------------------------ traço
    def _canvas_to_project(self, x, y):
        canvas = self.iface.mapCanvas()
        tr = QgsCoordinateTransform(canvas.mapSettings().destinationCrs(),
                                    QgsCoordinateReferenceSystem(f"EPSG:{self.epsg}"), QgsProject.instance())
        p = tr.transform(QgsPointXY(x, y))
        return p.x(), p.y()

    def draw_trace(self):
        if not self.need_db():
            return
        canvas = self.iface.mapCanvas()
        self._prev = canvas.mapTool()
        self._tool = PolylineTool(canvas)
        self._tool.finished.connect(self._drawn)
        canvas.setMapTool(self._tool)
        self.lblTrace.setText(tr_("Clique os vértices no mapa; botão direito ou duplo clique termina."))

    def _drawn(self, pts):
        self.trace = [self._canvas_to_project(x, y) for x, y in pts]
        self._restore_tool()
        self._update_trace_label()

    def _restore_tool(self):
        canvas = self.iface.mapCanvas()
        if self._prev is not None:
            canvas.setMapTool(self._prev)
        elif self._tool is not None:
            canvas.unsetMapTool(self._tool)

    def pick_center(self):
        if not self.need_db():
            return
        canvas = self.iface.mapCanvas()
        self._prev = canvas.mapTool()
        self._tool = PickTool(canvas)
        self._tool.picked.connect(self._picked_center)
        canvas.setMapTool(self._tool)

    def _picked_center(self, x, y):
        px, py = self._canvas_to_project(x, y)
        self.edX.setText(f"{px:.1f}")
        self.edY.setText(f"{py:.1f}")
        self._restore_tool()

    def open_line_file(self):
        path, _ = QFileDialog.getOpenFileName(self, tr_("Linhas das seções"), "",
                                              tr_("Vetores (*.shp *.gpkg *.kml *.geojson *.dxf);;Todos (*)"))
        if not path:
            return
        lyr = QgsVectorLayer(path, os.path.splitext(os.path.basename(path))[0], "ogr")
        if not lyr.isValid():
            QMessageBox.warning(self, TITLE, tr_("Não foi possível abrir o arquivo."))
            return
        QgsProject.instance().addMapLayer(lyr)
        self.cbLayer.setLayer(lyr)

    def _from_layer(self, *_):
        lyr = self.cbLayer.currentLayer()
        if lyr is not None:
            n = lyr.selectedFeatureCount() if self.ckSelOnly.isChecked() else lyr.featureCount()
            self.lblTrace.setText(tr_("{0} linha(s) em '{1}' – cada uma vira uma seção.").format(n, lyr.name()))

    def _layer_traces(self):
        lyr = self.cbLayer.currentLayer()
        if lyr is None:
            return []
        tr = QgsCoordinateTransform(lyr.crs(), QgsCoordinateReferenceSystem(f"EPSG:{self.epsg}"),
                                    QgsProject.instance())
        feats = lyr.selectedFeatures() if self.ckSelOnly.isChecked() else lyr.getFeatures()
        out = []
        fld = self.edNameField.text().strip()
        for f in feats:
            g = QgsGeometry(f.geometry())
            if g.isEmpty():
                continue
            g.transform(tr)
            lines = g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]
            for ln in lines:
                if len(ln) >= 2:
                    name = str(f[fld]) if fld and fld in f.fields().names() and f[fld] is not None else ""
                    out.append(([(p.x(), p.y()) for p in ln], name))
        return out

    def _traces(self):
        """[(vértices, nome)] conforme o método."""
        key = METHODS[self.cbMethod.currentIndex()][0]
        if key == "draw":
            return [(self.trace, self.edName.text().strip())] if self.trace else []
        if key == "layer":
            return self._layer_traces()
        if key == "point":
            try:
                x = float(self.edX.text().replace(",", "."))
                y = float(self.edY.text().replace(",", "."))
            except ValueError:
                return []
            return [(S.by_point_azimuth(x, y, self.spAz.value(), self.spLen.value()), self.edName.text().strip())]
        hid = self.cbHole.currentText()
        holes = S.load_holes(self.gpkg) if hid else {}
        if hid not in holes:
            return []
        h = holes[hid]
        (x0, y0, _), (x1, y1, _) = h.pts[0], h.pts[-1]
        az = S.azimuth(x0, y0, x1, y1) if (x1 - x0) ** 2 + (y1 - y0) ** 2 > 1 else 0.0
        return [(S.by_point_azimuth((x0 + x1) / 2, (y0 + y1) / 2, az, self.spHoleLen.value()),
                 self.edName.text().strip() or tr_("Seção do {0}").format(hid))]

    def _orient(self, v):
        mode = self.cbLook.currentIndex()
        if mode == 2:
            return list(v)
        auto = S.auto_orientation(v)
        return list(reversed(auto)) if mode == 1 else auto

    def _update_trace_label(self):
        if METHODS[self.cbMethod.currentIndex()][0] != "draw" or not self.trace:
            return
        v = self._orient(self.trace)
        sec = S.Section(v)
        kind = "cerca (fence)" if len(v) > 2 else tr_("típica")
        self.lblTrace.setText(tr_("Traço {0}: {1} vértices · {2:,.0f} m · azimute {3:05.1f}° · olhando para {4} ({5:03.0f}°)").format(kind, len(v), sec.length, sec.az, S.compass(sec.look), sec.look).replace(",", "."))

    # ------------------------------------------------------------------ criação
    def _next_ids(self, prefix, n):
        have = {r[0] for r in S.list_sections(self.gpkg)}
        out, k = [], 1
        while len(out) < n:
            sid = f"{prefix}-{k:02d}"
            if sid not in have:
                out.append(sid)
            k += 1
        return out

    def _geology_path(self):
        bf = bases_folder()
        if not bf:
            return None
        try:
            bases = catalog.load(bf)
        except (OSError, ValueError):
            bases = []
        b = catalog.by_id(bases, "sgb_geologia_1m") or {"id": "sgb_geologia_1m", "pasta": "SGB_GEOLOGIA_1M",
                                                        "prefixo": "sgb_geologia_1m"}
        return catalog.latest(bf, b)

    def _content(self, sec, ctx):
        topo = []
        dem = self.cbDem.currentLayer()
        if dem is not None:
            try:
                topo = S.sample_dem(dem.source(), sec, max(sec.length / 400.0, 2.0), self.epsg)
            except Exception:  # noqa: BLE001 – MDE fora da área ou ilegível: usa os collars
                topo = []
        if not topo:
            topo = S.topo_from_collars(sec, ctx["holes"], max(sec.front, sec.back))
        geol = S.geology_along(ctx["geol"], sec, self.epsg) if ctx["geol"] else []
        return S.build(sec, ctx["holes"], ctx["litho"], ctx["assays"], ctx["element"], topo, geol,
                       ctx["mapping"], ctx["trenches"], assays2=ctx.get("assays2"), element2=ctx.get("element2"),
                       bar_pct=self.bar_pct)

    def _context(self):
        from qgis.PyQt.QtWidgets import QApplication
        QApplication.processEvents()
        el = self.cbEl.currentData()
        return {"holes": S.load_holes(self.gpkg), "litho": S.load_litho(self.gpkg),
                "assays": S.load_assays(self.gpkg, el) if el else {}, "element": el or "",
                "assays2": S.load_assays(self.gpkg, self.el2) if self.el2 and self.el2 != el else {},
                "element2": self.el2 if self.el2 != el else "",
                "geol": self._geology_path() if self.ckGeo.isChecked() else None,
                "mapping": S.load_mapping(self.gpkg) if self.ckMap.isChecked() else [],
                "trenches": S.load_trenches(self.gpkg) if self.ckTr.isChecked() else []}

    def create(self):
        if not self.need_db():
            return
        traces = self._traces()
        if not traces:
            QMessageBox.warning(self, TITLE, tr_("Defina o traço no passo 1."))
            return
        prefix = (self.edPrefix.text().strip() or "S").replace("'", "")
        jobs = []                    # (vértices, nome, tipo)
        for v, name in traces:
            v = self._orient(v)
            if self.ckSeries.isChecked():
                if len(v) != 2:
                    QMessageBox.warning(self, TITLE, tr_("A série paralela usa um traço reto (2 vértices)."))
                    return
                for _id, vv, off in S.parallel_series(v, self.spSpacing.value(), self.spBefore.value(),
                                                      self.spAfter.value()):
                    jobs.append((vv, (name + " " if name else tr_("série ")) + f"{off:+.0f} m", tr_("série")))
            else:
                jobs.append((v, name, "cerca" if len(v) > 2 else tr_("típica")))
        ids = self._next_ids(prefix, len(jobs))
        from qgis.PyQt.QtWidgets import QApplication
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            ctx = self._context()
            now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
            made = []
            for sid, (v, name, kind) in zip(ids, jobs):
                sec = S.Section(v, sid, name or sid, self.spFront.value(), self.spBack.value(), self.spVE.value())
                content, info = self._content(sec, ctx)
                S.save(self.gpkg, sec, content, info, kind, now)
                made.append((sid, len(info["holes"])))
        except Exception as e:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, TITLE, tr_("Falha ao criar a seção:\n{0}").format(e))
            return
        QApplication.restoreOverrideCursor()
        self.refresh_list()
        self.show_plan()
        self.trace = None
        self.lblTrace.setText(tr_("Seções criadas: ") + ", ".join(tr_("{0} ({1} furos)").format(s, n) for s, n in made))
        self.open_viewer(made[0][0])

    def _selected_ids(self):
        rows = sorted({i.row() for i in self.tbl.selectedIndexes()})
        return [self.tbl.item(r, 0).text() for r in rows]

    def rebuild(self):
        if not self.need_db():
            return
        ids = self._selected_ids()
        if not ids:
            QMessageBox.information(self, TITLE, tr_("Selecione uma ou mais seções na lista."))
            return
        ctx = self._context()
        for sid in ids:
            r = S.section_row(self.gpkg, sid)
            sec = S.Section(r["vertices"], sid, r.get("name") or sid, self.spFront.value(), self.spBack.value(),
                            self.spVE.value())
            content, info = self._content(sec, ctx)
            S.save(self.gpkg, sec, content, info, r.get("kind") or tr_("típica"), r.get("created") or "")
        self.refresh_list()
        self.show_plan()
        if self.viewer is not None and self.viewer.isVisible():
            self.viewer.open(self.gpkg, ids[0])

    def rebuild_section(self, sid):
        """Refaz só uma seção (usado pelo visualizador ao trocar o elemento dos teores)."""
        r = S.section_row(self.gpkg, sid)
        if not r:
            return
        ctx = self._context()
        sec = S.Section(r["vertices"], sid, r.get("name") or sid, self.spFront.value(), self.spBack.value(),
                        self.spVE.value())
        content, info = self._content(sec, ctx)
        S.save(self.gpkg, sec, content, info, r.get("kind") or tr_("típica"), r.get("created") or "")

    def delete(self):
        ids = self._selected_ids()
        if not ids or not self.need_db():
            return
        if QMessageBox.question(self, TITLE, tr_("Excluir {0} seção(ões) e as interpretações delas?\n").format(len(ids))
                                             + ", ".join(ids)) != QMessageBox.StandardButton.Yes:
            return
        for sid in ids:
            S.delete_section(self.gpkg, sid)
        self.refresh_list()
        self.show_plan()

    def refresh_list(self):
        rows = S.list_sections(self.gpkg) if self.gpkg else []
        self.tbl.setRowCount(len(rows))
        for i, (sid, name, kind, az, look, ln, nh, ve, ni) in enumerate(rows):
            vals = (sid, name or "", f"{az:05.1f}°", f"{S.compass(look)} ({look:03.0f}°)", f"{ln:,.0f}".replace(",", "."),
                    nh, ni)
            for j, v in enumerate(vals):
                it = QTableWidgetItem(str(v))
                if j == 1:
                    it.setToolTip(f"{kind} · EV {ve:g}×")
                self.tbl.setItem(i, j, it)

    def show_plan(self):
        if not self.gpkg:
            return
        prj = QgsProject.instance()
        root = prj.layerTreeRoot()
        gname = f"DHARMA – {os.path.basename(self.gpkg)}"
        group = root.findGroup(gname) or root.insertGroup(0, gname)
        sub = group.findGroup("Seções") or group.insertGroup(0, "Seções")
        have = {n.layer().source().split("|layername=")[-1] for n in sub.findLayers() if n.layer()}
        for t, title in (("sections", tr_("Traços das seções")), ("section_corridors", tr_("Janelas das seções"))):
            if t in have:
                for n in sub.findLayers():
                    if n.layer() and n.layer().source().endswith(t):
                        n.layer().dataProvider().reloadData()
                        n.layer().triggerRepaint()
                continue
            lyr = QgsVectorLayer(f"{self.gpkg}|layername={t}", title, "ogr")
            if not lyr.isValid():
                continue
            if t == "sections":
                sym = QgsLineSymbol.createSimple({"line_color": "15,90,140", "line_width": "0.8"})
                try:
                    from qgis.core import QgsMarkerLineSymbolLayer
                    arrow = QgsMarkerLineSymbolLayer()
                    arrow.setPlacements(_enum(arrow, "Placement", "LastVertex")) if hasattr(arrow, "setPlacements") \
                        else arrow.setPlacement(QgsMarkerLineSymbolLayer.LastVertex)
                    arrow.setSubSymbol(QgsMarkerSymbol.createSimple({"name": "arrowhead", "color": "15,90,140",
                                                                     "size": "3"}))
                    sym.appendSymbolLayer(arrow)
                except Exception as exc:  # noqa: BLE001 – sem a seta, fica só a linha
                    _LOG.debug("ui_sections.py:1478: %r", exc)
                lyr.renderer().setSymbol(sym)
                pal = QgsPalLayerSettings()
                pal.fieldName = "section_id"
                pal.setFormat(_text(9, (15, 90, 140), True))
                try:
                    from qgis.core import Qgis
                    pal.placement = Qgis.LabelPlacement.Line
                except AttributeError:
                    pal.placement = QgsPalLayerSettings.Line
                lyr.setLabeling(QgsVectorLayerSimpleLabeling(pal))
                lyr.setLabelsEnabled(True)
            else:
                lyr.renderer().setSymbol(QgsFillSymbol.createSimple({"color": "15,155,189,25", "outline_color":
                                                                     "15,155,189", "outline_width": "0.3",
                                                                     "outline_style": "dash"}))
            prj.addMapLayer(lyr, False)
            sub.addLayer(lyr)

    def export_layouts(self):
        """Abre a seção escolhida no visualizador e a janela da prancha (PDF/JPG)."""
        self.open_viewer()
        if self.viewer is not None and getattr(self.viewer, "sec", None) is not None:
            self.viewer.export_layout()

    def open_viewer(self, sid=None):
        if not self.need_db():
            return
        if not sid:
            ids = self._selected_ids()
            sid = ids[0] if ids else (self.tbl.item(0, 0).text() if self.tbl.rowCount() else None)
        if not sid:
            QMessageBox.information(self, TITLE, tr_("Crie uma seção primeiro."))
            return
        if self.viewer is None:
            self.viewer = SectionViewer(self)
            self.iface.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.viewer)
        self.viewer.open(self.gpkg, sid)

    # ------------------------------------------------------------------ exportação
    def export3d(self):
        if not self.need_db():
            return
        ids = self._selected_ids() if self.cbScope.currentIndex() == 0 else [r[0] for r in S.list_sections(self.gpkg)]
        if not ids:
            QMessageBox.information(self, TITLE, tr_("Selecione as seções na lista ou escolha 'Todas as seções'."))
            return
        fmts = [f for f, c in (("gpkg", self.ckGpkg), ("dxf", self.ckDxf), ("csv", self.ckCsv)) if c.isChecked()]
        if not fmts:
            return
        folder = QFileDialog.getExistingDirectory(self, tr_("Pasta para a exportação 3D"), os.path.dirname(self.gpkg))
        if not folder:
            return
        stem = os.path.join(folder, f"dharma_secoes_3d_{datetime.datetime.now():%Y%m%d_%H%M}")
        done, counts = [], {}
        for fmt in fmts:
            path = f"{stem}.{fmt}"
            counts = S.export_3d(self.gpkg, ids, path, fmt, self.ckHoles.isChecked(), self.ckPlanes.isChecked(),
                                 self.epsg)
            done.append(counts.pop("_path", path))
        if not counts.get("interp_lines") and not counts.get("interp_polygons"):
            msg = tr_("Atenção: as seções escolhidas ainda não têm interpretações traçadas.\n\n")
        else:
            msg = ""
        QMessageBox.information(self, TITLE, msg + "Exportado:\n" + "\n".join(done) + "\n\n"
                                + "\n".join(f"{k}: {v}" for k, v in counts.items()))
