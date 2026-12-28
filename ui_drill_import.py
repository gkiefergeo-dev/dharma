# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Diálogo de importação do banco de sondagem completo (Collar, Survey, Litho, Assay)."""
from .core.i18n import tr_
import os

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QHBoxLayout, QHeaderView, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QTextBrowser,
    QVBoxLayout,
)

from . import ui_theme as T
from .core import drill_import as D
from .core import io_tables, schema
from .ui_colmap import confirm_mapping, saved_mapping
import logging
_LOG = logging.getLogger("dharma")

FILTER = io_tables.FILE_FILTER
TCHOICES = [("collar", "Collar"), ("survey", "Survey"), ("litho", "Litho"), ("assays", "Assay"),
            (None, tr_("— não importar —"))]


class DrillImportDialog(QDialog):

    def __init__(self, dock, only=None):
        super().__init__(dock)
        self.dock = dock
        self.only = only                     # importação de uma tabela só (Survey, Litho ou Assay)
        self.choices = [c for c in TCHOICES if c[0] in (only, None)] if only else TCHOICES
        self.plans = []
        self.setWindowTitle(tr_("DHARMA · Importar {0}").format(D.LABEL[only]) if only else tr_("DHARMA · Importar banco de sondagem"))
        self.resize(820, 560)
        lay = QVBoxLayout(self)
        if only:
            lay.addWidget(T.hint(
                tr_("Importa só a tabela <b>{0}</b> para o banco aberto (os furos precisam existir no Collar do banco). Mesmas regras da importação completa: colunas reconhecidas pelo nome (confira em <i>Conferir…</i>), validação, relatório de erros").format(D.LABEL[only])
                + (tr_(", Assay longo ou largo (uma coluna por elemento) e controles QAQC") if only == "assays" else "")
                + tr_(". Escolha um CSV ou uma aba do Excel.")))
        else:
            lay.addWidget(T.hint(
            tr_("Importa de uma vez as tabelas usuais de um banco de sondagem – <b>Collar, Survey, Litho e Assay</b> – "
            "exportadas de bancos de sondagem, softwares de modelagem, Excel ou outra fonte. Escolha os arquivos (CSV ou "
            "Excel; um Excel com várias abas também serve). O DHARMA reconhece cada tabela pelo nome e pelas colunas; "
            "confira a coluna <i>Importar como</i>. O Assay pode vir no formato longo (elemento + teor) ou largo "
            "(uma coluna por elemento: Au_ppm, Cu_pct, Fe %…).")))
        row = QHBoxLayout()
        b = T.style_button(QPushButton("Escolher arquivos…"), "mActionFileOpen.svg", "primary")
        b.clicked.connect(self.choose)
        row.addWidget(b)
        bc = T.style_button(QPushButton(tr_("Limpar")), "mActionDeleteSelected.svg")
        bc.clicked.connect(self.clear)
        row.addWidget(bc)
        row.addStretch(1)
        lay.addLayout(row)
        self.tbl = QTableWidget(0, 6)
        self.tbl.setHorizontalHeaderLabels([tr_("Arquivo / aba"), tr_("Importar como"), tr_("Linhas"), "Colunas reconhecidas",
                                            tr_("Pendência"), "Colunas"])
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.verticalHeader().setVisible(False)
        h = self.tbl.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.tbl, 1)
        self.ckNeg = QCheckBox(tr_("Valor negativo no Assay = abaixo do limite de detecção (−0,005 → <0,005)"))
        self.ckNeg.setToolTip(tr_("Convenção de bancos antigos. -99/-999 e códigos NS, IS, LNR sempre contam como "
                              "'sem análise' e não são gravados."))
        self.ckNeg.setChecked(True)
        lay.addWidget(self.ckNeg)
        self.lblCrs = T.hint(tr_("Datum/zona padrão do Collar (quando o arquivo não tiver as colunas): <b>{0}</b> · zona <b>{1}</b> (mude na aba Drilling, em Coordenadas de entrada).").format(dock.comboDatum.currentText(), dock.comboZone.currentText()))
        lay.addWidget(self.lblCrs)
        self.out = QTextBrowser()
        self.out.setMaximumHeight(170)
        self.out.setVisible(False)
        lay.addWidget(self.out)
        bb = QDialogButtonBox()
        self.btnCheck = bb.addButton("Validar", QDialogButtonBox.ButtonRole.ActionRole)
        self.btnGo = bb.addButton(tr_("Validar e importar"), QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton(QDialogButtonBox.StandardButton.Close)
        self.btnCheck.clicked.connect(lambda: self.run(write=False))
        self.btnGo.clicked.connect(lambda: self.run(write=True))
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._sync_buttons()

    # ------------------------------------------------------------------
    def clear(self):
        self.plans = []
        self.fill()

    def choose(self):
        paths, _ = QFileDialog.getOpenFileNames(self, tr_("Tabelas do banco de sondagem"), "", FILTER)
        if not paths:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        errs = []
        try:
            for p in paths:
                try:
                    sheets = io_tables.sheet_names(p) if io_tables.is_spreadsheet(p) else [None]
                    for sh in sheets or [None]:
                        pl = D.plan_file(p, sh)
                        if self.only and pl["table"] != self.only:
                            # um arquivo/aba só: é a tabela pedida; numa planilha com várias abas, só a que bate
                            pl["table"] = self.only if len(sheets or [None]) == 1 else None
                            D.describe(pl)
                        if pl["table"]:
                            saved = saved_mapping(pl["table"], pl["headers"])
                            if saved:
                                pl["manual"] = saved
                                D.describe(pl)
                        self.plans.append(pl)
                except Exception as e:  # noqa: BLE001 – arquivo ilegível vira aviso
                    errs.append(f"{os.path.basename(p)}: {e}")
        finally:
            QApplication.restoreOverrideCursor()
        if errs:
            QMessageBox.warning(self, "DHARMA", tr_("Não foi possível ler:\n") + "\n".join(errs))
        self.fill()
        for i, pl in enumerate(self.plans):        # colunas obrigatórias não reconhecidas: pergunta já
            if pl["table"] and pl["missing"] and not pl.get("_asked"):
                pl["_asked"] = True
                self.edit_columns(i)

    def fill(self):
        self.tbl.setRowCount(len(self.plans))
        for i, p in enumerate(self.plans):
            self.tbl.setItem(i, 0, QTableWidgetItem(p["name"]))
            cb = QComboBox()
            for t, lab in self.choices:
                cb.addItem(lab, t)
            cb.setCurrentIndex(next((k for k, (t, _) in enumerate(self.choices) if t == p["table"]), 0))
            cb.currentIndexChanged.connect(lambda _=0, i=i, cb=cb: self._retable(i, cb.currentData()))
            self.tbl.setCellWidget(i, 1, cb)
            bt = QPushButton("Conferir…")
            bt.setToolTip(tr_("Escolher qual coluna do arquivo vai para cada campo (X, Y, furo, de/até…)"))
            bt.clicked.connect(lambda _=False, i=i: self.edit_columns(i))
            self.tbl.setCellWidget(i, 5, bt)
            self._fill_row(i)
        self._sync_buttons()

    def _fill_row(self, i):
        p = self.plans[i]
        self.tbl.setItem(i, 2, QTableWidgetItem(str(len(p["data"]))))
        cols = ", ".join(f"{h}→{f}" for h, f in p["mapping"].items())
        if p["wide"]:
            cols += tr_(" · {0} coluna(s) de teor: ").format(len(p['wide'])) + ", ".join(
                f"{el}{(' ' + u) if u else ''}" for _h, el, u, _m in p["wide"][:12])
            if len(p["wide"]) > 12:
                cols += "…"
        it = QTableWidgetItem(cols)
        it.setToolTip(cols + tr_("\n\nColunas do arquivo: ") + ", ".join(p["headers"]))
        self.tbl.setItem(i, 3, it)
        miss = ("faltando: " + ", ".join(p["missing"])) if p["missing"] else ("" if p["table"] else "ignorado")
        mi = QTableWidgetItem(miss or "ok")
        mi.setForeground(Qt.GlobalColor.red if p["missing"] else Qt.GlobalColor.darkGreen)
        self.tbl.setItem(i, 4, mi)

    def edit_columns(self, i):
        p = self.plans[i]
        t = p["table"]
        if not t:
            return
        fields = D.table_fields(t)
        req = list(D.REQUIRED[t])
        note = ""
        if t == "assays":
            fields = [f for f in fields if f != "units"]
            note = (tr_("Assay largo (uma coluna por elemento, ex.: Au_ppm): deixe <i>Teor</i> e <i>Elemento</i> em "
                    "branco – as colunas de elemento são reconhecidas sozinhas."))
        m = confirm_mapping(self, t, f"{D.LABEL[t]} · {p['name']}", p["headers"], p["data"], fields, req,
                            note=note)
        if m is None:
            return
        p["manual"] = m
        D.describe(p)
        self._fill_row(i)
        self._sync_buttons()

    def _retable(self, i, t):
        self.plans[i]["table"] = t
        self.plans[i].pop("manual", None)
        D.describe(self.plans[i])
        self._fill_row(i)
        self._sync_buttons()

    def _sync_buttons(self):
        ok = any(p["table"] and not p["missing"] for p in self.plans)
        self.btnCheck.setEnabled(ok)
        self.btnGo.setEnabled(ok)

    # ------------------------------------------------------------------
    def run(self, write):
        dk = self.dock
        if not dk._need_db():
            return
        for t in ((self.only,) if self.only else D.TABLES):
            if dk._editing_conflict(t):
                return
        db = {"db_holes": dk._holes(),
              "db_survey": dk._query("SELECT hole_id, depth FROM survey"),
              "db_litho": dk._existing_intervals("litho"),
              "db_assays": dk._existing_intervals("assays", "element")}
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            res = D.validate_all(self.plans, datum=dk.comboDatum.currentText(), zone=dk.comboZone.currentText(),
                                 neg_as_bdl=self.ckNeg.isChecked(), **db)
        finally:
            QApplication.restoreOverrideCursor()
        allp = [q for r in res.values() for q in r["problems"]]
        problems = [q for q in allp if q.get("level") != "aviso"]
        notices = [q for q in allp if q.get("level") == "aviso"]
        lines = [tr_("<b>{0}</b>: {1} linha(s) lida(s), <b>{2}</b> válida(s), {3} com problema").format(D.LABEL[t], r['read'], len(r['valid']), len([q for q in r['problems'] if q.get('level') != 'aviso']))
                 for t, r in res.items() if r["read"] or r["problems"]]
        qc_n = sum(len(D.qc_rows(p)[2]) for p in self.plans if p.get("table") == "assays" and not p.get("missing"))
        if qc_n:
            lines.append(tr_("<b>Controles QAQC</b>: {0} (padrões, brancos e duplicatas) → aba 8 · QAQC").format(qc_n))
        for p in self.plans:
            if p.get("skipped_dup"):
                lines.append(tr_("• {0}: {1} análise(s) repetida(s) de outra aba ignorada(s)").format(p['name'], p['skipped_dup']))
            if p.get("dup_cols"):
                lines.append(tr_("• {0}: coluna(s) repetida(s) ignorada(s) – {1} (vale a primeira de cada elemento)").format(p['name'], ', '.join(p['dup_cols'])))
        if notices:
            lines.append(tr_("{0} aviso(s) (não impedem a importação): ").format(len(notices)) + "; ".join(
                f"{q.get('hole_id', '')} {q['msg'].replace('Aviso: ', '')}" for q in notices[:5]))
        report = ""
        if problems:
            first = next(p for p in self.plans if p["table"])
            report = io_tables.write_report(os.path.join(os.path.dirname(first["path"]), "banco_sondagem.csv"),
                                            [dict(q, msg=f"[{q.get('arquivo', '')}] {q['msg']}") for q in allp])
            lines.append(tr_("Relatório de erros: <i>{0}</i>").format(report))
            lines += [tr_("• {0} linha {1} ({2}): {3}").format(q.get('arquivo', ''), q.get('line', ''), q.get('hole_id', ''), q['msg'])
                      for q in problems[:12]]
        self.out.setHtml("<br>".join(lines))
        self.out.setVisible(True)
        if not write:
            return
        n_valid = sum(len(r["valid"]) for r in res.values())
        if not n_valid:
            QMessageBox.warning(self, "DHARMA", tr_("Nenhuma linha válida – nada foi importado."))
            return
        if problems and QMessageBox.question(
                self, "DHARMA", tr_("{0} linha(s) com problema ficarão de fora (veja o relatório). Importar as {1} linhas válidas?").format(len(problems), n_valid)) != QMessageBox.StandardButton.Yes:
            return
        warn, done = [], []
        try:
            for t in D.TABLES:
                rows = dk.fill_project_fields(t, res[t]["valid"])
                if not rows:
                    continue
                w = schema.insert_rows(dk.gpkg_path, t, rows,
                                       schema.CoordConverter(dk.project_epsg) if t == "collar" else None)
                warn += w or []
                done.append(f"{D.LABEL[t]}: {len(rows)}")
                dk._reload(t)
        except Exception as e:  # noqa: BLE001 – mostra a falha; as tabelas anteriores já foram gravadas
            QMessageBox.warning(self, "DHARMA", tr_("Erro ao gravar {0}: {1}\n\nGravado antes do erro: ").format(t, e)
                                + (", ".join(done) or "nada"))
            return
        if qc_n:
            try:
                qc = D.write_qc(dk.gpkg_path, self.plans)
                if qc["controles"]:
                    done.append(f"QAQC: {qc['controles']} controles ("
                                + ", ".join(f"{n} {k}" for k, n in sorted(qc["tipos"].items())) + ")")
            except Exception as e:  # noqa: BLE001
                warn.append(tr_("controles QAQC não gravados: {0}").format(e))
        dk.refresh_all_picklists()
        if any(d.startswith("Collar") for d in done):
            dk.link_anm(["collar"])
        if dk.layers.get("collar") is not None:
            try:
                dk.style_collar(dk.layers["collar"])
            except Exception as exc:  # noqa: BLE001 – estilo não impede a importação
                _LOG.debug("ui_drill_import.py:276: %r", exc)
        msg = tr_("Banco importado – ") + "; ".join(done) + "."
        if any(d.startswith("Litho") for d in done):
            tip = dk._lith_group_tip()
            if tip:
                msg += "\n\n" + tip
        if warn:
            msg += "\n\nAvisos:\n" + "\n".join(warn[:10])
        QMessageBox.information(self, "DHARMA", msg)
        self.accept()
