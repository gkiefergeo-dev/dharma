# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Aba 2 · Projeto: criar (pelo SIGMINE) ou abrir um projeto DHARMA."""
from .core.i18n import tr_
import glob
import os

from osgeo import osr
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsFillSymbol,
    QgsGeometry, QgsMarkerSymbol, QgsProject, QgsRectangle, QgsReferencedRectangle, QgsSettings,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
    QPushButton, QRadioButton, QStackedWidget, QTableWidget, QTableWidgetItem, QToolButton,
    QVBoxLayout, QWidget,
)

from .core import catalog, io_tables, schema
from .core import project as P
from .core.crs import DATUMS_GLOBAL, all_utm_zones, utm_epsg
from .core.validation import to_float
from .processing.common import safe_name
from . import ui_theme as T
from .ui_bases import GROUP_BASES, add_gpkg_to_group, bases_folder
import logging
_LOG = logging.getLogger("dharma")

S_PROJECTS = "DHARMA/projects_folder"
PREVIEW = tr_("DHARMA – prévia")
METHODS = [("processos", tr_("1 · Direito(s) minerário(s)")),
           ("ponto", tr_("2 · Coordenada central"))]


def _ogr_to_qgs(g):
    return QgsGeometry.fromWkt(g.ExportToWkt())


def style_project_layers(layers):
    if "project_area" in layers:
        layers["project_area"].renderer().setSymbol(QgsFillSymbol.createSimple(
            {"color": "0,0,0,0", "outline_color": "220,30,30,255", "outline_width": "0.8"}))
    if "project_claims" in layers:
        layers["project_claims"].renderer().setSymbol(QgsFillSymbol.createSimple(
            {"color": "255,165,0,70", "outline_color": "200,110,0,255", "outline_width": "0.4"}))
    if "project_center" in layers:
        layers["project_center"].renderer().setSymbol(QgsMarkerSymbol.createSimple(
            {"name": "star", "color": "220,30,30,255", "size": "5"}))
    if "collar" in layers:
        layers["collar"].renderer().setSymbol(QgsMarkerSymbol.createSimple(
            {"name": "circle", "color": "0,0,0,255", "size": "2.2"}))
    for l in layers.values():
        l.triggerRepaint()


def build_qgis_project(gpkg, name, epsg, qgz_path, iface=None):
    """Monta e salva o projeto QGIS (.qgz) de um GeoPackage DHARMA."""
    prj = QgsProject.instance()
    prj.clear()
    crs = QgsCoordinateReferenceSystem(f"EPSG:{epsg}")
    prj.setCrs(crs)
    prj.setTitle(name)
    root = prj.layerTreeRoot()
    g_proj = root.addGroup(tr_("Projeto – {0}").format(name))
    g_dh = g_proj.addGroup("Sondagem")
    layers = {}
    for t in ("project_center", "collar", "project_area", "project_claims"):
        lyr = QgsVectorLayer(f"{gpkg}|layername={t}", {
            "project_center": tr_("Centro do projeto"), "collar": tr_("Furos (collar)"),
            "project_area": tr_("Área do projeto"), "project_claims": tr_("Processos ANM do projeto")}[t], "ogr")
        if lyr.isValid():
            prj.addMapLayer(lyr, False)
            (g_dh if t == "collar" else g_proj).addLayer(lyr)
            layers[t] = lyr
    for t in ("survey", "litho", "assays"):
        lyr = QgsVectorLayer(f"{gpkg}|layername={t}", t, "ogr")
        if lyr.isValid():
            prj.addMapLayer(lyr, False)
            g_dh.addLayer(lyr)
    style_project_layers(layers)

    # bases de fundo disponíveis (ligadas: SIGMINE, geologia/estradas/hidrografia, ocorrências)
    folder = bases_folder()
    if folder:
        try:
            bases = catalog.load(folder)
        except (OSError, ValueError):
            bases = []
        for b in bases:
            path = catalog.latest(folder, b)
            if path:
                add_gpkg_to_group(path, b["nome"], GROUP_BASES,
                                  visible=b["id"] in ("sigmine", "sgb_geologia_1m", "sgb_ocorrencias"), project=prj,
                                  base_id=b["id"])
    g_bases = root.findGroup(GROUP_BASES)
    if g_bases is not None:
        g_bases.setExpanded(False)

    if "project_area" in layers:
        ext = QgsRectangle(layers["project_area"].extent())
        ext.scale(1.6)
        prj.viewSettings().setDefaultViewExtent(QgsReferencedRectangle(ext, crs))
        if iface is not None:
            iface.mapCanvas().setDestinationCrs(crs)
            iface.mapCanvas().setExtent(ext)
            iface.mapCanvas().refresh()
    prj.write(qgz_path)
    return qgz_path


class ProjectTab(QWidget):

    def __init__(self, dock):
        super().__init__()
        self.dock = dock
        self.iface = dock.iface
        self.result = None
        self.sigmine_srs = None
        self.custom_epsg = None
        lay = QVBoxLayout(self)
        lay.setSpacing(8)

        # ---------------- projeto ativo / abrir
        g = QGroupBox(tr_("Projeto ativo"))
        gl = QVBoxLayout(g)
        self.lblActive = QLabel(tr_("Nenhum projeto aberto."))
        self.lblActive.setWordWrap(True)
        gl.addWidget(self.lblActive)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr_("Pasta dos projetos")))
        self.edRoot = QLineEdit(QgsSettings().value(S_PROJECTS, "", type=str))
        self.edRoot.setReadOnly(True)
        row.addWidget(self.edRoot)
        b = T.style_button(QToolButton(), "mIconFolderOpen.svg", tooltip=tr_("Pasta onde os projetos são criados"))
        b.clicked.connect(self.choose_root)
        row.addWidget(b)
        gl.addLayout(row)
        self.btnOpen = T.style_button(QPushButton(tr_("Abrir projeto existente…")), "mActionFileOpen.svg",
                                      min_h=30)
        self.btnOpen.clicked.connect(self.open_project)
        gl.addWidget(self.btnOpen)
        self.btnGeof = T.style_button(QPushButton(tr_("Aerolevantamentos geofísicos da área…")),
                                      "mIconRaster.svg", "accent", min_h=30)
        self.btnGeof.setToolTip(tr_("Lista os aerolevantamentos do SGB que cobrem a área do projeto e abre a pasta "
                                "oficial das imagens (GeoTIFF/grids) no navegador"))
        self.btnGeof.setEnabled(False)
        self.btnGeof.clicked.connect(self.geophysics)
        gl.addWidget(self.btnGeof)
        self.active_gpkg = None
        lay.addWidget(g)

        # ---------------- novo projeto
        g = QGroupBox(tr_("Novo projeto"))
        outer = QVBoxLayout(g)
        outer.addWidget(T.step(tr_("Passo 1 · Defina a área")))
        form = QFormLayout()
        outer.addLayout(form)
        self.edName = QLineEdit()
        self.edName.setPlaceholderText("ex.: Serra Azul Fe")
        form.addRow(tr_("Nome *"), self.edName)

        srow = QHBoxLayout()
        self.cbSigmine = QComboBox()
        self.cbSigmine.setToolTip(tr_("Base SIGMINE usada na busca (baixe na aba Bases)"))
        srow.addWidget(self.cbSigmine, 1)
        b = T.style_button(QToolButton(), "mActionRefresh.svg", tooltip="Atualizar lista")
        b.clicked.connect(self.refresh_sigmine)
        srow.addWidget(b)
        b2 = T.style_button(QToolButton(), "mActionFileOpen.svg",
                            tooltip=tr_("Escolher outro arquivo SIGMINE (.gpkg/.shp)"))
        b2.clicked.connect(self.browse_sigmine)
        srow.addWidget(b2)
        form.addRow("SIGMINE", srow)

        self.cbMethod = QComboBox()
        for _k, t in METHODS:
            self.cbMethod.addItem(t)
        form.addRow(tr_("Definir área por"), self.cbMethod)

        self.stack = QStackedWidget()
        # 1 direito(s) minerário(s)
        w = QWidget()
        l2 = QVBoxLayout(w)
        l2.setContentsMargins(0, 0, 0, 0)
        self.txtList = QPlainTextEdit()
        self.txtList.setPlaceholderText(tr_("Digite um ou mais processos ANM (um por linha, ou separados "
                                        "por ; ou ,)\n999.123/2015\n999.456/2018"))
        self.txtList.setMaximumHeight(96)
        l2.addWidget(self.txtList)
        bi = T.style_button(QPushButton(tr_("Importar lista de CSV/Excel…")), "mActionSharingImport.svg")
        self.btnImportList = bi
        bi.clicked.connect(self.import_list)
        l2.addWidget(bi)
        self.stack.addWidget(w)
        # 2 ponto
        w = QWidget()
        l3 = QFormLayout(w)
        rr = QHBoxLayout()
        self.rbUTM = QRadioButton("UTM")
        self.rbGeo = QRadioButton("Lat/Long (graus decimais)")
        self.rbUTM.setChecked(True)
        rr.addWidget(self.rbUTM)
        rr.addWidget(self.rbGeo)
        l3.addRow(tr_("Coordenada em"), rr)
        self.edPX = QLineEdit()
        self.edPY = QLineEdit()
        self.lblPX, self.lblPY = QLabel("E (X)"), QLabel("N (Y)")
        l3.addRow(self.lblPX, self.edPX)
        l3.addRow(self.lblPY, self.edPY)
        self.cbDatum = QComboBox()
        self.cbDatum.addItems(DATUMS_GLOBAL)
        self.cbZone = QComboBox()
        self.cbZone.addItems(all_utm_zones())
        self.cbZone.setCurrentText("23S")
        self.lblDatum, self.lblZone = QLabel("Datum"), QLabel("Zona UTM")
        l3.addRow(self.lblDatum, self.cbDatum)
        l3.addRow(self.lblZone, self.cbZone)
        self.spRadius = QDoubleSpinBox()
        self.spRadius.setRange(0.5, 100)
        self.spRadius.setValue(5)
        self.spRadius.setSuffix(" km")
        self.spRadius.setToolTip(tr_("Vizinhos num raio de R km; se o ponto não cair em nenhum processo, "
                                 "a área do projeto é um círculo com esse raio"))
        l3.addRow("Raio", self.spRadius)
        self.stack.addWidget(w)
        form.addRow(self.stack)
        self.cbMethod.currentIndexChanged.connect(self._method_changed)
        self._method_changed(0)
        self.rbUTM.toggled.connect(self._coord_mode)
        self._coord_mode()

        crow = QHBoxLayout()
        self.lblCrs = QLabel(tr_("automático (SIRGAS 2000 / UTM da área)"))
        self.lblCrs.setWordWrap(True)
        crow.addWidget(self.lblCrs, 1)
        bc = T.style_button(QToolButton(), "mActionSetProjection.svg", tooltip="Escolher outro CRS")
        bc.setText("Alterar…")
        bc.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        bc.clicked.connect(self.choose_crs)
        crow.addWidget(bc)
        form.addRow(tr_("CRS do projeto"), crow)

        outer.addWidget(T.step(tr_("Passo 2 · Confira no mapa")))
        self.btnFind = T.style_button(QPushButton(tr_("Localizar no SIGMINE e mostrar no mapa")),
                                      "mActionZoomToLayer.svg", min_h=32)
        outer.addWidget(self.btnFind)
        outer.addWidget(T.step(tr_("Passo 3 · Crie o projeto")))
        self.btnCreate = T.style_button(QPushButton(tr_("Criar projeto (GeoPackage + projeto QGIS)")),
                                        "mActionNewGeoPackageLayer.svg", "primary", min_h=36)
        outer.addWidget(self.btnCreate)
        self.btnFind.clicked.connect(self.locate)
        self.btnCreate.clicked.connect(self.create)
        lay.addWidget(g)

        self.lblNote = T.hint("")
        lay.addWidget(self.lblNote)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels([tr_("Processo"), "Papel", "Titular", "Fase", tr_("Substância"), tr_("Área (ha)")])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.setMinimumHeight(150)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        lay.addWidget(self.table)
        lay.addStretch(1)
        self.refresh_sigmine()

    # ------------------------------------------------------------------
    def _warn(self, t):
        QMessageBox.warning(self, "DHARMA", t)

    def _method_changed(self, i):
        """O quadro do método ocupa só a altura da página visível."""
        from qgis.PyQt.QtWidgets import QSizePolicy
        self.stack.setCurrentIndex(i)
        for k in range(self.stack.count()):
            pol = QSizePolicy.Policy.Preferred if k == i else QSizePolicy.Policy.Ignored
            self.stack.widget(k).setSizePolicy(pol, pol)
        self.stack.adjustSize()

    def _coord_mode(self):
        utm = self.rbUTM.isChecked()
        self.lblPX.setText("E (X)" if utm else "Longitude")
        self.lblPY.setText("N (Y)" if utm else "Latitude")
        self.edPX.setPlaceholderText("600000" if utm else "-44.0432")
        self.edPY.setPlaceholderText("7800000" if utm else "-19.8932")
        for w in (self.cbDatum, self.cbZone, self.lblDatum, self.lblZone):
            w.setVisible(utm)

    def choose_root(self):
        f = QFileDialog.getExistingDirectory(self, tr_("Pasta onde os projetos são criados"),
                                             self.edRoot.text())
        if f:
            QgsSettings().setValue(S_PROJECTS, f)
            self.edRoot.setText(f)

    def refresh_sigmine(self):
        cur = self.cbSigmine.currentData()
        self.cbSigmine.clear()
        folder = bases_folder()
        seen = set()
        if folder:
            b = {"id": "sigmine", "pasta": "SIGMINE", "prefixo": "sigmine"}
            try:
                b = catalog.by_id(catalog.load(folder), "sigmine") or b
            except (OSError, ValueError):
                pass
            for p in catalog.versions(folder, b):
                self.cbSigmine.addItem(tr_("SIGMINE {0} (bases)").format(catalog.version_date(p)), p)
                seen.add(os.path.normcase(p))
        for lyr in QgsProject.instance().mapLayers().values():
            src = lyr.source().split("|")[0]
            if "sigmine" in (lyr.name() + src).lower() and os.path.exists(src) \
                    and os.path.normcase(src) not in seen:
                self.cbSigmine.addItem(tr_("Camada: {0}").format(lyr.name()), src)
                seen.add(os.path.normcase(src))
        if self.cbSigmine.count() == 0:
            self.cbSigmine.addItem(tr_("— baixe o SIGMINE na aba Bases —"), None)
        if cur:
            i = self.cbSigmine.findData(cur)
            if i >= 0:
                self.cbSigmine.setCurrentIndex(i)

    def browse_sigmine(self):
        p, _ = QFileDialog.getOpenFileName(self, tr_("Arquivo SIGMINE"), bases_folder(),
                                           "SIGMINE (*.gpkg *.shp)")
        if p:
            self.cbSigmine.insertItem(0, tr_("Arquivo: {0}").format(os.path.basename(p)), p)
            self.cbSigmine.setCurrentIndex(0)

    def import_list(self):
        p, _ = QFileDialog.getOpenFileName(self, tr_("Lista de processos"), "",
                                           io_tables.FILE_FILTER)
        if not p:
            return
        sheet = None
        if io_tables.is_spreadsheet(p):
            sheets = io_tables.sheet_names(p)
            if len(sheets) > 1:
                sheet, ok = QInputDialog.getItem(self, "DHARMA", tr_("Qual aba?"), sheets, 0, False)
                if not ok:
                    return
        try:
            items, errors = P.processes_from_table(p, sheet)
        except Exception as e:
            self._warn(tr_("Não foi possível ler a planilha:\n{0}").format(e))
            return
        cur = self.txtList.toPlainText().strip()
        new = "\n".join(P.label(n, a) for n, a in items)
        self.txtList.setPlainText((cur + "\n" + new).strip())
        msg = tr_("{0} processo(s) lidos.").format(len(items))
        if errors:
            msg += "\n\nIgnorados:\n" + "\n".join(errors[:10])
        QMessageBox.information(self, "DHARMA", msg)

    def choose_crs(self):
        from qgis.gui import QgsProjectionSelectionDialog
        dlg = QgsProjectionSelectionDialog(self)
        if self.custom_epsg:
            dlg.setCrs(QgsCoordinateReferenceSystem(f"EPSG:{self.custom_epsg}"))
        if dlg.exec():
            auth = dlg.crs().authid()
            if auth.upper().startswith("EPSG:"):
                self.custom_epsg = int(auth.split(":")[1])
                self.lblCrs.setText(f"{auth} – {dlg.crs().description()}")
            else:
                self.custom_epsg = None
                self.lblCrs.setText(tr_("automático (SIRGAS 2000 / UTM da área)"))

    # ------------------------------------------------------------------
    def _point_lonlat(self):
        x, y = to_float(self.edPX.text()), to_float(self.edPY.text())
        if x is None or y is None:
            raise ValueError(tr_("Informe as duas coordenadas."))
        if self.rbGeo.isChecked():
            lon, lat = x, y
            if abs(lat) > abs(lon) and abs(lon) <= 35:      # trocou a ordem?
                lon, lat = lat, lon
            if not (-75 <= lon <= -28 and -35 <= lat <= 7):
                raise ValueError(tr_("Lat/Long fora do Brasil: lat {0}, lon {1}.").format(lat, lon))
            return lon, lat
        epsg, exact = utm_epsg(self.cbDatum.currentText(), self.cbZone.currentText())
        src, dst = osr.SpatialReference(), osr.SpatialReference()
        src.ImportFromEPSG(epsg)
        dst.ImportFromEPSG(4674)
        for s in (src, dst):
            s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        lon, lat, _ = osr.CoordinateTransformation(src, dst).TransformPoint(x, y)
        return lon, lat

    def locate(self):
        path = self.cbSigmine.currentData()
        if not path:
            self._warn(tr_("Nenhum SIGMINE disponível. Baixe na aba 1 · Bases (ou escolha um arquivo)."))
            return False
        method = METHODS[self.cbMethod.currentIndex()][0]
        try:
            sig = P.Sigmine(path)
            if method == "processos":
                items, errors = P.parse_process_list(self.txtList.toPlainText())
                if not items:
                    raise ValueError(tr_("Digite pelo menos um processo ANM válido (ex.: 999.123/2015).") +
                                     ("\n" + "\n".join(errors) if errors else ""))
                method = "processo" if len(items) == 1 else "lista"
                res = P.define_area(sig, method, processes=items)
                if errors:
                    res["missing"] = res["missing"] + errors
            else:
                res = P.define_area(sig, method, point=self._point_lonlat(),
                                    radius_km=self.spRadius.value())
        except ValueError as e:
            self._warn(str(e))
            return False
        except Exception as e:
            self._warn(tr_("Erro ao consultar o SIGMINE:\n{0}").format(e))
            return False
        self.sigmine_srs = sig.srs
        res["sigmine_srs"] = sig.srs
        self.result = (method, path, res)
        epsg = self.custom_epsg or P.suggested_epsg(res)
        lon, lat = res["center"]
        note = res['note'] + tr_("\nCentro: lat {0:.5f}, lon {1:.5f} · CRS sugerido: EPSG:{2} ({3})").format(
            lat, lon, epsg, QgsCoordinateReferenceSystem(f'EPSG:{epsg}').description())
        if res["missing"]:
            note += tr_("\nNão encontrados: ") + ", ".join(res["missing"])
        self.lblNote.setText(note)
        self._fill_table(res["claims"])
        self._preview(res)
        return True

    def _fill_table(self, claims):
        self.table.setRowCount(0)
        for c in claims:
            r = self.table.rowCount()
            self.table.insertRow(r)
            area = c.get("area_ha")
            for col, v in enumerate((c.get("processo"), c.get("papel"), c.get("titular"),
                                     c.get("fase"), c.get("substancia"),
                                     f"{area:.2f}" if isinstance(area, (int, float)) else area)):
                self.table.setItem(r, col, QTableWidgetItem("" if v is None else str(v)))

    def _preview(self, res):
        prj = QgsProject.instance()
        for lyr in list(prj.mapLayers().values()):
            if lyr.name().startswith(PREVIEW):
                prj.removeMapLayer(lyr.id())
        area = QgsVectorLayer("MultiPolygon?crs=EPSG:4674&field=nota:string", tr_("{0} (área)").format(PREVIEW), "memory")
        f = QgsFeature(area.fields())
        f.setGeometry(_ogr_to_qgs(res["area"]))
        f.setAttributes([res["note"][:250]])
        area.dataProvider().addFeatures([f])
        claims = QgsVectorLayer(tr_("MultiPolygon?crs=EPSG:4674&field=processo:string&field=papel:string"
                                "&field=titular:string&field=fase:string&field=substancia:string"),
                                tr_("{0} (processos)").format(PREVIEW), "memory")
        feats = []
        for c in res["claims"]:
            if c.get("geom") is None:
                continue
            g = P.to_geographic(c["geom"], self.sigmine_srs)
            f = QgsFeature(claims.fields())
            f.setGeometry(_ogr_to_qgs(g))
            f.setAttributes([str(c.get(k) or "") for k in ("processo", "papel", "titular", "fase", "substancia")])
            feats.append(f)
        claims.dataProvider().addFeatures(feats)
        style_project_layers({"project_area": area, "project_claims": claims})
        prj.addMapLayer(claims)
        prj.addMapLayer(area)
        canvas = self.iface.mapCanvas()
        tr = QgsCoordinateTransform(area.crs(), canvas.mapSettings().destinationCrs(), prj)
        try:
            ext = tr.transformBoundingBox(area.extent())
            ext.scale(1.8)
            canvas.setExtent(ext)
            canvas.refresh()
        except Exception as exc:
            _LOG.debug("ui_project.py:478: %r", exc)

    # ------------------------------------------------------------------
    def create(self):
        name = self.edName.text().strip()
        if not name:
            self._warn(tr_("Dê um nome ao projeto."))
            return
        root = self.edRoot.text().strip()
        if not root:
            self.choose_root()
            root = self.edRoot.text().strip()
            if not root:
                return
        if self.result is None and not self.locate():
            return
        method, sig_path, res = self.result
        folder = os.path.join(root, safe_name(name))
        stem = safe_name(name)
        gpkg = os.path.join(folder, stem + ".gpkg")
        qgz = os.path.join(folder, stem + ".qgz")
        if os.path.exists(gpkg) or os.path.exists(qgz):
            self._warn(tr_("Já existe um projeto com esse nome:\n{0}\n\nUse 'Abrir projeto existente'.").format(folder))
            return
        epsg = self.custom_epsg or P.suggested_epsg(res)
        if QgsProject.instance().isDirty() and QMessageBox.question(
                self, "DHARMA", tr_("O projeto QGIS atual tem alterações não salvas e será fechado.\n"
                "Continuar mesmo assim?")) != QMessageBox.StandardButton.Yes:
            return
        try:
            os.makedirs(folder, exist_ok=True)
            P.create_project_gpkg(gpkg, name, epsg, res, method, sig_path)
            build_qgis_project(gpkg, name, epsg, qgz, self.iface)
        except Exception as e:
            self._warn(tr_("Não foi possível criar o projeto:\n{0}").format(e))
            return
        self.result = None
        self._activate(gpkg, qgz)
        QMessageBox.information(self, "DHARMA", tr_("Projeto '{0}' criado.\n\n{1}\n\nAs abas de campo (4 Mapping, 5 Geochemistry, 6 Trenches, 7 Drilling) já estão ligadas a este projeto. Comece pela aba 3 · Data Intelligence.").format(name, qgz))

    def open_project(self):
        p, _ = QFileDialog.getOpenFileName(self, tr_("Abrir projeto DHARMA"), self.edRoot.text(),
                                           tr_("Projeto DHARMA (*.qgz *.qgs *.gpkg)"))
        if not p:
            return
        stem, ext = os.path.splitext(p)
        if ext.lower() == ".gpkg":
            gpkg = p
            qgz = next((stem + e for e in (".qgz", ".qgs") if os.path.exists(stem + e)), None)
        else:
            qgz = p
            gpkg = stem + ".gpkg" if os.path.exists(stem + ".gpkg") else None
            if gpkg is None:
                cands = [g for g in glob.glob(os.path.join(os.path.dirname(p), "*.gpkg"))
                         if self._is_dharma(g)]
                gpkg = cands[0] if cands else None
        if gpkg and not self._is_dharma(gpkg):
            self._warn(tr_("Este GeoPackage não é um banco DHARMA. Para bancos do DARMA v0.5, "
                       "use a aba 7 · Drilling → Conectar (ele faz a migração)."))
            return
        if QgsProject.instance().isDirty() and QMessageBox.question(
                self, "DHARMA", tr_("O projeto QGIS atual tem alterações não salvas e será fechado.\n"
                "Continuar?")) != QMessageBox.StandardButton.Yes:
            return
        if qgz:
            QgsProject.instance().read(qgz)
        elif gpkg:
            meta = P.project_meta(gpkg)
            name = meta.get("project_name") or os.path.basename(stem)
            qgz = stem + ".qgz"
            build_qgis_project(gpkg, name, schema.project_epsg(gpkg), qgz, self.iface)
        if gpkg:
            self._activate(gpkg, qgz)
        else:
            self.lblActive.setText(tr_("Projeto QGIS aberto, sem banco DHARMA na pasta:\n{0}").format(qgz))

    @staticmethod
    def _is_dharma(path):
        try:
            return schema.inspect(path)["status"] == "dharma"
        except Exception:
            return False

    def _activate(self, gpkg, qgz):
        meta = P.project_meta(gpkg)
        name = meta.get("project_name") or os.path.splitext(os.path.basename(gpkg))[0]
        epsg = schema.project_epsg(gpkg)
        crs = QgsCoordinateReferenceSystem(f"EPSG:{epsg}")
        self.lblActive.setText(tr_("<b>{0}</b><br>CRS: EPSG:{1} – {2}<br>Banco: {3}<br>Projeto QGIS: {4}").format(name, epsg, crs.description(), gpkg, qgz or '—'))
        self.active_gpkg = gpkg
        self.btnGeof.setEnabled(True)
        self.dock.open_database(gpkg)

    def geophysics(self):
        if not self.active_gpkg:
            self._warn(tr_("Abra ou crie um projeto primeiro."))
            return
        from .core import aero, catalog
        from .ui_bases import bases_folder
        bf = bases_folder()
        paths = []
        if bf:
            try:
                bases = catalog.load(bf)
            except (OSError, ValueError):
                bases = []
            for bid in aero.AERO_IDS:
                b = catalog.by_id(bases, bid)
                paths.append(catalog.latest(bf, b) if b else None)
        if not any(paths):
            self._warn(tr_("Baixe a base 'Aerolevantamentos geofísicos' na aba Bases primeiro."))
            return
        rows = aero.surveys(self.active_gpkg, paths)
        AeroDialog(self, rows, self.active_gpkg, bf).exec()


class AeroDialog(QDialog):
    """Aerolevantamentos sobre a área, com o link oficial das imagens."""

    def __init__(self, parent, rows, project_gpkg=None, bases_dir=None):
        super().__init__(parent)
        from qgis.PyQt.QtWidgets import QDialogButtonBox
        from .core import geophys as GP
        self.rows, self.gpkg, self.bases_dir = rows, project_gpkg, bases_dir
        idx = GP.load_index()
        for r in rows:
            r["xyz"] = GP.index_entry(r["id"], idx)
        self.setWindowTitle(tr_("Aerolevantamentos geofísicos da área"))
        self.resize(820, 420)
        lay = QVBoxLayout(self)
        lay.addWidget(T.hint(
            tr_("{0} levantamento(s) do SGB cobrem a área do projeto. Selecione e clique em <b>Abrir imagens</b>: a pasta pública oficial abre no navegador, de onde você baixa os GeoTIFF/grids (MAG, gama etc.). Sugestão: guarde-os em <i>pasta das bases/AEROGEOFISICA_IMAGENS</i> para manter tudo num só lugar.<br><b>Baixar XYZ e recortar</b> traz os dados de linha (magnetometria e gamaespectrometria) só para a área do projeto + 20 km; o Data Intelligence passa a usá-los como evidência (K/Th, U, Th, magnético).").format(len(rows))))
        self.tbl = QTableWidget(len(rows), 8)
        self.tbl.setHorizontalHeaderLabels(["Levantamento", tr_("Métodos"), "Ano", tr_("Linhas (m)"), tr_("Cobre a área"),
                                            tr_("Situação"), "Imagens", tr_("Dados XYZ")])
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.verticalHeader().setVisible(False)
        for i, r in enumerate(rows):
            vals = [f"[{r['id']}] {r['titulo']}", r["metodos"], r["ano"], r["espacamento"],
                    f"{r['cobertura_pct']:.0f}%" if r["cobertura_pct"] is not None else "", r["situacao"],
                    tr_("link disponível") if r["link"] else tr_("sem imagens publicadas"),
                    self._xyz_label(r)]
            for j, v in enumerate(vals):
                it = QTableWidgetItem(str(v))
                if j == 6:
                    it.setToolTip(r["link"])
                self.tbl.setItem(i, j, it)
        self.tbl.resizeColumnsToContents()
        self.tbl.cellDoubleClicked.connect(lambda i, _c: self.open_link(i))
        lay.addWidget(self.tbl)
        bb = QDialogButtonBox()
        bo = bb.addButton(tr_("Abrir imagens no navegador"), QDialogButtonBox.ButtonRole.ActionRole)
        bx = bb.addButton(tr_("Baixar XYZ e recortar para o projeto"), QDialogButtonBox.ButtonRole.ActionRole)
        bx.clicked.connect(lambda: self.fetch_xyz(self.tbl.currentRow()))
        bx.setEnabled(bool(project_gpkg) and any(r["xyz"] for r in rows))
        bp = bb.addButton("Gerar produtos…", QDialogButtonBox.ButtonRole.ActionRole)
        bp.setToolTip(tr_("Grades de magnético e gama, derivadas (gradiente horizontal, sinal analítico, tilt), "
                      "ternário K-eTh-eU, potássio anômalo Kd, fator F e lineamentos magnéticos com densidade"))
        bp.clicked.connect(self.products)
        bp.setEnabled(bool(project_gpkg) and bool(GP.project_files(os.path.dirname(project_gpkg))))
        self.btnProducts = bp
        bc = bb.addButton("Copiar lista", QDialogButtonBox.ButtonRole.ActionRole)
        bb.addButton(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        bo.clicked.connect(lambda: self.open_link(self.tbl.currentRow()))
        bc.clicked.connect(self.copy)
        lay.addWidget(bb)

    def _xyz_label(self, r):
        from .core import geophys as GP
        if not r.get("xyz"):
            return tr_("não publicado")
        mb = sum(a.get("mb") or 0 for a in r["xyz"]["arquivos"])
        done = self.gpkg and os.path.exists(GP.output_path(self.gpkg, r["id"]))
        return ("recortado ✓ · " if done else "") + f"{mb:,.0f} MB".replace(",", ".")

    def fetch_xyz(self, i):
        from qgis.core import QgsProcessingFeedback
        from qgis.PyQt.QtWidgets import QMessageBox, QProgressDialog
        from .core import geophys as GP
        if not (0 <= i < len(self.rows)) or not self.rows[i].get("xyz"):
            QMessageBox.information(self, tr_("Aerogeofísica"), tr_("Selecione um levantamento com dados XYZ publicados."))
            return
        r = self.rows[i]
        bbox = GP.project_bbox(self.gpkg)
        if bbox is None:
            QMessageBox.warning(self, tr_("Aerogeofísica"), tr_("O projeto não tem área (project_area)."))
            return
        mb = sum(a.get("mb") or 0 for a in r["xyz"]["arquivos"])
        zip_dir = os.path.join(self.bases_dir or os.path.dirname(self.gpkg), "AEROGEOFISICA_XYZ")
        if QMessageBox.question(
                self, tr_("Baixar dados XYZ"),
                tr_("[{0}] {1}\n\nO arquivo do SGB tem {2:,.0f} MB").format(r['id'], r['titulo'], mb).replace(",", ".")
                + tr_(" e é baixado uma vez para\n") + zip_dir + tr_("\n\nDepois só os pontos da área (+20 km) vão para o "
                "projeto. Continuar?")) != QMessageBox.StandardButton.Yes:
            return
        dlg = QProgressDialog("Preparando…", "Cancelar", 0, 100, self)
        dlg.setWindowTitle(tr_("Aerogeofísica do SGB"))
        dlg.setMinimumDuration(0)
        fb = QgsProcessingFeedback()
        fb.progressChanged.connect(lambda v: dlg.setValue(int(v)))
        dlg.canceled.connect(fb.cancel)

        def say(m):
            dlg.setLabelText(m)
            QApplication.processEvents()
        try:
            out = GP.fetch_and_clip(r["xyz"], r["id"], bbox, zip_dir, GP.output_path(self.gpkg, r["id"]), fb, say)
        except Exception as e:  # noqa: BLE001 – rede, ZIP corrompido, disco: mostra e segue
            dlg.close()
            QMessageBox.warning(self, tr_("Aerogeofísica"), tr_("Não foi possível concluir: {0}").format(e))
            return
        dlg.close()
        self.tbl.item(i, 7).setText(self._xyz_label(r))
        msg = (tr_("{0:,} pontos na área").format(out['pontos']).replace(",", ".") + " · canais: "
               + (", ".join(out["canais"]) or "nenhum") + tr_("\nGravado em {0}").format(out['gpkg']))
        if out["notas"]:
            msg += "\n\nAvisos:\n" + "\n".join(out["notas"][:8])
        QMessageBox.information(self, tr_("Aerogeofísica"), msg)
        self.btnProducts.setEnabled(True)

    def products(self):
        from . import ui_geoproducts
        ui_geoproducts.run(self, self.gpkg)

    def open_link(self, i):
        if 0 <= i < len(self.rows) and self.rows[i]["link"]:
            from qgis.PyQt.QtCore import QUrl
            from qgis.PyQt.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl(self.rows[i]["link"]))

    def copy(self):
        keys = ("id", "titulo", "metodos", "ano", "espacamento", "cobertura_pct", "situacao", "link")
        txt = "\n".join([";".join(keys)] + [";".join("" if r[k] is None else str(r[k]) for k in keys)
                                            for r in self.rows])
        QApplication.clipboard().setText(txt)
