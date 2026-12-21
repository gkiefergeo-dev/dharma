# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Data Intelligence · Exportar: relatório HTML, planilha Excel com as justificativas, tabelas CSV
e poligonais REPEM (CSV de coordenadas em lote) das áreas livres."""
from .core.i18n import tr_
import datetime
import os
import re

from osgeo import ogr, osr
from qgis.core import QgsFillSymbol, QgsPalLayerSettings, QgsProject, QgsTextFormat, QgsVectorLayer, \
    QgsVectorLayerSimpleLabeling
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QApplication, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from . import ui_theme as T
from .core import intel as I
from .core import repem as RP
from .core import targeting as TG
from .core import xlsx
from .ui_about import CREDIT, metadata_value

TITLE = "DHARMA"


def _slug(t):
    t = I._plain(t)
    return re.sub(r"[^a-z0-9]+", "_", t).strip("_")[:20]


class ExportPanel(QWidget):
    def __init__(self, tab):
        super().__init__()
        self.tab = tab
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        g = QGroupBox(tr_("Relatórios"))
        gl = QVBoxLayout(g)
        gl.addWidget(T.tip_box(
            tr_("Exportar"),
            tr_("Leve o resultado para fora do QGIS. Tudo segue o ranking (1 = melhor) e só critérios geológicos."),
            [tr_("<b>Planilha Excel</b>: áreas potenciais em ordem, com a nota, a <b>justificativa</b> e a nota de cada "
             "critério; potencial por bem, ocorrências, processos e pesos"),
             tr_("<b>Relatório HTML</b> para ler, imprimir ou salvar em PDF"),
             tr_("<b>Tabelas CSV</b> de tudo o que entrou na análise"),
             tr_("<b>REPEM</b> (abaixo): poligonais N–S/L–O das áreas livres em CSV de coordenadas e memorial")]))
        row = QHBoxLayout()
        b = T.style_button(QPushButton("Planilha Excel"), "mActionAddTable.svg", "primary", min_h=34)
        b.clicked.connect(self.export_xlsx)
        row.addWidget(b)
        b = T.style_button(QPushButton(tr_("Relatório HTML")), "mActionFileSave.svg", "accent", min_h=34)
        b.clicked.connect(tab.export_report)
        row.addWidget(b)
        b = T.style_button(QPushButton("Tabelas CSV"), "mActionSharingExport.svg", min_h=34)
        b.clicked.connect(tab.export_csv)
        row.addWidget(b)
        gl.addLayout(row)
        lay.addWidget(g)

        g = QGroupBox(tr_("REPEM · requerimento de pesquisa das áreas livres"))
        f = QFormLayout(g)
        f.addRow(T.hint(
            tr_("Gera, para cada área livre marcada, uma poligonal com lados só N–S/L–O verdadeiros, inscrita na área "
            "livre (não encosta nos processos vizinhos), em SIRGAS 2000, com o 1º vértice como ponto de amarração. "
            "Acima do limite de área, a área é dividida em mais de um requerimento. Sai o CSV de coordenadas em lote "
            "(sinal; graus; minutos; segundos; milésimos – latitude e longitude), o memorial e a camada no mapa. "
            "<b>Confira no REPEM antes de protocolar</b>: a ANM é a referência final para a área livre.")))
        self.lst = QListWidget()
        self.lst.setMinimumHeight(160)
        f.addRow(self.lst)
        row = QHBoxLayout()
        ball = QPushButton(tr_("Marcar as 3 melhores"))
        ball.clicked.connect(lambda: self._mark_top(3))
        bnone = QPushButton("Desmarcar")
        bnone.clicked.connect(lambda: self._mark(()))
        row.addWidget(ball)
        row.addWidget(bnone)
        row.addStretch(1)
        f.addRow(row)
        self.cbLimit = QComboBox()
        for v, lab in RP.LIMITS:
            self.cbLimit.addItem(lab, v)
        f.addRow(tr_("Área máxima"), self.cbLimit)
        self.spCell = QDoubleSpinBox()
        self.spCell.setRange(0.5, 30)
        self.spCell.setDecimals(1)
        self.spCell.setValue(3.0)
        self.spCell.setSuffix(tr_(" ″ de arco"))
        self.spCell.setToolTip(tr_("Passo da grade em segundos de arco (≈ 30 m por segundo). Maior = menos vértices e "
                               "um pouco menos de área."))
        f.addRow(tr_("Passo da poligonal"), self.spCell)
        b = T.style_button(QPushButton("Gerar poligonais REPEM"), "mActionNewVectorLayer.svg", "primary", min_h=34)
        b.clicked.connect(self.export_repem)
        f.addRow(b)
        self.lbl = T.hint("")
        f.addRow(self.lbl)
        lay.addWidget(g)

    # ------------------------------------------------------------------
    def _free_rows(self):
        res = self.tab.res or {}
        tg = (res.get("targeting") or {}).get("rows")
        if tg:
            return [r for r in tg if r["tipo"] == "Área livre"]
        return [r for r in res.get("targets", []) if r["tipo"] == "Área livre"]

    def on_result(self):
        self.lst.clear()
        for i, r in enumerate(sorted(self._free_rows(), key=lambda r: r["rank"]), 1):
            it = QListWidgetItem(tr_("priority_{0}  ·  {1}  · {2:.0f} ha · nota {3:.0f}  (#{4} no ranking geral)").format(i, tr_(r['bem']), r['area_ha'], r['nota'], r['rank']))
            it.setData(Qt.ItemDataRole.UserRole, r["rank"])
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Unchecked)
            self.lst.addItem(it)
        self._mark_top(3)

    def _mark_top(self, n):
        """Marca as n melhores áreas livres do ranking (a lista já está em ordem)."""
        for i in range(self.lst.count()):
            self.lst.item(i).setCheckState(Qt.CheckState.Checked if i < n else Qt.CheckState.Unchecked)

    def _mark(self, _classes):
        self._mark_top(0)

    # ------------------------------------------------------------------ REPEM
    def export_repem(self):
        if not self.tab.res:
            return
        free = sorted(self._free_rows(), key=lambda r: r["rank"])
        prio = {r["rank"]: i for i, r in enumerate(free, 1)}   # 1 = melhor área livre
        rows = {r["rank"]: r for r in free}
        sel = [rows[k] for k in (self.lst.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.lst.count())
                                 if self.lst.item(i).checkState() == Qt.CheckState.Checked) if k in rows]
        if not sel:
            QMessageBox.warning(self, TITLE, tr_("Marque pelo menos uma área livre."))
            return
        folder = QFileDialog.getExistingDirectory(self, tr_("Pasta para os arquivos do REPEM"), self.tab._default_dir())
        if not folder:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        out, problems = [], []
        try:
            for r in sel:
                parts = RP.orthogonal_parts(r["geom"], self.spCell.value(), self.cbLimit.currentData())
                if not parts:
                    problems.append(tr_("#{0}: área livre estreita demais para uma poligonal com esse passo").format(r['rank']))
                for k, p in enumerate(parts, 1):
                    chk = RP.check(p["vertices"])
                    if chk:
                        problems.append(f"#{r['rank']}-{k}: " + "; ".join(chk))
                        continue
                    base = f"priority_{prio[r['rank']]}" + (f"_parte{k}" if len(parts) > 1 else "")
                    r = dict(r, prioridade=prio[r["rank"]])
                    with open(os.path.join(folder, base + ".csv"), "w", encoding="utf-8", newline="") as fh:
                        fh.write("\r\n".join(RP.csv_lines(p["vertices"])) + "\r\n")
                    self._memorial(os.path.join(folder, base + "_memorial.txt"), r, k, len(parts), p)
                    out.append((r, k, p, base))
            if out and self.tab.gpkg_out:
                self._layer(out)
        except Exception as e:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, TITLE, tr_("Falha ao gerar as poligonais:\n{0}").format(e))
            return
        QApplication.restoreOverrideCursor()
        tot = sum(p["area_ha"] for _, _, p, _ in out)
        tot_t = f"{tot:,.0f}".replace(",", ".")
        names = ", ".join(f"{b}.csv" for _, _, _, b in out[:6]) + (" …" if len(out) > 6 else "")
        msg = (tr_("{0} poligonal(is) para {1} área(s) livre(s), {2} ha no total.\nArquivos priority_N.csv (N = prioridade entre as áreas livres, 1 = melhor) e memoriais: {3}\nPasta: {4}").format(len(out), len(sel), tot_t, names, folder))
        if problems:
            msg += tr_("\n\nAtenção:\n") + "\n".join(problems[:10])
        self.lbl.setText(msg.replace("\n", "<br>"))
        QMessageBox.information(self, TITLE, msg)

    def _memorial(self, path, r, k, n, p):
        lines = [tr_("DHARMA – poligonal para requerimento de pesquisa (REPEM)"),
                 tr_("Prioridade {0} entre as áreas livres (#{1} no ranking geral) · {2} · parte {3} de {4}").format(r.get('prioridade', '?'), r['rank'], tr_(r['bem']), k, n),
                 tr_("Área: {0:.2f} ha (SIRGAS 2000, cálculo na policônica)").format(p['area_ha']).replace(".", ","),
                 tr_("Vértices: {0} · ponto de amarração = vértice 1").format(len(p['vertices'])),
                 tr_("Justificativa do alvo: {0}").format(r.get('motivos') or r.get('justificativa', '')), "",
                 tr_("Vértice | Latitude | Longitude | Rumo para o próximo | Distância (m)")]
        for i, la, lo, rumo, d in RP.memorial(p["vertices"]):
            lines.append(f"{i:3d} | {la} | {lo} | {rumo} | {d:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."))
        lines += ["", tr_("Indicativo: confirme a área livre e as regras da substância no REPEM antes de protocolar."),
                  tr_("Gerado pelo plugin DHARMA v{0} · {1}.").format(metadata_value('version'), CREDIT)]
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

    def _layer(self, out):
        gp = self.tab.gpkg_out
        prj = QgsProject.instance()
        for lyr in list(prj.mapLayers().values()):
            if "layername=intel_repem" in lyr.source():
                prj.removeMapLayer(lyr.id())
        ds = ogr.Open(gp, 1)
        if ds.GetLayerByName("intel_repem") is not None:
            ds.DeleteLayer("intel_repem")
        s = osr.SpatialReference()
        s.ImportFromEPSG(4674)
        s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        lyr = ds.CreateLayer("intel_repem", s, ogr.wkbPolygon, ["OVERWRITE=YES"])
        for fn, ft in (("prioridade", ogr.OFTInteger), ("rank", ogr.OFTInteger), ("parte", ogr.OFTInteger), ("bem", ogr.OFTString),
                       ("area_ha", ogr.OFTReal), ("vertices", ogr.OFTInteger), ("arquivo", ogr.OFTString)):
            lyr.CreateField(ogr.FieldDefn(fn, ft))
        for r, k, p, base in out:
            f = ogr.Feature(lyr.GetLayerDefn())
            f.SetField("prioridade", int(r.get("prioridade") or 0))
            f.SetField("rank", int(r["rank"]))
            f.SetField("parte", k)
            f.SetField("bem", r["bem"])
            f.SetField("area_ha", float(p["area_ha"]))
            f.SetField("vertices", len(p["vertices"]))
            f.SetField("arquivo", base + ".csv")
            f.SetGeometry(p["geom"])
            lyr.CreateFeature(f)
        ds = None
        vl = QgsVectorLayer(f"{gp}|layername=intel_repem", "Poligonais REPEM", "ogr")
        vl.renderer().setSymbol(QgsFillSymbol.createSimple({"color": "15,155,189,40", "outline_color": "11,124,151",
                                                            "outline_width": "0.7"}))
        st = QgsPalLayerSettings()
        st.fieldName = "concat('priority_', \"prioridade\", if(\"parte\" > 1 or \"parte\" < 1, concat('-', \"parte\"), ''), ' · ', " \
                       "format_number(\"area_ha\", 0), ' ha')"
        st.isExpression = True
        fmt = QgsTextFormat()
        fmt.setSize(8)
        st.setFormat(fmt)
        vl.setLabeling(QgsVectorLayerSimpleLabeling(st))
        vl.setLabelsEnabled(True)
        prj.addMapLayer(vl, False)
        root = prj.layerTreeRoot()
        g = root.findGroup(self.tab.GROUP) or root.insertGroup(0, self.tab.GROUP)
        g.insertLayer(0, vl)

    # ------------------------------------------------------------------ Excel
    def export_xlsx(self):
        res = self.tab.res
        if not res:
            return
        path, _ = QFileDialog.getSaveFileName(self, tr_("Salvar planilha"), os.path.join(
            self.tab._default_dir(), "dharma_data_intelligence.xlsx"), "Excel (*.xlsx)")
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        try:
            xlsx.write(path, workbook(res), author=f"DHARMA v{metadata_value('version')} – Gustavo Kiefer")
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, TITLE, tr_("Não foi possível salvar a planilha:\n{0}").format(e))
            return
        QMessageBox.information(self, TITLE, tr_("Planilha salva em:\n{0}").format(path))


def workbook(res):
    """Abas da planilha da Data Intelligence (lista de dicts para core/xlsx.write)."""
    when = res.get("when") or datetime.datetime.now().strftime("%d/%m/%Y %H:%M")
    head = tr_("DHARMA – Data Intelligence · {0} · raio {1} · {2}").format(res.get('label', ''), I._fmt_r(res['radius_m']), when)
    sheets = []
    tg = res.get("targeting") or {}
    rows = tg.get("rows") or []
    if rows:
        crit = TG.CRITERIA
        headers = (["#", "Bem", "Nota (0–100)", tr_("Confiança"), tr_("Justificativa da nota"), "Alertas", tr_("Tipo"), tr_("Área (ha)"),
                    tr_("Processo"), tr_("Situação"), tr_("Unidade geológica"), tr_("Dist. ao projeto (km)"), tr_("Sobre restrição (%)")]
                   + [f"{lab} (0–100)" for _, lab, _, _ in crit])
        data = []
        for r in rows:
            data.append([r["rank"], r["bem"], r["nota"], r["confianca"], r["motivos"], r["alertas"], r["tipo"],
                         r["area_ha"], r["processo"], r["situacao"], r["unidade"], r.get("dist_km"),
                         r["restricao_pct"]]
                        + [None if r.get(f"c_{k}") is None else round(100 * r[f"c_{k}"], 0) for k, _, _, _ in crit])
        sheets.append({"name": tr_("Áreas potenciais"), "title": head, "headers": headers, "rows": data, "wrap": [4, 5],
                       "widths": [5, 14, 10, 10, 70, 36, 16, 10, 14, 26, 24, 10, 10] + [12] * len(crit)})
    else:
        data = [[r["rank"], r["tipo"], r["bem"], r["nota"], r["area_ha"], r["processo"], r["unidade"], r["dist_km"],
                 r["justificativa"]] for r in res.get("targets", [])]
        sheets.append({"name": tr_("Áreas potenciais"), "title": head,
                       "headers": ["#", tr_("Tipo"), "Bem", "Nota", tr_("Área (ha)"), tr_("Processo"), "Unidade", "Dist. (km)",
                                   "Justificativa"], "rows": data, "wrap": [8],
                       "widths": [5, 16, 12, 8, 10, 14, 24, 10, 70]})
    sheets.append({"name": tr_("Potencial por bem"), "title": head,
                   "headers": ["Bem mineral", "Nota (0–100)", tr_("Confiança"), tr_("Linhas de evidência"),
                               tr_("Ocorrências e depósitos (0–1)"), tr_("Lavras do bem (0–1)"), "Litologia (0–1)", tr_("Evidências")],
                   "rows": [[p["bem"], p["nota"], p["confianca"], p["linhas"], p["s_occ"], p["s_claim"], p["s_litho"],
                             p["evidencias"]] for p in res["potential"]],
                   "wrap": [7], "widths": [16, 10, 10, 10, 12, 12, 12, 90]})
    sheets.append({"name": "Ocorrências", "title": head,
                   "headers": ["Fonte", tr_("Substâncias"), tr_("Importância"), "Status", "Hospedeira", "Local", tr_("Município/UF"),
                               "Dist. (km)", "Confirmada USGS", "Link"],
                   "rows": [[o.get("fonte"), o["substancias"], o["importancia"], o["status"], o["hospedeira"],
                             o["toponimia"], o["municipio"], o["dist_km"], o.get("confirmado_usgs"), o.get("url")]
                            for o in res["occurrences"]],
                   "widths": [12, 28, 12, 14, 24, 24, 16, 9, 9, 30]})
    sheets.append({"name": tr_("Processos"), "title": head,
                   "headers": [tr_("Processo"), "Fase", tr_("Substância"), "Titular", "Uso", tr_("Área (ha)"), tr_("Do projeto"), "Dist. (km)",
                               tr_("Último evento")],
                   "rows": [[c["processo"], c["fase"], c["substancia"], c["titular"], c["uso"], c["area_ha"],
                             int(bool(c["do_projeto"])), c["dist_km"], c.get("evento")] for c in res["claims"]],
                   "wrap": [8], "widths": [14, 24, 22, 32, 14, 10, 8, 9, 50]})
    W = tg.get("weights") or {}
    prm = tg.get("params") or {}
    crit_rows = [[lab, round(100 * W.get(k, 0), 1), tip] for k, lab, _w, tip in TG.CRITERIA]
    crit_rows += [["", None, ""],
                  ["Ordem", None, tr_("1 = melhor nota; disponibilidades com prioridade já declarada a terceiro vão para o "
                                  "fim da lista")],
                  [tr_("Potencial por bem"), None, tr_("45% ocorrências e depósitos (Geobank e USGS) + 30% litologia + 25% "
                                              "lavras do bem; processos de pesquisa não pontuam")],
                  [tr_("Geoquímica"), None, ", ".join(prm.get("geochem") or []) or tr_("sem geoquímica do projeto")],
                  [tr_("Aviso"), None, TG.DISCLAIMER],
                  ["Autor", None, CREDIT]]
    sheets.append({"name": tr_("Critérios e pesos"), "title": head, "headers": [tr_("Critério"), "Peso (%)", tr_("O que mede")],
                   "rows": crit_rows, "wrap": [2], "widths": [26, 10, 100]})
    return sheets
