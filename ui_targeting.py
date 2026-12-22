# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Painel de Targeting (dentro da aba Data Intelligence): pesos, matriz atratividade × concorrência,
ranking, ficha do alvo e camada no mapa."""
from .core.i18n import tr_, field_expr
import html
import os

from qgis.core import (
    QgsColorRampShader, QgsProcessingUtils, QgsRasterLayer, QgsRasterShader, QgsSingleBandPseudoColorRenderer,
    QgsFeatureRequest, QgsFillSymbol, QgsMapLayerProxyModel, QgsPalLayerSettings, QgsProject,
    QgsRuleBasedRenderer, QgsSettings, QgsTextBufferSettings, QgsTextFormat, QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)
from qgis.gui import QgsMapLayerComboBox
from qgis.PyQt.QtCore import QPointF, QRectF, Qt, pyqtSignal
from qgis.PyQt.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPolygonF
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QFormLayout, QGridLayout,
    QGroupBox, QHBoxLayout, QHeaderView, QLabel, QProgressBar, QPushButton, QSlider, QTableWidget,
    QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget,
)

from . import styles
from . import ui_theme as T
from .core import intel as I
from .core import geophys as GP
from .core import targeting as TG

S_W = "DHARMA/targeting2_w_"
S_TOP = "DHARMA/targeting_top"
TIPO_RGB = TG.TIPO_RGB
NOTA_BINS = [(80, "#1a7f3c"), (60, "#5aa864"), (40, "#d9a400"), (0, "#9e9e9e")]


def nota_rgb(v):
    return next(c for lim, c in NOTA_BINS if (v or 0) >= lim)


def _filter(name):
    F = getattr(QgsMapLayerProxyModel, "Filter", QgsMapLayerProxyModel)
    return getattr(F, name)


# ----------------------------------------------------------------------
# Gráfico do ranking: barras horizontais 1, 2, 3…
# ----------------------------------------------------------------------
class RankChart(QWidget):
    picked = pyqtSignal(int)          # rank

    def __init__(self):
        super().__init__()
        self.rows = []
        self.sel = None
        self._hits = []
        self.setMouseTracking(True)
        self.setToolTip(tr_("Os alvos em ordem: 1 = melhor. Clique numa barra para abrir a ficha."))

    def set_rows(self, rows):
        self.rows = rows
        self.setMinimumHeight(24 + 22 * max(len(rows), 1))
        self.update()

    def select(self, rank):
        self.sel = rank
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = self.palette()
        txt = pal.color(pal.ColorRole.WindowText)
        mid = pal.color(pal.ColorRole.Mid)
        f = QFont(self.font())
        p.setFont(f)
        left, right, top, h = 150, 44, 6, 18
        W = max(self.width() - left - right, 40)
        self._hits = []
        for i, r in enumerate(self.rows):
            y = top + i * 22
            sel = r["rank"] == self.sel
            if sel:
                p.fillRect(QRectF(0, y - 2, self.width(), h + 4), QColor(255, 204, 0, 60))
            p.setPen(txt)
            fb = QFont(f)
            fb.setBold(r["rank"] <= 3)
            p.setFont(fb)
            lab = f"{r['rank']:>2}  {tr_(r['bem'])}"
            p.drawText(QRectF(4, y, left - 8, h), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), lab)
            p.setFont(f)
            p.fillRect(QRectF(left, y + 2, W, h - 4), pal.color(pal.ColorRole.AlternateBase))
            col = QColor(nota_rgb(r["nota"]))
            if not r.get("disponivel", True):
                col.setAlpha(90)
            p.setBrush(QBrush(col))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(left, y + 2, W * max(r["nota"], 1) / 100.0, h - 4), 3, 3)
            # marcador do tipo (círculo = área livre, losango = disponibilidade)
            cx, cy = left - 10, y + h / 2.0
            p.setBrush(QBrush(QColor(TIPO_RGB.get(r["tipo"], "#333333"))))
            if r["tipo"] == "Área livre":
                p.drawEllipse(QPointF(cx, cy), 4, 4)
            else:
                p.drawPolygon(QPolygonF([QPointF(cx, cy - 5), QPointF(cx + 5, cy), QPointF(cx, cy + 5),
                                         QPointF(cx - 5, cy)]))
            p.setPen(txt)
            p.drawText(QRectF(left + W + 4, y, right - 4, h), int(Qt.AlignmentFlag.AlignVCenter), f"{r['nota']:.0f}")
            self._hits.append((y, y + h, r["rank"]))
        p.setPen(QPen(mid, 1, Qt.PenStyle.DotLine))
        for v in (25, 50, 75):
            x = left + W * v / 100.0
            p.drawLine(QPointF(x, top), QPointF(x, top + 22 * len(self.rows)))
        p.end()

    def mousePressEvent(self, e):
        pos = e.position() if hasattr(e, "position") else e.pos()
        for y0, y1, rank in self._hits:
            if y0 <= pos.y() <= y1:
                self.picked.emit(rank)
                return


# ----------------------------------------------------------------------
# Painel
# ----------------------------------------------------------------------
class TargetingPanel(QWidget):

    def __init__(self, tab):
        super().__init__()
        self.tab = tab           # IntelTab
        self.result = None
        self.layer = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(T.tip_box(
            tr_("Ranking de áreas · 1 = melhor"),
            tr_("Ordena as <b>áreas livres</b> (sem processo no SIGMINE) e as <b>disponibilidades</b> do raio pela "
            "<b>prospectividade geológica</b>: geologia favorável, mineralização conhecida no alvo, distrito "
            "mineral e geoquímica do projeto. Não há valoração em reais nem critérios de mercado."),
            [tr_("Lista 1, 2, 3… com a nota (0–100) e o porquê de cada posição"),
             tr_("Ficha do alvo com a nota de cada critério"),
             tr_("Camada <i>Targeting – ranking</i> no mapa (rótulo #1, #2…)"),
             tr_("Exportação em Excel e CSV do REPEM na subaba Exportar")]))

        # ---- pesos
        self.gW = QGroupBox(tr_("Critérios e pesos (opcional)"))
        self.gW.setCheckable(True)
        self.gW.setChecked(False)
        gl = QVBoxLayout(self.gW)
        gl.setContentsMargins(6, 2, 6, 4)
        self.wBody = QWidget()
        bl = QVBoxLayout(self.wBody)
        bl.setContentsMargins(0, 0, 0, 0)
        pr = QHBoxLayout()
        pr.addWidget(QLabel("Perfil"))
        self.cbPreset = QComboBox()
        self.cbPreset.addItems(list(TG.PRESETS) + ["Personalizado"])
        self.cbPreset.currentTextChanged.connect(self._preset)
        pr.addWidget(self.cbPreset, 1)
        bl.addLayout(pr)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        self.sliders, self.wlabels = {}, {}
        st = QgsSettings()
        for i, (k, label, w, tip) in enumerate(TG.CRITERIA):
            lb = QLabel(label)
            lb.setToolTip(tip)
            sl = QSlider(Qt.Orientation.Horizontal)
            sl.setRange(0, 50)
            sl.setValue(int(st.value(S_W + k, w, type=int)))
            sl.setToolTip(tip)
            vl = QLabel()
            vl.setMinimumWidth(34)
            vl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            sl.valueChanged.connect(self._weights_changed)
            grid.addWidget(lb, i, 0)
            grid.addWidget(sl, i, 1)
            grid.addWidget(vl, i, 2)
            self.sliders[k], self.wlabels[k] = sl, vl
        grid.setColumnStretch(1, 1)
        bl.addLayout(grid)
        bl.addWidget(T.hint(tr_("Os pesos são normalizados para somar 100%. Sem geoquímica do projeto, o critério "
                            "Geoquímica sai da conta.")))
        fl = QFormLayout()
        self.cbRestr = QgsMapLayerComboBox()
        self.cbRestr.setFilters(_filter("PolygonLayer"))
        self.cbRestr.setAllowEmptyLayer(True)
        self.cbRestr.setLayer(None)
        self.cbRestr.setToolTip(tr_("Polígonos para AVISAR sobreposição (UC, TI, áreas urbanas próprias…). "
                                "Não muda a nota nem a posição."))
        fl.addRow(tr_("Avisar sobreposição com"), self.cbRestr)
        self.ckApta = QCheckBox(tr_("Incluir áreas aptas que ainda aguardam rodada"))
        self.ckApta.setChecked(True)
        fl.addRow(self.ckApta)
        bl.addLayout(fl)
        gl.addWidget(self.wBody)
        self.wBody.setVisible(False)
        self.gW.toggled.connect(self.wBody.setVisible)
        lay.addWidget(self.gW)

        # ---- fundo aerogeofísico
        self.gA = QGroupBox(tr_("Fundo aerogeofísico no mapa"))
        al = QVBoxLayout(self.gA)
        al.setContentsMargins(6, 2, 6, 4)
        self.lblAero = T.hint("")
        al.addWidget(self.lblAero)
        ar = QHBoxLayout()
        self.cbAero = QComboBox()
        self.cbAero.addItem(tr_("automático (método do bem nº 1)"), "auto")
        for k, lab in GP.BACKGROUNDS:
            self.cbAero.addItem(lab, k)
        ar.addWidget(self.cbAero, 1)
        self.btnAero = QPushButton("Mostrar fundo")
        self.btnAero.setToolTip(tr_("Grade do canal escolhido (média por célula de 100 m + IDW) sob a camada do ranking"))
        self.btnAero.clicked.connect(self.show_background)
        ar.addWidget(self.btnAero)
        bm = QPushButton(tr_("Métodos por bem…"))
        bm.clicked.connect(self.show_methods)
        ar.addWidget(bm)
        al.addLayout(ar)
        lay.addWidget(self.gA)

        self.btnRank = T.style_button(QPushButton(tr_("Ranquear de novo")), "mActionSort.svg", "primary", min_h=34)
        self.btnRank.setToolTip(tr_("O ranking roda sozinho depois da análise; use este botão depois de mudar os pesos"))
        self.btnRank.clicked.connect(self.run)
        lay.addWidget(self.btnRank)
        self.lblInfo = T.hint("")
        lay.addWidget(self.lblInfo)

        self.out = QWidget()
        ol = QVBoxLayout(self.out)
        ol.setContentsMargins(0, 0, 0, 0)
        self.txtSum = QLabel()
        self.txtSum.setWordWrap(True)
        self.txtSum.setTextFormat(Qt.TextFormat.RichText)
        ol.addWidget(self.txtSum)
        fr = QHBoxLayout()
        fr.addWidget(QLabel("Mostrar"))
        self.cbTop = QComboBox()
        self.cbTop.addItems(["10 melhores", "20 melhores", "todos"])
        self.cbTop.setCurrentIndex(int(QgsSettings().value(S_TOP, 0, type=int)))
        self.cbTipo = QComboBox()
        self.cbTipo.addItems([tr_("áreas livres e disponibilidades"), tr_("só áreas livres"), tr_("só disponibilidades")])
        for cb in (self.cbTop, self.cbTipo):
            cb.currentIndexChanged.connect(self._fill)
            fr.addWidget(cb)
        fr.addStretch(1)
        ol.addLayout(fr)
        self.chart = RankChart()
        self.chart.picked.connect(self.select_rank)
        ol.addWidget(self.chart)
        leg = T.hint(tr_("● área livre  ◆ disponibilidade · barra = nota 0–100 (verde ≥ 80, verde-claro ≥ 60, "
                     "amarelo ≥ 40) · barra clara = prioridade já declarada a terceiro"))
        ol.addWidget(leg)
        self.tbl = QTableWidget(0, 6)
        self.tbl.setHorizontalHeaderLabels(["#", "Bem", "Nota", tr_("Tipo"), tr_("Área (ha)"), tr_("Processo · situação")])
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setWordWrap(False)
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.tbl.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.tbl.setMinimumHeight(220)
        self.tbl.itemSelectionChanged.connect(self._row_changed)
        ol.addWidget(self.tbl)
        ol.addWidget(T.step(tr_("Ficha do alvo")))
        self.card = QTextBrowser()
        self.card.setMinimumHeight(260)
        ol.addWidget(self.card)
        pr = QHBoxLayout()
        b1 = T.style_button(QPushButton(tr_("Ficha em PDF (este alvo)")), "mActionSaveAsPDF.svg", "accent")
        b1.clicked.connect(lambda: self.export_sheets(False))
        b2 = T.style_button(QPushButton(tr_("Fichas em PDF (10 primeiros)")), "mActionSaveAsPDF.svg")
        b2.clicked.connect(lambda: self.export_sheets(True))
        pr.addWidget(b1)
        pr.addWidget(b2)
        pr.addStretch(1)
        ol.addLayout(pr)
        ol.addWidget(T.hint(TG.DISCLAIMER))
        self.out.setVisible(False)
        lay.addWidget(self.out)
        self._weights_changed()

    # ------------------------------------------------------------------ pesos
    def weights(self):
        return {k: sl.value() for k, sl in self.sliders.items()}

    def _weights_changed(self):
        W = TG.normalize_weights(self.weights())
        for k, lb in self.wlabels.items():
            lb.setText(f"{W[k] * 100:.0f}%")
        cur = self.weights()
        name = next((n for n, w in TG.PRESETS.items() if all(int(w[k]) == cur[k] for k in TG.CRIT_KEYS)),
                    "Personalizado")
        self.cbPreset.blockSignals(True)
        self.cbPreset.setCurrentText(name)
        self.cbPreset.blockSignals(False)

    def _preset(self, name):
        w = TG.PRESETS.get(name)
        if not w:
            return
        for k, sl in self.sliders.items():
            sl.blockSignals(True)
            sl.setValue(int(w[k]))
            sl.blockSignals(False)
        self._weights_changed()

    # ------------------------------------------------------------------ execução
    def _restrictions(self):
        lyr = self.cbRestr.currentLayer()
        if lyr is None:
            return []
        from osgeo import ogr, osr
        srs = osr.SpatialReference()
        srs.ImportFromWkt(lyr.crs().toWkt())
        srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        out = []
        for f in lyr.getFeatures(QgsFeatureRequest().setNoAttributes()):
            g = f.geometry()
            if g is None or g.isEmpty():
                continue
            og = ogr.CreateGeometryFromWkb(bytes(g.asWkb()))
            og.AssignSpatialReference(srs)
            out.append(og)
        return out

    def run(self):
        res = self.tab.res
        if not res:
            return
        st = QgsSettings()
        for k, v in self.weights().items():
            st.setValue(S_W + k, v)
        geo = (res.get("bases") or {}).get("Geologia 1:1M")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.result = TG.rank(res, weights=self.weights(), geology=geo, project_gpkg=self.tab.project_gpkg(),
                                  restrictions=self._restrictions(), include_apta=self.ckApta.isChecked(),
                                  feedback=self._progress)
            res["targeting"] = self.result
            if hasattr(self.tab, "export"):
                self.tab.export.on_result()          # lista de áreas livres do REPEM segue o ranking novo
            if self.tab.gpkg_out:
                self._remove_layer()
                TG.save(self.tab.gpkg_out, self.result)
        except Exception as e:  # noqa: BLE001 – mostra qualquer falha ao usuário
            QApplication.restoreOverrideCursor()
            self.lblInfo.setText(tr_("<b>Falha no ranking:</b> {0}").format(html.escape(str(e))))
            return
        QApplication.restoreOverrideCursor()
        p = self.result["params"]
        used = [tr_("geoquímica do projeto ({0})").format(', '.join(p['geochem'])) if p["geochem"] else
                tr_("sem geoquímica do projeto (critério fora da conta)")]
        if p.get("aero"):
            used.append(tr_("aerogeofísica ({0}; {1} célula(s) anômala(s))").format(', '.join(p['aero']), p.get('aero_cells', 0)))
        else:
            used.append(tr_("sem aerogeofísica recortada no projeto (critério fora da conta)"))
        if p["restrictions"]:
            used.append(tr_("{0} polígono(s) de restrição só para aviso").format(p['restrictions']))
        self.lblInfo.setText(tr_("Dados usados: ") + "; ".join(used) + f" · {p['when']}")
        self.load_layer()
        self.show()

    # ------------------------------------------------------------------ aerogeofísica
    def _aero_files(self):
        gp = self.tab.project_gpkg()
        return GP.project_files(os.path.dirname(gp)) if gp else []

    def _sync_aero(self):
        files = self._aero_files()
        self.btnAero.setEnabled(bool(files) and bool(self.result and self.result["rows"]))
        if not files:
            self.lblAero.setText(tr_("Sem aerogeofísica no projeto: aba Projeto › Aerolevantamentos geofísicos da área › "
                                 "Baixar XYZ e recortar."))
            return
        top = self.result["rows"][0]["bem"] if self.result and self.result["rows"] else None
        m = GP.methods_for(top) if top else None
        self.lblAero.setText(tr_("{0} levantamento(s) recortado(s) no projeto. ").format(len(files))
                             + (tr_("Para <b>{0}</b> ({1}): {2}.").format(html.escape(top), html.escape(m[0]), html.escape(m[3])) if m else
                                (f"{html.escape(top)}: " if top else "") + tr_("sem método aerogeofísico direto.")))

    def show_methods(self):
        from qgis.PyQt.QtWidgets import QDialog, QDialogButtonBox
        dlg = QDialog(self)
        dlg.setWindowTitle(tr_("Aerogeofísica por grupo de substância"))
        dlg.resize(760, 460)
        v = QVBoxLayout(dlg)
        tb = QTextBrowser()
        rows = "".join(
            f"<tr><td><b>{html.escape(g)}</b></td><td>{html.escape('; '.join(f'{GP.LABEL.get(k, k)} (peso {v:g})' for k, v in rel.items()))}"
            f"</td><td>{html.escape(dict(GP.BACKGROUNDS)[bg])}</td><td>{html.escape(why)}</td></tr>"
            for g, _b, rel, bg, why in GP.METHODS)
        tb.setHtml(tr_("<p>Métodos mais usados em cada grupo e como entram no critério <i>Aerogeofísica</i> do ranking (células de 250 m anômalas na janela do raio, no alvo ou a até 1,5 km).</p><table border=1 cellspacing=0 cellpadding=4><tr><th>Grupo</th><th>Evidência usada</th><th>Fundo sugerido</th><th>Por quê</th></tr>{0}</table><p><i>{1}.</i></p>").format(rows, html.escape(GP.NOT_AIRBORNE)))
        v.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        dlg.exec()

    def show_background(self):
        files = self._aero_files()
        if not files or not self.result or not self.result["rows"]:
            return
        ch = self.cbAero.currentData()
        if ch == "auto":
            m = GP.methods_for(self.result["rows"][0]["bem"])
            ch = m[2] if m else "mag"
        lab = dict(GP.BACKGROUNDS)[ch]
        env = None
        for r in self.result["rows"]:
            e = r["geom"].GetEnvelope()
            env = e if env is None else (min(env[0], e[0]), max(env[1], e[1]), min(env[2], e[2]), max(env[3], e[3]))
        m = 0.02
        bbox = (env[0] - m, env[2] - m, env[1] + m, env[3] + m)
        base = self.tab._default_dir() if self.tab.gpkg_out else QgsProcessingUtils.tempFolder()
        d = os.path.join(base, "DHARMA_intel")
        os.makedirs(d, exist_ok=True)
        tif = os.path.join(d, f"aero_fundo_{ch}.tif")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            info = GP.background(files, ch, bbox, tif, self.tab.res["utm_epsg"])
        except Exception as e:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            self.lblInfo.setText(tr_("<b>Fundo aerogeofísico não gerado:</b> {0}").format(html.escape(str(e))))
            return
        QApplication.restoreOverrideCursor()
        prj = QgsProject.instance()
        name = tr_("Aerogeofísica – {0}").format(tr_(lab))
        for lyr in prj.mapLayersByName(name):
            prj.removeMapLayer(lyr.id())
        rl = QgsRasterLayer(tif, name)
        if not rl.isValid():
            return
        lo, hi = info["p2"], info["p98"]
        ramp = QgsColorRampShader(lo, hi)
        try:
            ramp.setColorRampType(QgsColorRampShader.Type.Interpolated)
        except AttributeError:
            ramp.setColorRampType(QgsColorRampShader.Interpolated)
        cols = [(43, 131, 186), (171, 221, 164), (255, 255, 191), (253, 174, 97), (215, 25, 28)]
        ramp.setColorRampItemList([QgsColorRampShader.ColorRampItem(lo + (hi - lo) * i / 4, QColor(*c),
                                                                     f"{lo + (hi - lo) * i / 4:.3g}")
                                   for i, c in enumerate(cols)])
        ramp.setClip(False)
        sh = QgsRasterShader()
        sh.setRasterShaderFunction(ramp)
        ren = QgsSingleBandPseudoColorRenderer(rl.dataProvider(), 1, sh)
        ren.setOpacity(0.7)
        rl.setRenderer(ren)
        prj.addMapLayer(rl, False)
        root = prj.layerTreeRoot()
        group = root.findGroup(self.tab.GROUP) or root.insertGroup(0, self.tab.GROUP)
        group.addLayer(rl)                 # no fim do grupo: fica embaixo do ranking e das demais camadas
        self.lblInfo.setText(tr_("Fundo: <b>{0}</b> ({1:,} células com dado; cores P2–P98)").format(html.escape(tr_(lab)), info['n_pts'])
                             .replace(",", "."))

    def _progress(self, msg):
        self.lblInfo.setText(f"<b>Ranqueando:</b> {html.escape(msg)}")
        QApplication.processEvents()

    def show(self):  # noqa: A003 – mantém o nome curto usado pela aba
        r = self.result
        self.txtSum.setText(f"<div style='font-size:12px'>{r['summary']}</div>")
        self._fill()
        self.out.setVisible(True)
        self._sync_aero()
        if r["rows"]:
            self.select_rank(r["rows"][0]["rank"], zoom=False)
        else:
            self.card.setHtml("")

    def _visible_rows(self):
        rows = self.result["rows"] if self.result else []
        t = self.cbTipo.currentIndex()
        if t == 1:
            rows = [r for r in rows if r["tipo"] == "Área livre"]
        elif t == 2:
            rows = [r for r in rows if r["tipo"] != "Área livre"]
        n = (10, 20, None)[self.cbTop.currentIndex()]
        return rows[:n] if n else rows

    def _fill(self):
        QgsSettings().setValue(S_TOP, self.cbTop.currentIndex())
        rows = self._visible_rows()
        self.chart.set_rows(rows)
        self.tbl.blockSignals(True)
        self.tbl.clearSelection()
        self.tbl.setRowCount(0)
        self.tbl.setRowCount(len(rows))
        for i, r in enumerate(rows):
            proc = " · ".join(x for x in (r["processo"], r["situacao"]) if x)
            vals = [r["rank"], tr_(r["bem"]), None, tr_(r["tipo"]), I._n(r["area_ha"]), proc]
            for j, v in enumerate(vals):
                if v is None:
                    continue
                it = QTableWidgetItem(str(v))
                if j in (0, 4):
                    it.setTextAlignment(int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
                if j == 0:
                    it.setData(Qt.ItemDataRole.UserRole, r["rank"])
                    fnt = it.font()
                    fnt.setBold(r["rank"] <= 3)
                    it.setFont(fnt)
                if j == 1:
                    it.setIcon(_swatch(styles.substance_rgb(r["bem"])))
                if j == 3:
                    it.setForeground(QColor(TIPO_RGB.get(r["tipo"], "#333333")))
                if j == 5:
                    it.setToolTip(r["motivos"] + (("\n⚠ " + r["alertas"]) if r["alertas"] else ""))
                    if r["alertas"]:
                        it.setText("⚠ " + it.text())
                self.tbl.setItem(i, j, it)
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(int(round(r["nota"])))
            bar.setFormat("%v")
            bar.setMaximumHeight(18)
            bar.setStyleSheet(f"QProgressBar {{ border: 1px solid palette(mid); border-radius: 4px; text-align: center; "
                              f"background: palette(base); }} QProgressBar::chunk {{ "
                              f"background: {nota_rgb(r['nota'])}; border-radius: 3px; }}")
            bar.setToolTip(tr_("confiança {0} · {1}").format(r['confianca'].lower(), r['motivos']))
            self.tbl.setCellWidget(i, 2, bar)
        self.tbl.setColumnWidth(2, 90)
        self.tbl.blockSignals(False)

    def _row(self, rank):
        return next((r for r in (self.result or {}).get("rows", []) if r["rank"] == rank), None)

    def _row_changed(self):
        i = self.tbl.currentRow()
        it = self.tbl.item(i, 0) if i >= 0 else None
        if it is not None:
            self.select_rank(it.data(Qt.ItemDataRole.UserRole), sync_table=False)

    def select_rank(self, rank, zoom=True, sync_table=True):
        r = self._row(rank)
        if r is None:
            return
        self.chart.select(rank)
        if sync_table:
            for i in range(self.tbl.rowCount()):
                it = self.tbl.item(i, 0)
                if it is not None and it.data(Qt.ItemDataRole.UserRole) == rank:
                    self.tbl.blockSignals(True)
                    self.tbl.selectRow(i)
                    self.tbl.blockSignals(False)
                    self.tbl.scrollToItem(it)
                    break
        self.card.setHtml(card_html(r, self.result))
        if zoom:
            self.tab.zoom_wkt(r["geom"].ExportToWkt())
        if self.layer is not None:
            try:
                self.layer.selectByExpression(f'"rank" = {int(rank)}')
            except RuntimeError:
                self.layer = None

    def export_sheets(self, top10):
        from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox
        if not self.result or not self.result["rows"]:
            return None
        if top10:
            rows = sorted(self._visible_rows(), key=lambda r: r["rank"])[:10]
        else:
            it = self.tbl.item(self.tbl.currentRow(), 0) if self.tbl.currentRow() >= 0 else None
            rk = it.data(Qt.ItemDataRole.UserRole) if it else self.result["rows"][0]["rank"]
            rows = [self._row(rk)]
        rows = [r for r in rows if r]
        if not rows:
            return None
        base = self.tab._default_dir() if self.tab.gpkg_out else os.path.expanduser("~")
        name = "fichas_alvos.pdf" if top10 else f"ficha_alvo_{rows[0]['rank']:02d}_{rows[0]['bem']}.pdf"
        path, _ = QFileDialog.getSaveFileName(self, tr_("Ficha do alvo (PDF)"), os.path.join(base, name), "PDF (*.pdf)")
        if not path:
            return None
        from . import target_sheet as TS
        from .ui_about import CREDIT, metadata_value
        gp = self.tab.project_gpkg()
        pname = os.path.splitext(os.path.basename(gp))[0] if gp else "DHARMA"
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            pdf, img_dir = TS.export(rows, self.result, self.tab.res, path, pname,
                                     f"DHARMA v{metadata_value('version')} · {CREDIT}")
        except Exception as e:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "DHARMA", tr_("Não foi possível gerar a ficha:\n{0}").format(e))
            return None
        QApplication.restoreOverrideCursor()
        QMessageBox.information(self, "DHARMA", tr_("{0} ficha(s) em:\n{1}\n\nMapas em PNG:\n{2}").format(len(rows), pdf, img_dir))
        return pdf

    # ------------------------------------------------------------------ mapa
    def _remove_layer(self):
        if self.layer is not None:
            try:
                QgsProject.instance().removeMapLayer(self.layer.id())
            except RuntimeError:
                pass
        self.layer = None

    def load_layer(self):
        out = self.tab.gpkg_out
        if not out or not self.result:
            return
        self._remove_layer()
        lyr = QgsVectorLayer(f"{out}|layername={TG.TARGETING_LAYER}", tr_("Targeting – ranking (1 = melhor)"), "ogr")
        if not lyr.isValid():
            return
        style_targeting(lyr)
        prj = QgsProject.instance()
        prj.addMapLayer(lyr, False)
        root = prj.layerTreeRoot()
        group = root.findGroup(self.tab.GROUP) or root.insertGroup(0, self.tab.GROUP)
        group.insertLayer(0, lyr)
        old = self.tab.layers.get("intel_alvos")
        if old is not None:
            node = root.findLayer(old.id())
            if node is not None:
                node.setItemVisibilityChecked(False)    # o ranking substitui a camada de candidatos
        self.layer = lyr
        self.tab.layers[TG.TARGETING_LAYER] = lyr


def _swatch(rgb, size=12):
    from qgis.PyQt.QtGui import QIcon, QPixmap
    pm = QPixmap(size, size)
    pm.fill(QColor(*rgb))
    return QIcon(pm)


def style_targeting(lyr):
    root = QgsRuleBasedRenderer.Rule(None)
    bins = [(80, 101, "nota 80–100"), (60, 80, "nota 60–80"), (40, 60, "nota 40–60"), (0, 40, tr_("nota abaixo de 40"))]
    for (lo, hi, label), (_l, rgb) in zip(bins, NOTA_BINS):
        c = QColor(rgb)
        for disp in (False, True):
            props = {"color": f"{c.red()},{c.green()},{c.blue()},{90 if lo >= 60 else 50}",
                     "outline_color": f"{c.red()},{c.green()},{c.blue()}",
                     "outline_width": "0.8" if lo >= 60 else "0.4",
                     "outline_style": "dash" if disp else "solid"}
            sym = QgsFillSymbol.createSimple(props)
            expr = (f"\"nota\" >= {lo} AND \"nota\" < {hi} AND "
                    + (tr_("\"tipo\" <> 'Área livre'") if disp else tr_("\"tipo\" = 'Área livre'")))
            root.appendChild(QgsRuleBasedRenderer.Rule(sym, 0, 0, expr,
                                                       f"{label} – {'disponibilidade' if disp else 'área livre'}"))
    lyr.setRenderer(QgsRuleBasedRenderer(root))
    pal = QgsPalLayerSettings()
    pal.fieldName = "'#' || \"rank\" || ' ' || " + field_expr("bem", lyr.uniqueValues(lyr.fields().indexOf("bem")))
    pal.isExpression = True
    fmt = QgsTextFormat()
    fmt.setSize(8.5)
    fmt.setColor(QColor(20, 20, 20))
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
    try:
        from qgis.core import Qgis
        props = lyr.selectionProperties()
        props.setSelectionSymbol(QgsFillSymbol.createSimple(
            {"color": "255,220,0,60", "outline_color": "255,190,0", "outline_width": "1.4"}))
        props.setSelectionRenderingMode(Qgis.SelectionRenderingMode.CustomSymbol)
    except (AttributeError, ImportError):
        pass


def _bar(v, col, w=120):
    v = max(0.0, min(1.0, v or 0.0))
    return (f"<table cellspacing=0 cellpadding=0 style='display:inline'><tr>"
            f"<td width={int(w * v) + 1} bgcolor='{col}' height=9></td>"
            f"<td width={int(w * (1 - v)) + 1} bgcolor='#e6e6e6' height=9></td></tr></table>")


def card_html(r, result):
    e = html.escape
    W = result["weights"]
    crit = []
    for k in TG.CRIT_KEYS:
        v = r.get(f"c_{k}")
        crit.append(f"<tr><td>{e(TG.CRIT_LABEL[k])}</td><td>{_bar(v, T.ACCENT) if v is not None else '<i>sem dado</i>'}</td>"
                    f"<td align=right>{'' if v is None else f'{v * 100:.0f}'}</td>"
                    f"<td align=right style='color:#888'>{W[k] * 100:.0f}%</td></tr>")
    extra = ""
    if r["tipo"] != "Área livre":
        extra = (tr_("<p><b>Processo</b> {0} · {1}{2}</p>").format(e(r['processo']), e(r['situacao']), (' · último titular: ' + e(r['titular_anterior'])) if r['titular_anterior'] else ''))
    alert = f"<p style='color:#c0392b'>⚠ {e(r['alertas'])}</p>" if r["alertas"] else ""
    return tr_("<div style='font-size:12px'>\n<p style='font-size:15px'><b>#{0} · {1}</b> · {2} · {3} ha</p>\n<p>Nota de prospectividade <b style='color:{4}'>{5:.0f}</b>/100 ·\nconfiança {6} (linhas de evidência independentes)</p>\n{7}{8}\n<p><b>Por quê:</b> {9}.</p>\n<p><b>Critérios</b> (nota 0–100 · peso)</p><table cellspacing=2>{10}</table></div>").format(r['rank'], e(tr_(r['bem'])), e(tr_(r['tipo'])), I._n(r['area_ha']), nota_rgb(r['nota']), r['nota'], tr_(r['confianca'].lower()), extra, alert, e(r['motivos']), ''.join(crit))


def report_section(result):
    """Trecho HTML do ranking para o relatório da aba."""
    if not result:
        return ""
    e = html.escape
    rows = "".join(
        f"<tr><td><b>{r['rank']}</b></td><td><b>{e(tr_(r['bem']))}</b></td><td>{r['nota']:.0f}</td>"
        f"<td>{e(r['tipo'])}</td><td>{I._n(r['area_ha'])}</td><td>{e(r['processo'])} {e(r['situacao'])}</td>"
        f"<td>{e(r['motivos'])}{(' ⚠ ' + e(r['alertas'])) if r['alertas'] else ''}</td></tr>"
        for r in result["rows"])
    W = result["weights"]
    w = ", ".join(f"{TG.CRIT_LABEL[k]} {W[k] * 100:.0f}%" for k in TG.CRIT_KEYS)
    return (tr_("<h2>Ranking de áreas (1 = melhor)</h2>{0}<table><tr><th>#</th><th>Bem</th><th>Nota</th><th>Tipo</th><th>ha</th><th>Processo · situação</th><th>Por quê</th></tr>{1}</table><p class='note'>Só critérios geológicos. Pesos: {2}. Disponibilidades com prioridade já declarada a terceiro vão para o fim da lista.</p><p class='note'>{3}</p>").format(result['summary'], rows, e(w), e(TG.DISCLAIMER)))
