# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Aba Data Intelligence: leitura automática da vizinhança do projeto e potencial mineral sugerido."""
from .core.i18n import tr_, field_expr
import datetime
import html
import os
import time

from osgeo import ogr
from qgis.core import (
    QgsCategorizedSymbolRenderer, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFillSymbol,
    QgsGeometry, QgsLineSymbol, QgsMarkerSymbol, QgsProcessingUtils, QgsProject, QgsRectangle,
    QgsRendererCategory, QgsRuleBasedRenderer, QgsSettings, QgsVectorLayer,
)
from qgis.gui import QgsMapToolEmitPoint
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QIcon, QPixmap
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog,
    QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QProgressBar, QPushButton, QRadioButton, QScrollArea, QStackedWidget, QTableWidget,
    QTableWidgetItem, QTabWidget, QTextBrowser, QToolButton, QVBoxLayout, QWidget,
)

from . import styles
from . import ui_theme as T
from .core import catalog
from .core import intel as I
from .ui_about import CREDIT, metadata_value
from .ui_bases import bases_folder
from .ui_targeting import TargetingPanel, report_section

GROUP = tr_("DHARMA – Data Intelligence")
CONF_RGB = {"Alta": "#2e9d5b", "Média": T.GOLD, "Baixa": "#9e9e9e"}
S_RADIUS = "DHARMA/intel_radius_m"

USGS_BASES = [("usgs_mrds", "USGS MRDS"), ("usgs_mmd", tr_("USGS depósitos maiores")),
              ("usgs_pp1802", tr_("USGS minerais críticos")), ("usgs_minfac", tr_("USGS minas do mundo")),
              ("usgs_vms", "USGS VMS")]
SOURCES = [("project", tr_("Projeto ativo")), ("preview", tr_("Área localizada na aba Projeto (prévia)")),
           ("point", tr_("Ponto no mapa / coordenada"))]


def _swatch(rgb, size=12):
    pm = QPixmap(size, size)
    pm.fill(QColor(*rgb))
    return QIcon(pm)


def _item(v, align_right=False):
    it = QTableWidgetItem("" if v is None else str(v))
    if align_right:
        it.setTextAlignment(int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
    return it


class _Kpi(QFrame):
    def __init__(self, title):
        super().__init__()
        self.setObjectName("kpi")
        self.setStyleSheet("#kpi { border: 1px solid palette(mid); border-radius: 8px; "
                           "background: palette(base); }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(0)
        self.value = QLabel("–")
        self.value.setStyleSheet(f"font-size: 20px; font-weight: bold; color: {T.ACCENT};")
        self.value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cap = QLabel(title)
        cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cap.setWordWrap(True)
        cap.setStyleSheet("font-size: 11px; color: palette(dark);")
        lay.addWidget(self.value)
        lay.addWidget(cap)

    def set(self, v):
        self.value.setText(str(v))


class NavPages(QWidget):
    """Navegação da Data Intelligence: quadro de botões (3 × 2) que cabe num painel estreito, sem
    abas cortadas, e páginas roláveis embaixo. Imita a API do QTabWidget usada no resto do código."""

    def __init__(self):
        super().__init__()
        from qgis.PyQt.QtCore import QSize
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.grid = QGridLayout()
        self.grid.setSpacing(4)
        lay.addLayout(self.grid)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet("color: palette(mid);")
        lay.addWidget(line)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)
        self.buttons = []
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self._size = QSize(22, 22)

    def addTab(self, widget, icon, title):  # noqa: N802 – mesma API do QTabWidget
        i = len(self.buttons)
        b = QToolButton()
        b.setProperty("role", "nav")
        b.setCheckable(True)
        b.setIcon(icon)
        b.setIconSize(self._size)
        b.setText(title)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        from qgis.PyQt.QtWidgets import QSizePolicy
        b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        b.setMinimumHeight(50)
        b.clicked.connect(lambda _=False, i=i: self.setCurrentIndex(i))
        self.group.addButton(b, i)
        self.grid.addWidget(b, i // 3, i % 3)
        self.buttons.append(b)
        self.stack.addWidget(widget)
        if i == 0:
            b.setChecked(True)
        return i

    def setTabToolTip(self, i, tip):  # noqa: N802
        self.buttons[i].setToolTip(tip)

    def setTabEnabled(self, i, on):  # noqa: N802
        b = self.buttons[i]
        b.setEnabled(on)
        tip = b.toolTip().split("\n(")[0]
        b.setToolTip(tip if on else tip + tr_("\n(disponível depois de rodar a análise)"))

    def isTabEnabled(self, i):  # noqa: N802
        return self.buttons[i].isEnabled()

    def setCurrentIndex(self, i):  # noqa: N802
        self.stack.setCurrentIndex(i)
        self.buttons[i].setChecked(True)

    def currentIndex(self):  # noqa: N802
        return self.stack.currentIndex()

    def count(self):
        return len(self.buttons)

    def widget(self, i):
        return self.stack.widget(i)

    def tabText(self, i):  # noqa: N802
        return self.buttons[i].text().replace("\n", " ")


class IntelTab(QWidget):
    GROUP = GROUP

    def __init__(self, dock):
        super().__init__()
        self.dock = dock
        self.iface = dock.iface
        self.res = None
        self.gpkg_out = None
        self.layers = {}
        self.picked = None        # (lon, lat) escolhido no mapa
        self._gp = None           # banco do projeto usado na última análise
        self._tool = None
        self._prev_tool = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 4, 0, 0)
        self.sub = NavPages()
        outer.addWidget(self.sub)
        pages = {}
        for key, title, ic, tip in (
                ("analise", tr_("1 · Análise"), "processingAlgorithm.svg",
                 tr_("Escolha o ponto de partida e o raio e rode a leitura da vizinhança")),
                ("potencial", "2 · Potencial", "mActionSort.svg", tr_("Bens minerais sugeridos e suas evidências")),
                ("targeting", "3 · Ranking", "mActionMeasureArea.svg",
                 tr_("Áreas livres e disponibilidades em ordem: 1 = melhor")),
                ("calor", tr_("4 · Mapa de calor"), "mIconRaster.svg", tr_("Favorabilidade contínua por bem mineral")),
                ("detalhes", "5 · Detalhes", "mActionOpenTable.svg", tr_("Ocorrências, processos, litologias, titulares")),
                ("exportar", tr_("6 · Exportar"), "mActionFileSave.svg", tr_("Relatório HTML, Excel, CSV e REPEM"))):
            w = QWidget()
            pl = QVBoxLayout(w)
            pl.setContentsMargins(4, 0, 4, 4)
            pl.setSpacing(8)
            sc = QScrollArea()
            sc.setWidgetResizable(True)
            sc.setFrameShape(QFrame.Shape.NoFrame)
            sc.setWidget(w)
            self.sub.addTab(sc, T.icon(ic), title)
            self.sub.setTabToolTip(self.sub.count() - 1, tip)
            pages[key] = pl
        self.pages = pages
        lay = pages["analise"]
        lay.addWidget(T.tip_box(
            tr_("Data Intelligence · leitura geológica da vizinhança"),
            tr_("Cruza o ponto ou a área do projeto com as bases públicas baixadas na aba Bases – ocorrências do "
            "Geobank (SGB), depósitos do USGS (MRDS, depósitos maiores do mundo e minerais críticos), lavras do "
            "SIGMINE e geologia 1:1M – e, quando baixadas, as bases complementares do SGB: geoquímica regional "
            "(concentrado de bateia, pintas de ouro, sedimento de corrente, solo e rocha), províncias minerais, "
            "estruturas 1:1M e kimberlitos. Avalia o <b>potencial mineral só por critérios geológicos</b>."),
            [tr_("<b>Potencial</b>: bens minerais em ordem de nota, com as evidências"),
             tr_("<b>Ranking</b>: áreas livres e disponibilidades numeradas 1, 2, 3… (1 = melhor)"),
             tr_("<b>Mapa de calor</b> de favorabilidade e zonas favoráveis em polígono"),
             tr_("<b>Exportar</b>: relatório HTML, planilha Excel com as justificativas e CSV para o REPEM")]))

        # ---------------- origem
        g = QGroupBox(tr_("Passo 1 · Ponto de partida"))
        gl = QVBoxLayout(g)
        self.cbSource = QComboBox()
        for _k, t in SOURCES:
            self.cbSource.addItem(t)
        gl.addWidget(self.cbSource)
        self.stack = QStackedWidget()
        self.stack.addWidget(QWidget())
        w = QWidget()
        pl = QGridLayout(w)
        pl.setContentsMargins(0, 0, 0, 0)
        self.edLat = QLineEdit()
        self.edLat.setPlaceholderText("lat  -19.9200")
        self.edLon = QLineEdit()
        self.edLon.setPlaceholderText("lon  -43.9400")
        pl.addWidget(self.edLat, 0, 0)
        pl.addWidget(self.edLon, 0, 1)
        self.btnPick = T.style_button(QToolButton(), "mActionCapturePoint.svg",
                                      tooltip=tr_("Clique no mapa para escolher o centro da análise"))
        self.btnPick.setText(tr_("Escolher no mapa"))
        self.btnPick.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btnPick.clicked.connect(self.pick_on_map)
        pl.addWidget(self.btnPick, 1, 0, 1, 2)
        self.stack.addWidget(w)
        gl.addWidget(self.stack)
        self.lblSource = T.hint("")
        gl.addWidget(self.lblSource)
        lay.addWidget(g)

        # ---------------- buffer
        g = QGroupBox(tr_("Passo 2 · Raio de busca"))
        gl = QVBoxLayout(g)
        row = QHBoxLayout()
        self.spRadius = QDoubleSpinBox()
        self.spRadius.setDecimals(1)
        self.spRadius.setRange(0.1, 100000)
        self.cbUnit = QComboBox()
        self.cbUnit.addItems(["km", "m"])
        r = QgsSettings().value(S_RADIUS, 10000.0, type=float)
        self._set_radius(r)
        self.cbUnit.currentIndexChanged.connect(self._unit_changed)
        row.addWidget(self.spRadius, 1)
        row.addWidget(self.cbUnit)
        gl.addLayout(row)
        quick = QHBoxLayout()
        quick.setSpacing(3)
        quick.addWidget(QLabel(tr_("Rápido:")))
        for km in (2, 5, 10, 20, 50):
            b = QToolButton()
            b.setText(f"{km} km")
            b.clicked.connect(lambda _=False, km=km: self._set_radius(km * 1000.0))
            quick.addWidget(b)
        quick.addStretch(1)
        gl.addLayout(quick)
        self.rbCenter = QRadioButton(tr_("a partir do centro"))
        self.rbArea = QRadioButton(tr_("a partir do limite da área (recomendado para áreas grandes)"))
        self.rbArea.setToolTip(tr_("O buffer envolve a área do projeto (processos)"))
        self.rbCenter.setChecked(True)
        bg = QButtonGroup(self)
        bg.addButton(self.rbCenter)
        bg.addButton(self.rbArea)
        gl.addWidget(self.rbCenter)
        gl.addWidget(self.rbArea)
        lay.addWidget(g)

        # ---------------- opções (recolhidas)
        self.gOpt = QGroupBox(tr_("Opções (blocos das áreas livres, materiais de construção, gravação)"))
        self.gOpt.setCheckable(True)
        self.gOpt.setChecked(False)
        ol = QVBoxLayout(self.gOpt)
        optw = QWidget()
        og = QGridLayout(optw)
        og.setContentsMargins(0, 0, 0, 0)
        og.addWidget(QLabel(tr_("Áreas livres em blocos de")), 0, 0)
        self.spBlock = QDoubleSpinBox()
        self.spBlock.setRange(50, 10000)
        self.spBlock.setDecimals(0)
        self.spBlock.setSingleStep(250)
        self.spBlock.setSuffix(" ha")
        self.spBlock.setValue(QgsSettings().value("DHARMA/intel_block_ha", 1000.0, type=float))
        self.spBlock.setToolTip(tr_("A área livre é dividida em blocos deste tamanho, cada um pontuado. "
                                "Requerimento de pesquisa: limite usual de 2.000 ha (10.000 ha na Amazônia Legal)."))
        og.addWidget(self.spBlock, 0, 1)
        og.addWidget(QLabel(tr_("Bloco mínimo")), 1, 0)
        self.spMin = QDoubleSpinBox()
        self.spMin.setRange(1, 1000)
        self.spMin.setDecimals(0)
        self.spMin.setSuffix(" ha")
        self.spMin.setValue(20)
        og.addWidget(self.spMin, 1, 1)
        self.ckConstr = QCheckBox(tr_("Incluir materiais de construção (areia, brita, argila…)"))
        self.ckSave = QCheckBox(tr_("Gravar o resultado no GeoPackage do projeto (camadas intel_*)"))
        self.ckSave.setChecked(True)
        self.ckDetail = QCheckBox(tr_("Geologia de detalhe do SGB (1:50.000 · 1:100.000 · 1:250.000), baixada só "
                                  "para a área"))
        self.ckDetail.setToolTip(tr_("Consulta as cartas de semidetalhe do GeoSGB no geoportal do SGB só no retângulo do "
                                 "raio e guarda no projeto (reaproveitada por 30 dias). Onde há folha de detalhe, "
                                 "ela pesa mais que a 1:1M na afinidade litológica e nos alvos. Precisa de internet."))
        self.ckDetail.setChecked(QgsSettings().value("DHARMA/intel_detail2", False, type=bool))   # opcional
        og.addWidget(self.ckConstr, 2, 0, 1, 2)
        og.addWidget(self.ckDetail, 3, 0, 1, 2)
        self.ckAero = QCheckBox(tr_("Aerogeofísica do SGB recortada no projeto (K/Th, U, Th, magnético)"))
        self.ckAero.setToolTip(tr_("Usa os arquivos aerogeofisica_*.gpkg da pasta do projeto. Para criá-los: aba Projeto › "
                               "Aerolevantamentos geofísicos da área › Baixar XYZ e recortar."))
        self.ckAero.setChecked(QgsSettings().value("DHARMA/intel_aero", True, type=bool))
        og.addWidget(self.ckAero, 4, 0, 1, 2)
        og.addWidget(self.ckSave, 5, 0, 1, 2)
        ol.addWidget(optw)
        optw.setVisible(False)
        self.gOpt.toggled.connect(optw.setVisible)
        lay.addWidget(self.gOpt)

        self.btnRun = T.style_button(QPushButton(tr_("Analisar vizinhança")), "processingAlgorithm.svg",
                                     "primary", min_h=40)
        self.btnRun.clicked.connect(self.run)
        rr = QHBoxLayout()
        rr.addWidget(self.btnRun, 1)
        self.btnStop = QPushButton("Parar")
        self.btnStop.setToolTip(tr_("Interrompe a análise em andamento"))
        self.btnStop.setMinimumHeight(40)
        self.btnStop.setEnabled(False)
        self.btnStop.clicked.connect(self._stop)
        rr.addWidget(self.btnStop)
        lay.addLayout(rr)
        self._cancel, self._log, self._t0 = False, None, 0.0
        self.lblBases = T.hint("")
        lay.addWidget(self.lblBases)

        # ---------------- resultados
        self.results = QWidget()
        rl = QVBoxLayout(self.results)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(T.step("Panorama"))
        grid = QGridLayout()
        grid.setSpacing(6)
        self.kpi = {}
        for i, (k, t) in enumerate((("occ", tr_("ocorrências e depósitos")), ("dep", tr_("depósitos / minas")),
                                    ("claims", tr_("processos vizinhos")), ("free", tr_("do raio sem processo")),
                                    ("avail", tr_("em disponibilidade")), ("targets", tr_("áreas ranqueadas")))):
            self.kpi[k] = _Kpi(t)
            grid.addWidget(self.kpi[k], i // 3, i % 3)
        rl.addLayout(grid)
        rl.addWidget(T.step(tr_("Leitura dos dados")))
        self.txt = QTextBrowser()
        self.txt.setOpenExternalLinks(False)
        self.txt.setMinimumHeight(280)
        rl.addWidget(self.txt)
        nxt = QHBoxLayout()
        for idx, label in ((1, "Ver potencial"), (2, "Ver ranking"), (3, tr_("Mapa de calor")), (5, tr_("Exportar"))):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, idx=idx: self.sub.setCurrentIndex(idx))
            nxt.addWidget(b)
        rl.addLayout(nxt)
        self.results.setVisible(False)
        lay.addWidget(self.results)
        lay.addStretch(1)

        # ---- Potencial
        pl = pages["potencial"]
        pl.addWidget(T.tip_box(
            tr_("Potencial mineral (só geologia)"),
            tr_("Bens minerais em ordem de nota (0–100): <b>45%</b> ocorrências e depósitos (Geobank e USGS), "
            "<b>30%</b> litologia favorável e <b>25%</b> mineralização comprovada por lavra nos processos. Processos "
            "de pesquisa não pontuam. <b>Confiança</b> = quantas linhas de evidência independentes concordam."),
            [tr_("Clique num bem para destacar no mapa as ocorrências e processos dele"),
             tr_("Os cinco bens mais fortes alimentam o Ranking e o Mapa de calor")]))
        self.tblPot = QTableWidget(0, 4)
        self.tblPot.setHorizontalHeaderLabels(["Bem mineral", "Nota", tr_("Confiança"), tr_("Evidências")])
        self._setup_table(self.tblPot)
        self.tblPot.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tblPot.setMinimumHeight(360)
        self.tblPot.setToolTip(tr_("Selecione um bem para destacar no mapa as ocorrências e processos dele"))
        self.tblPot.itemSelectionChanged.connect(self._focus_commodity)
        pl.addWidget(self.tblPot)
        rowb = QHBoxLayout()
        self.lblFocus = T.hint(tr_("Selecione um bem para destacá-lo no mapa."))
        rowb.addWidget(self.lblFocus, 1)
        bclr = T.style_button(QToolButton(), "mActionFilter2.svg", tooltip=tr_("Mostrar tudo de novo"))
        bclr.setText(tr_("Limpar destaque"))
        bclr.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        bclr.clicked.connect(self._clear_focus)
        rowb.addWidget(bclr)
        pl.addLayout(rowb)
        pl.addStretch(1)

        # ---- Targeting
        self.targeting = TargetingPanel(self)
        pages["targeting"].addWidget(self.targeting)
        pages["targeting"].addStretch(1)

        # ---- Mapa de calor
        from .ui_heatmap import HeatPanel
        self.heat = HeatPanel(self)
        pages["calor"].addWidget(self.heat)
        pages["calor"].addStretch(1)

        # ---- Detalhes
        dl = pages["detalhes"]
        dl.addWidget(T.tip_box("Detalhes", tr_("Tabelas com tudo o que entrou na análise. Clique no cabeçalho para "
                               "ordenar; <b>duplo clique</b> numa linha aproxima o mapa.")))
        self.detail = QTabWidget()
        self.tblOcc = self._detail_table([tr_("Substâncias"), tr_("Importância"), "Status", "Hospedeira",
                                          "Local", "Dist. (km)", "Fonte"])
        self.tblClaims = self._detail_table([tr_("Processo"), "Fase", tr_("Substância"), "Titular", tr_("Área (ha)"),
                                             "Dist. (km)"])
        self.tblLitho = self._detail_table(["Sigla", "Unidade", "Litotipos", "Idade", tr_("% área"),
                                            "% buffer", "Afinidade"])
        self.tblHold = self._detail_table(["Titular", tr_("Processos"), tr_("Área (ha)"), tr_("Em lavra"), tr_("Substâncias")])
        self.tblAvail = self._detail_table([tr_("Processo"), tr_("Substância"), tr_("Área (ha)"), "Dist. (km)"])
        for tb, name, ic in ((self.tblOcc, "Ocorrências", "mIconPointLayer.svg"),
                             (self.tblClaims, tr_("Processos"), "mIconPolygonLayer.svg"),
                             (self.tblLitho, "Litologias", "mActionStyleManager.svg"),
                             (self.tblHold, "Titulares", "mActionIdentify.svg"),
                             (self.tblAvail, "Disponibilidade", "mIconSuccess.svg")):
            tb.setMinimumHeight(420)
            self.detail.addTab(tb, T.icon(ic), name)
        dl.addWidget(self.detail)
        dl.addStretch(1)

        # ---- Exportar
        from .ui_intel_export import ExportPanel
        self.export = ExportPanel(self)
        el = pages["exportar"]
        el.addWidget(self.export)
        self.btnMap = T.style_button(QPushButton(tr_("Recarregar camadas no mapa")), "mActionShowAllLayers.svg")
        self.btnMap.clicked.connect(self.load_layers)
        el.addWidget(self.btnMap)
        el.addWidget(T.hint(I.DISCLAIMER))
        el.addStretch(1)
        for i in range(1, self.sub.count()):
            self.sub.setTabEnabled(i, False)

        self.cbSource.currentIndexChanged.connect(self.refresh)
        self.edLat.textChanged.connect(self.refresh)
        self.edLon.textChanged.connect(self.refresh)
        self.refresh()

    # ------------------------------------------------------------------ helpers
    def _setup_table(self, tb):
        tb.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        tb.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        tb.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        tb.setAlternatingRowColors(True)
        tb.verticalHeader().setVisible(False)
        tb.setWordWrap(False)
        tb.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)

    def _detail_table(self, headers):
        tb = QTableWidget(0, len(headers))
        tb.setHorizontalHeaderLabels(headers)
        self._setup_table(tb)
        tb.setSortingEnabled(True)
        tb.setMinimumHeight(200)
        tb.cellDoubleClicked.connect(lambda r, c, tb=tb: self._zoom_row(tb, r))
        return tb

    def _set_radius(self, meters):
        if meters >= 1000 or self.cbUnit.currentText() == "km":
            self.cbUnit.blockSignals(True)
            self.cbUnit.setCurrentText("km")
            self.cbUnit.blockSignals(False)
            self.spRadius.setValue(meters / 1000.0)
        else:
            self.spRadius.setValue(meters)

    def _unit_changed(self):
        v = self.spRadius.value()
        self.spRadius.setValue(v * 1000.0 if self.cbUnit.currentText() == "m" else v / 1000.0)

    def radius_m(self):
        v = self.spRadius.value()
        return v * 1000.0 if self.cbUnit.currentText() == "km" else v

    def _warn(self, t):
        QMessageBox.warning(self, "DHARMA", t)

    # ------------------------------------------------------------------ origem
    def _inputs(self):
        """(center lonlat, área ogr|None, processos, rótulo, gpkg do projeto|None) ou None."""
        key = SOURCES[self.cbSource.currentIndex()][0]
        pt = self.dock.project_tab
        if key == "project":
            gp = pt.active_gpkg
            if not gp:
                return None
            center, area, procs = I.project_inputs(gp)
            if center is None:
                return None
            name = os.path.splitext(os.path.basename(gp))[0]
            return center, area, procs, tr_("projeto <b>{0}</b>").format(html.escape(name)), gp
        if key == "preview":
            if not pt.result:
                return None
            _m, _p, res = pt.result
            procs = [c.get("processo", "") for c in res.get("claims", []) if c.get("papel") == "alvo"]
            return res["center"], res.get("area"), procs, tr_("área localizada (prévia)"), pt.active_gpkg
        try:
            lat = float(self.edLat.text().replace(",", "."))
            lon = float(self.edLon.text().replace(",", "."))
        except ValueError:
            return None
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return None
        return (lon, lat), None, [], tr_("ponto escolhido"), pt.active_gpkg

    def refresh(self):
        key = SOURCES[self.cbSource.currentIndex()][0]
        self.stack.setCurrentIndex(1 if key == "point" else 0)
        self.stack.setVisible(key == "point")
        pt = self.dock.project_tab
        # escolhe automaticamente a melhor origem disponível na primeira vez
        if key == "project" and not pt.active_gpkg and pt.result and not getattr(self, "_auto", False):
            self._auto = True
            self.cbSource.setCurrentIndex(1)
            return
        inp = self._inputs()
        if inp is None:
            msg = {"project": tr_("Nenhum projeto aberto – abra ou crie um na aba Projeto, ou use um ponto no mapa."),
                   "preview": tr_("Nenhuma área localizada – use <i>Localizar no SIGMINE</i> na aba Projeto."),
                   "point": tr_("Digite lat/long em graus decimais ou clique em <i>Escolher no mapa</i>.")}[key]
            self.lblSource.setText(msg)
            self.btnRun.setEnabled(False)
            self.rbArea.setEnabled(False)
        else:
            (lon, lat), area, procs, label, _gp = inp
            t = f"Centro: {label} – lat {lat:.5f}, lon {lon:.5f}"
            if procs:
                t += tr_(" · {0} processo(s) do projeto").format(len(procs))
            self.lblSource.setText(t)
            self.btnRun.setEnabled(True)
            self.rbArea.setEnabled(area is not None)
            if area is None:
                self.rbCenter.setChecked(True)
        self.ckSave.setEnabled(bool(pt.active_gpkg))
        bf = bases_folder()
        sig, occ, geo, us = self._base_paths()
        named = [("SIGMINE", sig), (tr_("Ocorrências Geobank"), occ), ("Geologia 1:1M", geo)] + \
                [(n, us.get(k)) for k, n in USGS_BASES]
        from .core import evidence_extra as EX
        ex = self._extra_paths()
        named += [(lab.replace(" (SGB)", ""), ex.get(k)) for _b, k, lab in EX.BASES]
        miss = [n for n, p in named if not p]
        self.lblBases.setText((tr_("<b>Bases (versão do dia):</b> ") + ", ".join(
            f"{n} {catalog.version_date(p) or ''}".strip() for n, p in named if p)
            + ("" if not miss else tr_(" · <b>faltando:</b> {0} – baixe na aba Bases para ter mais evidências").format(', '.join(miss))))
            if bf else tr_("Defina a pasta das bases na aba Bases."))

    def _base_paths(self):
        bf = bases_folder()
        if not bf:
            return None, None, None, {}
        try:
            bases = catalog.load(bf)
        except (OSError, ValueError):
            bases = []

        def latest(bid, pasta, pref):
            b = catalog.by_id(bases, bid) or {"id": bid, "pasta": pasta, "prefixo": pref}
            return catalog.latest(bf, b)
        return (latest("sigmine", "SIGMINE", "sigmine"),
                latest("sgb_ocorrencias", "SGB_OCORRENCIAS", "sgb_ocorrencias"),
                latest("sgb_geologia_1m", "SGB_GEOLOGIA_1M", "sgb_geologia_1m"),
                {k: latest(k, k.upper(), k) for k, _n in USGS_BASES})

    def _extra_paths(self):
        """{chave: GPKG} das bases complementares do SGB (geoquímica, estruturas, províncias, diamante)."""
        from .core import evidence_extra as EX
        bf = bases_folder()
        if not bf:
            return {}
        try:
            bases = catalog.load(bf)
        except (OSError, ValueError):
            bases = []
        out = {}
        for bid, key, _lab in EX.BASES:
            b = catalog.by_id(bases, bid) or {"id": bid, "pasta": bid.upper(), "prefixo": bid}
            p = catalog.latest(bf, b)
            if p:
                out[key] = p
        return out

    def pick_on_map(self):
        canvas = self.iface.mapCanvas()
        self._prev_tool = canvas.mapTool()
        self._tool = QgsMapToolEmitPoint(canvas)
        self._tool.canvasClicked.connect(self._picked)
        canvas.setMapTool(self._tool)
        self.lblSource.setText(tr_("Clique no mapa no ponto de interesse…"))

    def _picked(self, point, _button=None):
        canvas = self.iface.mapCanvas()
        src = canvas.mapSettings().destinationCrs()
        tr = QgsCoordinateTransform(src, QgsCoordinateReferenceSystem("EPSG:4674"), QgsProject.instance())
        p = tr.transform(point)
        self.edLat.setText(f"{p.y():.6f}")
        self.edLon.setText(f"{p.x():.6f}")
        if self._prev_tool is not None:
            canvas.setMapTool(self._prev_tool)
        else:
            canvas.unsetMapTool(self._tool)
        self.cbSource.setCurrentIndex(2)
        self.refresh()

    # ------------------------------------------------------------------ análise
    def run(self):
        inp = self._inputs()
        if inp is None:
            self._warn(tr_("Defina o ponto de partida (passo 1)."))
            return
        center, area, procs, label, gp = inp
        sig, occ, geo, usg = self._base_paths()
        if not any((sig, occ, geo)):
            self._warn(tr_("Nenhuma base encontrada. Baixe SIGMINE, Ocorrências minerais e Geologia 1:1M na aba Bases."))
            return
        from .core import evidence_extra as EX
        ex = self._extra_paths()
        QgsSettings().setValue(S_RADIUS, self.radius_m())
        QgsSettings().setValue("DHARMA/intel_block_ha", self.spBlock.value())
        QgsSettings().setValue("DHARMA/intel_detail2", self.ckDetail.isChecked())
        QgsSettings().setValue("DHARMA/intel_aero", self.ckAero.isChecked())
        from .core import geophys as GP
        aero = GP.project_files(os.path.dirname(gp)) if gp and self.ckAero.isChecked() else []
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self._cancel, self._t0 = False, time.time()
        self._log = None
        if gp:     # registro das etapas com o tempo de cada uma (para achar onde demora)
            try:
                d = os.path.join(os.path.dirname(gp), "DHARMA_intel")
                os.makedirs(d, exist_ok=True)
                self._log = os.path.join(d, "analise_log.txt")
                with open(self._log, "w", encoding="utf-8") as fh:
                    fh.write(tr_("DHARMA – análise de {0} – raio {1:.0f} m – detalhe SGB: {2}\n").format(label, self.radius_m(), 'sim' if self.ckDetail.isChecked() else 'não'))
            except OSError:
                self._log = None
        self.btnStop.setEnabled(True)
        self.btnRun.setEnabled(False)
        det_gpkg, det_fetch = None, None
        if self.ckDetail.isChecked():
            from .core import geology_detail as GD
            det_gpkg = (os.path.join(os.path.dirname(gp), "geologia_detalhe_sgb.gpkg") if gp else
                        os.path.join(QgsProcessingUtils.tempFolder(), "dharma_geologia_detalhe_sgb.gpkg"))
            try:
                det_fetch = GD.fetch(GD.bbox_of(center, self.radius_m(), area), det_gpkg, say=self._progress)
            except I.Cancelled:
                self._finish_run(tr_("Análise interrompida."))
                return
            except Exception as e:  # noqa: BLE001 – sem a de detalhe a análise segue com a 1:1M
                det_fetch = {"layers": {}, "notes": [tr_("geologia de detalhe não baixada ({0})").format(e)], "cache": []}
        try:
            self.res = I.analyze(center, self.radius_m(), sigmine=sig, occurrences=occ, geology=geo,
                                 geology_detail=det_gpkg,
                                 area_geo=area, from_area=self.rbArea.isChecked(), project_processes=procs,
                                 include_construction=self.ckConstr.isChecked(),
                                 block_ha=self.spBlock.value(), min_ha=self.spMin.value(),
                                 usgs=[p for p in usg.values() if p], extra=ex, aero=aero,
                                 feedback=self._progress)
            self.res["label"] = label
            if det_fetch is not None:
                self.res.setdefault("geology_detail", {})["download"] = det_fetch
            self.res["when"] = datetime.datetime.now().strftime("%d/%m/%Y %H:%M")
            self.res["bases"] = {"SIGMINE": sig, "Ocorrências": occ, "Geologia 1:1M": geo,
                                 **{n: usg.get(k) for k, n in USGS_BASES},
                                 **{lab: ex.get(k) for _b, k, lab in EX.BASES},
                                 **({"Geologia de detalhe (SGB)": det_gpkg} if det_gpkg and os.path.exists(det_gpkg)
                                    else {})}
            self._gp = gp
            self._write_output(gp)
        except I.Cancelled:
            self._finish_run(tr_("Análise interrompida."))
            return
        except Exception as e:  # noqa: BLE001 – mostra qualquer falha ao usuário
            self._finish_run("")
            self._warn(tr_("Falha na análise: {0}").format(e))
            return
        self._finish_run(None)
        self._progress_log(tr_("análise concluída em {0:.0f} s").format(time.time() - self._t0))
        self.refresh()
        self.show_results()
        self.load_layers()
        self.targeting.run()
        self.kpi["targets"].set(len((self.targeting.result or {}).get("rows", [])))

    def _finish_run(self, msg):
        QApplication.restoreOverrideCursor()
        self.btnStop.setEnabled(False)
        self.btnRun.setEnabled(True)
        if msg:
            self.lblBases.setText(f"<b>{html.escape(msg)}</b>")
            self._progress_log(msg)

    def _progress_log(self, msg):
        if self._log:
            try:
                with open(self._log, "a", encoding="utf-8") as fh:
                    fh.write(f"{datetime.datetime.now():%H:%M:%S}  +{time.time() - self._t0:6.1f} s  {msg}\n")
            except OSError:
                pass

    def project_gpkg(self):
        return self._gp

    def zoom_wkt(self, wkt):
        tb = QTableWidget(1, 1)
        it = QTableWidgetItem("")
        it.setData(Qt.ItemDataRole.UserRole, wkt)
        tb.setItem(0, 0, it)
        self._zoom_row(tb, 0)

    def _stop(self):
        self._cancel = True
        self.lblBases.setText("<b>Parando…</b>")

    def _progress(self, msg):
        if msg is not None:
            el = time.time() - self._t0
            self.lblBases.setText(f"<b>Analisando ({el:.0f} s):</b> {html.escape(msg)}")
            if self._log:
                try:
                    with open(self._log, "a", encoding="utf-8") as fh:
                        fh.write(f"{datetime.datetime.now():%H:%M:%S}  +{el:6.1f} s  {msg}\n")
                except OSError:
                    pass
        QApplication.processEvents()
        if self._cancel:
            self._cancel = False
            raise I.Cancelled()

    def _write_output(self, gp):
        if gp and self.ckSave.isChecked() and self.ckSave.isEnabled():
            out = gp
        else:
            out = os.path.join(QgsProcessingUtils.tempFolder(),
                               f"dharma_intel_{datetime.datetime.now():%Y%m%d_%H%M%S}.gpkg")
            ogr.GetDriverByName("GPKG").CreateDataSource(out)
        # camadas do QGIS que apontam para o arquivo seguram o banco: remove antes de regravar
        self._remove_group()
        I.save(out, self.res)
        self.gpkg_out = out

    def show_results(self):
        r = self.res
        L = r["landscape"]
        self.kpi["occ"].set(len(r["occurrences"]))
        self.kpi["dep"].set(f"{L['n_deposits']} / {len(L['mines'])}")
        self.kpi["claims"].set(sum(not c["do_projeto"] for c in r["claims"]))
        self.kpi["free"].set(f"{L['free_pct']:.0f}%")
        self.kpi["avail"].set(len(L["available"]))

        pot = r["potential"]
        self.tblPot.clearSelection()
        self.tblPot.setRowCount(0)
        self.tblPot.setRowCount(len(pot))
        for i, p in enumerate(pot):
            it = _item(tr_(p["bem"]))
            it.setIcon(_swatch(styles.substance_rgb(p["bem"])))
            it.setData(Qt.ItemDataRole.UserRole, p["bem"])
            f = it.font()
            f.setBold(i < 3)
            it.setFont(f)
            self.tblPot.setItem(i, 0, it)
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(int(round(p["nota"])))
            bar.setFormat("%v")
            bar.setMaximumHeight(18)
            bar.setStyleSheet(f"QProgressBar {{ border: 1px solid palette(mid); border-radius: 4px; "
                              f"text-align: center; background: palette(base); }} "
                              f"QProgressBar::chunk {{ background: {CONF_RGB[p['confianca']]}; border-radius: 3px; }}")
            bar.setToolTip(tr_("ocorrências {0:.2f} · processos {1:.2f} · litologia {2:.2f}").format(p['s_occ'], p['s_claim'], p['s_litho']))
            self.tblPot.setCellWidget(i, 1, bar)
            c = _item(tr_(p["confianca"]))
            c.setForeground(QColor(CONF_RGB[p["confianca"]]))
            self.tblPot.setItem(i, 2, c)
            e = _item(p["evidencias"])
            e.setToolTip(p["evidencias"])
            self.tblPot.setItem(i, 3, e)
        self.tblPot.setColumnWidth(1, 110)


        steps = "".join(f"<li>{s}</li>" for s in I.next_steps(r))
        self.txt.setHtml(tr_("<div style='font-size:12px'>{0}<p><b>Próximos passos sugeridos</b></p><ol>{1}</ol></div>").format(r['summary'], steps))

        def fill(tb, rows, cols, geoms=None):
            tb.setSortingEnabled(False)
            tb.setRowCount(len(rows))
            for i, row in enumerate(rows):
                for j, v in enumerate(cols(row)):
                    num = isinstance(v, (int, float)) and not isinstance(v, bool)
                    it = QTableWidgetItem()
                    if num:
                        it.setData(Qt.ItemDataRole.DisplayRole, round(float(v), 2))
                        it.setTextAlignment(int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
                    else:
                        it.setText("" if v is None else str(v))
                        it.setToolTip(it.text())
                    if j == 0 and geoms is not None:
                        it.setData(Qt.ItemDataRole.UserRole, row.get("geom").ExportToWkt() if row.get("geom") else None)
                    tb.setItem(i, j, it)
            tb.setSortingEnabled(True)

        fill(self.tblOcc, r["occurrences"], lambda o: (
            o["substancias"], o["importancia"], o["status"], o["hospedeira"],
            ", ".join(x for x in (o["toponimia"], o["municipio"]) if x), o["dist_km"],
            ("USGS" if o.get("fonte", "").startswith("USGS") else
             "Geobank + USGS" if o.get("confirmado_usgs") else "Geobank")), geoms=True)
        fill(self.tblClaims, r["claims"], lambda c: (
            c["processo"] + (tr_("  ★ projeto") if c["do_projeto"] else ""), c["fase"], c["substancia"],
            c["titular"], c["area_ha"], c["dist_km"]), geoms=True)
        fill(self.tblLitho, r["lithologies"], lambda x: (
            x["sigla"], x["nome"], x["litotipos"], x["idade"], x["pct_area"], x["pct_buffer"], x["afinidade"]),
            geoms=True)
        fill(self.tblHold, L["holders"], lambda h: (h["titular"], h["n"], h["area_ha"], h["lavra"], h["substancias"]))
        fill(self.tblAvail, L["available"], lambda c: (c["processo"], c["substancia"], c["area_ha"], c["dist_km"]),
             geoms=True)
        for tb, col in ((self.tblOcc, 5), (self.tblClaims, 5), (self.tblAvail, 3)):
            tb.sortByColumn(col, Qt.SortOrder.AscendingOrder)
        self.tblLitho.sortByColumn(4, Qt.SortOrder.DescendingOrder)
        self.tblHold.sortByColumn(2, Qt.SortOrder.DescendingOrder)
        self.detail.setTabText(0, tr_("Ocorrências ({0})").format(len(r['occurrences'])))
        self.detail.setTabText(1, tr_("Processos ({0})").format(len(r['claims'])))
        self.detail.setTabText(2, f"Litologias ({len(r['lithologies'])})")
        self.detail.setTabText(3, f"Titulares ({len(L['holders'])})")
        self.detail.setTabText(4, f"Disponibilidade ({len(L['available'])})")
        self.results.setVisible(True)
        for i in range(1, self.sub.count()):
            self.sub.setTabEnabled(i, True)
        self.heat.on_result()
        self.export.on_result()

    # ------------------------------------------------------------------ mapa
    def _remove_group(self):
        root = QgsProject.instance().layerTreeRoot()
        g = root.findGroup(GROUP)
        if g is not None:
            ids = [n.layerId() for n in g.findLayers()]
            root.removeChildNode(g)
            QgsProject.instance().removeMapLayers(ids)
        self.layers = {}
        if hasattr(self, "targeting"):
            self.targeting.layer = None

    def load_layers(self):
        if not self.res or not self.gpkg_out:
            return
        self._remove_group()
        prj = QgsProject.instance()
        root = prj.layerTreeRoot()
        group = root.insertGroup(0, GROUP)
        spec = [("intel_alvos", tr_("Candidatos a alvo (pré-seleção)"), self._style_targets),
                ("intel_ocorrencias", tr_("Ocorrências no raio"), self._style_occ),
                ("intel_processos", tr_("Processos no raio"), self._style_claims),
                ("intel_buffer", tr_("Raio de busca ({0})").format(I._fmt_r(self.res['radius_m'])), self._style_buffer),
                ("intel_geoq_regional", tr_("Geoquímica regional SGB (positivos por bem)"), self._style_geoq),
                ("intel_aerogeofisica", tr_("Aerogeofísica SGB (células anômalas)"), self._style_aero),
                ("intel_estruturas", "Estruturas (cisalhamento, falhas)", self._style_struct),
                ("intel_provincias", tr_("Províncias minerais"), self._style_prov),
                ("intel_litologias", tr_("Litologias no raio"), self._style_litho)]
        present = _gpkg_layers(self.gpkg_out)
        for lname, title, fn in spec:
            if present is not None and lname not in present:
                continue
            lyr = QgsVectorLayer(f"{self.gpkg_out}|layername={lname}", title, "ogr")
            if not lyr.isValid() or lyr.featureCount() == 0:
                continue
            fn(lyr)
            prj.addMapLayer(lyr, False)
            node = group.addLayer(lyr)
            node.setExpanded(False)
            if lname == "intel_litologias":
                node.setItemVisibilityChecked(False)   # a geologia de fundo já está no mapa
            self.layers[lname] = lyr
        buf = self.layers.get("intel_buffer")
        if buf is not None:
            canvas = self.iface.mapCanvas()
            tr = QgsCoordinateTransform(buf.crs(), canvas.mapSettings().destinationCrs(), prj)
            ext = tr.transformBoundingBox(buf.extent())
            ext.scale(1.08)
            canvas.setExtent(ext)
            canvas.refresh()

    def _style_geoq(self, lyr):
        cats = []
        for bem in sorted({f["bem"] for f in lyr.getFeatures()}):
            from .styles import substance_rgb
            c = substance_rgb(bem)
            r, g, b = (int(v) for v in tuple(c)[:3])
            sym = QgsMarkerSymbol.createSimple({"name": "triangle", "color": f"{r},{g},{b}",
                                                "outline_color": "40,40,40", "size": "2.6"})
            cats.append(QgsRendererCategory(bem, sym, tr_("{0} (geoquímica regional)").format(bem)))
        lyr.setRenderer(QgsCategorizedSymbolRenderer("bem", cats))

    def _style_aero(self, lyr):
        cats = []
        shapes = {"K/Th": ("diamond", "230,120,0"), "urânio": ("star", "40,170,40"),
                  "tório": ("pentagon", "150,60,200"), "magnético": ("square", "200,30,30")}
        for fonte in sorted({f["fonte"] for f in lyr.getFeatures()}):
            name, color = next((v for k, v in shapes.items() if k in str(fonte)), ("circle", "90,90,90"))
            sym = QgsMarkerSymbol.createSimple({"name": name, "color": color, "outline_color": "40,40,40",
                                                "size": "2.4"})
            cats.append(QgsRendererCategory(fonte, sym, str(fonte)))
        lyr.setRenderer(QgsCategorizedSymbolRenderer("fonte", cats))

    def _style_struct(self, lyr):
        root = QgsRuleBasedRenderer.Rule(None)
        for expr, label, color, width, style in (
                (tr_("\"tipo\" LIKE '%cisalh%'"), tr_("Zona de cisalhamento"), "180,0,0", "0.7", "solid"),
                (tr_("\"tipo\" LIKE '%empurr%' OR \"tipo\" LIKE '%transcorr%' OR \"tipo\" LIKE '%falha%'"),
                 tr_("Falha / empurrão"), "60,60,60", "0.5", "solid"),
                ("ELSE", "Lineamento / outras", "120,120,120", "0.3", "dash")):
            sym = QgsLineSymbol.createSimple({"line_color": color, "line_width": width, "line_style": style})
            rule = QgsRuleBasedRenderer.Rule(sym, 0, 0, "" if expr == "ELSE" else expr, label)
            if expr == "ELSE":
                rule.setIsElse(True)
            root.appendChild(rule)
        lyr.setRenderer(QgsRuleBasedRenderer(root))

    def _style_prov(self, lyr):
        lyr.renderer().setSymbol(QgsFillSymbol.createSimple({"color": "0,0,0,0", "outline_color": "150,60,170",
                                                             "outline_width": "0.6", "outline_style": "dash"}))

    def _style_targets(self, lyr):
        from qgis.core import (QgsPalLayerSettings, QgsTextBufferSettings, QgsTextFormat,
                               QgsVectorLayerSimpleLabeling)
        root = QgsRuleBasedRenderer.Rule(None)
        free = QgsFillSymbol.createSimple({"color": "46,157,91,0", "outline_color": "30,130,70",
                                           "outline_width": "0.5"})
        try:
            from qgis.core import QgsLinePatternFillSymbolLayer
            hatch = QgsLinePatternFillSymbolLayer()
            hatch.setLineAngle(45)
            hatch.setDistance(1.6)
            hatch.setColor(QColor(46, 157, 91))
            hatch.setLineWidth(0.25)
            free.appendSymbolLayer(hatch)
        except Exception:  # noqa: BLE001 – sem hachura, fica o contorno
            free.setColor(QColor(46, 157, 91, 60))
        disp = QgsFillSymbol.createSimple({"color": "46,157,91,35", "outline_color": "20,110,55",
                                           "outline_width": "0.8", "outline_style": "dash"})
        for expr, label, sym in ((tr_("\"tipo\" = 'Área livre'"), tr_("Área livre (sem processo)"), free),
                                 (tr_("lower(\"tipo\") LIKE '%disponib%'"), "Disponibilidade / apta", disp)):
            root.appendChild(QgsRuleBasedRenderer.Rule(sym, 0, 0, expr, label))
        lyr.setRenderer(QgsRuleBasedRenderer(root))
        pal = QgsPalLayerSettings()
        pal.fieldName = "'#' || \"rank\" || ' ' || " + field_expr("bem", lyr.uniqueValues(lyr.fields().indexOf("bem"))) + " || ' (' || round(\"nota\") || ')'"
        pal.isExpression = True
        fmt = QgsTextFormat()
        fmt.setSize(8.5)
        fmt.setColor(QColor(15, 90, 45))
        f = fmt.font()
        f.setBold(True)
        fmt.setFont(f)
        buf = QgsTextBufferSettings()
        buf.setEnabled(True)
        buf.setSize(0.9)
        buf.setColor(QColor(255, 255, 255))
        fmt.setBuffer(buf)
        pal.setFormat(fmt)
        lyr.setLabeling(QgsVectorLayerSimpleLabeling(pal))
        lyr.setLabelsEnabled(True)

    def _style_occ(self, lyr):
        styles.style_occurrences(lyr)
        # USGS em quadrado; ocorrência do Geobank confirmada pelo USGS com contorno grosso
        try:
            from qgis.core import QgsProperty, QgsSymbolLayer
            P = getattr(QgsSymbolLayer, "Property", QgsSymbolLayer)
            name_p = getattr(P, "Name", None) or getattr(QgsSymbolLayer, "PropertyName")
            width_p = getattr(P, "StrokeWidth", None) or getattr(QgsSymbolLayer, "PropertyStrokeWidth")
            r = lyr.renderer()
            for i, cat in enumerate(r.categories()):
                sym = cat.symbol().clone()
                sl = sym.symbolLayer(0)
                sl.setDataDefinedProperty(name_p, QgsProperty.fromExpression(
                    "CASE WHEN \"fonte\" LIKE 'USGS%' THEN 'square' ELSE 'circle' END"))
                sl.setDataDefinedProperty(width_p, QgsProperty.fromExpression(
                    "CASE WHEN \"confirmado_usgs\" = 1 OR \"fonte\" LIKE 'USGS%' THEN 0.5 ELSE 0.2 END"))
                r.updateCategorySymbol(i, sym)
        except (AttributeError, ImportError):
            pass

    def _style_litho(self, lyr):
        styles.style_geology(lyr)
        lyr.setOpacity(0.55)

    def _style_buffer(self, lyr):
        sym = QgsFillSymbol.createSimple({"color": "0,0,0,0", "outline_color": T.ACCENT,
                                          "outline_width": "0.7", "outline_style": "dash"})
        lyr.renderer().setSymbol(sym)

    def _style_claims(self, lyr):
        root = QgsRuleBasedRenderer.Rule(None)
        rules = [
            ('"do_projeto" = 1', tr_("Processo do projeto"), "215,48,39,70", "215,48,39", "0.7"),
            ('lower("fase") LIKE \'%disponibilidade%\'', "Disponibilidade (oportunidade)", "46,157,91,60",
             "46,157,91", "0.45"),
            ('lower("fase") LIKE \'%lavra%\'', tr_("Lavra / requerimento de lavra"), "232,169,58,40", "200,120,20", "0.4"),
            ("ELSE", tr_("Outros processos"), "0,0,0,0", "60,60,60", "0.26"),
        ]
        for expr, label, fill, line, w in rules:
            sym = QgsFillSymbol.createSimple({"color": fill, "outline_color": line, "outline_width": w})
            rule = QgsRuleBasedRenderer.Rule(sym, 0, 0, "" if expr == "ELSE" else expr, label)
            if expr == "ELSE":
                rule.setIsElse(True)
            root.appendChild(rule)
        lyr.setRenderer(QgsRuleBasedRenderer(root))
        # destaque só no contorno (QGIS ≥ 3.34); nas versões antigas fica a cor de seleção padrão
        try:
            from qgis.core import Qgis
            props = lyr.selectionProperties()
            props.setSelectionSymbol(QgsFillSymbol.createSimple(
                {"color": "255,230,0,45", "outline_color": "255,200,0", "outline_width": "0.9"}))
            props.setSelectionRenderingMode(Qgis.SelectionRenderingMode.CustomSymbol)
        except (AttributeError, ImportError):
            pass

    def _focus_commodity(self):
        rows = self.tblPot.selectionModel().selectedRows() if self.tblPot.selectionModel() else []
        if not rows:
            return
        bem = self.tblPot.item(rows[0].row(), 0).data(Qt.ItemDataRole.UserRole)
        safe = bem.replace("'", "''")
        occ = self.layers.get("intel_ocorrencias")
        cl = self.layers.get("intel_processos")
        n_o = n_c = 0
        ext = None
        if occ is not None:
            occ.selectByExpression(f"\"substancias\" LIKE '%{safe}%'")
            n_o = occ.selectedFeatureCount()
            if n_o:
                ext = QgsRectangle(occ.boundingBoxOfSelected())
                ext_crs = occ.crs()
        if cl is not None:
            cl.selectByExpression(f"\"substancia\" LIKE '%{safe}%'")
            n_c = cl.selectedFeatureCount()
            if n_c:
                bb = cl.boundingBoxOfSelected()
                if ext is None:
                    ext, ext_crs = QgsRectangle(bb), cl.crs()
                else:
                    ext.combineExtentWith(bb)
        if ext is not None and not ext.isEmpty():
            canvas = self.iface.mapCanvas()
            tr = QgsCoordinateTransform(ext_crs, canvas.mapSettings().destinationCrs(), QgsProject.instance())
            ext = tr.transformBoundingBox(ext)
            ext.scale(1.2)
            canvas.setExtent(ext)
        self.lblFocus.setText(tr_("No mapa: <b>{0}</b> – {1} ocorrência(s) e {2} processo(s) em destaque (amarelo).").format(html.escape(bem), n_o, n_c))
        self.iface.mapCanvas().refresh()

    def _clear_focus(self):
        occ = self.layers.get("intel_ocorrencias")
        cl = self.layers.get("intel_processos")
        for lyr in (occ, cl):
            if lyr is not None:
                lyr.removeSelection()
        self.tblPot.clearSelection()
        self.lblFocus.setText(tr_("Selecione um bem para destacá-lo no mapa."))
        self.iface.mapCanvas().refresh()

    def _zoom_row(self, tb, row):
        it = tb.item(row, 0)
        wkt = it.data(Qt.ItemDataRole.UserRole) if it else None
        if not wkt:
            return
        g = QgsGeometry.fromWkt(wkt)
        canvas = self.iface.mapCanvas()
        tr = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4674"),
                                    canvas.mapSettings().destinationCrs(), QgsProject.instance())
        g.transform(tr)
        ext = g.boundingBox()
        if ext.width() == 0 or ext.height() == 0:
            c = ext.center()
            d = 1500 if canvas.mapSettings().destinationCrs().isGeographic() is False else 0.015
            ext = QgsRectangle(c.x() - d, c.y() - d, c.x() + d, c.y() + d)
        else:
            ext.scale(1.3)
        canvas.setExtent(ext)
        canvas.flashGeometries([g], canvas.mapSettings().destinationCrs())
        canvas.refresh()

    # ------------------------------------------------------------------ exportação
    def _default_dir(self):
        return os.path.dirname(self.gpkg_out) if self.gpkg_out and not self.gpkg_out.startswith(
            QgsProcessingUtils.tempFolder()) else os.path.expanduser("~")

    def export_report(self):
        if not self.res:
            return
        path, _ = QFileDialog.getSaveFileName(self, tr_("Salvar relatório"), os.path.join(
            self._default_dir(), "dharma_data_intelligence.html"), "HTML (*.html)")
        if not path:
            return
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(report_html(self.res))
        QMessageBox.information(self, "DHARMA", tr_("Relatório salvo em:\n{0}").format(path))

    def export_csv(self):
        if not self.res:
            return
        folder = QFileDialog.getExistingDirectory(self, tr_("Pasta para as tabelas"), self._default_dir())
        if not folder:
            return
        import csv
        L = self.res["landscape"]
        sets = {"potencial": (self.res["potential"], ["bem", "nota", "confianca", "linhas", "s_occ", "s_claim",
                                                      "s_litho", "evidencias"]),
                "ocorrencias": (self.res["occurrences"], ["substancias", "importancia", "status", "hospedeira",
                                                          "morfologia", "toponimia", "municipio", "dist_km"]),
                "processos": (self.res["claims"], ["processo", "fase", "substancia", "titular", "uso",
                                                   "area_ha", "do_projeto", "dist_km"]),
                "litologias": (self.res["lithologies"], ["sigla", "nome", "litotipos", "idade", "pct_area",
                                                         "pct_buffer", "afinidade"]),
                "alvos": (self.res.get("targets", []), ["rank", "tipo", "bem", "nota", "area_ha", "processo",
                                                        "unidade", "dist_km", "justificativa"]),
                "titulares": (L["holders"], ["titular", "n", "area_ha", "lavra", "substancias"])}
        tgr = (self.res.get("targeting") or {}).get("rows")
        if tgr:
            from .core import targeting as TG
            sets["targeting"] = (tgr, ["rank", "tipo", "bem", "processo", "situacao", "area_ha", "nota",
                                       "confianca", "restricao_pct", "motivos", "alertas"]
                                 + [f"c_{k}" for k in TG.CRIT_KEYS])
        for name, (rows, cols) in sets.items():
            with open(os.path.join(folder, f"intel_{name}.csv"), "w", newline="", encoding="utf-8-sig") as fh:
                w = csv.writer(fh, delimiter=";")
                w.writerow(cols)
                for r in rows:
                    w.writerow([str(r.get(c, "")).replace(".", ",") if isinstance(r.get(c), float) else r.get(c, "")
                                for c in cols])
        QMessageBox.information(self, "DHARMA", tr_("{0} tabelas salvas em:\n{1}").format(len(sets), folder))


# ----------------------------------------------------------------------
def report_html(res):
    """Relatório autocontido (abre em qualquer navegador, imprime em PDF)."""
    e = html.escape
    L = res["landscape"]
    lon, lat = res["center"]
    rows = []
    for p in res["potential"][:15]:
        col = CONF_RGB[p["confianca"]]
        rows.append(f"<tr><td><b>{e(tr_(p['bem']))}</b></td><td><div class='bar'><span style='width:{p['nota']:.0f}%;"
                    f"background:{col}'></span></div>{p['nota']:.0f}</td><td style='color:{col}'>{tr_(p['confianca'])}</td>"
                    f"<td>{e(p['evidencias'])}</td></tr>")
    occ = "".join(f"<tr><td>{e(o['substancias'])}</td><td>{e(o['importancia'])}</td><td>{e(o['status'])}</td>"
                  f"<td>{e(o['toponimia'] or o['municipio'])}</td><td>{o['dist_km']:.1f}</td></tr>"
                  for o in res["occurrences"][:40])
    lit = "".join(f"<tr><td><b>{e(x['sigla'])}</b> {e(x['nome'])}</td><td>{e(x['litotipos'])}</td>"
                  f"<td>{x['pct_area']:.0f}%</td><td>{x['pct_buffer']:.0f}%</td></tr>" for x in res["lithologies"][:15])
    hold = "".join(f"<tr><td>{e(h['titular'])}</td><td>{h['n']}</td><td>{h['area_ha']:,.0f}</td>"
                   f"<td>{e(h['substancias'])}</td></tr>" for h in L["holders"][:12])
    steps = "".join(f"<li>{s}</li>" for s in I.next_steps(res))
    tgt = "".join(f"<tr><td>{t['rank']}</td><td>{e(tr_(t['tipo']))}</td><td><b>{e(tr_(t['bem']))}</b></td><td>{t['nota']:.0f}</td>"
                  f"<td>{t['area_ha']:,.0f}</td><td>{e(t['processo'])}</td><td>{e(t['justificativa'])}</td></tr>"
                  for t in res.get("targets", []))
    bases = "".join(f"<li>{e(k)}: {e(os.path.basename(v)) if v else 'não usada'}</li>" for k, v in res.get("bases", {}).items())
    return tr_("<!DOCTYPE html><html lang=\"pt-BR\"><head><meta charset=\"utf-8\">\n<title>DHARMA – Data Intelligence</title><style>\nbody{{font-family:-apple-system,Segoe UI,Roboto,sans-serif;max-width:980px;margin:24px auto;color:#222;padding:0 16px}}\nheader{{background:#0b1220;color:#fff;padding:18px 22px;border-radius:10px}}\nheader h1{{margin:0;font-size:22px;letter-spacing:2px}} header p{{margin:4px 0 0;color:#9fd8e8;font-size:13px}}\nh2{{color:{0};border-bottom:2px solid {1};padding-bottom:4px;margin-top:28px}}\n.kpis{{display:grid;grid-template-columns:repeat(7,1fr);gap:8px;margin-top:16px}}\n.kpi{{border:1px solid #ddd;border-radius:8px;text-align:center;padding:8px}}\n.kpi b{{display:block;font-size:22px;color:{2}}} .kpi span{{font-size:11px;color:#666}}\ntable{{border-collapse:collapse;width:100%;font-size:13px}} th,td{{border-bottom:1px solid #eee;padding:5px 6px;text-align:left;vertical-align:top}}\nth{{background:#f4f7f9}} .bar{{display:inline-block;width:90px;height:10px;background:#eee;border-radius:5px;margin-right:6px;vertical-align:middle}}\n.bar span{{display:block;height:10px;border-radius:5px}} .note{{font-size:12px;color:#666;margin-top:24px}}\n</style></head><body>\n<header><h1>DHARMA · DATA INTELLIGENCE</h1><p>{3} · lat {4:.5f}, lon {5:.5f} ·\nraio {6} {7} · {8}</p></header>\n<div class=\"kpis\">\n<div class=\"kpi\"><b>{9}</b><span>ocorrências</span></div>\n<div class=\"kpi\"><b>{10}</b><span>depósitos</span></div>\n<div class=\"kpi\"><b>{11}</b><span>processos vizinhos</span></div>\n<div class=\"kpi\"><b>{12:.0f}%</b><span>sem processo</span></div>\n<div class=\"kpi\"><b>{13}</b><span>disponibilidade</span></div>\n<div class=\"kpi\"><b>{14}</b><span>áreas ranqueadas</span></div></div>\n<h2>Leitura</h2>{15}\n<h2>Potencial mineral sugerido</h2><table><tr><th>Bem</th><th>Nota</th><th>Confiança</th><th>Evidências</th></tr>{16}</table>\n{17}\n<p class=\"note\">Blocos livres = sem processo no SIGMINE na data do download. Confirme na ANM antes de protocolar; limite usual de 2.000 ha por requerimento de pesquisa (10.000 ha na Amazônia Legal).</p>\n<h2>Próximos passos sugeridos</h2><ol>{18}</ol>\n<h2>Geologia</h2><table><tr><th>Unidade</th><th>Litotipos</th><th>% área</th><th>% raio</th></tr>{19}</table>\n<h2>Ocorrências minerais</h2><table><tr><th>Substâncias</th><th>Importância</th><th>Status</th><th>Local</th><th>km</th></tr>{20}</table>\n<h2>Titulares vizinhos</h2><table><tr><th>Titular</th><th>Processos</th><th>Área (ha)</th><th>Substâncias</th></tr>{21}</table>\n<p class=\"note\"><b>Bases:</b></p><ul class=\"note\">{22}</ul>\n<p class=\"note\">{23} Nota de 0 a 100, só geológica = 45% ocorrências e depósitos + 30% litologia + 25% lavras do bem; quando há\nbases complementares do SGB entram também geoquímica regional (12%), província mineral (5%) e estruturas (8%, só bens\nde controle estrutural), com os pesos renormalizados, e bônus quando linhas independentes convergem. Confiança: alta = 3 linhas de evidência, média = 2, baixa = 1.</p>\n<p class=\"note\">Gerado pelo plugin DHARMA v{24} para QGIS · {25}.</p></body></html>").format(T.ACCENT, T.ACCENT, T.ACCENT, res.get('label', ''), lat, lon, I._fmt_r(res['radius_m']), 'do limite da área' if res['from_area'] else 'do centro', res.get('when', ''), len(res['occurrences']), L['n_deposits'], sum(not c['do_projeto'] for c in res['claims']), L['free_pct'], len(L['available']), len((res.get('targeting') or {}).get('rows', [])) or len(res.get('targets', [])), res['summary'], ''.join(rows), report_section(res.get('targeting')) or ('<h2>Alvos para novos requerimentos</h2><table><tr><th>#</th><th>Tipo</th><th>Bem</th><th>Nota</th><th>Área (ha)</th><th>Processo</th><th>Por quê</th></tr>' + tgt + '</table>'), steps, lit, occ, hold, bases, e(I.DISCLAIMER), metadata_value('version'), CREDIT)


def _gpkg_layers(path):
    """Nomes das tabelas de feições do GeoPackage (None se não der para ler)."""
    import sqlite3
    try:
        con = sqlite3.connect(path)
        try:
            return {r[0] for r in con.execute("SELECT table_name FROM gpkg_contents")}
        finally:
            con.close()
    except sqlite3.Error:
        return None
