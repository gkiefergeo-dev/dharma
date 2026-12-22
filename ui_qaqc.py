# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Aba QAQC: auditoria do banco, plano de amostragem, padrões/controles e avaliação analítica."""
from .core.i18n import tr_
import csv
import datetime
import os

from qgis.PyQt.QtCore import QByteArray, Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
    QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLineEdit, QMessageBox, QPushButton, QScrollArea,
    QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from . import ui_theme as T
from .core import fieldwork as F
from .core import io_tables
from .core import qaqc as Q
from .core import qaqc_report as QR
from .ui_about import CREDIT, metadata_value
from .ui_field import TABLE_FILTER, FieldBase

TITLE = "DHARMA"
LEVEL_COLOR = {"erro": "#d7191c", "falha": "#d7191c", "aviso": "#c77800", "info": "#5a6b7b",
               "reprovado": "#d7191c", "atenção": "#c77800", "aprovado": "#1a9641"}


def _table(headers, stretch=None):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setAlternatingRowColors(True)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    if stretch is not None:
        t.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
    t.setMinimumHeight(220)
    return t


def _fill(t, rows, color_col=None):
    t.setRowCount(len(rows))
    for i, r in enumerate(rows):
        for j, v in enumerate(r):
            it = QTableWidgetItem("" if v is None else (tr_(str(v)) if j == color_col else str(v)))
            if j == color_col and str(v) in LEVEL_COLOR:
                it.setForeground(QColor(LEVEL_COLOR[str(v)]))
                f = it.font()
                f.setBold(True)
                it.setFont(f)
            t.setItem(i, j, it)


def _scroll(w):
    sc = QScrollArea()
    sc.setWidgetResizable(True)
    sc.setWidget(w)
    return sc


class QaqcTab(QWidget):
    def __init__(self, dock):
        super().__init__()
        self.dock = dock
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.sub = QTabWidget()
        self.sub.setDocumentMode(True)
        self.audit = AuditBox(dock)
        self.plan = PlanBox(dock)
        self.controls = ControlsBox(dock)
        self.analysis = QcAnalysisBox(dock)
        for w, title, ic, tip in (
                (self.audit, "Auditoria", "mIconWarning.svg", tr_("Consistência do banco inteiro: furos, intervalos, survey, "
                                                              "amostras, resultados e coordenadas")),
                (self.plan, tr_("Plano de amostragem"), "mActionNewTable.svg", tr_("Numeração com padrões, brancos e "
                                                                          "duplicatas já nas posições")),
                (self.controls, tr_("Padrões e controles"), "mActionAddTable.svg", tr_("Biblioteca de padrões (CRM) e lista "
                                                                              "das amostras de controle")),
                (self.analysis, tr_("Avaliação"), "mActionCalculateField.svg", tr_("Gráficos de controle, brancos, "
                                                                          "duplicatas e aprovação dos lotes"))):
            self.sub.addTab(_scroll(w), T.icon(ic), title)
            self.sub.setTabToolTip(self.sub.count() - 1, tip)
        lay.addWidget(self.sub)

    def on_db(self):
        for w in (self.audit, self.plan, self.controls, self.analysis):
            w.on_db()


class AuditBox(FieldBase):
    def __init__(self, dock):
        super().__init__(dock)
        lay = QVBoxLayout(self)
        lay.addWidget(T.hint(
            tr_("Confere o banco inteiro antes de modelar ou reportar: HOLE-ID duplicado, dados sem collar, intervalos "
            "invertidos, sobrepostos ou além do furo, lacunas na descrição, desvios bruscos no survey, teores "
            "negativos, unidades misturadas, amostras sem resultado (e vice-versa), controles sem padrão ou sem "
            "original e coordenadas longe da área do projeto.")))
        lay.addWidget(self.banner())
        row = QHBoxLayout()
        b = T.style_button(QPushButton(tr_("Auditar banco")), "mActionCheckGeometry.svg", "primary", min_h=34)
        b.clicked.connect(self.run)
        row.addWidget(b)
        b2 = T.style_button(QPushButton(tr_("Exportar (CSV)")), "mActionSharingExport.svg")
        b2.clicked.connect(self.export)
        row.addWidget(b2)
        lay.addLayout(row)
        self.lbl = T.hint("")
        lay.addWidget(self.lbl)
        self.tbl = _table([tr_("Nível"), tr_("Tabela"), "Registro", "Problema"], stretch=3)
        self.tbl.setMinimumHeight(360)
        lay.addWidget(self.tbl)
        self.rows = []

    def on_db(self):
        self.update_banner()

    def run(self):
        if not self.need_db():
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.rows = Q.audit(self.gpkg, Q.project_area(self.gpkg))
        except Exception as e:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, TITLE, tr_("Falha na auditoria:\n{0}").format(e))
            return
        QApplication.restoreOverrideCursor()
        _fill(self.tbl, [(r["nivel"], r["tabela"], r["id"], r["msg"]) for r in self.rows], color_col=0)
        n = {k: sum(r["nivel"] == k for r in self.rows) for k in ("erro", "aviso", "info")}
        self.lbl.setText(tr_("<b>{0}</b> erro(s) · <b>{1}</b> aviso(s) · {2} informação(ões).").format(n['erro'], n['aviso'], n['info'])
                         + (tr_(" Banco sem problemas encontrados.") if not self.rows else ""))

    def export(self):
        if not self.rows:
            return
        path, _ = QFileDialog.getSaveFileName(self, tr_("Salvar auditoria"), os.path.join(
            os.path.dirname(self.gpkg), "dharma_auditoria.csv"), "CSV (*.csv)")
        if path:
            with open(path, "w", newline="", encoding="utf-8-sig") as fh:
                w = csv.writer(fh, delimiter=";")
                w.writerow(["nivel", "tabela", "registro", "problema"])
                w.writerows([(r["nivel"], r["tabela"], r["id"], r["msg"]) for r in self.rows])


class PlanBox(FieldBase):
    def __init__(self, dock):
        super().__init__(dock)
        lay = QVBoxLayout(self)
        lay.addWidget(T.hint(
            tr_("Gera a sequência de etiquetas com os controles já posicionados (padrão da indústria: cerca de 1 em 20 "
            "para cada tipo). Duplicatas apontam para a amostra anterior. Os controles podem ser gravados no banco "
            "(tabela qc_samples) para a avaliação depois que os resultados chegarem.")))
        lay.addWidget(self.banner())
        g = QGroupBox(tr_("Numeração"))
        f = QFormLayout(g)
        self.edPrefix = QLineEdit("DH")
        self.spStart = QSpinBox()
        self.spStart.setRange(0, 99_999_999)
        self.spStart.setValue(1)
        self.spDigits = QSpinBox()
        self.spDigits.setRange(1, 9)
        self.spDigits.setValue(5)
        self.spN = QSpinBox()
        self.spN.setRange(1, 100000)
        self.spN.setValue(200)
        f.addRow("Prefixo", self.edPrefix)
        f.addRow(tr_("Primeiro número"), self.spStart)
        f.addRow(tr_("Dígitos"), self.spDigits)
        f.addRow(tr_("Amostras regulares"), self.spN)
        lay.addWidget(g)
        g = QGroupBox("Controles")
        f = QFormLayout(g)
        self.spCrm, self.spBlank, self.spDup = QSpinBox(), QSpinBox(), QSpinBox()
        for sp in (self.spCrm, self.spBlank, self.spDup):
            sp.setRange(0, 200)
            sp.setValue(20)
            sp.setPrefix(tr_("1 a cada "))
            sp.setSpecialValueText(tr_("não inserir"))
        f.addRow(tr_("Padrão (CRM)"), self.spCrm)
        f.addRow("Branco", self.spBlank)
        f.addRow("Duplicata", self.spDup)
        self.cbDup = QComboBox()
        for k in ("field_dup", "coarse_dup", "pulp_dup"):
            self.cbDup.addItem(Q.TYPE_NAMES[k], k)
        f.addRow(tr_("Tipo de duplicata"), self.cbDup)
        self.edCrms = QLineEdit()
        self.edCrms.setPlaceholderText(tr_("ex.: CDN-GS-1P5, G310-6 (alternam na sequência)"))
        f.addRow(tr_("Padrões"), self.edCrms)
        self.ckRandom = QCheckBox(tr_("Variar a posição dentro de cada bloco (o laboratório não prevê os controles)"))
        f.addRow(self.ckRandom)
        self.ckBlank1 = QCheckBox(tr_("Começar o lote com um branco"))
        self.ckBlank1.setChecked(True)
        f.addRow(self.ckBlank1)
        self.edBatch = QLineEdit()
        self.edBatch.setPlaceholderText("remessa / lote (opcional)")
        f.addRow("Lote", self.edBatch)
        self.ckSave = QCheckBox(tr_("Gravar os controles no banco (qc_samples)"))
        self.ckSave.setChecked(True)
        f.addRow(self.ckSave)
        b = T.style_button(QPushButton("Gerar plano (CSV)"), "mActionFileSave.svg", "primary", min_h=34)
        b.clicked.connect(self.run)
        f.addRow(b)
        self.lbl = T.hint("")
        f.addRow(self.lbl)
        lay.addWidget(g)
        lay.addStretch(1)

    def on_db(self):
        self.update_banner()
        if self.gpkg:
            stds = sorted({k[0] for k in Q.standards(self.gpkg)})
            if stds and not self.edCrms.text():
                self.edCrms.setText(", ".join(stds))

    def run(self):
        crms = [c.strip() for c in self.edCrms.text().split(",") if c.strip()]
        if self.spCrm.value() and not crms:
            QMessageBox.warning(self, TITLE, tr_("Informe pelo menos um padrão (CRM) ou desligue a inserção de padrões."))
            return
        rows = Q.sampling_plan(self.edPrefix.text().strip(), self.spStart.value(), self.spN.value(),
                               self.spDigits.value(), self.spCrm.value(), self.spBlank.value(), self.spDup.value(),
                               self.cbDup.currentData(), crms, self.ckRandom.isChecked(),
                               seed=datetime.datetime.now().microsecond, first_blank=self.ckBlank1.isChecked())
        base = os.path.dirname(self.gpkg) if self.gpkg else os.path.expanduser("~")
        path, _ = QFileDialog.getSaveFileName(self, tr_("Salvar plano de amostragem"), os.path.join(
            base, f"plano_amostragem_{rows[0]['sample_id']}.csv"), "CSV (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh, delimiter=";")
            w.writerow(["seq", "sample_id", "controle", "amostra_original", "padrao", "lote"])
            for r in rows:
                w.writerow([r["seq"], r["sample_id"], Q.TYPE_NAMES.get(r["qc_type"], "amostra"), r["parent_id"],
                            r["standard_id"], self.edBatch.text()])
        n_qc = sum(1 for r in rows if r["qc_type"])
        msg = tr_("{0} etiquetas ({1} amostras + {2} controles, {3:.0f}%).").format(len(rows), len(rows) - n_qc, n_qc, 100 * n_qc / len(rows))
        if self.ckSave.isChecked() and self.gpkg and os.path.exists(self.gpkg):
            F.ensure_schema(self.gpkg)
            n_new = Q.save_plan(self.gpkg, rows, self.edBatch.text(), "plano DHARMA")
            msg += tr_(" {0} controle(s) gravado(s) no banco.").format(n_new)
            if n_new < n_qc:
                msg += tr_(" {0} já existiam (mesma etiqueta) e foram mantidos.").format(n_qc - n_new)
        self.lbl.setText(msg + tr_("<br>Arquivo: {0}").format(os.path.basename(path)))
        self.spStart.setValue(self.spStart.value() + len(rows))


class ControlsBox(FieldBase):
    def __init__(self, dock):
        super().__init__(dock)
        lay = QVBoxLayout(self)
        lay.addWidget(T.hint(
            tr_("Biblioteca de padrões: valor certificado e desvio-padrão por elemento, do certificado do fornecedor "
            "(colunas: padrão, elemento, valor, DP, unidade). Os controles da geoquímica de superfície vêm do campo "
            "'Controle (QA/QC)' das amostras; os de sondagem e trincheira, da lista de controles (gerada pelo plano "
            "ou importada: amostra, tipo, original, padrão, lote).")))
        lay.addWidget(self.banner())
        row = QHBoxLayout()
        b = T.style_button(QPushButton(tr_("Importar padrões…")), "mActionSharingImport.svg", "primary")
        b.clicked.connect(lambda: self.do_import("qc_standards"))
        row.addWidget(b)
        b = T.style_button(QPushButton(tr_("Importar lista de controles…")), "mActionSharingImport.svg")
        b.clicked.connect(lambda: self.do_import("qc_samples"))
        row.addWidget(b)
        lay.addLayout(row)
        lay.addWidget(T.step(tr_("Padrões cadastrados")))
        self.tblStd = _table([tr_("Padrão"), "Elemento", tr_("Valor"), "DP", "Unidade", "Fornecedor"])
        self.tblStd.setMinimumHeight(180)
        lay.addWidget(self.tblStd)
        self.lbl = T.hint("")
        lay.addWidget(self.lbl)
        lay.addStretch(1)

    def on_db(self):
        self.update_banner()
        self.tblStd.setRowCount(0)
        if not self.gpkg:
            return
        try:
            F.ensure_schema(self.gpkg)
        except Exception:  # noqa: BLE001 – banco antigo sem CRS: só mostra vazio
            return
        rows = F.query(self.gpkg, "SELECT standard_id, element, value, sd, units, provider FROM qc_standards "
                                  "ORDER BY standard_id, element")
        _fill(self.tblStd, rows)
        reg = Q.qc_registry(self.gpkg)
        cnt = {}
        for r in reg.values():
            cnt[r["type"]] = cnt.get(r["type"], 0) + 1
        self.lbl.setText("Controles registrados: " + (", ".join(f"{n} {Q.TYPE_NAMES[k].lower()}" for k, n in cnt.items())
                                                       or "nenhum") + ".")

    def do_import(self, table):
        if not self.need_db():
            return
        path, _ = QFileDialog.getOpenFileName(self, tr_("Importar"), "", TABLE_FILTER)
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
            F.ensure_schema(self.gpkg)
            n, bad = Q.import_table(self.gpkg, table, headers, data)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, TITLE, tr_("Não foi possível importar:\n{0}").format(e))
            return
        self.on_db()
        msg = tr_("{0} linha(s) importada(s).").format(n)
        if bad:
            msg += tr_("\n\n{0} linha(s) com problema:\n").format(len(bad)) + "\n".join(bad[:10])
        QMessageBox.information(self, TITLE, msg)


class QcAnalysisBox(FieldBase):
    def __init__(self, dock):
        super().__init__(dock)
        lay = QVBoxLayout(self)
        lay.addWidget(T.hint(
            tr_("Avalia os controles de um elemento: padrões (±2 DP aviso, ±3 DP falha, regra 2-2s, viés, troca de "
            "etiqueta), brancos (contaminação e arraste) e duplicatas (HARD: 90% dos pares abaixo de 30% campo, "
            "20% preparação, 10% polpa). Aprova ou reprova cada lote/certificado.")))
        lay.addWidget(self.banner())
        g = QGroupBox(tr_("Parâmetros"))
        f = QFormLayout(g)
        self.cbEl = QComboBox()
        f.addRow("Elemento", self.cbEl)
        self.spDl = QDoubleSpinBox()
        self.spDl.setDecimals(4)
        self.spDl.setRange(0, 1e6)
        self.spDl.setSpecialValueText(tr_("do certificado / automático"))
        f.addRow(tr_("Limite de detecção"), self.spDl)
        r = QHBoxLayout()
        self.spBw, self.spBf, self.spDx = QDoubleSpinBox(), QDoubleSpinBox(), QDoubleSpinBox()
        for sp, v, tip in ((self.spBw, 3, "aviso"), (self.spBf, 5, "falha"), (self.spDx, 10, tr_("mín. duplicatas"))):
            sp.setRange(1, 100)
            sp.setValue(v)
            sp.setSuffix("× LD")
            sp.setToolTip(tip)
        r.addWidget(T.hint(tr_("branco: aviso")))
        r.addWidget(self.spBw)
        r.addWidget(T.hint("falha"))
        r.addWidget(self.spBf)
        f.addRow(r)
        f.addRow(tr_("Duplicatas a partir de"), self.spDx)
        row = QHBoxLayout()
        b = T.style_button(QPushButton("Avaliar"), "mActionCalculateField.svg", "primary", min_h=34)
        b.clicked.connect(self.run)
        row.addWidget(b)
        b = T.style_button(QPushButton(tr_("Relatório QAQC (HTML)")), "mActionFileSave.svg", "accent", min_h=34)
        b.clicked.connect(self.report)
        row.addWidget(b)
        b = T.style_button(QPushButton(tr_("Relatório de validação (PDF)")), "mActionSaveAsPDF.svg", "accent", min_h=34,
                           tooltip=tr_("Auditoria do banco + QAQC de todos os elementos com controles, com tabelas e "
                                   "gráficos, num PDF (os gráficos também ficam em PNG)"))
        b.clicked.connect(self.report_pdf)
        row.addWidget(b)
        f.addRow(row)
        lay.addWidget(g)
        self.lbl = T.hint("")
        lay.addWidget(self.lbl)
        lay.addWidget(T.step("Lotes"))
        self.tblB = _table(["Lote / certificado", "Controles", "Falhas", "Avisos", tr_("Situação")])
        self.tblB.setMinimumHeight(150)
        lay.addWidget(self.tblB)
        lay.addWidget(T.step("Ocorrências"))
        self.tblI = _table(["Lote", tr_("Nível"), tr_("Amostra"), tr_("Descrição")], stretch=3)
        lay.addWidget(self.tblI)
        lay.addWidget(T.step(tr_("Gráficos de QAQC")))
        lay.addWidget(T.hint(tr_("Padrões: gráfico de controle de cada padrão, escore z de todos em sequência e viés por "
                             "padrão. Brancos: sequência e arraste da amostra anterior. Duplicatas: original × "
                             "duplicata com as linhas HARD, HARD por posto, Thompson–Howarth e diferença relativa. "
                             "Check assays (2º laboratório): dispersão com 1:1 e regressão RMA, Q-Q e diferença "
                             "relativa.")))
        cr = QHBoxLayout()
        self.cbChart = QComboBox()
        self.cbChart.currentIndexChanged.connect(self._show_chart)
        cr.addWidget(self.cbChart, 1)
        bsave = T.style_button(QPushButton(tr_("Salvar gráficos (SVG e PNG)")), "mActionFileSave.svg",
                               tooltip=tr_("Grava todos os gráficos em SVG e PNG (Word, PowerPoint, navegador, Inkscape)"))
        bsave.clicked.connect(self.save_charts)
        cr.addWidget(bsave)
        lay.addLayout(cr)
        self.charts = []
        self.svg = None
        try:
            from qgis.PyQt.QtSvg import QSvgWidget
            self.svg = QSvgWidget()
            self.svg.setMinimumHeight(300)
            lay.addWidget(self.svg)
        except ImportError:   # QtSvg ausente: gráficos só no relatório e nos arquivos SVG
            lay.addWidget(T.hint(tr_("Visualização indisponível nesta instalação do QGIS (QtSvg); use o relatório.")))
        self.res = None

    def on_db(self):
        self.update_banner()
        cur = self.cbEl.currentText()
        self.cbEl.clear()
        if self.gpkg and os.path.exists(self.gpkg):
            keys = Q.element_keys(self.gpkg)
            self.cbEl.addItems(keys)
            if cur in keys:
                self.cbEl.setCurrentText(cur)

    def params(self):
        return {"blank_warn": self.spBw.value(), "blank_fail": self.spBf.value(), "dup_min_x": self.spDx.value()}

    def run(self):
        if not self.need_db():
            return None
        key = self.cbEl.currentText()
        if not key:
            QMessageBox.warning(self, TITLE, tr_("Nenhum resultado analítico no banco."))
            return None
        p = self.params()
        self.res = Q.analyze(self.gpkg, key, self.spDl.value() or None, p["blank_warn"], p["blank_fail"],
                             p["dup_min_x"])
        r = self.res
        if not r["counts"]:
            self.lbl.setText(tr_("Nenhuma amostra de controle com resultado para esse elemento. Cadastre os controles "
                             "(Padrões e controles) ou marque o campo 'Controle (QA/QC)' das amostras de geoquímica."))
        else:
            nb = {s: sum(b["status"] == s for b in r["batches"].values()) for s in ("aprovado", "atenção", "reprovado")}
            self.lbl.setText(tr_("<b>{0}</b> · LD {1} ({2}) · inserção {3:.1f}% · lotes: <span style='color:#1a9641'>{4} aprovado(s)</span>, <span style='color:#c77800'>{5} em atenção</span>, <span style='color:#d7191c'>{6} reprovado(s)</span>.").format(key, QR._f(r['dl']), r['dl_src'], r['insertion'], nb['aprovado'], nb['atenção'], nb['reprovado']))
        _fill(self.tblB, [(b, s["n_qc"], s["fail"], s["warn"], s["status"])
                          for b, s in sorted(r["batches"].items())], color_col=4)
        _fill(self.tblI, [(i["lote"], i["nivel"], i["amostra"], i["msg"]) for i in r["issues"]], color_col=1)
        unit = Q.split_key(r["key"])[1] or ""
        self.charts = QR.charts(r, self.params(), {"pct": "%", "gt": "g/t"}.get(unit, unit))
        self.cbChart.blockSignals(True)
        self.cbChart.clear()
        self.cbChart.addItems([n for n, _ in self.charts])
        self.cbChart.blockSignals(False)
        self._show_chart()
        return r

    def _show_chart(self):
        if self.svg is None:
            return
        i = self.cbChart.currentIndex()
        if 0 <= i < len(self.charts):
            svg = self.charts[i][1]
            self.svg.load(QByteArray(svg.encode("utf-8")))
            import re
            m = re.search(r'width="(\d+)" height="(\d+)"', svg)
            if m:
                w, h = int(m.group(1)), int(m.group(2))
                self.svg.setFixedHeight(int(min(self.width() - 20, w * 1.3) * h / w) if self.width() > 100 else h)
        else:
            self.svg.load(QByteArray(b"<svg xmlns='http://www.w3.org/2000/svg' width='10' height='10'/>"))

    def save_charts(self):
        if not self.charts:
            QMessageBox.warning(self, TITLE, tr_("Rode a avaliação primeiro."))
            return
        folder = QFileDialog.getExistingDirectory(self, tr_("Pasta para os gráficos de QAQC"), os.path.dirname(self.gpkg))
        if not folder:
            return
        import re
        key = re.sub(r"[^0-9A-Za-z_]+", "_", self.res["key"])
        for k, (name, svg) in enumerate(self.charts, 1):
            fn = re.sub(r"[^0-9A-Za-z]+", "_", io_tables.norm(name)).strip("_")
            with open(os.path.join(folder, f"qaqc_{key}_{k:02d}_{fn}.svg"), "w", encoding="utf-8") as fh:
                fh.write(svg)
            try:
                from .report_pdf import svg_to_png
                svg_to_png(svg, os.path.join(folder, f"qaqc_{key}_{k:02d}_{fn}.png"))
            except Exception:  # noqa: BLE001 # nosec B110 - sem QtSvg fica só o SVG
                pass
        QMessageBox.information(self, TITLE, tr_("{0} gráfico(s) salvo(s) em SVG e PNG em:\n{1}").format(len(self.charts), folder))

    def validation_html(self):
        """Auditoria do banco + QAQC de cada elemento com controles."""
        import html as H
        import re
        now = datetime.datetime.now().strftime("%d/%m/%Y %H:%M")
        o = [tr_("<h1>Relatório de validação do banco de dados</h1><p>{0} · {1}<br>Gerado pelo plugin DHARMA v{2} para QGIS · {3}.</p>").format(H.escape(os.path.basename(self.gpkg)), now, metadata_value('version'), H.escape(CREDIT))]
        aud = Q.audit(self.gpkg, Q.project_area(self.gpkg))
        ne = sum(a["nivel"] == "erro" for a in aud)
        nw = sum(a["nivel"] == "aviso" for a in aud)
        o.append(tr_("<h2>1. Auditoria do banco</h2><p><b>{0}</b> erro(s) e <b>{1}</b> aviso(s) em collar, survey, litologia, assays, amostras e trincheiras. ").format(ne, nw) + (tr_("Nenhum problema encontrado.") if not aud else "") +
                 "</p>")
        if aud:
            o.append(tr_("<table border='1' cellspacing='0' cellpadding='2'><tr><th>Nível</th><th>Tabela</th>"
                     "<th>Furo / id</th><th>Descrição</th></tr>"))
            for a in aud[:300]:
                col = "#d7191c" if a["nivel"] == "erro" else "#c77800"
                o.append(f"<tr><td style='color:{col}'>{a['nivel']}</td><td>{H.escape(a['tabela'])}</td>"
                         f"<td>{H.escape(a['id'])}</td><td>{H.escape(a['msg'])}</td></tr>")
            o.append("</table>" + (tr_("<p>(+ {0} itens; lista completa na aba Auditoria)</p>").format(len(aud) - 300)
                                    if len(aud) > 300 else ""))
        p = self.params()
        sec, n_el = 2, 0
        for key in Q.element_keys(self.gpkg):
            res = Q.analyze(self.gpkg, key, None, p["blank_warn"], p["blank_fail"], p["dup_min_x"])
            if not res["counts"]:
                continue
            n_el += 1
            body = QR.page(os.path.basename(self.gpkg), res, p, "", now)
            body = re.sub(r"(?s)^.*?<body>", "", body)
            body = re.sub(r"(?s)</body>.*$", "", body)
            body = body.replace("<h2>", "<h3>").replace("</h2>", "</h3>")
            body = body.replace("<h1>Relatório de QAQC – ", f"<h2>{sec}. QAQC – ", 1).replace("</h1>", "</h2>", 1)
            o.append(body)
            sec += 1
        if not n_el:
            o.append(tr_("<h2>2. QAQC</h2><p>Nenhum elemento com amostras de controle (padrões, brancos ou duplicatas) "
                     "cadastradas.</p>"))
        return "\n".join(o), ne, nw, n_el

    def report_pdf(self):
        if not self.need_db():
            return None
        path, _ = QFileDialog.getSaveFileName(self, tr_("Relatório de validação (PDF)"), os.path.join(
            os.path.dirname(self.gpkg), "relatorio_validacao.pdf"), "PDF (*.pdf)")
        if not path:
            return None
        from qgis.PyQt.QtWidgets import QApplication
        from .report_pdf import html_to_pdf, svgs_to_imgs
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            body, ne, nw, n_el = self.validation_html()
            img_dir = os.path.splitext(path)[0] + "_graficos"
            body, pngs = svgs_to_imgs(body, img_dir, "qaqc")
            html_to_pdf("<html><body>" + body + "</body></html>", path, tr_("Relatório de validação – DHARMA"))
        except Exception as e:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, TITLE, tr_("Não foi possível gerar o PDF:\n{0}").format(e))
            return None
        QApplication.restoreOverrideCursor()
        QMessageBox.information(self, TITLE, f"Relatório salvo em:\n{path}\n\nAuditoria: {ne} erro(s), {nw} aviso(s); "
                                f"QAQC de {n_el} elemento(s); {len(pngs)} gráfico(s) também em PNG em\n{img_dir}")
        return path

    def report(self):
        r = self.run()
        if r is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, tr_("Salvar relatório de QAQC"), os.path.join(
            os.path.dirname(self.gpkg), f"qaqc_{r['key']}.html"), "HTML (*.html)")
        if not path:
            return
        text = QR.page(os.path.basename(self.gpkg), r, self.params(),
                       tr_("Gerado pelo plugin DHARMA v{0} para QGIS · {1}.").format(metadata_value('version'), CREDIT),
                       datetime.datetime.now().strftime("%d/%m/%Y %H:%M"))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        QMessageBox.information(self, TITLE, tr_("Relatório salvo em:\n{0}").format(path))
