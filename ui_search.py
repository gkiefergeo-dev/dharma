# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Aba 11 · Busca SIGMINE: processo, titular, CPF/CNPJ, substância, fase, evento, ano, área, município e
buscas espaciais (ponto + raio, área do projeto, feições de uma camada, extensão do mapa, vizinhos de um processo)."""
from .core.i18n import tr_
import datetime
import os

from osgeo import ogr, osr
from qgis.core import (QgsCategorizedSymbolRenderer, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsFillSymbol, QgsMapLayerProxyModel, QgsPalLayerSettings, QgsProject, QgsRendererCategory,
                       QgsTextFormat, QgsVectorLayer, QgsVectorLayerSimpleLabeling)
from qgis.gui import QgsCheckableComboBox, QgsFieldComboBox, QgsMapLayerComboBox
from qgis.PyQt.QtCore import QDate, Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QCompleter, QDateEdit,
                                 QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView,
                                 QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox,
                                 QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from . import ui_theme as T
from .core import catalog
from .core import io_tables
from .core import sigmine_search as S

TITLE = tr_("DHARMA · Busca SIGMINE")
GROUP = tr_("DHARMA – Busca SIGMINE")
FASE_RGB = {"REQUERIMENTO DE PESQUISA": "#9ecae1", "AUTORIZAÇÃO DE PESQUISA": "#3182bd",
            "REQUERIMENTO DE LAVRA": "#fdae6b", "CONCESSÃO DE LAVRA": "#e6550d", "LAVRA GARIMPEIRA": "#a63603",
            "LICENCIAMENTO": "#31a354", "REQUERIMENTO DE LICENCIAMENTO": "#a1d99b", "DISPONIBILIDADE": "#bcbddc",
            "DIREITO DE REQUERER A LAVRA": "#fd8d3c", "REGISTRO DE EXTRAÇÃO": "#756bb1",
            "REQUERIMENTO DE LAVRA GARIMPEIRA": "#fdd0a2", "REQUERIMENTO DE REGISTRO DE EXTRAÇÃO": "#dadaeb",
            "APTO PARA DISPONIBILIDADE": "#d9d9d9", "DADO NÃO CADASTRADO": "#bdbdbd"}
SPATIAL = [("none", tr_("Sem filtro espacial")), ("point", tr_("Ponto (lat/long) + raio")), ("project", tr_("Área do projeto + buffer")),
           ("layer", tr_("Feições de uma camada + buffer")), ("extent", tr_("Extensão atual do mapa")),
           ("process", tr_("Vizinhos de um processo")), ("municipio", tr_("Município"))]


def bases_folder():
    from .ui_bases import bases_folder as bf
    return bf()


def _br(v, dec=0):
    """Número no formato brasileiro (1.234,5)."""
    return f"{v:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _num(t):
    try:
        return float(str(t).replace(",", ".")) if str(t).strip() else None
    except ValueError:
        return None


class SearchTab(QWidget):
    def __init__(self, dock):
        super().__init__()
        self.dock = dock
        self.iface = dock.iface
        self.idx = None
        self.rows = []
        self.query = {}
        lay = QVBoxLayout(self)
        lay.addWidget(T.hint(
            tr_("Busca nos processos minerários do <b>SIGMINE</b> (ANM) já baixado na aba 1 · Bases: por processo, titular, "
            "CPF/CNPJ, substância, fase, último evento, ano, área, município e por localização (ponto e raio, área do "
            "projeto, feições de uma camada, extensão do mapa, vizinhos de um processo). Os filtros se somam.")))
        # ---------------- base
        gb = QGroupBox(tr_("Base"))
        fb = QFormLayout(gb)
        row = QHBoxLayout()
        self.cbBase = QComboBox()
        row.addWidget(self.cbBase, 1)
        b = T.style_button(QPushButton(), "mActionRefresh.svg", tooltip=tr_("Atualizar a lista de versões"))
        b.clicked.connect(self.refresh)
        row.addWidget(b)
        fb.addRow("SIGMINE", row)
        self.lblBase = QLabel("")
        self.lblBase.setWordWrap(True)
        fb.addRow(self.lblBase)
        lay.addWidget(gb)
        # ---------------- atributos
        ga = QGroupBox("Atributos")
        fa = QFormLayout(ga)
        self.edProc = QPlainTextEdit()
        self.edProc.setPlaceholderText(tr_("Ex.: 999.123/2019 · 999123 · /2021 – um ou vários (cole uma lista)"))
        self.edProc.setFixedHeight(54)
        fa.addRow(tr_("Processo(s)"), self.edProc)
        row = QHBoxLayout()
        self.edTit = QLineEdit()
        self.edTit.setPlaceholderText(tr_("Nome ou parte do nome; vários separados por ;"))
        row.addWidget(self.edTit, 1)
        self.cbTitMode = QComboBox()
        for k, lab in (("contains", tr_("contém")), ("all", tr_("todas as palavras")), ("starts", tr_("começa com")), ("exact", "exato")):
            self.cbTitMode.addItem(lab, k)
        row.addWidget(self.cbTitMode)
        fa.addRow("Titular", row)
        row = QHBoxLayout()
        self.edDoc = QLineEdit()
        self.edDoc.setPlaceholderText(tr_("CNPJ ou CPF (só números ou formatado)"))
        self.edDoc.textChanged.connect(self._doc_hint)
        row.addWidget(self.edDoc, 1)
        bd = T.style_button(QPushButton(tr_("Tabela de CNPJ…")), "mActionAddTable.svg",
                            tooltip=tr_("Carregar uma tabela própria PROCESSO → CPF/CNPJ (o SIGMINE público não traz o documento)"))
        bd.clicked.connect(self.load_docs)
        row.addWidget(bd)
        fa.addRow("CPF/CNPJ", row)
        self.lblDoc = QLabel("")
        self.lblDoc.setWordWrap(True)
        self.lblDoc.setStyleSheet("color:#6b7b8c;font-size:11px")
        fa.addRow("", self.lblDoc)
        self.cbSubs = QgsCheckableComboBox()
        self.cbSubs.setDefaultText("todas")
        fa.addRow(tr_("Substância"), self.cbSubs)
        self.cbFase = QgsCheckableComboBox()
        self.cbFase.setDefaultText("todas")
        fa.addRow("Fase", self.cbFase)
        row = QHBoxLayout()
        self.cbUf = QgsCheckableComboBox()
        self.cbUf.setDefaultText("todas")
        row.addWidget(self.cbUf, 1)
        row.addWidget(QLabel("Uso"))
        self.cbUso = QgsCheckableComboBox()
        self.cbUso.setDefaultText("todos")
        row.addWidget(self.cbUso, 1)
        fa.addRow("UF", row)
        row = QHBoxLayout()
        self.edEvt = QLineEdit()
        self.edEvt.setPlaceholderText(tr_("ex.: alvará, RFP, exigência, caducidade"))
        row.addWidget(self.edEvt, 1)
        self.ckEvtDate = QCheckBox("desde")
        row.addWidget(self.ckEvtDate)
        self.deEvt = QDateEdit(QDate.currentDate().addMonths(-12))
        self.deEvt.setCalendarPopup(True)
        self.deEvt.setDisplayFormat("dd/MM/yyyy")
        row.addWidget(self.deEvt)
        fa.addRow(tr_("Último evento"), row)
        row = QHBoxLayout()
        self.spAno0, self.spAno1 = QSpinBox(), QSpinBox()
        for sp in (self.spAno0, self.spAno1):
            sp.setRange(0, 2100)
            sp.setSpecialValueText("—")
        row.addWidget(self.spAno0)
        row.addWidget(QLabel("a"))
        row.addWidget(self.spAno1)
        row.addSpacing(12)
        row.addWidget(QLabel(tr_("Área (ha)")))
        self.spA0, self.spA1 = QDoubleSpinBox(), QDoubleSpinBox()
        for sp in (self.spA0, self.spA1):
            sp.setRange(0, 1e7)
            sp.setDecimals(1)
            sp.setSpecialValueText("—")
        row.addWidget(self.spA0)
        row.addWidget(QLabel("a"))
        row.addWidget(self.spA1)
        fa.addRow("Ano", row)
        lay.addWidget(ga)
        # ---------------- espacial
        gs = QGroupBox(tr_("Localização"))
        fs = QFormLayout(gs)
        self.cbSpatial = QComboBox()
        for k, lab in SPATIAL:
            self.cbSpatial.addItem(lab, k)
        self.cbSpatial.currentIndexChanged.connect(self._spatial_page)
        fs.addRow("Filtro", self.cbSpatial)
        self.stack = QStackedWidget()
        self.stack.addWidget(QWidget())
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(0, 0, 0, 0)
        self.edLat, self.edLon = QLineEdit(), QLineEdit()
        self.edLat.setPlaceholderText("-15,45")
        self.edLon.setPlaceholderText("-50,33")
        rr = QHBoxLayout()
        rr.addWidget(QLabel("Lat"))
        rr.addWidget(self.edLat)
        rr.addWidget(QLabel("Long"))
        rr.addWidget(self.edLon)
        bc = T.style_button(QPushButton(), "mActionPan.svg", tooltip=tr_("Usar o centro do mapa"))
        bc.clicked.connect(self._center_from_map)
        rr.addWidget(bc)
        f.addRow(rr)
        self.stack.addWidget(w)
        self.stack.addWidget(QLabel(tr_("Usa a área do projeto aberto (aba 2 · Projeto).")))
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(0, 0, 0, 0)
        self.cbLayer = QgsMapLayerComboBox()
        self.cbLayer.setFilters(QgsMapLayerProxyModel.Filter.VectorLayer if hasattr(QgsMapLayerProxyModel, "Filter")
                                else QgsMapLayerProxyModel.VectorLayer)
        f.addRow(tr_("Camada"), self.cbLayer)
        self.ckSel = QCheckBox(tr_("só as feições selecionadas"))
        self.ckSel.setChecked(True)
        f.addRow(self.ckSel)
        self.stack.addWidget(w)
        self.stack.addWidget(QLabel(tr_("Usa o retângulo visível no mapa.")))
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(0, 0, 0, 0)
        self.edNeighbor = QLineEdit()
        self.edNeighbor.setPlaceholderText(tr_("processo de referência, ex.: 999.123/2019"))
        f.addRow(tr_("Processo"), self.edNeighbor)
        self.ckExcludeRef = QCheckBox(tr_("não listar o próprio processo"))
        self.ckExcludeRef.setChecked(True)
        f.addRow(self.ckExcludeRef)
        self.stack.addWidget(w)
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(0, 0, 0, 0)
        self.cbMunLayer = QgsMapLayerComboBox()
        self.cbMunLayer.setFilters(QgsMapLayerProxyModel.Filter.PolygonLayer if hasattr(QgsMapLayerProxyModel, "Filter")
                                   else QgsMapLayerProxyModel.PolygonLayer)
        self.cbMunLayer.setAllowEmptyLayer(True)
        self.cbMunLayer.layerChanged.connect(self._mun_layer)
        f.addRow("Malha municipal", self.cbMunLayer)
        self.cbMunField = QgsFieldComboBox()
        self.cbMunField.fieldChanged.connect(self._mun_names)
        f.addRow(tr_("Campo do nome"), self.cbMunField)
        self.edMun = QLineEdit()
        self.edMun.setPlaceholderText(tr_("nome do município (ex.: Faina)"))
        f.addRow(tr_("Município"), self.edMun)
        self.lblMun = QLabel(tr_("O SIGMINE não traz o município: use uma malha municipal (ex.: IBGE) carregada no mapa "
                             "ou baixada na aba Bases."))
        self.lblMun.setWordWrap(True)
        self.lblMun.setStyleSheet("color:#6b7b8c;font-size:11px")
        f.addRow(self.lblMun)
        self.stack.addWidget(w)
        fs.addRow(self.stack)
        self._spatial_page(0)
        row = QHBoxLayout()
        self.spBuf = QDoubleSpinBox()
        self.spBuf.setRange(0, 500)
        self.spBuf.setDecimals(1)
        self.spBuf.setValue(5.0)
        self.spBuf.setSuffix(" km")
        row.addWidget(self.spBuf)
        self.cbGeomMode = QComboBox()
        self.cbGeomMode.addItem(tr_("que tocam a área"), "intersects")
        self.cbGeomMode.addItem("inteiramente dentro", "within")
        row.addWidget(self.cbGeomMode, 1)
        fs.addRow("Buffer / raio", row)
        lay.addWidget(gs)
        # ---------------- botões
        row = QHBoxLayout()
        b = T.style_button(QPushButton(tr_("Buscar")), "mActionFilter2.svg", "primary", min_h=34)
        b.clicked.connect(self.run)
        row.addWidget(b, 2)
        b = T.style_button(QPushButton(tr_("Limpar")), "mActionDeleteSelected.svg", min_h=34)
        b.clicked.connect(self.clear)
        row.addWidget(b, 1)
        lay.addLayout(row)
        # ---------------- resultados
        gr = QGroupBox("Resultados")
        vr = QVBoxLayout(gr)
        self.lblSum = QLabel("")
        self.lblSum.setWordWrap(True)
        self.lblSum.setTextFormat(Qt.TextFormat.RichText)
        vr.addWidget(self.lblSum)
        self.tbl = QTableWidget(0, 7)
        self.tbl.setHorizontalHeaderLabels([tr_("Processo"), "Titular", tr_("Substância"), "Fase", tr_("Área (ha)"), "UF", tr_("Último evento")])
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.setSortingEnabled(True)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        self.tbl.setMinimumHeight(240)
        self.tbl.cellDoubleClicked.connect(self.zoom_row)
        vr.addWidget(self.tbl)
        row = QHBoxLayout()
        for lab, ic, fn, tip in ((tr_("No mapa"), "mActionAddLayer.svg", self.to_map, tr_("Camada com os resultados, cor por fase")),
                                 ("Excel", "mIconTableLayer.svg", self.to_xlsx, tr_("Planilha com processos, titulares e resumo")),
                                 ("CSV", "mActionFileSave.svg", self.to_csv, tr_("Tabela separada por ;")),
                                 ("GeoPackage", "mActionFileSave.svg", self.to_gpkg, tr_("Polígonos com os atributos"))):
            b = T.style_button(QPushButton(lab), ic, tooltip=tip)
            b.clicked.connect(fn)
            row.addWidget(b)
        vr.addLayout(row)
        lay.addWidget(gr)
        lay.addStretch(1)
        self.refresh()

    # ------------------------------------------------------------------ base
    def refresh(self):
        cur = self.cbBase.currentData()
        self.cbBase.clear()
        folder = bases_folder()
        if folder:
            b = {"id": "sigmine", "pasta": "SIGMINE", "prefixo": "sigmine"}
            try:
                b = catalog.by_id(catalog.load(folder), "sigmine") or b
            except (OSError, ValueError):
                pass
            for p in catalog.versions(folder, b):
                self.cbBase.addItem(f"SIGMINE {catalog.version_date(p)}", p)
        if self.cbBase.count() == 0:
            self.cbBase.addItem(tr_("— baixe o SIGMINE na aba 1 · Bases —"), None)
        if cur:
            i = self.cbBase.findData(cur)
            if i >= 0:
                self.cbBase.setCurrentIndex(i)
        self.lblBase.setText("")

    def on_db(self):
        self.refresh()

    def ensure_index(self):
        path = self.cbBase.currentData()
        if not path:
            QMessageBox.warning(self, TITLE, tr_("Nenhum SIGMINE na pasta de bases. Baixe na aba 1 · Bases."))
            return None
        if self.idx is not None and self.idx.path == path:
            return self.idx
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.lblBase.setText(tr_("Indexando o SIGMINE (só na primeira vez de cada versão)…"))
            QApplication.processEvents()
            self.idx = S.open_index(path)
        except Exception as e:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, TITLE, tr_("Não foi possível ler o SIGMINE:\n{0}").format(e))
            return None
        QApplication.restoreOverrideCursor()
        self._fill_lists()
        doc = (tr_("com coluna de CPF/CNPJ") if self.idx.doc_field else
               tr_("sem CPF/CNPJ (o SIGMINE público não traz o documento)"))
        nproc = len({(r["numero"], r["ano"]) if r["numero"] is not None else r["fid"] for r in self.idx.rows})
        self.lblBase.setText(tr_("{0} processos ({1} polígonos) · {2}").format(_br(nproc), _br(len(self.idx.rows)), doc))
        self._doc_hint()
        return self.idx

    def _fill_lists(self):
        for cb, key, split in ((self.cbSubs, "substancia", True), (self.cbFase, "fase", False),
                               (self.cbUf, "uf", False), (self.cbUso, "uso", False)):
            checked = cb.checkedItems()
            cb.clear()
            for v, n in self.idx.distinct(key, split):
                cb.addItem(f"{v}  ({_br(n)})", v)
            for i in range(cb.count()):
                if cb.itemData(i) in checked:
                    cb.setItemCheckState(i, Qt.CheckState.Checked)
        comp = QCompleter(sorted({r["titular"] for r in self.idx.rows if r["titular"]}), self)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        self.edTit.setCompleter(comp)

    def _checked(self, cb):
        return [cb.itemData(i) for i in range(cb.count()) if cb.itemCheckState(i) == Qt.CheckState.Checked]

    def _doc_hint(self, *_a):
        d = S.digits(self.edDoc.text())
        msg = []
        if d:
            if len(d) == 14:
                msg.append(tr_("CNPJ válido") if S.cnpj_ok(d) else tr_("CNPJ com dígito verificador inválido"))
            elif len(d) == 11:
                msg.append(tr_("CPF válido") if S.cpf_ok(d) else tr_("CPF com dígito verificador inválido"))
            else:
                msg.append(tr_("busca pelo início do número"))
        if self.idx is not None and not self.idx.has_documents():
            msg.append(tr_("para buscar por CPF/CNPJ carregue uma tabela PROCESSO → CNPJ (o SIGMINE público não traz o "
                       "documento do titular)"))
        elif self.idx is not None and self.idx.docs:
            msg.append(tr_("{0} processo(s) com documento na tabela carregada").format(len(self.idx.docs)))
        self.lblDoc.setText(" · ".join(msg))

    def load_docs(self):
        if self.ensure_index() is None:
            return
        p, _ = QFileDialog.getOpenFileName(self, tr_("Tabela PROCESSO → CPF/CNPJ"), "",
                                           "Tabelas (*.csv *.txt *.xlsx *.xls *.ods)")
        if not p:
            return
        try:
            headers, data = io_tables.read_table(p)
            n = self.idx.load_documents(headers, data)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, TITLE, tr_("Não foi possível ler a tabela:\n{0}").format(e))
            return
        self._doc_hint()
        QMessageBox.information(self, TITLE, tr_("{0} processo(s) com CPF/CNPJ carregados.").format(n))

    # ------------------------------------------------------------------ espacial
    def _spatial_page(self, i):
        """Mostra só a página escolhida e ajusta a altura a ela (o QStackedWidget reserva a da maior)."""
        from qgis.PyQt.QtWidgets import QSizePolicy
        for j in range(self.stack.count()):
            pol = QSizePolicy.Policy.Preferred if j == i else QSizePolicy.Policy.Ignored
            self.stack.widget(j).setSizePolicy(pol, pol)
        self.stack.setCurrentIndex(i)
        self.stack.adjustSize()
        self.stack.setVisible(i != 0)

    def _center_from_map(self):
        c = self.iface.mapCanvas()
        pt = c.extent().center()
        tr = QgsCoordinateTransform(c.mapSettings().destinationCrs(), QgsCoordinateReferenceSystem("EPSG:4674"),
                                    QgsProject.instance())
        p = tr.transform(pt)
        self.edLat.setText(f"{p.y():.5f}")
        self.edLon.setText(f"{p.x():.5f}")

    def _mun_layer(self, lyr):
        self.cbMunField.setLayer(lyr)
        if lyr is not None:
            for name in ("NM_MUN", "NM_MUNICIP", "NOME", "MUNICIPIO", "name", "NM_MUNICIPIO"):
                if lyr.fields().indexOf(name) >= 0:
                    self.cbMunField.setField(name)
                    break

    def _mun_names(self, field):
        lyr = self.cbMunLayer.currentLayer()
        if lyr is None or not field:
            return
        idx = lyr.fields().indexOf(field)
        if idx < 0:
            return
        names = sorted({str(v) for v in lyr.uniqueValues(idx) if v})
        comp = QCompleter(names, self)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        self.edMun.setCompleter(comp)

    def _qgis_geom_to_ogr(self, geoms, crs):
        """[QgsGeometry] em crs → geometria OGR (união) com SRS."""
        u = None
        for g in geoms:
            og = ogr.CreateGeometryFromWkb(bytes(g.asWkb()))
            u = og if u is None else u.Union(og)
        if u is None:
            return None, None
        s = osr.SpatialReference()
        s.ImportFromWkt(crs.toWkt())
        s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        return u, s

    def spatial(self):
        """(geometria no SRS do SIGMINE, rótulo, processo de referência) ou (None, None, None). Pode levantar ValueError."""
        mode = self.cbSpatial.currentData()
        km = self.spBuf.value()
        out_srs = self.idx.srs()
        ref = None
        if mode == "none":
            return None, None, None
        if mode == "point":
            lat, lon = _num(self.edLat.text()), _num(self.edLon.text())
            if lat is None or lon is None:
                raise ValueError(tr_("informe latitude e longitude (graus decimais)"))
            g = ogr.Geometry(ogr.wkbPoint)
            g.AddPoint_2D(lon, lat)
            s = osr.SpatialReference()
            s.ImportFromEPSG(4674)
            s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
            label = tr_("raio de {0:g} km de {1:.4f}, {2:.4f}").format(km, lat, lon)
        elif mode == "project":
            gp = getattr(self.dock, "gpkg_path", None)
            if not gp:
                raise ValueError(tr_("abra um projeto (aba 2 · Projeto)"))
            ds = ogr.Open(gp)
            lyr = ds.GetLayerByName("project_area")
            if lyr is None or lyr.GetFeatureCount() == 0:
                raise ValueError(tr_("o projeto não tem área (project_area)"))
            g = None
            for f in lyr:
                gg = f.GetGeometryRef().Clone()
                g = gg if g is None else g.Union(gg)
            s = lyr.GetSpatialRef().Clone()
            s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
            label = tr_("área do projeto + {0:g} km").format(km)
        elif mode == "layer":
            lyr = self.cbLayer.currentLayer()
            if lyr is None:
                raise ValueError(tr_("escolha uma camada"))
            feats = lyr.selectedFeatures() if self.ckSel.isChecked() else list(lyr.getFeatures())
            if not feats:
                raise ValueError(tr_("nenhuma feição selecionada na camada"))
            g, s = self._qgis_geom_to_ogr([f.geometry() for f in feats], lyr.crs())
            label = tr_("{0} feição(ões) de “{1}” + {2:g} km").format(len(feats), lyr.name(), km)
        elif mode == "extent":
            c = self.iface.mapCanvas()
            e = c.extent()
            from qgis.core import QgsGeometry
            g, s = self._qgis_geom_to_ogr([QgsGeometry.fromRect(e)], c.mapSettings().destinationCrs())
            km = 0
            label = tr_("extensão do mapa")
        elif mode == "process":
            terms = S.parse_process_terms(self.edNeighbor.text())
            if not terms or terms[0][0] is None or terms[0][1] is None:
                raise ValueError(tr_("informe o processo de referência (número/ano)"))
            ref = terms[0]
            g = S.process_geom(self.idx, *ref)
            if g is None:
                raise ValueError(tr_("processo {0} não encontrado nesta versão do SIGMINE").format(S.fmt_proc(*ref)))
            s = out_srs
            label = tr_("vizinhos até {0:g} km do processo {1}").format(km, S.fmt_proc(*ref))
        elif mode == "municipio":
            lyr = self.cbMunLayer.currentLayer()
            field = self.cbMunField.currentField()
            name = self.edMun.text().strip()
            if lyr is None or not field or not name:
                raise ValueError(tr_("escolha a malha municipal, o campo do nome e o município"))
            target = S.norm(name)
            feats = [f for f in lyr.getFeatures() if S.norm(f[field]) == target]
            if not feats:
                raise ValueError(tr_("município “{0}” não encontrado na camada").format(name))
            g, s = self._qgis_geom_to_ogr([f.geometry() for f in feats], lyr.crs())
            label = tr_("município de {0}").format(name) + (f" + {km:g} km" if km else "")
        else:
            return None, None, None
        geom = S.buffer_geom(g, s, km, out_srs)
        return geom, label, ref

    # ------------------------------------------------------------------ busca
    def build_query(self):
        q = {"processos": self.edProc.toPlainText(), "titular": self.edTit.text(),
             "titular_mode": self.cbTitMode.currentData(), "documento": self.edDoc.text(),
             "substancias": self._checked(self.cbSubs), "fases": self._checked(self.cbFase),
             "ufs": self._checked(self.cbUf), "usos": self._checked(self.cbUso), "evento": self.edEvt.text(),
             "evento_desde": self.deEvt.date().toPyDate() if self.ckEvtDate.isChecked() else None,
             "ano_min": self.spAno0.value() or None, "ano_max": self.spAno1.value() or None,
             "area_min": self.spA0.value() or None, "area_max": self.spA1.value() or None,
             "geom_mode": self.cbGeomMode.currentData()}
        return q

    def run(self):
        if self.ensure_index() is None:
            return None
        q = self.build_query()
        try:
            geom, label, ref = self.spatial()
        except ValueError as e:
            QMessageBox.warning(self, TITLE, str(e))
            return None
        q["geom"], q["geom_label"] = geom, label
        if S.digits(q["documento"]) and not self.idx.has_documents():
            QMessageBox.warning(self, TITLE, tr_("Esta base não tem CPF/CNPJ. Carregue uma tabela PROCESSO → CNPJ "
                                             "(botão “Tabela de CNPJ…”) ou busque pelo nome do titular."))
            return None
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            t0 = datetime.datetime.now()
            rows = S.search(self.idx, q)
            if ref:
                rows = [r for r in rows if not (self.ckExcludeRef.isChecked() and (r["numero"], r["ano"]) == ref)]
            dt = (datetime.datetime.now() - t0).total_seconds()
        finally:
            QApplication.restoreOverrideCursor()
        self.rows, self.query = rows, q
        self.fill(rows, dt)
        return rows

    def fill(self, rows, dt=0.0):
        self.tbl.setSortingEnabled(False)
        show = rows[:5000]
        self.tbl.setRowCount(len(show))
        for i, r in enumerate(show):
            vals = [r["processo"], r["titular"], r["substancia"], r["fase"], r["area_ha"], r["uf"], r["ult_evento"]]
            for j, v in enumerate(vals):
                it = QTableWidgetItem()
                if j == 4 and v is not None:
                    it.setData(Qt.ItemDataRole.DisplayRole, round(float(v), 2))
                else:
                    it.setText("" if v is None else str(v))
                if j == 0:
                    it.setData(Qt.ItemDataRole.UserRole, r["fid"])
                if j == 3 and v in FASE_RGB:
                    it.setForeground(QColor(FASE_RGB[v]).darker(140))
                self.tbl.setItem(i, j, it)
        self.tbl.setSortingEnabled(True)
        self.tbl.resizeColumnsToContents()
        for j, w in ((1, 220), (6, 260)):
            self.tbl.setColumnWidth(j, min(self.tbl.columnWidth(j), w))
        s = S.summary(rows)
        tops = "; ".join(f"{t} ({n})" for t, (n, _a) in s["titulares"][:4])
        subs = ", ".join(f"{k} ({n})" for k, n in s["substancias"][:4])
        fases = ", ".join(f"{k.capitalize()} ({n})" for k, n in s["fases"][:4])
        more = tr_(" – mostrando 5.000 de {0}").format(_br(len(rows))) if len(rows) > 5000 else ""
        self.lblSum.setText(
            tr_("<b>{0}</b> processo(s) · <b>{1}</b> ha · {2} titular(es) · {3} s{4}<br><span style='color:#4b5b6b'>{5}</span><br><b>Titulares</b> (por área): {6}<br><b>Substâncias:</b> {7}<br><b>Fases:</b> {8}").format(_br(s['n']), _br(s['area_ha']), _br(s['n_titulares']), _br(dt, 1), more, S.describe(self.query), tops, subs, fases))

    def clear(self):
        self.edProc.clear()
        self.edTit.clear()
        self.edDoc.clear()
        self.edEvt.clear()
        self.ckEvtDate.setChecked(False)
        for cb in (self.cbSubs, self.cbFase, self.cbUf, self.cbUso):
            cb.deselectAllOptions()
        for sp in (self.spAno0, self.spAno1, self.spA0, self.spA1):
            sp.setValue(0)
        self.cbSpatial.setCurrentIndex(0)
        self.tbl.setRowCount(0)
        self.lblSum.setText("")
        self.rows = []

    # ------------------------------------------------------------------ saídas
    def _need_rows(self):
        if not self.rows:
            QMessageBox.information(self, TITLE, tr_("Faça uma busca primeiro."))
            return False
        return True

    def _out_dir(self):
        gp = getattr(self.dock, "gpkg_path", None)
        d = os.path.join(os.path.dirname(gp), "DHARMA_busca") if gp else os.path.expanduser("~")
        os.makedirs(d, exist_ok=True)
        return d

    def to_csv(self, path=None):
        if not self._need_rows():
            return None
        path = path or QFileDialog.getSaveFileName(self, "CSV", os.path.join(self._out_dir(), "busca_sigmine.csv"),
                                                   "CSV (*.csv)")[0]
        if path:
            S.write_csv(path, self.idx, self.rows)
        return path

    def to_xlsx(self, path=None):
        if not self._need_rows():
            return None
        path = path or QFileDialog.getSaveFileName(self, "Excel", os.path.join(self._out_dir(), "busca_sigmine.xlsx"),
                                                   "Excel (*.xlsx)")[0]
        if path:
            S.write_xlsx(path, self.idx, self.rows, S.describe(self.query), S.summary(self.rows, top=50))
        return path

    def to_gpkg(self, path=None):
        if not self._need_rows():
            return None
        path = path or QFileDialog.getSaveFileName(self, "GeoPackage", os.path.join(self._out_dir(), "busca_sigmine.gpkg"),
                                                   "GeoPackage (*.gpkg)")[0]
        if path:
            S.write_gpkg(path, "busca_sigmine", self.idx, self.rows)
        return path

    def to_map(self):
        if not self._need_rows():
            return None
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(self._out_dir(), "buscas_sigmine.gpkg")
        name = f"busca_{stamp}"
        S.write_gpkg(path, name, self.idx, self.rows)
        lyr = QgsVectorLayer(f"{path}|layername={name}", tr_("Busca SIGMINE – {0} processo(s)").format(len(self.rows)), "ogr")
        if not lyr.isValid():
            QMessageBox.warning(self, TITLE, tr_("Não foi possível carregar a camada."))
            return None
        cats = []
        for fase in sorted({r["fase"] for r in self.rows if r["fase"]}):
            sym = QgsFillSymbol.createSimple({"color": QColor(FASE_RGB.get(fase, "#999999")).name(),
                                              "outline_color": "30,30,30", "outline_width": "0.3"})
            sym.setOpacity(0.55)
            cats.append(QgsRendererCategory(fase, sym, fase.capitalize()))
        lyr.setRenderer(QgsCategorizedSymbolRenderer("fase", cats))
        pal = QgsPalLayerSettings()
        pal.fieldName = "processo"
        fmt = QgsTextFormat()
        fmt.setSize(8)
        pal.setFormat(fmt)
        lyr.setLabeling(QgsVectorLayerSimpleLabeling(pal))
        lyr.setLabelsEnabled(True)
        prj = QgsProject.instance()
        root = prj.layerTreeRoot()
        grp = root.findGroup(GROUP) or root.insertGroup(0, GROUP)
        prj.addMapLayer(lyr, False)
        grp.insertLayer(0, lyr)
        c = self.iface.mapCanvas()
        try:
            tr = QgsCoordinateTransform(lyr.crs(), c.mapSettings().destinationCrs(), prj)
            e = tr.transformBoundingBox(lyr.extent())
            e.scale(1.1)
            c.setExtent(e)
            c.refresh()
        except Exception:  # noqa: BLE001  # nosec B110 – zoom é conveniência
            pass
        self.layer = lyr
        return lyr

    def zoom_row(self, row, _col):
        it = self.tbl.item(row, 0)
        if it is None or self.idx is None:
            return
        fid = it.data(Qt.ItemDataRole.UserRole)
        r = next((x for x in self.rows if x["fid"] == fid), None)
        if r is None:
            return
        g = S.geometries(self.idx, [r]).get(fid)
        if g is None:
            return
        from qgis.core import QgsGeometry
        qg = QgsGeometry.fromWkt(g.ExportToWkt())
        crs = QgsCoordinateReferenceSystem()
        crs.createFromWkt(self.idx.srs().ExportToWkt())
        c = self.iface.mapCanvas()
        tr = QgsCoordinateTransform(crs, c.mapSettings().destinationCrs(), QgsProject.instance())
        e = tr.transformBoundingBox(qg.boundingBox())
        e.scale(1.6)
        c.setExtent(e)
        c.refresh()
        try:
            c.flashGeometries([qg], crs)
        except Exception:  # noqa: BLE001  # nosec B110 – destaque é conveniência
            pass
