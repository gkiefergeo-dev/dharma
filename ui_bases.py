# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Aba 1 · Bases de fundo: catálogo personalizável, download e carga no mapa."""
from .core.i18n import tr_
import os

from qgis.core import QgsApplication, QgsProject, QgsSettings, QgsVectorLayer
from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout,
    QInputDialog, QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QToolButton,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from . import ui_theme as T

from .core import catalog
import logging
_LOG = logging.getLogger("dharma")

S_BASES = "DHARMA/bases_folder"
GROUP_BASES = tr_("Bases de fundo")
CHECKED, UNCHECKED = Qt.CheckState.Checked, Qt.CheckState.Unchecked


def bases_folder():
    return QgsSettings().value(S_BASES, "", type=str)


def add_gpkg_to_group(gpkg_path, title, group_name=GROUP_BASES, visible=True, project=None,
                      base_id=None):
    """Adiciona todas as camadas de um GPKG a um grupo (sem duplicar). Retorna camadas."""
    from . import styles
    from osgeo import ogr
    project = project or QgsProject.instance()
    root = project.layerTreeRoot()
    group = root.findGroup(group_name) or root.addGroup(group_name)
    ds = ogr.Open(gpkg_path)
    if ds is None:
        return []
    names = [ds.GetLayer(i).GetName() for i in range(ds.GetLayerCount())]
    ds = None
    names = [n for n in names if n != "layer_styles"]
    existing = {os.path.normcase(l.source()) for l in project.mapLayers().values()}
    out = []
    for n in names:
        uri = f"{gpkg_path}|layername={n}"
        if os.path.normcase(uri) in existing:
            continue
        lyr = QgsVectorLayer(uri, title if len(names) == 1 else f"{title} – {n}", "ogr")
        if lyr.isValid():
            if base_id:
                try:
                    styles.ensure_style(lyr, gpkg_path, n, base_id)
                except Exception as exc:
                    _LOG.debug("ui_bases.py:56: %r", exc)
            project.addMapLayer(lyr, False)
            node = group.addLayer(lyr)
            node.setItemVisibilityChecked(visible and styles.default_visible(base_id, n))
            node.setExpanded(False)
            out.append(lyr)
    if out:
        styles.reorder_group(group)
    return out


class BasesTab(QWidget):

    def __init__(self, dock):
        super().__init__()
        self.dock = dock
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.addWidget(T.hint(tr_("Bases públicas que ficam de fundo em todos os projetos e alimentam a Data "
                             "Intelligence. Todos os downloads ficam numa <b>única pasta</b>, com <b>uma versão "
                             "por dia</b> (<i>BASE/02_gpkg/base_AAAAMMDD.gpkg</i>) e um inventário central das "
                             "versões. O catálogo é seu: dá para incluir ZIPs, serviços ArcGIS REST, WFS, OGC API "
                             "ou arquivos do computador.")))

        g1 = QGroupBox(tr_("Passo 1 · Pasta das bases"))
        row = QHBoxLayout(g1)
        self.edFolder = QLineEdit(bases_folder())
        self.edFolder.setReadOnly(True)
        self.edFolder.setPlaceholderText(tr_("escolha uma pasta (vale para todos os projetos)"))
        row.addWidget(self.edFolder)
        b = T.style_button(QToolButton(), "mIconFolderOpen.svg", tooltip=tr_("Escolher a pasta das bases"))
        b.clicked.connect(self.choose_folder)
        row.addWidget(b)
        lay.addWidget(g1)

        g2 = QGroupBox(tr_("Passo 2 · Marque, baixe e carregue"))
        l2 = QVBoxLayout(g2)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr_("Base"), tr_("Tipo"), tr_("Última versão"), tr_("Versões")])
        self.tree.setRootIsDecorated(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setMinimumHeight(230)
        from qgis.PyQt.QtWidgets import QHeaderView
        hdr = self.tree.header()
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemDoubleClicked.connect(lambda it, _c: self.show_versions(it))
        l2.addWidget(self.tree)
        self.btnDownload = T.style_button(QPushButton("Baixar / atualizar marcadas"),
                                          "downloading_svg.svg", "primary", min_h=34)
        self.btnLoad = T.style_button(QPushButton(tr_("Carregar marcadas no mapa")),
                                      "mActionShowAllLayers.svg", min_h=30)
        l2.addWidget(self.btnDownload)
        l2.addWidget(self.btnLoad)
        rv = QHBoxLayout()
        self.btnVersions = T.style_button(QPushButton(tr_("Versões da base…")), "mActionHistory.svg",
                                          tooltip=tr_("Lista as versões diárias da base selecionada (duplo clique "
                                                  "também abre) e carrega uma versão antiga no mapa"))
        self.btnInventory = T.style_button(QPushButton(tr_("Inventário de versões")), "mActionOpenTable.svg",
                                           tooltip=tr_("Abre o 00_inventario_versoes.csv da pasta de bases"))
        self.btnOpenFolder = T.style_button(QToolButton(), "mIconFolderOpen.svg", tooltip=tr_("Abrir a pasta das bases"))
        self.btnVersions.clicked.connect(lambda: self.show_versions(self.tree.currentItem()))
        self.btnInventory.clicked.connect(self.open_inventory)
        self.btnOpenFolder.clicked.connect(lambda: bases_folder() and QDesktopServices.openUrl(
            QUrl.fromLocalFile(bases_folder())))
        rv.addWidget(self.btnVersions, 1)
        rv.addWidget(self.btnInventory, 1)
        rv.addWidget(self.btnOpenFolder)
        l2.addLayout(rv)
        self.lblInfo = T.hint("")
        l2.addWidget(self.lblInfo)
        lay.addWidget(g2)

        g3 = QGroupBox(tr_("Catálogo e estilos"))
        grid = QGridLayout(g3)
        self.btnAdd = T.style_button(QPushButton(tr_("Adicionar base…")), "mActionAdd.svg")
        self.btnEdit = T.style_button(QPushButton(tr_("Editar catálogo")), "mActionEditTable.svg")
        self.btnRefresh = T.style_button(QPushButton("Atualizar lista"), "mActionRefresh.svg")
        self.btnRestore = T.style_button(QPushButton(tr_("Restaurar padrão")), "mActionUndo.svg")
        self.btnStyles = T.style_button(
            QPushButton(tr_("Reaplicar estilos padrão nas bases carregadas")), "mActionStyleManager.svg",
            tooltip=tr_("SIGMINE: contorno preto 0,26 mm · Geologia: cores USGS por idade · "
                    "Ocorrências: cor pela substância · Hidrografia em azul"))
        grid.addWidget(self.btnAdd, 0, 0)
        grid.addWidget(self.btnEdit, 0, 1)
        grid.addWidget(self.btnRefresh, 1, 0)
        grid.addWidget(self.btnRestore, 1, 1)
        grid.addWidget(self.btnStyles, 2, 0, 1, 2)
        lay.addWidget(g3)
        lay.addWidget(self._services_box())
        lay.addStretch(1)

        self.btnDownload.clicked.connect(self.download)
        self.btnLoad.clicked.connect(self.load_selected)
        self.btnAdd.clicked.connect(self.add_base)
        self.btnEdit.clicked.connect(self.edit_catalog)
        self.btnRefresh.clicked.connect(self.refresh)
        self.btnRestore.clicked.connect(self.restore)
        self.btnStyles.clicked.connect(self.reapply_styles)
        self.refresh()

    # ------------------------------------------------------------------
    def _warn(self, t):
        QMessageBox.warning(self, "DHARMA", t)

    def folder(self):
        f = bases_folder()
        if not f:
            self.choose_folder()
            f = bases_folder()
        return f

    def choose_folder(self):
        f = QFileDialog.getExistingDirectory(self, tr_("Pasta das bases de fundo"), bases_folder())
        if f:
            QgsSettings().setValue(S_BASES, f)
            self.edFolder.setText(f)
            self._refresh_provider()
            self.refresh()

    def _refresh_provider(self):
        from .processing.provider import DharmaProvider
        prov = QgsApplication.processingRegistry().providerById("dharma")
        if isinstance(prov, DharmaProvider):
            prov.refreshAlgorithms()

    def refresh(self):
        folder = bases_folder()
        try:
            self.bases = catalog.load(folder or None)
        except (OSError, ValueError) as e:
            self._warn(tr_("Catálogo com erro (JSON inválido?):\n{0}\n\nUse 'Restaurar padrão'.").format(e))
            self.bases = catalog.load(None)
        checked = {it.data(0, Qt.ItemDataRole.UserRole) for it in self._items() if it.checkState(0) == CHECKED}
        self.tree.clear()
        groups = {}
        for b in self.bases:
            g = groups.get(b["grupo"])
            if g is None:
                g = QTreeWidgetItem([b["grupo"]])
                g.setFlags(g.flags() & ~Qt.ItemFlag.ItemIsSelectable)
                self.tree.addTopLevelItem(g)
                groups[b["grupo"]] = g
            last = catalog.latest(folder, b) if folder else None
            nv = len(catalog.versions(folder, b)) if folder else 0
            it = QTreeWidgetItem([b["nome"], b.get("tipo", ""), catalog.version_date(last) or tr_("não baixada"),
                                  str(nv) if nv else ""])
            it.setData(0, Qt.ItemDataRole.UserRole, b["id"])
            it.setToolTip(0, b.get("url") or b.get("caminho", ""))
            want = b["id"] in checked if checked else b.get("padrao")
            it.setCheckState(0, CHECKED if want else UNCHECKED)
            g.addChild(it)
        self.tree.expandAll()
        n = sum(1 for b in self.bases if folder and catalog.latest(folder, b))
        self.lblInfo.setText(tr_("{0} de {1} bases já preparadas.").format(n, len(self.bases))
                             if folder else tr_("Escolha a pasta onde as bases ficarão guardadas."))

    def _items(self):
        out = []
        for i in range(self.tree.topLevelItemCount()):
            g = self.tree.topLevelItem(i)
            out += [g.child(j) for j in range(g.childCount())]
        return out

    def selected_ids(self):
        return [it.data(0, Qt.ItemDataRole.UserRole) for it in self._items() if it.checkState(0) == CHECKED]

    # ------------------------------------------------------------------
    def download(self):
        folder = self.folder()
        if not folder:
            return
        ids = self.selected_ids()
        if not ids:
            self._warn(tr_("Marque pelo menos uma base."))
            return
        catalog.ensure_user_catalog(folder)
        self._refresh_provider()               # o diálogo usa o catálogo atual
        bases = catalog.load(folder)
        idx = [i for i, b in enumerate(bases) if b["id"] in ids]
        from .processing.provider import open_dialog
        open_dialog("dharma:bases_download", {"BASES": idx, "BASE_FOLDER": folder, "LOAD": True})
        self.refresh()

    def load_selected(self):
        folder = self.folder()
        if not folder:
            return
        loaded, missing = 0, []
        for b in self.bases:
            if b["id"] not in self.selected_ids():
                continue
            path = catalog.latest(folder, b)
            if not path:
                missing.append(b["nome"])
                continue
            loaded += len(add_gpkg_to_group(path, b["nome"], base_id=b["id"]))
        msg = tr_("{0} camada(s) carregada(s) no grupo '{1}'.").format(loaded, GROUP_BASES)
        if missing:
            msg += tr_("\n\nAinda não baixadas:\n") + "\n".join(missing)
        QMessageBox.information(self, "DHARMA", msg)

    def reapply_styles(self):
        from . import styles
        folder = bases_folder()
        if not folder:
            return
        by_dir = {}
        for b in self.bases:
            by_dir[os.path.normcase(os.path.abspath(catalog.gpkg_dir(folder, b)))] = b["id"]
        n = 0
        for lyr in QgsProject.instance().mapLayers().values():
            parts = lyr.source().split("|")
            base_id = by_dir.get(os.path.normcase(os.path.dirname(os.path.abspath(parts[0]))))
            if not base_id:
                continue
            lname = next((p.split("=", 1)[1] for p in parts[1:] if p.startswith("layername=")), "")
            if styles.ensure_style(lyr, parts[0], lname, base_id, force=True):
                n += 1
        QMessageBox.information(self, "DHARMA", tr_("Estilo padrão aplicado (e gravado nos GeoPackages) em {0} camada(s).").format(n))

    def add_base(self):
        folder = self.folder()
        if not folder:
            return
        nome, ok = QInputDialog.getText(self, tr_("Nova base"), tr_("Nome da base:"))
        if not ok or not nome.strip():
            return
        tipos = [tr_("zip – URL de um .zip com shapefiles"), tr_("arcgis – camada ArcGIS REST (…/MapServer/0)"),
                 tr_("wfs – serviço WFS"), "oapif – OGC API Features", tr_("arquivo – arquivo no computador")]
        tipo, ok = QInputDialog.getItem(self, tr_("Nova base"), tr_("Tipo de fonte:"), tipos, 0, False)
        if not ok:
            return
        tipo = tipo.split(" ")[0]
        entry = {"nome": nome.strip(), "tipo": tipo, "grupo": tr_("Minhas bases"), "padrao": True}
        if tipo == "arquivo":
            path, _ = QFileDialog.getOpenFileName(self, tr_("Arquivo da base"), "",
                                                  "Vetores (*.zip *.shp *.gpkg *.geojson *.kml)")
            if not path:
                return
            entry["caminho"] = path
        else:
            url, ok = QInputDialog.getText(self, tr_("Nova base"), "URL:")
            if not ok or not url.strip():
                return
            entry["url"] = url.strip()
            if tipo == "wfs":
                t, ok = QInputDialog.getText(self, tr_("Nova base"), tr_("typename (nome da camada no WFS):"))
                if not ok:
                    return
                entry["typename"] = t.strip()
            if tipo == "oapif":
                t, ok = QInputDialog.getText(self, tr_("Nova base"), tr_("collection (id da coleção):"))
                if not ok:
                    return
                entry["collection"] = t.strip()
        g, ok = QInputDialog.getText(self, tr_("Nova base"), tr_("Grupo (para organizar a lista):"),
                                     text=tr_("Minhas bases"))
        if ok and g.strip():
            entry["grupo"] = g.strip()
        catalog.add_base(folder, entry)
        self._refresh_provider()
        self.refresh()

    def edit_catalog(self):
        folder = self.folder()
        if not folder:
            return
        path = catalog.ensure_user_catalog(folder)
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        QMessageBox.information(self, "DHARMA", tr_("Catálogo aberto no editor:\n{0}\n\nDepois de salvar, clique em 'Atualizar lista'.").format(path))

    def restore(self):
        folder = self.folder()
        if not folder:
            return
        if QMessageBox.question(self, "DHARMA", tr_("Voltar ao catálogo padrão? (uma cópia .bak do "
                                "atual é guardada)")) != QMessageBox.StandardButton.Yes:
            return
        catalog.restore_default(folder)
        self._refresh_provider()
        self.refresh()

    # ------------------------------------------------------------------ versões
    def open_inventory(self):
        folder = bases_folder()
        inv = catalog.inventory_path(folder)
        if not inv or not os.path.exists(inv):
            QMessageBox.information(self, "DHARMA", tr_("O inventário é criado no primeiro download desta versão "
                                    "do DHARMA (00_inventario_versoes.csv na pasta das bases)."))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(inv))

    def show_versions(self, item):
        folder = bases_folder()
        bid = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None
        b = catalog.by_id(self.bases, bid) if bid else None
        if not folder or b is None:
            self._warn(tr_("Selecione uma base na lista."))
            return
        VersionsDialog(self, folder, b).exec()

    # ------------------------------------------------------------------ serviços online
    def _services_box(self):
        from . import ui_services as U
        g = QGroupBox(tr_("Serviços online e portais (WMS, WFS, XYZ, vector tiles, ArcGIS REST)"))
        g.setCheckable(True)
        g.setChecked(False)
        outer = QVBoxLayout(g)
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(T.hint(
            tr_("Serviços não são baixados: viram <b>conexões no Navegador do QGIS</b> (grupo “DHARMA · …”) ou "
            "camadas ao vivo. Inclui os serviços geológicos do SGB, USGS, Macrostrat, OneGeology, Andes, "
            "Austrália e outros. Para guardar uma versão diária de uma camada WFS/ArcGIS, use "
            "<i>Adicionar base…</i> com a URL e o nome da camada.")))
        self.svcTree = QTreeWidget()
        self.svcTree.setHeaderLabels([tr_("Serviço"), tr_("Tipo"), tr_("Região")])
        self.svcTree.setAlternatingRowColors(True)
        self.svcTree.setMinimumHeight(220)
        from qgis.PyQt.QtWidgets import QHeaderView
        h = self.svcTree.header()
        h.setStretchLastSection(False)
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        bl.addWidget(self.svcTree)
        grid = QGridLayout()
        b1 = T.style_button(QPushButton(tr_("Conectar marcados no Navegador")), "mActionAddWmsLayer.svg",
                            tooltip=tr_("Cria as conexões WMS/WFS/XYZ/vector tiles/ArcGIS no painel Navegador"))
        b2 = T.style_button(QPushButton(tr_("Abrir no mapa (XYZ / tiles)")), "mActionAddXyzLayer.svg",
                            tooltip=tr_("Adiciona ao mapa os serviços de tiles marcados (camadas ao vivo)"))
        b3 = T.style_button(QPushButton(tr_("Abrir página / download")), "mActionHelpContents.svg",
                            tooltip=tr_("Abre no navegador o portal, a API ou o arquivo do serviço selecionado"))
        b1.clicked.connect(self.connect_services)
        b2.clicked.connect(self.open_live)
        b3.clicked.connect(self.open_service_page)
        grid.addWidget(b1, 0, 0, 1, 2)
        grid.addWidget(b2, 1, 0)
        grid.addWidget(b3, 1, 1)
        bl.addLayout(grid)
        self.lblSvc = T.hint("")
        bl.addWidget(self.lblSvc)
        outer.addWidget(body)
        body.setVisible(False)
        g.toggled.connect(body.setVisible)
        self._fill_services(U)
        return g

    def _fill_services(self, U):
        self.services = catalog.services(bases_folder() or None)
        self.svcTree.clear()
        groups = {}
        for i, sv in enumerate(self.services):
            gi = groups.get(sv["grupo"])
            if gi is None:
                gi = QTreeWidgetItem([sv["grupo"]])
                gi.setFlags(gi.flags() & ~Qt.ItemFlag.ItemIsSelectable)
                self.svcTree.addTopLevelItem(gi)
                groups[sv["grupo"]] = gi
            it = QTreeWidgetItem([sv["nome"], U.TYPE_LABEL.get(sv["tipo"], sv["tipo"]), sv.get("regiao", "")])
            it.setData(0, Qt.ItemDataRole.UserRole, i)
            it.setToolTip(0, f"{sv['url']}\n{sv.get('nota', '')}".strip())
            it.setCheckState(0, CHECKED if sv["grupo"].startswith(("Geologia e recursos minerais – Brasil",
                                                                    "Depósitos minerais")) and
                             sv["tipo"] in U.CONNECTABLE else UNCHECKED)
            gi.addChild(it)
        self.svcTree.expandAll()

    def _svc_checked(self):
        out = []
        for i in range(self.svcTree.topLevelItemCount()):
            g = self.svcTree.topLevelItem(i)
            out += [self.services[g.child(j).data(0, Qt.ItemDataRole.UserRole)] for j in range(g.childCount())
                    if g.child(j).checkState(0) == CHECKED]
        return out

    def connect_services(self):
        from . import ui_services as U
        sel = [sv for sv in self._svc_checked() if sv["tipo"] in U.CONNECTABLE]
        if not sel:
            self._warn(tr_("Marque pelo menos um serviço WMS, WFS, XYZ, vector tiles ou ArcGIS REST."))
            return
        names = [U.add_connection(sv) for sv in sel]
        U.refresh_browser(self.dock.iface)
        self.lblSvc.setText(tr_("{0} conexão(ões) criada(s) no Navegador do QGIS, com o prefixo “DHARMA ·”. Se não aparecerem, clique em Atualizar no Navegador ou reinicie o QGIS.").format(len([n for n in names if n])))

    def open_live(self):
        from . import ui_services as U
        sel = [sv for sv in self._svc_checked() if sv["tipo"] in U.LIVE]
        if not sel:
            self._warn(tr_("Marque um serviço XYZ ou vector tiles (ex.: Macrostrat). Os demais tipos entram pelo "
                       "Navegador do QGIS depois de conectados."))
            return
        root = QgsProject.instance().layerTreeRoot()
        group = root.findGroup("Serviços online") or root.addGroup("Serviços online")
        ok = [sv["nome"] for sv in sel if U.add_live_layer(sv, group) is not None]
        self.lblSvc.setText(tr_("{0} camada(s) ao vivo no grupo “Serviços online”.").format(len(ok))
                            + ("" if len(ok) == len(sel) else tr_(" Alguma não abriu – serviço fora do ar?")))

    def open_service_page(self):
        from . import ui_services as U
        it = self.svcTree.currentItem()
        idx = it.data(0, Qt.ItemDataRole.UserRole) if it is not None else None
        if idx is None:
            self._warn(tr_("Selecione um serviço na lista."))
            return
        U.open_page(self.services[idx])


class VersionsDialog(QDialog):
    """Versões diárias de uma base: data, feições, tamanho; carrega uma versão antiga no mapa."""

    def __init__(self, parent, folder, base):
        super().__init__(parent)
        self.folder, self.base = folder, base
        self.setWindowTitle(tr_("Versões – {0}").format(base['nome']))
        self.resize(560, 360)
        lay = QVBoxLayout(self)
        lay.addWidget(T.hint(tr_("Pasta: <i>{0}</i>. Uma versão por dia de download; a mais nova é usada pela Data Intelligence e pelos projetos.").format(catalog.gpkg_dir(folder, base))))
        self.rows = catalog.version_table(folder, base)
        self.tbl = QTableWidget(len(self.rows), 4)
        self.tbl.setHorizontalHeaderLabels([tr_("Data"), "Hora", tr_("Feições"), "MB"])
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.verticalHeader().setVisible(False)
        for i, r in enumerate(self.rows):
            for j, v in enumerate((r["data"] or "", r["hora"], r["feicoes"], r["mb"])):
                self.tbl.setItem(i, j, QTableWidgetItem(str(v)))
        if self.rows:
            self.tbl.selectRow(0)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.tbl)
        bb = QDialogButtonBox()
        bload = bb.addButton(tr_("Carregar esta versão"), QDialogButtonBox.ButtonRole.ActionRole)
        bdir = bb.addButton(tr_("Abrir pasta"), QDialogButtonBox.ButtonRole.ActionRole)
        bb.addButton(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        bload.clicked.connect(self.load)
        bdir.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(catalog.gpkg_dir(folder, base))))
        lay.addWidget(bb)
        if not self.rows:
            lay.addWidget(T.hint(tr_("Nenhuma versão baixada ainda.")))
            bload.setEnabled(False)

    def load(self):
        i = self.tbl.currentRow()
        if i < 0:
            return
        r = self.rows[i]
        title = f"{self.base['nome']} ({r['data']})"
        n = len(add_gpkg_to_group(r["arquivo"], title, base_id=self.base["id"]))
        QMessageBox.information(self, "DHARMA", tr_("{0} camada(s) da versão {1} carregada(s).").format(n, r['data']))
