# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Conferência das colunas na importação: o usuário vê qual coluna da planilha vai para cada campo do DHARMA
(X, Y, furo, de/até…) e corrige quando os nomes forem diferentes. O mapeamento confirmado é lembrado para
planilhas com os mesmos cabeçalhos."""
from .core.i18n import tr_
import hashlib
import json

from qgis.core import QgsSettings
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
    QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .core import io_tables
from . import ui_theme as T

NONE = tr_("— não importar —")
S_KEY = "DHARMA/colmap/"


def _sig(table, headers):
    h = "|".join(sorted(io_tables.norm(x) for x in headers))
    return S_KEY + table + "_" + hashlib.sha1(h.encode("utf-8")).hexdigest()[:16]  # nosec B324 - só chave de cache


def saved_mapping(table, headers):
    raw = QgsSettings().value(_sig(table, headers), "", type=str)
    try:
        m = json.loads(raw) if raw else {}
    except ValueError:
        return {}
    return {h: f for h, f in m.items() if h in headers}


def save_mapping(table, headers, mapping):
    QgsSettings().setValue(_sig(table, headers), json.dumps(mapping, ensure_ascii=False))


class ColumnMapDialog(QDialog):
    """Um combo por campo do DHARMA com as colunas da planilha; prévia das primeiras linhas."""

    def __init__(self, parent, title, headers, data, fields, required=(), mapping=None, labels=None,
                 note=""):
        super().__init__(parent)
        self.setWindowTitle(f"Colunas – {title}")
        self.resize(760, 620)
        self.headers, self.fields = list(headers), list(fields)
        labels = labels or {}
        mapping = dict(mapping or {})
        inv = {f: h for h, f in mapping.items()}
        lay = QVBoxLayout(self)
        lay.addWidget(T.hint(
            tr_("Confira qual coluna da sua planilha vai para cada campo do DHARMA. As colunas reconhecidas pelo nome "
            "já vêm escolhidas; troque o que estiver errado – por exemplo, quando X e Y estiverem em colunas com "
            "outros nomes (<i>COORD_E</i>, <i>UTM_LESTE</i>, <i>Easting_SAD</i>…). Campos com * são obrigatórios.")
            + (f"<br>{note}" if note else "")))
        prev = QTableWidget(min(len(data), 6), len(self.headers))
        prev.setHorizontalHeaderLabels(self.headers)
        prev.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        for i, r in enumerate(data[:6]):
            for j, h in enumerate(self.headers):
                prev.setItem(i, j, QTableWidgetItem(str(r.get(h, ""))))
        prev.setMaximumHeight(170)
        lay.addWidget(QLabel(tr_("<b>Primeiras linhas da planilha</b>")))
        lay.addWidget(prev)

        box = QWidget()
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self.combos = {}
        for f in self.fields:
            cb = QComboBox()
            cb.addItem(NONE, "")
            for h in self.headers:
                cb.addItem(h, h)
            if f in inv:
                cb.setCurrentIndex(cb.findData(inv[f]))
            cb.currentIndexChanged.connect(self._check)
            txt = labels.get(f) or io_tables.FIELD_LABELS.get(f, f)
            lbl = QLabel(f"<b>{txt} *</b>" if f in required else txt)
            lbl.setToolTip(tr_("campo do DHARMA: {0}").format(f))
            form.addRow(lbl, cb)
            self.combos[f] = cb
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setWidget(box)
        lay.addWidget(QLabel(tr_("<b>Campo do DHARMA ← coluna da planilha</b>")))
        lay.addWidget(sc, 1)
        self.required = list(required)
        self.lblMsg = QLabel()
        self.lblMsg.setWordWrap(True)
        lay.addWidget(self.lblMsg)
        row = QHBoxLayout()
        self.ckRemember = QCheckBox(tr_("Lembrar estas colunas para planilhas com os mesmos cabeçalhos"))
        self.ckRemember.setChecked(True)
        row.addWidget(self.ckRemember, 1)
        lay.addLayout(row)
        self.bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.bb.button(QDialogButtonBox.StandardButton.Ok).setText(tr_("Importar com estas colunas"))
        self.bb.accepted.connect(self.accept)
        self.bb.rejected.connect(self.reject)
        lay.addWidget(self.bb)
        self._check()

    def mapping(self):
        return {cb.currentData(): f for f, cb in self.combos.items() if cb.currentData()}

    def _check(self):
        used = [cb.currentData() for cb in self.combos.values() if cb.currentData()]
        dup = sorted({h for h in used if used.count(h) > 1})
        miss = [io_tables.FIELD_LABELS.get(f, f) for f in self.required if not self.combos[f].currentData()]
        msgs = []
        if miss:
            msgs.append("Falta escolher: " + ", ".join(miss) + ".")
        if dup:
            msgs.append(tr_("Coluna usada em mais de um campo: ") + ", ".join(dup) + ".")
        self.lblMsg.setText(f"<span style='color:#b00020'>{' '.join(msgs)}</span>" if msgs else
                            tr_("<span style='color:#1a7f37'>{0} coluna(s) serão importadas; {1} ficam de fora.</span>").format(len(used), len(self.headers) - len(used)))
        self.bb.button(QDialogButtonBox.StandardButton.Ok).setEnabled(not msgs)


def confirm_mapping(parent, table, title, headers, data, fields, required=(), labels=None, note="",
                    either=None):
    """Mapeamento automático + saved + conferência do usuário. Retorna {coluna: campo} ou None (cancelado).
    either: pares alternativos de obrigatórios, ex. [("x", "lon"), ("y", "lat")] – basta um de cada par."""
    auto = io_tables.map_headers(headers, fields)
    saved = saved_mapping(table, headers)
    mapping = dict(auto)
    if saved:
        mapping = {h: f for h, f in auto.items() if f not in saved.values() and h not in saved}
        mapping.update(saved)
    req = list(required)
    if either:
        have = set(mapping.values())
        for a, b in either:
            for f in (a, b):
                if f in req:
                    req.remove(f)
            if a not in have and b not in have:
                req.append(a)
    dlg = ColumnMapDialog(parent, title, headers, data, fields, req, mapping, labels, note)
    if not (dlg.exec() if hasattr(dlg, "exec") else dlg.exec_()):
        return None
    m = dlg.mapping()
    if dlg.ckRemember.isChecked():
        save_mapping(table, headers, m)
    return m
