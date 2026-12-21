# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Janela de exportação do banco de sondagem validado para Leapfrog, Datamine e outros."""
from .core.i18n import tr_
import os

from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
    QLineEdit, QPushButton, QTextBrowser, QVBoxLayout,
)

from . import ui_theme as T
from .core import export_model as EX


class ExportModelDialog(QDialog):

    def __init__(self, parent, gpkg, epsg):
        super().__init__(parent)
        self.gpkg, self.epsg, self.result = gpkg, epsg, None
        self.setWindowTitle(tr_("DHARMA · Exportar sondagem para modelagem 3D"))
        self.resize(720, 560)
        lay = QVBoxLayout(self)
        lay.addWidget(T.hint(
            tr_("Audita o banco e grava collar, survey, assays (uma coluna por elemento) e litologia em CSV, com os "
            "nomes de coluna que o software escolhido reconhece sozinho. Furos com erro ficam de fora (opcional) "
            "e aparecem no relatório <i>validacao.csv</i>; o <i>LEIA-ME.txt</i> traz o EPSG, a convenção de "
            "mergulho e o passo a passo da importação.")))
        f = QFormLayout()
        self.cbTarget = QComboBox()
        for k, v in EX.TARGETS.items():
            self.cbTarget.addItem(v["label"], k)
        self.cbTarget.currentIndexChanged.connect(self._default_dir)
        f.addRow("Software", self.cbTarget)
        r = QHBoxLayout()
        self.edDir = QLineEdit()
        b = QPushButton("…")
        b.clicked.connect(self._pick)
        r.addWidget(self.edDir, 1)
        r.addWidget(b)
        f.addRow(tr_("Pasta"), r)
        self.ckErr = QCheckBox(tr_("deixar de fora os furos com erro na auditoria"))
        self.ckErr.setChecked(True)
        f.addRow("", self.ckErr)
        self.ckGrp = QCheckBox(tr_("incluir a litologia agrupada (litho_grouped), se existir"))
        self.ckGrp.setChecked(True)
        f.addRow("", self.ckGrp)
        self.edMissing = QLineEdit("")
        self.edMissing.setPlaceholderText(tr_("vazio (ex.: -99 para Datamine)"))
        f.addRow(tr_("Valor ausente"), self.edMissing)
        lay.addLayout(f)
        r = QHBoxLayout()
        bx = T.style_button(QPushButton(tr_("Validar e exportar")), "mActionFileSave.svg", "primary")
        bx.clicked.connect(self.run)
        self.btnOpen = QPushButton(tr_("Abrir a pasta"))
        self.btnOpen.setEnabled(False)
        self.btnOpen.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.edDir.text())))
        r.addWidget(bx)
        r.addWidget(self.btnOpen)
        r.addStretch(1)
        lay.addLayout(r)
        self.txt = QTextBrowser()
        lay.addWidget(self.txt, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._default_dir()

    def _default_dir(self, *_):
        base = os.path.dirname(self.gpkg)
        t = self.cbTarget.currentData()
        self.edDir.setText(os.path.join(base, f"DHARMA_export_{t}" + (f"_EPSG{self.epsg}" if self.epsg else "")))
        if t == "datamine" and not self.edMissing.text():
            self.edMissing.setText("-")
        elif t != "datamine" and self.edMissing.text() == "-":
            self.edMissing.setText("")

    def _pick(self):
        d = QFileDialog.getExistingDirectory(self, tr_("Pasta de exportação"), os.path.dirname(self.edDir.text()))
        if d:
            self.edDir.setText(d)

    def run(self):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            s = EX.export(self.gpkg, self.edDir.text(), self.cbTarget.currentData(), self.ckErr.isChecked(),
                          self.edMissing.text().strip(), epsg=self.epsg, with_grouped=self.ckGrp.isChecked())
        except Exception as e:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            self.txt.setPlainText(tr_("Não foi possível exportar: {0}").format(e))
            return
        QApplication.restoreOverrideCursor()
        self.result = s
        files = "".join(tr_("<li>{0}: {1} linha(s)</li>").format(os.path.basename(p), s['counts'][k]) for k, p in s["files"].items())
        skip = "".join(f"<li><b>{h}</b>: {'; '.join(s['reasons'].get(h, [])[:3])}</li>" for h in s["skipped"][:30])
        self.txt.setHtml(
            tr_("<p><b>{0}</b> de {1} furo(s) exportados para <b>{2}</b>. Auditoria: {3} erro(s), {4} aviso(s).</p><ul>{5}</ul>").format(s['holes_exported'], s['holes_total'], s['target'], s['errors'], s['warnings'], files)
            + (f"<p>Teores: {', '.join(s['elements'])}</p>" if s["elements"] else "")
            + (tr_("<p><b>Ficaram de fora:</b></p><ul>{0}</ul>").format(skip) if skip else "")
            + tr_("<p>Relatório completo em <i>validacao.csv</i>; instruções em <i>LEIA-ME.txt</i>.</p>"))
        self.btnOpen.setEnabled(True)
