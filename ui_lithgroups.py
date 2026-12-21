# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Janela dos grupos litológicos: sugere, o usuário confere e grava (usados nas seções e no 3D)."""
from .core.i18n import tr_
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QGroupBox,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout,
)

from . import ui_theme as T
from .core import lithgroups as LG


class LithGroupsDialog(QDialog):

    def __init__(self, parent, gpkg):
        super().__init__(parent)
        self.gpkg = gpkg
        self.setWindowTitle(tr_("DHARMA · Grupos litológicos"))
        self.resize(760, 720)
        lay = QVBoxLayout(self)
        lay.addWidget(T.hint(
            tr_("Junte as litologias descritas nos furos (códigos ou nomes: SAP, BIF, IFR, XIS, QV…) em poucos "
            "<b>grupos</b>. Os grupos colorem os furos nas <b>seções</b> e no <b>3D</b> e simplificam a legenda. "
            "A sugestão usa os nomes e códigos usuais – confira e troque o grupo quando precisar (pode digitar um "
            "grupo novo). Clique na cor para mudar a cor do grupo.")))
        self.tbl = QTableWidget(0, 4)
        self.tbl.setHorizontalHeaderLabels([tr_("Litologia no banco"), "Metros (intervalos)", "Grupo", tr_("Cor do grupo")])
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        h = self.tbl.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.tbl, 1)
        row = QHBoxLayout()
        b = QPushButton(tr_("Sugerir de novo (todas)"))
        b.clicked.connect(lambda: self.fill(fresh=True))
        row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        # regra por palavra-chave
        kw = QHBoxLayout()
        kw.addWidget(QLabel(tr_("Toda litologia que contém")))
        self.edKey = QLineEdit()
        self.edKey.setPlaceholderText("ex.: itab, xist, QV")
        kw.addWidget(self.edKey)
        kw.addWidget(QLabel(tr_("vai para o grupo")))
        self.cbKeyGroup = QComboBox()
        self.cbKeyGroup.setEditable(True)
        self.cbKeyGroup.addItems([g for g, _c, _p in LG.GROUPS] + [LG.NO_GROUP])
        kw.addWidget(self.cbKeyGroup, 1)
        bk = QPushButton("Aplicar")
        bk.clicked.connect(self.apply_keyword)
        kw.addWidget(bk)
        lay.addLayout(kw)
        # agrupar intervalos
        box = QGroupBox(tr_("Agrupar intervalos dos furos (composição litológica)"))
        bl = QVBoxLayout(box)
        bl.addWidget(T.hint(
            tr_("Junta intervalos <b>contíguos</b> com o mesmo valor e, com espessura mínima, absorve os intervalos mais "
            "finos no vizinho mais espesso – o agrupamento usual antes de modelar no Leapfrog/Datamine. O resultado "
            "vai para a tabela <i>litho_grouped</i> do banco (a tabela <i>litho</i> não muda) e pode ser exportado "
            "em CSV.")))
        gr = QHBoxLayout()
        gr.addWidget(QLabel(tr_("Agrupar por")))
        self.cbField = QComboBox()
        for k, lab in LG.GROUP_FIELDS:
            self.cbField.addItem(lab, k)
        gr.addWidget(self.cbField)
        gr.addWidget(QLabel(tr_("espessura mínima")))
        self.spMin = QDoubleSpinBox()
        self.spMin.setRange(0, 100)
        self.spMin.setDecimals(1)
        self.spMin.setSuffix(" m")
        self.spMin.setValue(2.0)
        self.spMin.setToolTip(tr_("0 = só junta os contíguos iguais"))
        gr.addWidget(self.spMin)
        bg = QPushButton("Gerar intervalos agrupados")
        bg.clicked.connect(self.group_intervals)
        gr.addWidget(bg)
        self.btnCsv = QPushButton(tr_("Exportar CSV…"))
        self.btnCsv.setEnabled(False)
        self.btnCsv.clicked.connect(self.export_csv)
        gr.addWidget(self.btnCsv)
        bl.addLayout(gr)
        self.lblGroup = QLabel("")
        self.lblGroup.setWordWrap(True)
        bl.addWidget(self.lblGroup)
        lay.addWidget(box)
        self.grouped = []
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.colors = {}
        self.fill()

    def _groups(self):
        names = [g for g, _c, _p in LG.GROUPS] + [LG.NO_GROUP]
        for i in range(self.tbl.rowCount()):
            cb = self.tbl.cellWidget(i, 2)
            if cb is not None and cb.currentText() and cb.currentText() not in names:
                names.append(cb.currentText())
        return names

    def fill(self, fresh=False):
        rocks = LG.rocks(self.gpkg)
        mp = {} if fresh else LG.load(self.gpkg)
        self.tbl.setRowCount(len(rocks))
        for g, c in mp.values():
            self.colors.setdefault(g, c)
        names = [g for g, _c, _p in LG.GROUPS] + [LG.NO_GROUP] + sorted({g for g, _ in mp.values()})
        names = list(dict.fromkeys(names))
        for i, (r, m, n) in enumerate(rocks):
            it = QTableWidgetItem(r)
            it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.tbl.setItem(i, 0, it)
            it = QTableWidgetItem(f"{m:,.1f} m ({n})".replace(",", "X").replace(".", ",").replace("X", "."))
            it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.tbl.setItem(i, 1, it)
            g = mp[r][0] if r in mp else LG.suggest(r)
            cb = QComboBox()
            cb.setEditable(True)
            cb.addItems(names)
            cb.setCurrentText(g)
            cb.currentTextChanged.connect(lambda _t, i=i: self._paint(i))
            self.tbl.setCellWidget(i, 2, cb)
            bt = QPushButton()
            bt.clicked.connect(lambda _=False, i=i: self._pick_color(i))
            self.tbl.setCellWidget(i, 3, bt)
            self._paint(i)

    def _color(self, g):
        return self.colors.get(g) or LG.color_of(g)

    def _paint(self, i):
        cb, bt = self.tbl.cellWidget(i, 2), self.tbl.cellWidget(i, 3)
        if cb is None or bt is None:
            return
        c = self._color(cb.currentText())
        bt.setText(c)
        fg = "#000" if QColor(c).lightness() > 140 else "#fff"
        bt.setStyleSheet(f"background:{c}; color:{fg}; border:1px solid #888; border-radius:4px; padding:2px 6px;")

    def _pick_color(self, i):
        g = self.tbl.cellWidget(i, 2).currentText()
        c = QColorDialog.getColor(QColor(self._color(g)), self, tr_("Cor do grupo {0}").format(g))
        if not c.isValid():
            return
        self.colors[g] = c.name()
        for k in range(self.tbl.rowCount()):
            if self.tbl.cellWidget(k, 2).currentText() == g:
                self._paint(k)

    def mapping(self):
        out = {}
        for i in range(self.tbl.rowCount()):
            r = self.tbl.item(i, 0).text()
            g = self.tbl.cellWidget(i, 2).currentText().strip() or LG.NO_GROUP
            out[r] = (g, self._color(g))
        return out

    def apply_keyword(self):
        key, grp = self.edKey.text().strip(), self.cbKeyGroup.currentText().strip() or LG.NO_GROUP
        if not key:
            return
        n = 0
        for i in range(self.tbl.rowCount()):
            if LG.norm(key) in LG.norm(self.tbl.item(i, 0).text()):
                cb = self.tbl.cellWidget(i, 2)
                if cb.findText(grp) < 0:
                    cb.addItem(grp)
                if cb.currentText() != grp:
                    cb.setCurrentText(grp)
                    n += 1
        self.lblGroup.setText(tr_("Regra “{0}” → {1}: {2} litologia(s) alterada(s) (grave para manter).").format(key, grp, n))

    def group_intervals(self):
        field, mn = self.cbField.currentData(), self.spMin.value()
        try:
            self.grouped, n0 = LG.group_intervals(self.gpkg, field, mn, mapping=self.mapping())
            LG.write_grouped(self.gpkg, self.grouped, field, mn)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "DHARMA", tr_("Não foi possível agrupar:\n{0}").format(e))
            return
        vals = {}
        for r in self.grouped:
            vals[r["valor"]] = vals.get(r["valor"], 0) + (r["to_m"] - r["from_m"])
        top = ", ".join(f"{k} {v:,.0f} m".replace(",", ".") for k, v in sorted(vals.items(), key=lambda kv: -kv[1])[:6])
        self.lblGroup.setText(tr_("<b>{0}</b> intervalos → <b>{1}</b> agrupados ({2}, mínimo {3:g} m), gravados em <i>litho_grouped</i>. Maiores: {4}.").format(n0, len(self.grouped), self.cbField.currentText().lower(), mn, top))
        self.btnCsv.setEnabled(bool(self.grouped))

    def export_csv(self):
        path, _ = QFileDialog.getSaveFileName(self, "Intervalos agrupados", "litho_agrupado.csv", "CSV (*.csv)")
        if path:
            LG.export_grouped_csv(path, self.grouped)
            self.lblGroup.setText(self.lblGroup.text() + f"<br>CSV: {path}")

    def save(self):
        m = self.mapping()
        try:
            LG.save(self.gpkg, m)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "DHARMA", tr_("Não foi possível gravar os grupos:\n{0}").format(e))
            return
        self.accept()
