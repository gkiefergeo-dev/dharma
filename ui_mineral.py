# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Janela "Mineralização e geoquímica dos assays": intercepções por teor de corte, superfícies (isópacas,
isoteores, GT, topo da mineralização) e estatística/correlação/limiares dos assays."""
from .core.i18n import tr_
import csv
import html
import os

from qgis.core import (
    QgsColorRampShader, QgsPalLayerSettings, QgsProject, QgsRasterLayer, QgsRasterShader,
    QgsSingleBandPseudoColorRenderer, QgsVectorLayer, QgsVectorLayerSimpleLabeling,
)
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
    QFormLayout, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QRadioButton, QTableWidget,
    QTableWidgetItem, QTabWidget, QTextBrowser, QVBoxLayout, QWidget,
)

from . import ui_theme as T
from .core import mineralization as M

GROUP = tr_("DHARMA – Mineralização (sondagem)")
RAMP = [(68, 1, 84), (59, 82, 139), (33, 145, 140), (94, 201, 98), (253, 231, 37)]


def _n(v, d=2):
    if v is None:
        return ""
    a = abs(v)
    s = f"{v:,.0f}" if a >= 1000 else f"{v:,.{d}f}" if a >= 1 else f"{v:.3g}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


class MineralDialog(QDialog):

    def __init__(self, parent, gpkg, epsg):
        super().__init__(parent)
        self.gpkg, self.epsg = gpkg, int(epsg) if epsg else None
        self.rows, self.outputs = [], []
        self.setWindowTitle(tr_("DHARMA · Mineralização e geoquímica dos assays"))
        self.resize(900, 680)
        lay = QVBoxLayout(self)
        tabs = QTabWidget()
        tabs.addTab(self._tab_surfaces(), tr_("Intercepções e superfícies"))
        tabs.addTab(self._tab_stats(), tr_("Estatística, correlação e limiares"))
        lay.addWidget(tabs, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    # ------------------------------------------------------------------ aba 1
    def _tab_surfaces(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(T.hint(
            tr_("Para um elemento e um <b>teor de corte</b>, acha as intercepções mineralizadas de cada furo (com "
            "diluição interna limitada) e gera as superfícies: <b>isópacas</b> (espessura mineralizada), "
            "<b>isoteores</b> (teor médio), <b>teor × espessura</b> e <b>topo da mineralização</b> (cota). Furos "
            "estéreis entram com espessura zero e fecham as isópacas. Grades em GeoTIFF na pasta "
            "<i>DHARMA_mineralizacao</i> do projeto; pontos e isolinhas no GeoPackage.")))
        f = QFormLayout()
        self.cbEl = QComboBox()
        for e, u in M.elements(self.gpkg):
            self.cbEl.addItem(f"{e} ({u})" if u else e, e)
        self.cbEl.currentIndexChanged.connect(self._suggest_cut)
        f.addRow(tr_("Elemento"), self.cbEl)
        self.spCut = QDoubleSpinBox()
        self.spCut.setDecimals(3)
        self.spCut.setRange(0, 1e6)
        f.addRow(tr_("Teor de corte"), self.spCut)
        self.lblCut = QLabel("")
        f.addRow("", self.lblCut)
        r = QHBoxLayout()
        self.spMin = QDoubleSpinBox()
        self.spMin.setRange(0, 500)
        self.spMin.setValue(1.0)
        self.spMin.setSuffix(" m")
        self.spWaste = QDoubleSpinBox()
        self.spWaste.setRange(0, 100)
        self.spWaste.setValue(2.0)
        self.spWaste.setSuffix(" m")
        r.addWidget(QLabel(tr_("intercepção mínima")))
        r.addWidget(self.spMin)
        r.addWidget(QLabel(tr_("estéril interno máximo")))
        r.addWidget(self.spWaste)
        r.addStretch(1)
        f.addRow(tr_("Composição"), r)
        r = QHBoxLayout()
        self.rbDown = QRadioButton(tr_("ao longo do furo"))
        self.rbVert = QRadioButton("vertical")
        self.rbDown.setChecked(True)
        r.addWidget(self.rbDown)
        r.addWidget(self.rbVert)
        r.addStretch(1)
        f.addRow(tr_("Espessura"), r)
        r = QHBoxLayout()
        self.ck = {}
        for key, _suf, title, _z in M.SURFACES:
            c = QCheckBox(tr_(title).split(" – ")[0].split(" (")[0])
            c.setToolTip(tr_(title))
            c.setChecked(True)
            self.ck[key] = c
            r.addWidget(c)
        r.addStretch(1)
        f.addRow(tr_("Superfícies"), r)
        self.spCell = QDoubleSpinBox()
        self.spCell.setRange(0, 5000)
        self.spCell.setSpecialValueText(tr_("automática"))
        self.spCell.setSuffix(" m")
        f.addRow(tr_("Célula da grade"), self.spCell)
        lay.addLayout(f)
        r = QHBoxLayout()
        b = T.style_button(QPushButton(tr_("Calcular e gerar superfícies")), "mActionAddRasterLayer.svg", "primary")
        b.clicked.connect(self.run)
        r.addWidget(b)
        self.btnCsv = QPushButton(tr_("Exportar intercepções (CSV)…"))
        self.btnCsv.setEnabled(False)
        self.btnCsv.clicked.connect(self.export_intercepts)
        r.addWidget(self.btnCsv)
        r.addStretch(1)
        lay.addLayout(r)
        self.tbl = QTableWidget(0, 7)
        self.tbl.setHorizontalHeaderLabels([tr_("Furo"), tr_("Intercepções"), tr_("Espessura (m)"), tr_("Teor médio"), "GT",
                                            tr_("Topo (prof. / cota)"), tr_("Detalhe")])
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.tbl, 1)
        self.out = QLabel("")
        self.out.setWordWrap(True)
        lay.addWidget(self.out)
        self._suggest_cut()
        return w

    def _suggest_cut(self, *_):
        el = self.cbEl.currentData()
        st = next((s for s in M.stats(self.gpkg) if s["elemento"] == el), None) if el else None
        if st:
            self.spCut.setValue(float(f"{st['p75']:.3g}"))
            self.lblCut.setText(tr_("sugestão: P75 = {0} · P50 {1} · P90 {2} · máx. {3} {4}").format(_n(st['p75']), _n(st['p50']), _n(st['p90']), _n(st['max']), st['unidade']))

    def run(self):
        el = self.cbEl.currentData()
        if not el:
            QMessageBox.warning(self, "DHARMA", tr_("O banco não tem assays."))
            return
        cut = self.spCut.value()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.rows = M.per_hole(self.gpkg, el, cut, self.spMin.value(), self.spWaste.value(), self.rbVert.isChecked())
            prefix = M.layer_prefix(el, cut)
            M.write_holes(self.gpkg, prefix + "_furos", self.rows, self.epsg, el, cut)
            which = [k for k, c in self.ck.items() if c.isChecked()]
            out_dir = os.path.join(os.path.dirname(self.gpkg), "DHARMA_mineralizacao")
            self.outputs, notes = M.surfaces(self.gpkg, self.rows, self.epsg, out_dir, prefix,
                                             self.spCell.value() or None, which) if which else ([], [])
        except Exception as e:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "DHARMA", tr_("Não foi possível calcular: {0}").format(e))
            return
        QApplication.restoreOverrideCursor()
        self._fill_table()
        self._load(prefix, el, cut)
        ok = [r for r in self.rows if r["n_int"]]
        msg = (tr_("<b>{0}</b> de {1} furo(s) com intercepção ≥ {2} de {3}. ").format(len(ok), len(self.rows), _n(cut), el)
               + tr_("Gerado: ") + (", ".join(tr_("{0} ({1} níveis, célula {2} m)").format(tr_(o['titulo']).split(' – ')[0], len(o['niveis']), _n(o['cell'], 0)) for o in self.outputs) or tr_("só os pontos")) + ".")
        if notes:
            msg += "<br>Avisos: " + "; ".join(notes)
        self.out.setText(msg)
        self.btnCsv.setEnabled(bool(self.rows))

    def _fill_table(self):
        rows = sorted(self.rows, key=lambda r: -r["gt"])
        self.tbl.setRowCount(len(rows))
        for i, r in enumerate(rows):
            vals = [r["hole_id"], str(r["n_int"]), _n(r["espessura"], 1), _n(r["teor"]), _n(r["gt"], 1),
                    (f"{_n(r['topo_prof'], 1)} m / {_n(r['topo_cota'], 0)}" if r["n_int"] else "—"),
                    r["intercepcoes"] or tr_("estéril")]
            for j, v in enumerate(vals):
                self.tbl.setItem(i, j, QTableWidgetItem(v))
        self.tbl.resizeColumnsToContents()

    def _load(self, prefix, el, cut):
        prj = QgsProject.instance()
        root = prj.layerTreeRoot()
        top = root.findGroup(GROUP) or root.insertGroup(0, GROUP)
        title = f"{el} ≥ {_n(cut)}"
        old = top.findGroup(title)
        if old is not None:
            for lyr in old.findLayers():
                prj.removeMapLayer(lyr.layerId())
            top.removeChildNode(old)
        g = top.insertGroup(0, title)
        pts = QgsVectorLayer(f"{self.gpkg}|layername={prefix}_furos", tr_("Furos – intercepções"), "ogr")
        if pts.isValid():
            self._label(pts, tr_("if(\"n_int\" > 0, \"hole_id\" || ' ' || format_number(\"espessura\", 1) || ' m @ ' "
                             "|| format_number(\"teor\", 2), \"hole_id\" || ' (estéril)')"))
            prj.addMapLayer(pts, False)
            g.addLayer(pts)
        for o in self.outputs:
            ln = QgsVectorLayer(f"{self.gpkg}|layername={o['camada']}", tr_(o["titulo"]).split(" – ")[0] + tr_(" (linhas)"),
                                "ogr")
            if ln.isValid():
                self._label(ln, tr_("format_number(\"teor\", 2)"))
                prj.addMapLayer(ln, False)
                g.addLayer(ln)
        for o in self.outputs:
            rl = QgsRasterLayer(o["tif"], tr_(o["titulo"]))
            if rl.isValid():
                self._ramp(rl)
                prj.addMapLayer(rl, False)
                node = g.addLayer(rl)
                node.setItemVisibilityChecked(o["chave"] == "espessura")

    @staticmethod
    def _label(lyr, expr):
        ps = QgsPalLayerSettings()
        ps.fieldName = expr
        ps.isExpression = True
        lyr.setLabeling(QgsVectorLayerSimpleLabeling(ps))
        lyr.setLabelsEnabled(True)

    @staticmethod
    def _ramp(rl):
        st = rl.dataProvider().bandStatistics(1)
        lo, hi = st.minimumValue, st.maximumValue
        ramp = QgsColorRampShader(lo, hi)
        try:
            ramp.setColorRampType(QgsColorRampShader.Type.Interpolated)
        except AttributeError:
            ramp.setColorRampType(QgsColorRampShader.Interpolated)
        n = len(RAMP) - 1
        ramp.setColorRampItemList([QgsColorRampShader.ColorRampItem(lo + (hi - lo) * i / n, QColor(*c), _n(lo + (hi - lo) * i / n))
                                   for i, c in enumerate(RAMP)])
        sh = QgsRasterShader()
        sh.setRasterShaderFunction(ramp)
        r = QgsSingleBandPseudoColorRenderer(rl.dataProvider(), 1, sh)
        r.setOpacity(0.75)
        rl.setRenderer(r)

    def export_intercepts(self):
        path, _ = QFileDialog.getSaveFileName(self, tr_("Intercepções"), "intercepcoes.csv", "CSV (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh, delimiter=";")
            w.writerow(["HOLE_ID", "FROM", "TO", "COMPRIMENTO", "ESPESSURA", tr_("TEOR"), "GT", "N_AMOSTRAS"])
            for r in self.rows:
                for it in r["_ints"]:
                    w.writerow([r["hole_id"], _n(it["from_m"]), _n(it["to_m"]), _n(it["len"]), _n(it["esp"]),
                                _n(it["grade"], 3), _n(it["gt"]), it["n"]])
        self.out.setText(self.out.text() + f"<br>CSV: {path}")

    # ------------------------------------------------------------------ aba 2
    def _tab_stats(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(T.hint(
            tr_("Estatística de todos os elementos analisados nos furos, <b>correlação de Spearman</b> entre os "
            "elementos medidos no mesmo intervalo (≥ 0,7 forte, em verde; ≤ −0,7 forte negativa, em vermelho) e "
            "<b>limiares de anomalia</b> do elemento escolhido pelos mesmos métodos do módulo Geochemistry "
            "(percentis, Tukey, MAD, C–A fractal).")))
        r = QHBoxLayout()
        b = QPushButton("Calcular")
        b.clicked.connect(self.run_stats)
        r.addWidget(b)
        r.addWidget(QLabel(tr_("Limiares de")))
        self.cbEl2 = QComboBox()
        for e, u in M.elements(self.gpkg):
            self.cbEl2.addItem(f"{e} ({u})" if u else e, e)
        r.addWidget(self.cbEl2)
        bh = QPushButton(tr_("Relatório HTML…"))
        bh.clicked.connect(self.save_html)
        r.addWidget(bh)
        r.addStretch(1)
        lay.addLayout(r)
        self.txt = QTextBrowser()
        lay.addWidget(self.txt, 1)
        return w

    def _stats_html(self):
        st = M.stats(self.gpkg)
        h = [tr_("<h3>Estatística dos assays</h3><table border=1 cellspacing=0 cellpadding=3>"
             "<tr><th>Elemento</th><th>n</th><th>mín.</th><th>P25</th><th>P50</th><th>média</th><th>média pond.</th>"
             "<th>P75</th><th>P90</th><th>P97,5</th><th>máx.</th><th>CV</th></tr>")]
        for s in st:
            h.append("<tr>" + "".join(f"<td>{x}</td>" for x in [
                html.escape(f"{s['elemento']} ({s['unidade']})"), s["n"], _n(s["min"]), _n(s["p25"]), _n(s["p50"]),
                _n(s["media"]), _n(s["media_pond"]), _n(s["p75"]), _n(s["p90"]), _n(s["p975"]), _n(s["max"]),
                _n(s["cv"])]) + "</tr>")
        h.append("</table>")
        els, R, n = M.correlation(self.gpkg)
        if R is not None:
            h.append(tr_("<h3>Correlação de Spearman ({0} intervalos com todos os elementos)</h3><table border=1 cellspacing=0 cellpadding=3><tr><th></th>").format(n)
                     + "".join(f"<th>{html.escape(e)}</th>" for e in els) + "</tr>")
            for i, e in enumerate(els):
                cells = []
                for j in range(len(els)):
                    v = float(R[i, j])
                    bg = "#b7e1a1" if v >= 0.7 and i != j else "#f4b6b6" if v <= -0.7 else "#eeeeee" if i == j else ""
                    cells.append(f"<td style='background:{bg}' align=right>{v:+.2f}</td>")
                h.append(f"<tr><th>{html.escape(e)}</th>{''.join(cells)}</tr>")
            h.append("</table>")
        else:
            h.append(tr_("<p>Correlação: elementos analisados juntos em poucos intervalos ({0}).</p>").format(n))
        el = self.cbEl2.currentData()
        th = M.thresholds(self.gpkg, el) if el else []
        if th:
            h.append(tr_("<h3>Limiares de anomalia – {0}</h3><table border=1 cellspacing=0 cellpadding=3><tr><th>Método</th><th>limiar</th><th>forte</th><th>n ≥ limiar</th></tr>").format(html.escape(el)))
            for t in th:
                h.append(f"<tr><td>{html.escape(t['name'])}</td><td>{_n(t['threshold'])}</td><td>{_n(t['strong'])}</td>"
                         f"<td>{t['n_anom']}</td></tr>")
            h.append(tr_("</table><p>Use um desses limiares como teor de corte na aba ao lado.</p>"))
        return "\n".join(h)

    def run_stats(self):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.txt.setHtml(self._stats_html())
        except Exception as e:  # noqa: BLE001
            self.txt.setPlainText(tr_("Não foi possível calcular: {0}").format(e))
        finally:
            QApplication.restoreOverrideCursor()

    def save_html(self):
        path, _ = QFileDialog.getSaveFileName(self, tr_("Relatório"), os.path.join(os.path.dirname(self.gpkg),
                                                                               "assays_estatistica.html"), "HTML (*.html)")
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("<html><head><meta charset='utf-8'><title>DHARMA – assays</title></head><body "
                         "style='font-family:sans-serif'>" + self._stats_html() + "</body></html>")
