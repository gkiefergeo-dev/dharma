# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Geochemistry · Data analysis: estatística, limiares de anomalia, isoteores, zonas anômalas,
bacias de captação e análise multielementar (core/geochem.py)."""
from .core.i18n import tr_
import datetime
import html
import os

from qgis.core import (
    QgsCategorizedSymbolRenderer, QgsColorRampShader, QgsFillSymbol, QgsLineSymbol, QgsMarkerSymbol,
    QgsPalLayerSettings, QgsProject, QgsRasterLayer, QgsRasterShader, QgsRendererCategory,
    QgsSingleBandPseudoColorRenderer, QgsTextBufferSettings, QgsTextFormat, QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)
from qgis.gui import QgsMapLayerComboBox
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
    QGroupBox, QHBoxLayout, QHeaderView, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from . import ui_theme as T
from .core import fieldwork as F
from .core import geochem as G
from .core import geochem_report as R
from .ui_about import CREDIT, metadata_value
from .ui_field import TYPE_STYLE, FieldBase

TITLE = "DHARMA"
GROUP = tr_("DHARMA – Geoquímica")
LEVEL_FIELDS = [("", tr_("Não nivelar")), ("lithology", "Litologia (rocha)"), ("catchment", tr_("Rochas da bacia")),
                ("horizon", tr_("Horizonte do solo")), ("material", "Material"), ("line_id", tr_("Linha (solo)"))]


def _raster_filter():
    from qgis.core import QgsMapLayerProxyModel
    f = getattr(QgsMapLayerProxyModel, "Filter", QgsMapLayerProxyModel)
    return f.RasterLayer


def class_colors(n):
    base = G.CLASS_COLORS.get(n)
    if base:
        return base
    return (G.CLASS_COLORS[6] * 2)[:n]


class AnalysisBox(FieldBase):
    """Tratamento dos resultados de laboratório da geoquímica de superfície."""

    def __init__(self, dock):
        super().__init__(dock)
        lay = QVBoxLayout(self)
        lay.addWidget(T.hint(
            tr_("Produtos usuais do tratamento geoquímico: estatística por tipo de amostra (sem os controles de "
            "QAQC), limiares de anomalia por vários métodos, mapa de classes, grade de isoteores (log), isolinhas, "
            "zonas anômalas e, para sedimento de corrente, bacias de captação a partir de um MDE.")))
        lay.addWidget(self.banner())

        g = QGroupBox(tr_("Passo 1 · Dados"))
        f = QFormLayout(g)
        self.cbEl = QComboBox()
        self.cbType = QComboBox()
        for key, en, pt in F.SAMPLE_TYPES:
            self.cbType.addItem(f"{en} ({pt.lower()})", key)
        self.cbType.setCurrentIndex(1)
        self.cbLevel = QComboBox()
        for k, lab in LEVEL_FIELDS:
            self.cbLevel.addItem(lab, k)
        self.cbLevel.setToolTip(tr_("Calcula o limiar de cada grupo (≥ 15 amostras) para não confundir background alto "
                                "de uma litologia com anomalia"))
        f.addRow("Elemento", self.cbEl)
        f.addRow(tr_("Tipo de amostra"), self.cbType)
        f.addRow(tr_("Nivelar por"), self.cbLevel)
        lay.addWidget(g)

        g = QGroupBox(tr_("Passo 2 · Limiares de anomalia"))
        gl = QVBoxLayout(g)
        row = QHBoxLayout()
        self.cbMethod = QComboBox()
        for k, lab in G.METHODS:
            self.cbMethod.addItem(lab, k)
        self.cbMethod.setCurrentIndex(1)
        row.addWidget(self.cbMethod, 1)
        b = T.style_button(QPushButton("Calcular"), "mActionCalculateField.svg", "primary")
        b.clicked.connect(self.compute)
        row.addWidget(b)
        gl.addLayout(row)
        self.tbl = QTableWidget(0, 3)
        self.tbl.setHorizontalHeaderLabels([tr_("Método"), "Limiar", "Nº ≥ limiar"])
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tbl.setMaximumHeight(170)
        gl.addWidget(self.tbl)
        self.lblStats = T.hint(tr_("Escolha o elemento e clique em Calcular: o quadro compara os métodos."))
        gl.addWidget(self.lblStats)
        lay.addWidget(g)

        g = QGroupBox(tr_("Passo 3 · Produtos no mapa"))
        f = QFormLayout(g)
        self.ckPoints = QCheckBox(tr_("Mapa de classes (pontos)"))
        self.ckPoints.setChecked(True)
        self.ckGrid = QCheckBox(tr_("Grade de isoteores + isolinhas + zonas anômalas"))
        self.ckGrid.setChecked(True)
        self.ckGrid.setToolTip(tr_("Solo, sedimento e rocha. Interpola log10 do teor; não extrapola além do raio de busca."))
        self.ckBasins = QCheckBox(tr_("Bacias de captação (sedimento de corrente)"))
        self.ckBasins.setChecked(True)
        f.addRow(self.ckPoints)
        f.addRow(self.ckGrid)
        self.cbInterp = QComboBox()
        for k, lab in G.INTERP:
            self.cbInterp.addItem(lab, k)
        f.addRow(tr_("Interpolação"), self.cbInterp)
        r2 = QHBoxLayout()
        self.spCell = QDoubleSpinBox()
        self.spCell.setRange(0, 5000)
        self.spCell.setSuffix(" m")
        self.spCell.setSpecialValueText("auto")
        self.spCell.setToolTip(tr_("Tamanho da célula; auto = ¼ do espaçamento entre amostras"))
        self.spRadius = QDoubleSpinBox()
        self.spRadius.setRange(0, 50000)
        self.spRadius.setSuffix(" m")
        self.spRadius.setSpecialValueText("auto")
        self.spRadius.setToolTip(tr_("Raio de busca; auto = 2,5 × o espaçamento entre amostras"))
        r2.addWidget(T.hint(tr_("célula")))
        r2.addWidget(self.spCell)
        r2.addWidget(T.hint("raio"))
        r2.addWidget(self.spRadius)
        f.addRow(r2)
        f.addRow(self.ckBasins)
        self.cbDem = QgsMapLayerComboBox()
        self.cbDem.setFilters(_raster_filter())
        self.cbDem.setAllowEmptyLayer(True)
        self.cbDem.setToolTip(tr_("Modelo digital de elevação (qualquer CRS) para delimitar as bacias"))
        f.addRow("MDE", self.cbDem)
        b = T.style_button(QPushButton("Gerar produtos"), "mActionStyleManager.svg", "accent", min_h=34)
        b.clicked.connect(self.run_products)
        f.addRow(b)
        b2 = T.style_button(QPushButton(tr_("Relatório estatístico (HTML)")), "mActionFileSave.svg")
        b2.clicked.connect(self.report)
        f.addRow(b2)
        self.lblOut = T.hint("")
        f.addRow(self.lblOut)
        lay.addWidget(g)

        g = QGroupBox("Multielementar")
        gl = QVBoxLayout(g)
        gl.addWidget(T.hint(tr_("Marque os elementos (ex.: farejadores Au–As–Sb–Bi). Correlação de Spearman, PCA "
                            "sobre clr e índice aditivo (média dos z-scores de log10).")))
        self.lstEl = QListWidget()
        self.lstEl.setMaximumHeight(120)
        gl.addWidget(self.lstEl)
        row = QHBoxLayout()
        b = T.style_button(QPushButton(tr_("Mapa do índice")), "mActionAddLayer.svg")
        b.clicked.connect(self.index_map)
        row.addWidget(b)
        b = T.style_button(QPushButton(tr_("Correlação e PCA (HTML)")), "mActionFileSave.svg")
        b.clicked.connect(self.multi_report)
        row.addWidget(b)
        gl.addLayout(row)
        lay.addWidget(g)
        lay.addStretch(1)
        self.last = None

    # ------------------------------------------------------------------
    def on_db(self):
        self.update_banner()
        cur = self.cbEl.currentText()
        self.cbEl.clear()
        self.lstEl.clear()
        if self.gpkg:
            els = F.lab_elements(self.gpkg)
            self.cbEl.addItems(els)
            if cur in els:
                self.cbEl.setCurrentText(cur)
            for e in els:
                it = QListWidgetItem(e)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Unchecked)
                self.lstEl.addItem(it)

    def _rows(self):
        col = self.cbEl.currentText()
        if not col:
            QMessageBox.warning(self, TITLE, tr_("Importe resultados de laboratório primeiro (subaba Lab results)."))
            return None
        stype = self.cbType.currentData()
        rows, epsg = G.samples(self.gpkg, col, stype, group_field=self.cbLevel.currentData() or None)
        if len(rows) < 5:
            QMessageBox.warning(self, TITLE, tr_("Só {0} amostra(s) de {1} com {2} (fora os controles de QAQC). São necessárias pelo menos 5.").format(len(rows), self.cbType.currentText(), col))
            return None
        return col, stype, rows, epsg or self.dock.project_epsg

    def compute(self):
        if not self.need_db():
            return
        got = self._rows()
        if got is None:
            return
        col, stype, rows, epsg = got
        vals = [r["v"] for r in rows]
        st = G.describe(vals, sum(1 for r in rows if r["cens"]))
        cmp_rows = G.compare_methods(vals)
        self.tbl.setRowCount(len(cmp_rows))
        for i, r in enumerate(cmp_rows):
            for j, v in enumerate((tr_(r["name"]), R._f(r["threshold"]), str(r["n_anom"]) if r["threshold"] else "–")):
                it = QTableWidgetItem(v)
                if j:
                    it.setTextAlignment(int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
                if r["method"] == self.cbMethod.currentData():
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                self.tbl.setItem(i, j, it)
        u = G.unit_of(col)
        self.lblStats.setText(
            tr_("<b>{0}</b> · n = {1} ({2} &lt;LD) · mediana {3} · média geom. {4} · P95 {5} · máx {6} {7}. Métodos em log10 resistem melhor à assimetria; o C–A usa a grade (gere os produtos para refiná-lo).").format(col, st['n'], st['n_cens'], R._f(st['median']), R._f(st['gmean']), R._f(st['p95']), R._f(st['max']), u))
        return got, st, cmp_rows

    # ------------------------------------------------------------------ produtos
    def _out_dir(self):
        d = os.path.join(os.path.dirname(self.gpkg), "DHARMA_geoquimica")
        os.makedirs(d, exist_ok=True)
        return d

    def _group(self, title):
        root = QgsProject.instance().layerTreeRoot()
        g = root.findGroup(GROUP) or root.insertGroup(0, GROUP)
        old = g.findGroup(title)
        if old is not None:
            ids = [n.layerId() for n in old.findLayers()]
            g.removeChildNode(old)
            QgsProject.instance().removeMapLayers(ids)
        return g.insertGroup(0, title)

    def _release(self, names):
        """Tira do mapa camadas que apontam para as tabelas que vão ser regravadas."""
        prj = QgsProject.instance()
        for lyr in list(prj.mapLayers().values()):
            src = lyr.source()
            if any(f"layername={n}" in src for n in names) or any(src.endswith(n) for n in names):
                prj.removeMapLayer(lyr.id())

    def run_products(self):
        if not self.need_db():
            return
        got = self._rows()
        if got is None:
            return
        col, stype, rows, epsg = got
        method = self.cbMethod.currentData()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        made, msgs = [], []
        try:
            grid = None
            names = {k: G.layer_name(k, col, stype) for k in ("classes", "isolinhas", "zonas", "bacias")}
            self._release(list(names.values()) + [f"{names['classes']}.tif"])
            tif = os.path.join(self._out_dir(), f"{names['classes'].replace('_classes', '')}_{method}.tif")
            self._release([os.path.basename(tif)])
            if self.ckGrid.isChecked() and stype != "stream_sediment":
                cell = self.spCell.value() or G.suggest_cell([(r["x"], r["y"]) for r in rows])[0]
                grid = G.interpolate([(r["x"], r["y"], r["v"]) for r in rows], tif, epsg, cell,
                                     self.cbInterp.currentData(), radius=self.spRadius.value() or None)
            general, per = G.classify_samples(rows, method, by_group=bool(self.cbLevel.currentData()),
                                              ca_values=grid["values"] if grid else None,
                                              cell_area=grid["cell_area"] if grid else 1.0)
            if general is None:
                raise ValueError(tr_("não foi possível calcular os limiares com esse método (dados insuficientes)"))
            label = self.cbType.currentText().split(" (")[0]
            tg = self._group(f"{col} – {label} ({dict(G.METHODS)[method].split(' (')[0]})")
            if self.ckPoints.isChecked():
                G.save_points(self.gpkg, names["classes"], rows, epsg)
                lyr = QgsVectorLayer(f"{self.gpkg}|layername={names['classes']}", f"{col} – classes", "ogr")
                self._style_points(lyr, general, stype)
                self._add(lyr, tg)
                made.append(tr_("mapa de classes"))
            if grid:
                nl = G.contours(tif, self.gpkg, names["isolinhas"], general["breaks"][1:] or general["breaks"], epsg)
                nz = G.zones(tif, self.gpkg, names["zonas"], general["breaks"], general["labels"],
                             general["anomaly"], epsg, only_anomalous=True)
                if nz:
                    lz = QgsVectorLayer(f"{self.gpkg}|layername={names['zonas']}", tr_("{0} – zonas anômalas").format(col), "ogr")
                    self._style_zones(lz, general)
                    self._add(lz, tg)
                if nl:
                    lc = QgsVectorLayer(f"{self.gpkg}|layername={names['isolinhas']}", f"{col} – isoteores", "ogr")
                    self._style_contours(lc, G.unit_of(col))
                    self._add(lc, tg)
                rl = QgsRasterLayer(tif, f"{col} – grade ({self.cbInterp.currentText().split(' (')[0]})")
                self._style_grid(rl, general)
                self._add(rl, tg, opacity=0.75)
                made += [tr_("grade {0}×{1} (célula {2} m, raio {3} m)").format(grid['nx'], grid['ny'], R._f(grid['cell']), R._f(grid['radius'])), f"{nl} isolinha(s)", tr_("{0} zona(s) anômala(s)").format(nz)]
            elif self.ckGrid.isChecked() and stype == "stream_sediment":
                msgs.append(tr_("Sedimento de corrente não é interpolado: use as bacias de captação."))
            if self.ckBasins.isChecked() and stype == "stream_sediment":
                dem = self.cbDem.currentLayer()
                if dem is None:
                    msgs.append(tr_("Bacias de captação: escolha um MDE (ex.: Copernicus/SRTM/ANADEM) no Passo 3."))
                else:
                    stream = os.path.join(self._out_dir(), "drenagem_mde.tif")
                    self._release([os.path.basename(stream)])
                    pts = [{"sample_id": r["sample_id"], "x": r["x"], "y": r["y"], "valor": r["v"],
                            "classe": r["classe"], "faixa": r["faixa"], "anomalo": r["anomalo"]} for r in rows]
                    res = G.catchments(dem.source(), pts, epsg, self.gpkg, names["bacias"], stream_tif=stream,
                                       feedback=lambda m: (self.lblOut.setText(m), QApplication.processEvents()))
                    lb = QgsVectorLayer(f"{self.gpkg}|layername={names['bacias']}", tr_("{0} – bacias de captação").format(col),
                                        "ogr")
                    self._style_basins(lb, general)
                    self._add(lb, tg, opacity=0.8)
                    ls = QgsRasterLayer(stream, tr_("Drenagem (do MDE)"))
                    self._style_streams(ls)
                    self._add(ls, tg)
                    made.append(tr_("{0} bacia(s) de captação (MDE {1} m)").format(res['n'], R._f(res['cell'])))
            self.last = {"col": col, "stype": stype, "label": label, "rows": rows, "general": general, "per": per,
                         "grid": grid, "made": made}
        except Exception as e:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, TITLE, tr_("Não foi possível gerar os produtos:\n{0}").format(e))
            return
        QApplication.restoreOverrideCursor()
        n_an = sum(r["anomalo"] for r in rows)
        self.lblOut.setText(tr_("<b>{0}</b>: limiar {1} {2} · {3} amostra(s) anômala(s) de {4} · ").format(col, R._f(general['threshold']), G.unit_of(col), n_an, len(rows)) + " · ".join(made) +
                            ("<br>" + "<br>".join(html.escape(m) for m in msgs) if msgs else ""))
        self.compute()

    def _add(self, lyr, group, opacity=None):
        if not lyr.isValid():
            return
        if opacity is not None:
            lyr.setOpacity(opacity)
        QgsProject.instance().addMapLayer(lyr, False)
        group.addLayer(lyr)

    # ------------------------------------------------------------------ estilos
    @staticmethod
    def _cats(general, make):
        cols = class_colors(len(general["labels"]))
        return [QgsRendererCategory(i, make(cols[i], i), lab) for i, lab in enumerate(general["labels"])]

    def _style_points(self, lyr, general, stype):
        shape = TYPE_STYLE.get(stype, ("circle",))[0]
        n = len(general["labels"])
        cats = self._cats(general, lambda rgb, i: QgsMarkerSymbol.createSimple(
            {"name": shape, "color": rgb, "outline_color": "60,60,60", "outline_width": "0.2",
             "size": str(1.6 + 2.6 * i / max(n - 1, 1))}))
        lyr.setRenderer(QgsCategorizedSymbolRenderer("classe", cats))

    def _style_zones(self, lyr, general):
        cats = self._cats(general, lambda rgb, i: QgsFillSymbol.createSimple(
            {"color": rgb + ",110", "outline_color": rgb, "outline_width": "0.5"}))
        lyr.setRenderer(QgsCategorizedSymbolRenderer("classe", cats))

    def _style_basins(self, lyr, general):
        cats = self._cats(general, lambda rgb, i: QgsFillSymbol.createSimple(
            {"color": rgb + ",150", "outline_color": "40,90,160", "outline_width": "0.4"}))
        lyr.setRenderer(QgsCategorizedSymbolRenderer("classe", cats))
        self._label(lyr, "sample_id", "30,30,30")

    def _style_contours(self, lyr, unit):
        lyr.renderer().setSymbol(QgsLineSymbol.createSimple({"line_color": "60,20,20", "line_width": "0.35"}))
        self._label(lyr, "teor", "60,20,20", line=True)

    @staticmethod
    def _label(lyr, field, rgb, line=False):
        s = QgsPalLayerSettings()
        s.fieldName = f'format_number("{field}", 1)' if field == "teor" else field
        s.isExpression = field == "teor"
        if line:
            try:
                s.placement = QgsPalLayerSettings.Placement.Line
            except AttributeError:
                s.placement = QgsPalLayerSettings.Line
        fmt = QgsTextFormat()
        fmt.setSize(7.5)
        fmt.setColor(QColor(*[int(x) for x in rgb.split(",")]))
        buf = QgsTextBufferSettings()
        buf.setEnabled(True)
        buf.setSize(0.8)
        fmt.setBuffer(buf)
        s.setFormat(fmt)
        lyr.setLabeling(QgsVectorLayerSimpleLabeling(s))
        lyr.setLabelsEnabled(True)

    @staticmethod
    def _style_grid(rl, general):
        cols = class_colors(len(general["labels"]))
        ramp = QgsColorRampShader()
        try:
            ramp.setColorRampType(QgsColorRampShader.Type.Discrete)
        except AttributeError:
            ramp.setColorRampType(QgsColorRampShader.Discrete)
        items = []
        uppers = general["breaks"] + [float("inf")]
        for i, lab in enumerate(general["labels"]):
            c = QColor(*[int(x) for x in cols[i].split(",")])
            items.append(QgsColorRampShader.ColorRampItem(uppers[i], c, lab))
        ramp.setColorRampItemList(items)
        sh = QgsRasterShader()
        sh.setRasterShaderFunction(ramp)
        rl.setRenderer(QgsSingleBandPseudoColorRenderer(rl.dataProvider(), 1, sh))

    @staticmethod
    def _style_streams(rl):
        ramp = QgsColorRampShader()
        try:
            ramp.setColorRampType(QgsColorRampShader.Type.Discrete)
        except AttributeError:
            ramp.setColorRampType(QgsColorRampShader.Discrete)
        ramp.setColorRampItemList([QgsColorRampShader.ColorRampItem(0.5, QColor(0, 0, 0, 0), ""),
                                   QgsColorRampShader.ColorRampItem(float("inf"), QColor(31, 120, 180), "drenagem")])
        sh = QgsRasterShader()
        sh.setRasterShaderFunction(ramp)
        rl.setRenderer(QgsSingleBandPseudoColorRenderer(rl.dataProvider(), 1, sh))

    # ------------------------------------------------------------------ relatórios
    def _save_html(self, name, text):
        path, _ = QFileDialog.getSaveFileName(self, tr_("Salvar relatório"), os.path.join(self._out_dir(), name),
                                              "HTML (*.html)")
        if not path:
            return None
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        QMessageBox.information(self, TITLE, tr_("Relatório salvo em:\n{0}").format(path))
        return path

    def report(self):
        if not self.need_db():
            return
        got = self.compute()
        if got is None:
            return
        (col, stype, rows, epsg), st, cmp_rows = got
        last = self.last if self.last and self.last["col"] == col and self.last["stype"] == stype else None
        if last and last["general"]["method"] == self.cbMethod.currentData():
            chosen = last["general"]
        else:
            G.classify_samples(rows, self.cbMethod.currentData(), by_group=bool(self.cbLevel.currentData()))
            chosen = G.class_breaks([r["v"] for r in rows], self.cbMethod.currentData())
        if chosen is None:
            QMessageBox.warning(self, TITLE, tr_("Esse método não se aplica a estes dados; escolha outro."))
            return
        st["_values"] = [r["v"] for r in rows]
        groups = None
        if self.cbLevel.currentData():
            groups = {}
            for r in rows:
                groups.setdefault(r["grupo"], []).append(r["v"])
            groups = {g: (len(v), (G.class_breaks(v, chosen["method"]) or {}).get("threshold") if len(v) >= 15 else None)
                      for g, v in groups.items()}
        label = self.cbType.currentText().split(" (")[0]
        sec = R.element_section(col, label, st, cmp_rows, chosen, groups, last["made"] if last else ())
        text = R.page(tr_("Tratamento geoquímico – {0}").format(col),
                      f"{os.path.basename(self.gpkg)} · {datetime.datetime.now():%d/%m/%Y %H:%M}",
                      [sec], tr_("Gerado pelo plugin DHARMA v{0} para QGIS · {1}.").format(metadata_value('version'), CREDIT))
        self._save_html(f"geoquimica_{col}_{stype}.html", text)

    def _checked(self):
        return [self.lstEl.item(i).text() for i in range(self.lstEl.count())
                if self.lstEl.item(i).checkState() == Qt.CheckState.Checked]

    def _multi(self):
        if not self.need_db():
            return None
        cols = self._checked()
        if len(cols) < 2:
            QMessageBox.warning(self, TITLE, tr_("Marque pelo menos dois elementos na lista Multielementar."))
            return None
        ids, xy, X, epsg = G.matrix(self.gpkg, cols, self.cbType.currentData())
        if len(ids) < max(10, len(cols) + 2):
            QMessageBox.warning(self, TITLE, tr_("Só {0} amostra(s) têm todos os elementos marcados.").format(len(ids)))
            return None
        return cols, ids, xy, X, epsg or self.dock.project_epsg

    def multi_report(self):
        got = self._multi()
        if got is None:
            return
        cols, ids, xy, X, epsg = got
        pca = G.pca_clr(X, k=min(3, len(cols)))
        sec = R.multi_section(cols, len(ids), G.spearman(X), pca)
        text = R.page(tr_("Análise multielementar – ") + "–".join(c.split("_")[0] for c in cols),
                      f"{os.path.basename(self.gpkg)} · {self.cbType.currentText()} · "
                      f"{datetime.datetime.now():%d/%m/%Y %H:%M}", [sec],
                      tr_("Gerado pelo plugin DHARMA v{0} para QGIS · {1}.").format(metadata_value('version'), CREDIT))
        self._save_html("geoquimica_multielementar.html", text)

    def index_map(self):
        got = self._multi()
        if got is None:
            return
        cols, ids, xy, X, epsg = got
        idx, Z = G.zscore_index(X)
        pca = G.pca_clr(X, k=min(2, len(cols)))
        rows = []
        for i, sid in enumerate(ids):
            r = {"sample_id": sid, "x": xy[i][0], "y": xy[i][1], "v": float(idx[i]), "grupo": "", "cens": ""}
            for j, c in enumerate(cols):
                r[f"z_{c}"] = float(Z[i, j])
            r["pc1"] = float(pca["scores"][i, 0])
            rows.append(r)
        # índice pode ser negativo: classes por percentis do próprio índice
        s = sorted(r["v"] for r in rows)
        breaks = [G._pct(s, p) for p in (50, 75, 90, 95, 98)]
        labels = ["< P50", "P50 – P75", "P75 – P90", tr_("P90 – P95 · anômalo"), "P95 – P98", tr_("≥ P98 · fortemente anômalo")]
        general = {"breaks": breaks, "labels": labels, "anomaly": 3, "threshold": breaks[2]}
        for r in rows:
            r["classe"] = G.classify(r["v"], breaks)
            r["faixa"] = labels[r["classe"]]
            r["anomalo"] = int(r["classe"] >= 3)
            r["limiar"] = breaks[2]
        tag = "_".join(c.split("_")[0] for c in cols)
        name = G.layer_name(f"indice_{tag}", "multi", self.cbType.currentData())
        self._release([name])
        G.save_points(self.gpkg, name, rows, epsg, extra=[f"z_{c}" for c in cols] + ["pc1"])
        tg = self._group(tr_("Índice {0}").format('–'.join(c.split('_')[0] for c in cols)))
        lyr = QgsVectorLayer(f"{self.gpkg}|layername={name}", tr_("Índice multielementar (z-scores)"), "ogr")
        self._style_points(lyr, general, self.cbType.currentData())
        self._add(lyr, tg)
        self.lblOut.setText(tr_("Índice aditivo de {0} elementos em {1} amostras · P90 = {2:+.2f} (z médio). Campos z_* e pc1 na tabela de atributos.").format(len(cols), len(rows), breaks[2]))
