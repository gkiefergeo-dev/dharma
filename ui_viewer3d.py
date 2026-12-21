# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Aba 10 · 3D Viewer: visualização 3D dos furos do projeto (só visualização)."""
from .core.i18n import tr_
import os

from qgis.core import QgsMapLayerProxyModel, QgsProject, QgsRasterLayer, QgsVectorLayer
from qgis.gui import QgsMapLayerComboBox
from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (
    QAction, QApplication, QButtonGroup, QDoubleSpinBox, QFileDialog, QGroupBox, QHBoxLayout, QLabel,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QRadioButton, QVBoxLayout, QWidget,
)

from . import ui_theme as T
from .core import schema
from .core import sections as S
from .core import topo as TP
from .core import viewer3d as V
from .ui_about import CREDIT, metadata_value
import logging
_LOG = logging.getLogger("dharma")

TITLE = "DHARMA"


class Viewer3DTab(QWidget):

    def __init__(self, dock):
        super().__init__()
        self.dock = dock
        self.scene = None
        self.html_path = None
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.addWidget(T.tip_box(
            tr_("Furos em 3D · só visualização"),
            tr_("Monta os furos do banco do projeto em 3D – collar, desvio (survey), litologia e teores – sem alterar "
            "nada no banco. O visualizador abre no navegador (funciona offline) e pode ser enviado a quem não usa "
            "o QGIS."),
            [tr_("Rotação, zoom, deslocamento e vistas prontas (planta, olhando N, olhando L)"),
             tr_("Cor por litologia, grupo litológico, teor (classes P50/P75/P90/P97,5) ou tipo de sondagem"),
             tr_("Topografia gerada pelas cotas dos collars ou recortada de um MDE, com transparência ajustável"),
             tr_("Abrir direto na Vista 3D do QGIS, com o MDE como terreno e as demais camadas do projeto"),
             tr_("Sólidos e superfícies do Leapfrog, Datamine, Micromine… (DXF, OBJ ou STL) junto com os furos")]))
        self.lblDb = T.hint("")
        lay.addWidget(self.lblDb)
        g = QGroupBox("Teores a incluir")
        gl = QVBoxLayout(g)
        self.lst = QListWidget()
        self.lst.setMaximumHeight(140)
        gl.addWidget(self.lst)
        lay.addWidget(g)
        lay.addWidget(self._topo_box())
        lay.addWidget(self._solids_box())
        row = QHBoxLayout()
        b = T.style_button(QPushButton(tr_("Abrir no navegador")), "mActionShowAllLayers.svg", "primary", min_h=38)
        b.setToolTip(tr_("Visualizador HTML offline (pode ser enviado a quem não usa o QGIS)"))
        b.clicked.connect(self.open_viewer)
        row.addWidget(b)
        b3 = T.style_button(QPushButton(tr_("Abrir na Vista 3D do QGIS")), "mAction3DNavigation.svg", "primary",
                            min_h=38)
        b3.setToolTip(tr_("Cria a camada 3D dos furos, usa a topografia como terreno e abre uma nova Vista 3D do QGIS"))
        b3.clicked.connect(self.open_qgis3d)
        row.addWidget(b3)
        lay.addLayout(row)
        b2 = T.style_button(QPushButton(tr_("Só criar a camada 3D dos furos")), "mActionNewVectorLayer.svg", min_h=30)
        b2.clicked.connect(self.make_layer)
        lay.addWidget(b2)
        self.lbl = T.hint("")
        lay.addWidget(self.lbl)
        lay.addStretch(1)

    def _solids_box(self):
        g = QGroupBox(tr_("Sólidos 3D (Leapfrog, Datamine, Micromine…)"))
        gl = QVBoxLayout(g)
        gl.addWidget(T.hint(tr_("DXF texto (3DFACE, polyface mesh ou MESH – cada camada vira um sólido), OBJ ou STL, "
                            "no mesmo sistema de coordenadas do projeto. Malhas grandes são simplificadas só no "
                            "visualizador do navegador.")))
        self.lstSol = QListWidget()
        self.lstSol.setMaximumHeight(90)
        gl.addWidget(self.lstSol)
        r = QHBoxLayout()
        ba = QPushButton("Adicionar…")
        ba.clicked.connect(self._add_solids)
        br = QPushButton("Remover")
        br.clicked.connect(lambda: [self.lstSol.takeItem(self.lstSol.row(i)) for i in self.lstSol.selectedItems()]
                           and self._save_solids())
        r.addWidget(ba)
        r.addWidget(br)
        r.addStretch(1)
        gl.addLayout(r)
        return g

    def _solid_paths(self):
        return [self.lstSol.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.lstSol.count())
                if self.lstSol.item(i).checkState() == Qt.CheckState.Checked]

    def _add_solids(self):
        from qgis.PyQt.QtWidgets import QFileDialog
        files, _ = QFileDialog.getOpenFileNames(self, tr_("Sólidos 3D"), os.path.dirname(self.gpkg or ""),
                                                tr_("Malhas 3D (*.dxf *.obj *.stl);;Todos (*)"))
        have = set(self._all_solid_paths())
        for f in files:
            if f not in have:
                it = QListWidgetItem(os.path.basename(f))
                it.setData(Qt.ItemDataRole.UserRole, f)
                it.setToolTip(f)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked)
                self.lstSol.addItem(it)
        self._save_solids()

    def _all_solid_paths(self):
        return [self.lstSol.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.lstSol.count())]

    def _save_solids(self):
        """Lista de sólidos guardada no projeto (tabela meta do GeoPackage), para voltar na próxima vez."""
        if self.gpkg and os.path.exists(self.gpkg):
            try:
                import json
                import sqlite3
                con = sqlite3.connect(self.gpkg)
                con.execute("CREATE TABLE IF NOT EXISTS dharma_settings (key TEXT PRIMARY KEY, value TEXT)")
                con.execute("INSERT OR REPLACE INTO dharma_settings VALUES ('solids_3d', ?)",
                            (json.dumps(self._all_solid_paths()),))
                con.commit()
                con.close()
            except Exception:  # noqa: BLE001 # nosec B110 - só lembrança da lista
                pass

    def _load_solids(self):
        self.lstSol.clear()
        if not (self.gpkg and os.path.exists(self.gpkg)):
            return
        try:
            import json
            import sqlite3
            con = sqlite3.connect(self.gpkg)
            row = con.execute("SELECT value FROM dharma_settings WHERE key = 'solids_3d'").fetchone()
            con.close()
        except Exception:  # noqa: BLE001 – tabela ainda não existe
            row = None
        for f in json.loads(row[0]) if row else []:
            it = QListWidgetItem(os.path.basename(f) + ("" if os.path.exists(f) else tr_(" (não encontrado)")))
            it.setData(Qt.ItemDataRole.UserRole, f)
            it.setToolTip(f)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if os.path.exists(f) else Qt.CheckState.Unchecked)
            self.lstSol.addItem(it)

    def _topo_box(self):
        g = QGroupBox("Topografia")
        gl = QVBoxLayout(g)
        self.rbNone = QRadioButton(tr_("Sem topografia"))
        self.rbCollar = QRadioButton(tr_("Gerar pelas cotas (Z) dos collars"))
        self.rbDem = QRadioButton(tr_("Usar um MDE (camada raster aberta ou arquivo)"))
        self.rbCollar.setChecked(True)
        grp = QButtonGroup(self)
        for r in (self.rbNone, self.rbCollar, self.rbDem):
            grp.addButton(r)
            gl.addWidget(r)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr_("Célula (m):")))
        self.spCell = QDoubleSpinBox()
        self.spCell.setRange(0, 500)
        self.spCell.setDecimals(0)
        self.spCell.setSpecialValueText(tr_("automática"))
        self.spCell.setToolTip(tr_("Tamanho da célula da superfície gerada pelos collars (0 = automática)"))
        row.addWidget(self.spCell)
        row.addStretch(1)
        gl.addLayout(row)
        row2 = QHBoxLayout()
        self.cbDem = QgsMapLayerComboBox()
        self.cbDem.setFilters(QgsMapLayerProxyModel.Filter.RasterLayer if hasattr(QgsMapLayerProxyModel, "Filter")
                              else QgsMapLayerProxyModel.RasterLayer)
        self.cbDem.setAllowEmptyLayer(True)
        row2.addWidget(self.cbDem, 1)
        bf = QPushButton(tr_("Arquivo…"))
        bf.clicked.connect(self._pick_dem)
        row2.addWidget(bf)
        gl.addLayout(row2)
        gl.addWidget(T.hint(tr_("A superfície dos collars é uma aproximação (inverso da distância entre as cotas dos "
                            "furos); para relevo real, importe um MDE (SRTM, ALOS, levantamento com drone…). "
                            "O GeoTIFF gerado fica em <i>DHARMA_3D</i>, na pasta do projeto.")))
        self.rbDem.toggled.connect(lambda v: (self.cbDem.setEnabled(v), bf.setEnabled(v)))
        self.cbDem.setEnabled(False)
        bf.setEnabled(False)
        return g

    def _pick_dem(self):
        p, _ = QFileDialog.getOpenFileName(self, tr_("MDE (modelo digital de elevação)"), "",
                                           tr_("Rasters (*.tif *.tiff *.TIF *.img *.asc *.vrt *.hgt *.dem);;Todos (*)"))
        if not p:
            return
        lyr = QgsRasterLayer(p, os.path.splitext(os.path.basename(p))[0])
        if not lyr.isValid():
            QMessageBox.warning(self, TITLE, tr_("Não foi possível abrir o arquivo como raster."))
            return
        QgsProject.instance().addMapLayer(lyr)
        self.cbDem.setLayer(lyr)

    def _folder(self):
        folder = os.path.join(os.path.dirname(self.gpkg), "DHARMA_3D")
        os.makedirs(folder, exist_ok=True)
        return folder

    def _epsg(self):
        return getattr(self.dock, "project_epsg", None) or schema.project_epsg(self.gpkg)

    def make_topo(self, scene=None):
        """GeoTIFF da topografia escolhida (ou None). Mostra o motivo se não der."""
        if self.rbNone.isChecked():
            return None
        name = os.path.splitext(os.path.basename(self.gpkg))[0]
        try:
            if self.rbCollar.isChecked():
                out = os.path.join(self._folder(), f"{name}_topografia_collars.tif")
                self._release(out)
                path, n = TP.from_collars(self.gpkg, out, self._epsg(), cell=self.spCell.value() or None)
                if n < 3:
                    self.lbl.setText(tr_("Só {0} collar(es) com cota: a topografia gerada é quase plana.").format(n))
                return path
            lyr = self.cbDem.currentLayer()
            if lyr is None:
                QMessageBox.information(self, TITLE, tr_("Escolha a camada do MDE (ou um arquivo) para a topografia."))
                return None
            sc = scene or V.build_scene(self.gpkg, elements=[])
            if not sc:
                return None
            out = os.path.join(self._folder(), f"{name}_topografia_mde.tif")
            self._release(out)
            return TP.from_dem(lyr.source().split("|")[0], out, self._epsg(), TP.holes_bounds(sc))
        except Exception as e:  # noqa: BLE001 – a topografia é opcional
            QMessageBox.warning(self, TITLE, tr_("Topografia não gerada: {0}").format(e))
            return None

    @staticmethod
    def _release(path):
        prj = QgsProject.instance()
        for lyr in list(prj.mapLayers().values()):
            if os.path.normpath(lyr.source().split("|")[0]) == os.path.normpath(path):
                prj.removeMapLayer(lyr.id())

    @property
    def gpkg(self):
        return getattr(self.dock, "gpkg_path", None)

    def on_db(self):
        self.lst.clear()
        if hasattr(self, "lstSol"):
            self.lstSol.clear()
        if not self.gpkg or not os.path.exists(self.gpkg):
            self.lblDb.setText(tr_("Abra um projeto (aba Projeto) ou conecte um banco na aba Drilling."))
            return
        self.lblDb.setText(tr_("Banco: <b>{0}</b>").format(os.path.basename(self.gpkg)))
        self._load_solids()
        for e, u in S.assay_elements(self.gpkg):
            it = QListWidgetItem(f"{e} ({u})" if u else e)
            it.setData(Qt.ItemDataRole.UserRole, e)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked)
            self.lst.addItem(it)

    def _elements(self):
        return [self.lst.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.lst.count())
                if self.lst.item(i).checkState() == Qt.CheckState.Checked]

    def _build(self):
        if not self.gpkg or not os.path.exists(self.gpkg):
            QMessageBox.warning(self, TITLE, tr_("Abra um projeto ou conecte um banco de sondagem primeiro."))
            return None
        tif = self.make_topo()
        self.topo_tif = tif
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.scene = V.build_scene(self.gpkg, elements=self._elements() or None, topo_tif=tif)
            if self.scene and self._solid_paths():
                V.add_solids(self.scene, self._solid_paths())
        except Exception as e:  # noqa: BLE001 – mostra a falha
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, TITLE, tr_("Não foi possível montar a cena 3D:\n{0}").format(e))
            return None
        QApplication.restoreOverrideCursor()
        self.lbl.setText(V.summary(self.scene) + (tr_("<br><b>Sólidos:</b> ") + "; ".join(self.scene["solid_notes"])
                                                 if self.scene and self.scene.get("solid_notes") else ""))
        if not self.scene:
            QMessageBox.warning(self, TITLE, tr_("Nenhum furo com coordenadas e comprimento no banco."))
        return self.scene

    def open_viewer(self, _checked=False, open_browser=True):
        sc = self._build()
        if not sc:
            return None
        folder = self._folder()
        name = os.path.splitext(os.path.basename(self.gpkg))[0]
        path = os.path.join(folder, f"{name}_furos_3d.html")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(V.page(sc, tr_("{0} – furos em 3D").format(name),
                            f"DHARMA v{metadata_value('version')} · {CREDIT}"))
        self.html_path = path
        self.lbl.setText(V.summary(sc) + tr_("<br>Visualizador salvo em <i>{0}</i>.").format(path))
        if open_browser:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        return path

    def make_layer(self, _checked=False, scene=None):
        sc = scene or self._build()
        if not sc:
            return None
        epsg = getattr(self.dock, "project_epsg", None) or schema.project_epsg(self.gpkg)
        prj = QgsProject.instance()
        for lyr in list(prj.mapLayers().values()):          # libera o arquivo antes de regravar a camada
            if lyr.source().startswith(self.gpkg) and f"layername={V.TRACE_LAYER}" in lyr.source():
                prj.removeMapLayer(lyr.id())
        n = V.write_traces(self.gpkg, sc, epsg)
        lyr = QgsVectorLayer(f"{self.gpkg}|layername={V.TRACE_LAYER}", tr_("Furos 3D (intervalos)"), "ogr")
        if not lyr.isValid():
            QMessageBox.warning(self, TITLE, tr_("A camada 3D foi gravada, mas não abriu no QGIS."))
            return None
        _style_3d(lyr)
        prj.addMapLayer(lyr)
        if sc.get("_meshes"):
            for old in list(prj.mapLayers().values()):
                if old.source().startswith(self.gpkg) and f"layername={V.SOLID_LAYER}" in old.source():
                    prj.removeMapLayer(old.id())
            V.write_solids(self.gpkg, sc, epsg)
            sl = QgsVectorLayer(f"{self.gpkg}|layername={V.SOLID_LAYER}", tr_("Sólidos 3D"), "ogr")
            if sl.isValid():
                _style_solids(sl)
                prj.addMapLayer(sl)
        self.lbl.setText(tr_("{0} intervalo(s) na camada <i>{1}</i>. Abra <b>Exibir → Nova vista 3D</b> no QGIS para ver os furos com a topografia e as demais camadas.").format(n, V.TRACE_LAYER))
        return lyr


    def open_qgis3d(self):
        """Camada 3D dos furos + topografia como terreno do projeto + nova Vista 3D do QGIS."""
        sc = self._build()
        if not sc:
            return None
        lyr = self.make_layer(scene=sc)
        if lyr is None:
            return None
        prj = QgsProject.instance()
        dem = None
        if getattr(self, "topo_tif", None) and os.path.exists(self.topo_tif):
            dem = QgsRasterLayer(self.topo_tif, "Topografia (3D)")
            if dem.isValid():
                prj.addMapLayer(dem)
                _set_terrain(prj, dem)
            else:
                dem = None
        act = _find_action("mActionNew3DMapCanvas")
        if act is None:
            QMessageBox.information(self, TITLE, tr_("Camada 3D criada") + (tr_(" e topografia definida como terreno") if dem
                                                                        else "") +
                                    tr_(". Abra Exibir → Nova vista 3D no QGIS para ver os furos."))
            return lyr
        act.trigger()
        self.lbl.setText(self.lbl.text() + tr_("<br>Vista 3D do QGIS aberta") + (tr_(" com a topografia como terreno")
                                                                             if dem else "") +
                         tr_(". Dica: na janela 3D, use o botão de configurações para ajustar o exagero vertical."))
        return lyr


def _style_solids(lyr):
    """Cor de cada sólido (a mesma do visualizador) e renderização 3D quando o QGIS tem o módulo 3D."""
    from qgis.core import QgsCategorizedSymbolRenderer, QgsFillSymbol, QgsRendererCategory
    cats = []
    for f in lyr.getFeatures():
        sym = QgsFillSymbol.createSimple({"color": f["cor"], "outline_color": "40,40,40", "outline_width": "0.05"})
        sym.setOpacity(0.6)
        cats.append(QgsRendererCategory(f["nome"], sym, f["nome"]))
    lyr.setRenderer(QgsCategorizedSymbolRenderer("nome", cats))
    try:
        from qgis._3d import QgsPolygon3DSymbol, QgsVectorLayer3DRenderer
        s3 = QgsPolygon3DSymbol()
        try:
            from qgis.core import Qgis
            s3.setAltitudeClamping(Qgis.AltitudeClamping.Absolute)
        except (ImportError, AttributeError):
            pass
        lyr.setRenderer3D(QgsVectorLayer3DRenderer(s3))
    except Exception:  # noqa: BLE001 # nosec B110 - sem o módulo 3D, fica o estilo 2D
        pass


def _find_action(name):
    try:
        from qgis.utils import iface
        return iface.mainWindow().findChild(QAction, name) if iface and iface.mainWindow() else None
    except Exception:  # noqa: BLE001
        return None


def _set_terrain(prj, dem):
    """MDE como terreno do projeto (QGIS ≥ 3.26); as novas Vistas 3D já abrem com ele."""
    try:
        from qgis.core import QgsRasterDemTerrainProvider
        tp = QgsRasterDemTerrainProvider()
        tp.setLayer(dem)
        prj.elevationProperties().setTerrainProvider(tp)
        return True
    except (ImportError, AttributeError):
        return False


def _style_3d(lyr):
    """Traço 3D com largura para a Vista 3D do QGIS (se o módulo 3D estiver disponível)."""
    try:
        from qgis._3d import QgsLine3DSymbol, QgsVectorLayer3DRenderer
        sym = QgsLine3DSymbol()
        sym.setRenderAsSimpleLines(False)
        sym.setWidth(3.0)
        try:
            from qgis.core import Qgis
            sym.setAltitudeClamping(Qgis.AltitudeClamping.Absolute)
        except (AttributeError, ImportError):
            pass
        lyr.setRenderer3D(QgsVectorLayer3DRenderer(sym))
    except Exception as exc:  # noqa: BLE001 – sem o módulo 3D, fica só a camada 2D
        _LOG.debug("ui_viewer3d.py:422: %r", exc)
