# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Painel DHARMA: banco de sondagem collar → survey → litho → assays.

Toda gravação passa pelo núcleo (core/): validação primeiro, depois escrita
numa transação no GeoPackage. Funciona igual no Windows e no macOS.
"""
from .core.i18n import tr_
import csv
import os
import sqlite3

from qgis.core import QgsCoordinateReferenceSystem, QgsProject, QgsVectorLayer
from qgis.PyQt import QtCore, QtWidgets, uic
from qgis.PyQt.QtCore import QDate
from qgis.PyQt.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from .core import io_tables, schema, validation
from .core.crs import DATUMS_GLOBAL, all_utm_zones, utm_epsg
import logging
_LOG = logging.getLogger("dharma")

FORM_CLASS, _ = uic.loadUiType(os.path.join(os.path.dirname(__file__), "dockwidget_base.ui"))

VERSION = "1.0.1"
TITLE = "DHARMA"
YES, NO = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
EMPTY_DATE = QDate(1900, 1, 1)
TABLE_FILTER = io_tables.FILE_FILTER

# campos de cada tabela que o import procura nas planilhas
IMPORT_FIELDS = {t: [n for n, _ in schema.TABLES[t]] for t in schema.DATA_TABLES}
REQUIRED = {
    "collar": ["hole_id", "x", "y"],
    "survey": ["hole_id", "depth"],
    "litho": ["hole_id", "from_m", "to_m"],
    "assays": ["hole_id", "from_m", "to_m"],
}


class _SubTabs(QtWidgets.QWidget):
    """Subabas roláveis; on_db repassa para cada página."""

    def __init__(self, pages, T):
        super().__init__()
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.sub = QtWidgets.QTabWidget()
        self.sub.setDocumentMode(True)
        self.pages = [w for w, *_ in pages]
        for w, title, ic in pages:
            sc = QtWidgets.QScrollArea()
            sc.setWidgetResizable(True)
            sc.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
            sc.setWidget(w)
            self.sub.addTab(sc, T.icon(ic), title)
        lay.addWidget(self.sub)

    def on_db(self):
        for w in self.pages:
            if hasattr(w, "on_db"):
                w.on_db()


class DharmaDockWidget(QtWidgets.QDockWidget, FORM_CLASS):

    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.setupUi(self)
        self.gpkg_path = None
        self.project_epsg = None
        self.layers = {}

        self.setWindowTitle(TITLE)
        self.setObjectName("DharmaDockWidget")   # o QGIS lembra posição/tamanho entre sessões
        self.lblStatus.setText(f"DHARMA v{VERSION} – developed by Gustavo Kiefer, Geologist")
        self.grpCRS.setTitle(tr_("Coordenadas de entrada (datum e zona UTM do GPS/levantamento)"))
        self.lblProjectCrs = QtWidgets.QLabel(tr_("CRS do projeto: — (conecte um banco)"))
        self.lblProjectCrs.setWordWrap(True)
        self.grpConn.layout().addWidget(self.lblProjectCrs)
        hf = QtWidgets.QHBoxLayout()
        hf.addWidget(QtWidgets.QLabel(tr_("Furos no mapa:")))
        self.comboHoleFilter = QtWidgets.QComboBox()
        self.comboHoleFilter.addItem(tr_("Todos os tipos"), None)
        for code, label, _rgb in schema.HOLE_TYPES:
            self.comboHoleFilter.addItem(label, code)
        self.comboHoleFilter.currentIndexChanged.connect(self.filter_hole_type)
        hf.addWidget(self.comboHoleFilter, 1)
        self.lblHoleFilter = QtWidgets.QLabel("")
        hf.addWidget(self.lblHoleFilter)
        self.grpConn.layout().addLayout(hf)
        self.btnImportDb = QtWidgets.QPushButton(tr_("Importar banco completo (Collar · Survey · Litho · Assay)…"))
        self.btnImportDb.setToolTip(tr_("Importa de uma vez as quatro tabelas de um banco de sondagem (CSV ou Excel, "
                                    "Assay longo ou largo), com validação cruzada e relatório de erros"))
        self.btnImportDb.setMinimumHeight(32)
        self.btnImportDb.clicked.connect(self.import_database)
        self.grpConn.layout().addWidget(self.btnImportDb)
        one = QtWidgets.QHBoxLayout()
        one.addWidget(QtWidgets.QLabel(tr_("Importar só:")))
        for t, lab in (("collar", "Collar"), ("survey", "Survey"), ("litho", "Litho"), ("assays", "Assay")):
            b = QtWidgets.QPushButton(lab + "…")
            b.setToolTip(tr_("Importa só a tabela {0} (CSV ou aba do Excel) para o banco aberto, com conferência de colunas, validação e relatório de erros").format(lab))
            b.clicked.connect(lambda _=False, t=t: self.import_table(t))
            setattr(self, f"btnOnly{lab}", b)
            one.addWidget(b)
        self.grpConn.layout().addLayout(one)
        self.btnMineral = QtWidgets.QPushButton(tr_("Mineralização e geoquímica dos assays…"))
        self.btnMineral.setToolTip(tr_("Intercepções mineralizadas por teor de corte, superfícies de isópacas, isoteores, "
                                   "teor × espessura e topo da mineralização; estatística, correlação e limiares dos "
                                   "assays"))
        self.btnMineral.clicked.connect(self.mineralization)
        self.grpConn.layout().addWidget(self.btnMineral)
        self.btnExportModel = QtWidgets.QPushButton(tr_("Exportar para modelagem 3D (Leapfrog, Datamine…)…"))
        self.btnExportModel.setToolTip(tr_("Audita o banco e grava collar, survey, assays e litologia validados em CSV, "
                                       "com os nomes de coluna de cada software"))
        self.btnExportModel.clicked.connect(self.export_model)
        self.grpConn.layout().addWidget(self.btnExportModel)
        self.btnAnm = QtWidgets.QPushButton(tr_("Vincular processos ANM pelo SIGMINE"))
        self.btnAnm.setToolTip(tr_("Preenche o processo ANM de cada furo, ponto de mapeamento, amostra e trincheira pelo "
                               "polígono do SIGMINE em que caem; processos novos entram no projeto como "
                               "'dados de campo'. Também roda sozinho ao salvar e importar."))
        self.btnAnm.clicked.connect(lambda: self.link_anm(None, only_empty=False, quiet=False))
        self.grpConn.layout().addWidget(self.btnAnm)
        self.btnLithGroups = QtWidgets.QPushButton(tr_("Grupos litológicos…"))
        self.btnLithGroups.setToolTip(tr_("Junta as litologias dos furos em grupos (sugestão automática por nomes e "
                                      "códigos usuais) para colorir seções e 3D"))
        self.btnLithGroups.clicked.connect(self.edit_lith_groups)
        self.grpConn.layout().addWidget(self.btnLithGroups)
        self.btnBrowse.setToolTip(tr_("Escolha um .gpkg existente ou digite um nome novo para criar"))

        self._add_collar_metadata_fields()
        self._setup_dates()
        self._populate_crs_combos()
        for c in (self.comboLithoPrimaryRock, self.comboLithoAlteration, self.comboLithoMinStyle):
            c.setEditable(True)

        self.btnNext.clicked.connect(self._next_page)
        self.btnPrev.clicked.connect(self._prev_page)
        self.btnBrowse.clicked.connect(self._browse_gpkg)
        self.btnConnect.clicked.connect(self._connect_gpkg)
        self.btnLoadLayers.clicked.connect(self._load_layers)
        self.btnSaveCollar.clicked.connect(self.save_collar)
        self.btnGenGrid.clicked.connect(self._generate_grid)
        self.btnAddSurvey.clicked.connect(self.add_survey)
        self.btnAddLitho.clicked.connect(self.add_litho)
        for t, cap in (("collar", "Collar"), ("survey", "Survey"), ("litho", "Litho"), ("assays", "Assays")):
            getattr(self, f"btnImport{cap}").clicked.connect(lambda _=False, t=t: self.import_table(t))
            getattr(self, f"btnExport{cap}").clicked.connect(lambda _=False, t=t: self.export_table(t))

        self.stack.setCurrentIndex(0)
        self._update_page_label()
        self._build_tabs()

    def _build_tabs(self):
        """Abas: 1 Bases · 2 Projeto · 3 Data Intelligence · 4 Mapping · 5 Geochemistry · 6 Trenches ·
        7 Drilling (o painel original)."""
        from . import ui_theme as T
        from .ui_bases import BasesTab
        from .ui_field import GeochemTab, MappingTab, TrenchTab
        from .ui_intel import IntelTab
        from .ui_sections import SectionsTab
        from .ui_project import ProjectTab
        sondagem = self.widget()
        self._style_sondagem(T)
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setElideMode(QtCore.Qt.TextElideMode.ElideNone)
        self.bases_tab = BasesTab(self)
        self.project_tab = ProjectTab(self)
        self.intel_tab = IntelTab(self)
        self.mapping_tab = MappingTab(self)
        from .ui_structural import StructuralBox
        self.structural = StructuralBox(self)
        from .ui_qfield import QFieldBox
        self.qfield = QFieldBox(self)
        self.mapping_wrap = _SubTabs(((self.mapping_tab, tr_("Pontos"), "mActionCapturePoint.svg"),
                                      (self.structural, "Structural", "mActionRotatePointSymbols.svg"),
                                      (self.qfield, "QField", "mIconGps.svg")), T)
        self.geochem_tab = GeochemTab(self)
        self.trench_tab = TrenchTab(self)
        self.field_tabs = (self.mapping_wrap, self.geochem_tab, self.trench_tab)
        for w, title, ic, scroll in (
                (self.bases_tab, tr_("1 · Bases"), "mActionDataSourceManager.svg", True),
                (self.project_tab, tr_("2 · Projeto"), "mActionNewMap.svg", True),
                (self.intel_tab, tr_("3 · Data Intelligence"), "processingAlgorithm.svg", False),
                (self.mapping_wrap, "4 · Mapping", "mActionCapturePoint.svg", False),
                (self.geochem_tab, "5 · Geochemistry", "mActionAddTable.svg", False),
                (self.trench_tab, "6 · Trenches", "mActionCaptureLine.svg", True)):
            if scroll:
                sc = QtWidgets.QScrollArea()
                sc.setWidgetResizable(True)
                sc.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
                sc.setWidget(w)
                w = sc
            self.tabs.addTab(w, T.icon(ic), title)
        sc = QtWidgets.QScrollArea()             # rolagem: o formulário do furo é alto
        sc.setWidgetResizable(True)
        sc.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        sondagem.setMinimumHeight(sondagem.sizeHint().height())
        sc.setWidget(sondagem)
        self.tabs.addTab(sc, T.icon("mIconPointLayer.svg"), "7 · Drilling")
        from .ui_qaqc import QaqcTab
        self.qaqc_tab = QaqcTab(self)
        self.tabs.addTab(self.qaqc_tab, T.icon("mIconWarning.svg"), "8 · QAQC")
        self.sections_tab = SectionsTab(self)
        sc = QtWidgets.QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        sc.setWidget(self.sections_tab)
        self.tabs.addTab(sc, T.icon("mActionMeasure.svg"), "9 · Cross Sections")
        from .ui_viewer3d import Viewer3DTab
        self.viewer3d_tab = Viewer3DTab(self)
        sc = QtWidgets.QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        sc.setWidget(self.viewer3d_tab)
        self.tabs.addTab(sc, T.icon("mLayoutItem3DMap.svg"), "10 · 3D Viewer")
        from .ui_search import SearchTab
        self.search_tab = SearchTab(self)
        sc = QtWidgets.QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        sc.setWidget(self.search_tab)
        self.tabs.addTab(sc, T.icon("mActionFilter2.svg"), "11 · SIGMINE Search")
        for i, tip in enumerate((tr_("Baixe e atualize as bases públicas de fundo"),
                                 tr_("Crie um projeto pelo SIGMINE ou abra um existente"),
                                 tr_("Leitura automática da vizinhança: ocorrências, processos, geologia, "
                                 "potencial mineral e alvos para requerimento"),
                                 tr_("Mapeamento geológico: pontos, litologia, estruturas, alteração"),
                                 tr_("Geoquímica: sedimento de corrente, solo, sedimento, rocha e resultados"),
                                 tr_("Trincheiras: traçado, descrição e amostras de canal"),
                                 tr_("Banco de sondagem: collar, survey, litologia e análises"),
                                 tr_("QAQC: auditoria do banco, plano de amostragem, padrões, brancos e duplicatas"),
                                 tr_("Seções verticais: furos, topografia e geologia; interpretação e exportação 3D"),
                                 tr_("Furos em 3D (só visualização): litologia, teores e tipo de sondagem"),
                                 tr_("Busca no SIGMINE: processo, titular, CPF/CNPJ, substância, fase, evento, "
                                 "município e buscas espaciais com buffer"))):
            self.tabs.setTabToolTip(i, tip)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.btnDiag = QtWidgets.QToolButton()
        self.btnDiag.setIcon(T.icon("mIconWarning.svg"))
        self.btnDiag.setToolTip(tr_("Diagnóstico do ambiente: versões, pastas e conflitos com versões ou scripts antigos"))
        self.btnDiag.clicked.connect(self.show_diagnostics)
        root = T.wrap_with_header(self.tabs, VERSION, on_about=self.show_about, nav_extra=[self.btnDiag])
        self.nav = root.nav
        self.setWidget(root)
        self.setMinimumWidth(360)
        from .core.i18n import translate_tree
        translate_tree(root)

    def show_about(self):
        from .ui_about import show_about
        show_about(VERSION, self.iface.mainWindow())

    def show_diagnostics(self):
        from .dharma_plugin import show_diagnostics
        self._diag = show_diagnostics(self.iface.mainWindow())

    def _style_sondagem(self, T):
        """Ícones e destaques na aba Sondagem (widgets vêm do .ui)."""
        self.lblStatus.hide()
        self.grpConn.setTitle(tr_("Banco de dados (GeoPackage)"))
        self.lblDatumHint = T.hint(tr_("Padrão do projeto: conecte um banco."))
        self.formCRS.addRow(self.lblDatumHint)
        T.style_button(self.btnBrowse, "mIconFolderOpen.svg", tooltip=tr_("Escolher ou criar o arquivo .gpkg"))
        T.style_button(self.btnConnect, "mActionFileOpen.svg", "primary")
        T.style_button(self.btnLoadLayers, "mActionShowAllLayers.svg")
        T.style_button(self.btnSaveCollar, "mActionFileSave.svg", "primary", min_h=32)
        T.style_button(self.btnAddSurvey, "mActionAdd.svg", "primary", min_h=32)
        T.style_button(self.btnAddLitho, "mActionAdd.svg", "primary", min_h=32)
        T.style_button(self.btnGenGrid, "mActionNewVectorLayer.svg")
        T.style_button(self.btnPrev, "mActionArrowLeft.svg")
        T.style_button(self.btnNext, "mActionArrowRight.svg")
        self.btnNext.setLayoutDirection(QtCore.Qt.LayoutDirection.RightToLeft)
        for cap in ("Collar", "Survey", "Litho", "Assays"):
            for kind, ic in (("Import", "mActionSharingImport.svg"), ("Export", "mActionSharingExport.svg")):
                b = getattr(self, f"btn{kind}{cap}")
                T.style_button(b, ic)
                b.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
                b.setText(tr_("Importar") if kind == "Import" else tr_("Exportar"))
                b.setToolTip(f"{'Importar de CSV/Excel' if kind == 'Import' else 'Exportar para CSV'} – {cap}")

    def _tab_changed(self, i):
        if i == 0:
            self.bases_tab.refresh()
        elif i == 1:
            self.project_tab.refresh_sigmine()
        elif i == 2:
            self.intel_tab.refresh()
        elif 3 <= i <= 5:
            self.field_tabs[i - 3].on_db()
        elif i == 7:
            self.qaqc_tab.on_db()
        elif i == 8:
            self.sections_tab.on_db()
        elif i == 9:
            self.viewer3d_tab.on_db()
        elif i == 10:
            self.search_tab.on_db()

    def open_database(self, path):
        """Liga a aba Drilling a um banco DHARMA já existente (usado pela aba Projeto)."""
        self.txtGPKGPath.setText(path)
        self.gpkg_path = path
        self.project_epsg = schema.project_epsg(path)
        crs = QgsCoordinateReferenceSystem(f"EPSG:{self.project_epsg}")
        self.lblProjectCrs.setText(tr_("CRS do projeto: EPSG:{0} – {1}").format(self.project_epsg, crs.description()))
        self._load_layers()
        self._db_changed()

    def _db_changed(self):
        """Banco do projeto mudou: completa as tabelas de campo e alinha datum/zona ao projeto."""
        from .core import fieldwork
        if not getattr(self, "gpkg_path", None) or not self.project_epsg:
            return
        try:
            schema.ensure_schema(self.gpkg_path)        # completa campos novos (ex.: tipo de sondagem)
            fieldwork.ensure_schema(self.gpkg_path)
        except Exception as e:  # noqa: BLE001
            self._warn(tr_("Não foi possível preparar as tabelas de campo:\n{0}").format(e))
        d = fieldwork.utm_default(self.project_epsg)
        if d:
            self.comboDatum.setCurrentText(d[0])
            self.comboZone.setCurrentText(d[1])
            self.lblDatumHint.setText(tr_("Padrão do projeto: <b>{0} / {1}</b> (altere se o GPS usou outro datum)").format(d[0], d[1]))
        self._apply_project_defaults()
        for t in getattr(self, "field_tabs", ()):
            t.on_db()
        if getattr(self, "qaqc_tab", None) is not None:
            self.qaqc_tab.on_db()
        if getattr(self, "sections_tab", None) is not None:
            self.sections_tab.on_db()
        if getattr(self, "viewer3d_tab", None) is not None:
            self.viewer3d_tab.on_db()

    def project_defaults(self):
        """Dados do projeto ativo usados como padrão no cadastro: nome, processos ANM, datum e zona."""
        out = {}
        if not self.gpkg_path:
            return out
        try:
            from .core import intel, project as P
            meta = P.project_meta(self.gpkg_path) or {}
            out["project_name"] = meta.get("project_name") or os.path.splitext(os.path.basename(self.gpkg_path))[0]
            procs = [p for p in intel.project_inputs(self.gpkg_path)[2] if p]
            if procs:
                out["anm_process"] = ", ".join(dict.fromkeys(procs))[:250]
        except Exception as exc:  # noqa: BLE001 – banco antigo sem metadados: segue sem padrão
            _LOG.debug("dockwidget.py:350: %r", exc)
        out["datum"] = self.comboDatum.currentText()
        out["utm_zone"] = self.comboZone.currentText()
        return out

    def _apply_project_defaults(self):
        """Preenche o formulário do collar com os dados do projeto (sem apagar o que o usuário digitou)."""
        d = self.project_defaults()
        auto = getattr(self, "_auto_meta", {})
        ed = self.meta_edits.get("anm_process")
        if ed is not None:
            if ed.text().strip() and ed.text().strip() == auto.get("anm_process"):
                ed.clear()                       # valor antigo (lista de processos do projeto)
            ed.setPlaceholderText(tr_("automático: processo do SIGMINE onde o furo cai"))
        for k in ("project_name",):
            ed = self.meta_edits.get(k)
            if ed is None:
                continue
            if not ed.text().strip() or ed.text().strip() == auto.get(k):
                ed.setText(d.get(k, ""))
            ed.setToolTip(tr_("Preenchido com os dados do projeto ativo – altere se precisar"))
        self._auto_meta = {k: d.get(k, "") for k in ("project_name", "anm_process")}

    def _lith_group_tip(self):
        """Sugestão de agrupamento depois de importar litologia."""
        from .core import lithgroups as LG
        try:
            rocks = LG.rocks(self.gpkg_path)
            saved = LG.load(self.gpkg_path)
        except Exception:  # noqa: BLE001
            return ""
        new = [r for r, _m, _n in rocks if r not in saved]
        if len(rocks) < 4 or not new:
            return ""
        groups = sorted({LG.suggest(r) for r, _m, _n in rocks})
        return (f"Dica: as {len(rocks)} litologias podem ser agrupadas em {len(groups)} grupo(s) "
                f"({', '.join(groups[:5])}{'…' if len(groups) > 5 else ''}). Confira em Drilling → Grupos "
                "litológicos; as seções e o 3D já usam a sugestão.")

    def edit_lith_groups(self):
        if not self._need_db():
            return
        from .core import lithgroups
        if not lithgroups.rocks(self.gpkg_path):
            self._warn(tr_("Ainda não há litologia descrita nos furos (tabela litho)."))
            return
        from .ui_lithgroups import LithGroupsDialog
        dlg = LithGroupsDialog(self, self.gpkg_path)
        if dlg.exec() if hasattr(dlg, "exec") else dlg.exec_():
            groups = sorted({g for g, _c in dlg.mapping().values()})
            self._info(tr_("{0} litologia(s) em {1} grupo(s). As seções e o 3D passam a colorir por grupo (refaça as seções abertas para atualizar).").format(len(dlg.mapping()), len(groups)))

    def link_anm(self, tables=None, only_empty=True, quiet=True):
        """Processo ANM de cada dado pelo SIGMINE (ver core/anm_link.py)."""
        if not self.gpkg_path:
            if not quiet:
                self._warn(tr_("Conecte ou crie o banco do projeto primeiro."))
            return None
        from .ui_anm import link
        old = self.project_defaults().get("anm_process", "")
        res = link(self, self.gpkg_path, tables or ["collar", "map_points", "geochem_samples", "trenches"],
                   only_empty=only_empty, auto_values=(old,), quiet=quiet)
        if res and res.get("added"):
            try:
                self._apply_project_defaults()
            except Exception as exc:  # noqa: BLE001
                _LOG.debug("dockwidget.py:416: %r", exc)
        return res

    def fill_project_fields(self, table, rows):
        """Completa, nas linhas importadas, os campos do projeto que vieram vazios."""
        if table != "collar":
            return rows
        d = self.project_defaults()
        for r in rows:
            for k in ("project_name",):           # anm_process vem do SIGMINE (link_anm)
                if d.get(k) and not str(r.get(k) or "").strip():
                    r[k] = d[k]
        return rows

    # ------------------------------------------------------------------
    # Montagem da interface
    # ------------------------------------------------------------------
    def _add_collar_metadata_fields(self):
        self.comboHoleType = QtWidgets.QComboBox()
        self.comboHoleType.addItem(tr_("— (não informado)"), None)
        for code, label, _rgb in schema.HOLE_TYPES:
            self.comboHoleType.addItem(label, code)
        self.comboHoleType.setCurrentIndex(1)
        self.comboHoleType.setToolTip(tr_("Tipo de sondagem: define o estilo no mapa e permite filtrar os furos"))
        self.formCollar.insertRow(1, tr_("Tipo de sondagem"), self.comboHoleType)
        self.meta_edits = {}
        for field, label in (("project_name", tr_("Projeto")), ("deposit_name", tr_("Depósito/alvo")),
                             ("anm_process", tr_("Processo ANM")), ("permit_id", tr_("Licença/alvará")),
                             ("comments", tr_("Comentários"))):
            ed = QtWidgets.QLineEdit()
            self.formCollar.addRow(label, ed)
            self.meta_edits[field] = ed

    def _setup_dates(self):
        for w in (self.dtStart, self.dtEnd):
            w.setMinimumDate(EMPTY_DATE)
            w.setSpecialValueText("—")
            w.setDate(EMPTY_DATE)
            w.setDisplayFormat("dd/MM/yyyy")

    def _populate_crs_combos(self):
        self.comboDatum.clear()
        self.comboDatum.addItems(DATUMS_GLOBAL)
        self.comboDatum.setCurrentText("SIRGAS2000")
        self.comboZone.clear()
        self.comboZone.addItems(all_utm_zones())
        self.comboZone.setCurrentText("23S")

    def _next_page(self):
        self.stack.setCurrentIndex(min(self.stack.currentIndex() + 1, self.stack.count() - 1))
        self._update_page_label()

    def _prev_page(self):
        self.stack.setCurrentIndex(max(self.stack.currentIndex() - 1, 0))
        self._update_page_label()

    def _update_page_label(self):
        self.lblPage.setText(tr_("Página {0}/{1}").format(self.stack.currentIndex() + 1, self.stack.count()))

    # ------------------------------------------------------------------
    # Mensagens
    # ------------------------------------------------------------------
    def _info(self, text):
        QMessageBox.information(self, TITLE, text)

    def _warn(self, text):
        QMessageBox.warning(self, TITLE, text)

    def _ask(self, text):
        return QMessageBox.question(self, TITLE, text, YES | NO, NO) == YES

    def _need_db(self):
        if not self.gpkg_path:
            self._warn(tr_("Conecte (ou crie) um banco GeoPackage primeiro."))
            return False
        return True

    # ------------------------------------------------------------------
    # Conexão / criação / migração
    # ------------------------------------------------------------------
    def _browse_gpkg(self):
        path, _ = QFileDialog.getSaveFileName(
            self, tr_("Escolha ou crie o banco DHARMA"), self.txtGPKGPath.text(),
            "GeoPackage (*.gpkg)", options=QFileDialog.Option.DontConfirmOverwrite)
        if path:
            if not path.lower().endswith(".gpkg"):
                path += ".gpkg"
            self.txtGPKGPath.setText(path)

    def _input_epsg(self):
        epsg, _exact = utm_epsg(self.comboDatum.currentText(), self.comboZone.currentText())
        return epsg

    def _choose_project_crs(self):
        """Pergunta o CRS do projeto (sugere o datum/zona de entrada)."""
        from qgis.gui import QgsProjectionSelectionDialog
        dlg = QgsProjectionSelectionDialog(self)
        dlg.setWindowTitle(tr_("CRS do projeto (todos os furos ficarão neste sistema)"))
        dlg.setCrs(QgsCoordinateReferenceSystem(f"EPSG:{self._input_epsg()}"))
        if not dlg.exec():
            return None
        crs = dlg.crs()
        auth = crs.authid()
        if not auth.upper().startswith("EPSG:"):
            self._warn(tr_("Escolha um CRS com código EPSG (ex.: SIRGAS 2000 / UTM 23S = EPSG:31983)."))
            return None
        if crs.isGeographic() and not self._ask(
                tr_("O CRS escolhido é geográfico (graus). Para sondagem o recomendado é UTM "
                "(metros). Continuar mesmo assim?")):
            return None
        return int(auth.split(":")[1])

    def _connect_gpkg(self):
        path = self.txtGPKGPath.text().strip()
        if not path:
            self._warn(tr_("Informe o arquivo GeoPackage (botão '...')."))
            return
        try:
            info = schema.inspect(path)
            status = info["status"]
            if status == "legacy":
                path = self._migrate(path)
                if not path:
                    return
            elif status in ("missing", "empty", "foreign"):
                if status == "foreign" and not self._ask(
                        tr_("Este GeoPackage não tem tabelas de sondagem. Criar as tabelas DHARMA nele?")):
                    return
                epsg = self._choose_project_crs()
                if epsg is None:
                    return
                schema.ensure_schema(path, epsg)
            else:
                schema.ensure_schema(path)
        except schema.SchemaError as e:
            self._warn(str(e))
            return
        except Exception as e:                       # erro inesperado: mostra, não trava o QGIS
            self._warn(tr_("Não foi possível abrir/criar o banco:\n{0}").format(e))
            return

        self.gpkg_path = path
        self.txtGPKGPath.setText(path)
        self.project_epsg = schema.project_epsg(path)
        crs = QgsCoordinateReferenceSystem(f"EPSG:{self.project_epsg}")
        self.lblProjectCrs.setText(tr_("CRS do projeto: EPSG:{0} – {1}").format(self.project_epsg, crs.description()))
        self._load_layers()
        self._db_changed()

    def _migrate(self, old_path):
        stem, ext = os.path.splitext(old_path)
        new_path = stem + "_dharma" + ext
        if os.path.exists(new_path):
            if self._ask(tr_("Este é um banco DARMA v0.5 e já existe a versão migrada:\n{0}\n\nAbrir a versão migrada?").format(new_path)):
                return new_path
            return None
        if not self._ask(tr_("Este banco foi criado pelo DARMA v0.5 (formato antigo: o collar não é uma camada espacial e cada furo pode estar num CRS diferente).\n\nCriar uma cópia no formato DHARMA?\n{0}\n\nO arquivo original NÃO será alterado.").format(new_path)):
            return None
        epsg = self._choose_project_crs()
        if epsg is None:
            return None
        rep = schema.migrate_legacy(old_path, new_path, epsg)
        lines = [f"{t}: {n} registros" for t, n in rep["copied"].items()]
        lines += rep["skipped"] + rep["warnings"]
        self._info(tr_("Migração concluída.\n\n") + "\n".join(lines))
        return new_path

    def _load_layers(self):
        """Usa as camadas deste banco que já estão no projeto; adiciona as que faltam."""
        if not self._need_db():
            return
        project = QgsProject.instance()
        norm = os.path.normcase(os.path.abspath(self.gpkg_path))
        present = {}
        for lyr in project.mapLayers().values():
            parts = lyr.source().split("|")
            if os.path.normcase(os.path.abspath(parts[0])) == norm:
                name = next((p.split("=", 1)[1] for p in parts[1:] if p.startswith("layername=")), None)
                if name:
                    present[name] = lyr
        self.layers = {}
        group = None
        for t in ("collar", "survey", "litho", "assays", "picklists"):
            if t in present:
                self.layers[t] = present[t]
                if t == "collar" and present[t].renderer() and present[t].renderer().type() == "singleSymbol":
                    self.style_collar(present[t])
                continue
            lyr = QgsVectorLayer(f"{self.gpkg_path}|layername={t}", t, "ogr")
            if lyr.isValid():
                if group is None:
                    root = project.layerTreeRoot()
                    gname = f"DHARMA – {os.path.basename(self.gpkg_path)}"
                    group = root.findGroup(gname) or root.insertGroup(0, gname)
                if t == "collar":
                    self.style_collar(lyr)
                project.addMapLayer(lyr, False)
                group.addLayer(lyr)
                self.layers[t] = lyr
        self.refresh_all_picklists()

    @staticmethod
    def style_collar(lyr):
        """Collars categorizados pelo tipo de sondagem."""
        from qgis.core import QgsCategorizedSymbolRenderer, QgsMarkerSymbol, QgsRendererCategory
        if lyr.fields().indexOf("hole_type") < 0:
            lyr.dataProvider().reloadData()       # campo criado depois que a camada foi aberta
            lyr.updateFields()
            if lyr.fields().indexOf("hole_type") < 0:
                return
        shapes = {"DDH": "circle", "RC": "square", "AUGER": "triangle", "TRADO": "triangle", "RAB": "diamond",
                  "AC": "diamond"}
        cats = []
        for code, label, rgb in schema.HOLE_TYPES:
            cats.append(QgsRendererCategory(code, QgsMarkerSymbol.createSimple(
                {"name": shapes.get(code, "circle"), "color": rgb, "outline_color": "255,255,255", "size": "3"}),
                label))
        cats.append(QgsRendererCategory(None, QgsMarkerSymbol.createSimple(
            {"name": "circle", "color": "90,90,90", "outline_color": "255,255,255", "size": "2.6"}), tr_("tipo não informado")))
        lyr.setRenderer(QgsCategorizedSymbolRenderer("hole_type", cats))

    def filter_hole_type(self):
        """Mostra no mapa só os furos do tipo escolhido."""
        code = self.comboHoleFilter.currentData()
        lyr = self.layers.get("collar")
        if lyr is None:
            return
        lyr.setSubsetString(f"\"hole_type\" = '{code}'" if code else "")
        lyr.triggerRepaint()
        n = lyr.featureCount()
        self.lblHoleFilter.setText(tr_("{0} furo(s) no mapa").format(n))

    def _reload(self, table):
        lyr = self.layers.get(table)
        if lyr is not None:
            try:
                lyr.dataProvider().reloadData()
            except Exception:
                lyr.reload()
            lyr.triggerRepaint()

    def _editing_conflict(self, table):
        lyr = self.layers.get(table)
        if lyr is not None and lyr.isEditable():
            self._warn(tr_("A camada '{0}' está em modo de edição no QGIS. Salve ou descarte as edições antes de gravar pelo DHARMA.").format(table))
            return True
        return False

    # ------------------------------------------------------------------
    # Leitura auxiliar
    # ------------------------------------------------------------------
    def _query(self, sql, params=()):
        con = sqlite3.connect(self.gpkg_path)
        try:
            return con.execute(sql, params).fetchall()
        finally:
            con.close()

    def _holes(self):
        return schema.existing_holes(self.gpkg_path) if self.gpkg_path else {}

    def _existing_intervals(self, table, group_field=None):
        g = group_field or "NULL"
        return self._query(f"SELECT hole_id, {g}, from_m, to_m FROM {table}")  # nosec B608 - nomes de tabela/coluna internos; valores via parâmetros

    def refresh_all_picklists(self):
        holes = sorted(self._holes())
        for combo in (self.comboSurveyHole, self.comboLithoHole):
            cur = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(holes)
            if cur in holes:
                combo.setCurrentText(cur)
            combo.blockSignals(False)
        for combo, pname in ((self.comboLithoPrimaryRock, "primary_rock"),
                             (self.comboLithoAlteration, "alteration"),
                             (self.comboLithoMinStyle, "mineralization_style")):
            vals = [r[0] for r in self._query(
                "SELECT value FROM picklists WHERE picklist_name=? ORDER BY value", (pname,))]
            cur = combo.currentText()
            combo.clear()
            combo.addItem("")
            combo.addItems(vals)
            combo.setCurrentText(cur)

    # ------------------------------------------------------------------
    # Formulários
    # ------------------------------------------------------------------
    @staticmethod
    def _date(w):
        return None if w.date() == EMPTY_DATE else w.date().toString("yyyy-MM-dd")

    def _show_problems(self, problems):
        self._warn(tr_("Não gravado:\n\n") + "\n".join(f"• {p['msg']}" for p in problems))

    def save_collar(self):
        if not self._need_db() or self._editing_conflict("collar"):
            return
        row = {"hole_id": self.edHole.text(), "x": self.edX.text(), "y": self.edY.text(),
               "z": self.edZ.text(), "azimuth": self.edAz.text(), "dip": self.edDip.text(),
               "length": self.edLen.text(), "start_date": self._date(self.dtStart),
               "end_date": self._date(self.dtEnd),
               "datum": self.comboDatum.currentText(), "utm_zone": self.comboZone.currentText(),
               "hole_type": self.comboHoleType.currentData()}
        row.update({k: ed.text().strip() or None for k, ed in self.meta_edits.items()})
        valid, problems = validation.validate_collars([row], self._holes())
        if problems:
            self._show_problems(problems)
            return
        warnings = schema.insert_rows(self.gpkg_path, "collar", valid,
                                      schema.CoordConverter(self.project_epsg))
        self._reload("collar")
        self.link_anm(["collar"])
        self.refresh_all_picklists()
        msg = tr_("Furo '{0}' salvo.").format(valid[0]['hole_id'])
        self._info(msg + ("\n\n" + "\n".join(warnings) if warnings else ""))
        self.edHole.clear()

    def add_survey(self):
        if not self._need_db() or self._editing_conflict("survey"):
            return
        row = {"hole_id": self.comboSurveyHole.currentText(), "depth": self.edSurveyDepth.text(),
               "azimuth": self.edSurveyAz.text(), "dip": self.edSurveyDip.text()}
        existing = self._query("SELECT hole_id, depth FROM survey")
        valid, problems = validation.validate_survey([row], self._holes(), existing)
        if problems:
            self._show_problems(problems)
            return
        schema.insert_rows(self.gpkg_path, "survey", valid)
        self._reload("survey")
        self._info(tr_("Survey gravado: {0} @ {1} m.").format(valid[0]['hole_id'], valid[0]['depth']))
        self.edSurveyDepth.clear()

    def add_litho(self):
        if not self._need_db() or self._editing_conflict("litho"):
            return
        row = {"hole_id": self.comboLithoHole.currentText(), "from_m": self.edLithoFrom.text(),
               "to_m": self.edLithoTo.text(),
               "primary_rock": self.comboLithoPrimaryRock.currentText().strip() or None,
               "alteration": self.comboLithoAlteration.currentText().strip() or None,
               "mineralization_style": self.comboLithoMinStyle.currentText().strip() or None,
               "mag_sus": self.edMagSus.text(),
               "mag_sus_device": self.edMagSusDevice.text().strip() or None,
               "descr": self.txtLithoDescr.toPlainText().strip() or None}
        valid, problems = validation.validate_intervals(
            [row], self._holes(), self._existing_intervals("litho"), extra_numeric=("mag_sus",))
        if problems:
            self._show_problems(problems)
            return
        schema.insert_rows(self.gpkg_path, "litho", valid)
        self._reload("litho")
        v = valid[0]
        self._info(tr_("Litho gravado: {0} {1}–{2} m.").format(v['hole_id'], v['from_m'], v['to_m']))
        # próximo intervalo começa onde este terminou
        self.edLithoFrom.setText(f"{v['to_m']:g}")
        self.edLithoTo.clear()

    # ------------------------------------------------------------------
    # Importação (CSV ou Excel) com validação e relatório
    # ------------------------------------------------------------------
    def import_database(self):
        if not self._need_db():
            return
        from .ui_drill_import import DrillImportDialog
        DrillImportDialog(self).exec()

    def import_table(self, table):
        """Importação de uma tabela só, pelo mesmo diálogo da importação completa (formato largo, conferência de
        colunas, validação cruzada com o banco e relatório)."""
        if not self._need_db() or self._editing_conflict(table):
            return
        from .ui_drill_import import DrillImportDialog
        DrillImportDialog(self, only=table).exec()

    def export_model(self):
        if not self._need_db():
            return
        from .ui_export_model import ExportModelDialog
        ExportModelDialog(self, self.gpkg_path, self.project_epsg).exec()

    def mineralization(self):
        if not self._need_db():
            return
        from .ui_mineral import MineralDialog
        MineralDialog(self, self.gpkg_path, self.project_epsg).exec()

    def import_table_simple(self, table):
        """Importação antiga (mantida para referência e testes): uma planilha, conferência de colunas e validação."""
        if not self._need_db() or self._editing_conflict(table):
            return
        path, _ = QFileDialog.getOpenFileName(self, tr_("Importar {0}").format(table.upper()), "", TABLE_FILTER)
        if not path:
            return
        try:
            sheet = None
            if io_tables.is_spreadsheet(path):
                sheets = io_tables.sheet_names(path)
                if len(sheets) > 1:
                    sheet, ok = QInputDialog.getItem(self, TITLE, tr_("Qual aba?"), sheets, 0, False)
                    if not ok:
                        return
            headers, data = io_tables.read_table(path, sheet)
        except Exception as e:
            self._warn(tr_("Não foi possível ler a planilha:\n{0}").format(e))
            return
        if not data:
            self._warn(tr_("A planilha está vazia."))
            return

        from .ui_colmap import confirm_mapping
        mapping = confirm_mapping(self, table, f"{table.upper()} · {os.path.basename(path)}", headers, data,
                                  IMPORT_FIELDS[table], REQUIRED[table])
        if mapping is None:
            return
        rows = [{mapping[h]: v for h, v in r.items() if h in mapping} for r in data]
        rows = self.fill_project_fields(table, rows)
        ignored = [h for h in headers if h not in mapping]

        holes = self._holes()
        if table == "collar":
            valid, problems = validation.validate_collars(
                rows, holes, self.comboDatum.currentText(), self.comboZone.currentText())
        elif table == "survey":
            valid, problems = validation.validate_survey(
                rows, holes, self._query("SELECT hole_id, depth FROM survey"))
        elif table == "litho":
            valid, problems = validation.validate_intervals(
                rows, holes, self._existing_intervals("litho"), extra_numeric=("mag_sus",))
        else:
            valid, problems = validation.validate_intervals(
                rows, holes, self._existing_intervals("assays", "element"),
                group_field="element", extra_numeric=("grade",))

        summary = (tr_("Arquivo: {0}\nLinhas lidas: {1}\nVálidas: {2}\nCom problema: {3}").format(os.path.basename(path), len(rows), len(valid), len(problems)))
        if ignored:
            summary += f"\nColunas ignoradas: {', '.join(ignored)}"
        if problems:
            report = io_tables.write_report(path, problems)
            summary += tr_("\n\nRelatório de erros:\n{0}").format(report)
            preview = "\n".join(tr_("linha {0}: {1}").format(p['line'], p['msg']) for p in problems[:8])
            summary += "\n\nPrimeiros problemas:\n" + preview
            if not valid:
                self._warn(summary + "\n\nNada foi importado.")
                return
            if not self._ask(summary + tr_("\n\nImportar as {0} linhas válidas e deixar as outras de fora?").format(len(valid))):
                return
        try:
            warnings = schema.insert_rows(
                self.gpkg_path, table, valid,
                schema.CoordConverter(self.project_epsg) if table == "collar" else None)
        except Exception as e:
            self._warn(tr_("Erro ao gravar — nada foi importado:\n{0}").format(e))
            return
        self._reload(table)
        if table == "collar":
            self.refresh_all_picklists()
            self.link_anm(["collar"])
        msg = tr_("Importação de {0} concluída.\n\n{1}").format(table, summary)
        if table == "litho":
            msg += "\n\n" + self._lith_group_tip()
        if warnings:
            msg += "\n\nAvisos:\n" + "\n".join(warnings[:10])
        self._info(msg)

    # ------------------------------------------------------------------
    # Exportação
    # ------------------------------------------------------------------
    def export_table(self, table):
        if not self._need_db():
            return
        path, _ = QFileDialog.getSaveFileName(self, tr_("Exportar {0}").format(table.upper()),
                                              f"{table}.csv", "CSV (*.csv)")
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        cols = [n for n, _ in schema.TABLES[table]]
        rows = self._query(f"SELECT {', '.join(cols)} FROM {table} ORDER BY hole_id")  # nosec B608 - nomes de tabela/coluna internos; valores via parâmetros
        try:
            # utf-8-sig: acentos corretos ao abrir no Excel (Windows e Mac)
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow(cols)
                w.writerows(rows)
        except OSError as e:
            self._warn(tr_("Falha ao exportar:\n{0}").format(e))
            return
        self._info(tr_("{0} registros exportados para:\n{1}").format(len(rows), path))

    def _generate_grid(self):
        self._info(tr_("Geração de malha planejada: prevista para uma próxima versão."))
