# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Janela de boas-vindas / "Sobre o DHARMA": apresentação, resumo dos recursos e primeiros passos.
Abre sozinha só na primeira vez que o plugin é instalado e, depois, pelo botão de informação do cabeçalho."""
from .core.i18n import tr_
import os
import re

from qgis.core import QgsSettings
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QPixmap
from qgis.PyQt.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QTextBrowser, QVBoxLayout,
)

from . import ui_theme as T

AUTHOR = "Gustavo Kiefer"
ROLE = "Geologist · Belo Horizonte, Brazil"
AUTHOR_LINE = f"{AUTHOR} · {ROLE}"
CREDIT = f"Developed by {AUTHOR}, Geologist (Belo Horizonte, Brazil)"
FOOTER = f"© 2026 {AUTHOR} · Geologist · Belo Horizonte, Brazil"
S_SEEN = "DHARMA/about_seen_version"
HERE = os.path.dirname(__file__)

S_WELCOMED = "DHARMA/welcome_done_3"     # _2: boas-vindas com a origem do nome (0.18)

# origem do nome – curta, aparece na abertura
SANSKRIT = (tr_("<b>Dharma</b> (sânscrito धर्म, raiz <i>dhṛ</i>, “sustentar”): aquilo que sustenta. "
            "<b>DH</b> é o furo de sondagem (<i>drill hole</i>), base de tudo; <b>ARMA</b>, o resto da rotina: "
            "<i>Area Ranking, Mapping &amp; Analysis</i>."))
SANSKRIT_SHORT = tr_("dharma, do sânscrito: aquilo que sustenta · DH = drill hole")

# (ícone, recurso, resumo curto) – a janela de boas-vindas mostra em duas colunas
TABS = [
    ("🗂", tr_("Bases"), tr_("SIGMINE, SGB, USGS e aerogeofísica, com versão diária")),
    ("📍", tr_("Projeto"), tr_("GeoPackage + projeto QGIS por processo ANM ou coordenada")),
    ("🔎", tr_("Data Intelligence"), tr_("potencial mineral, ranking 1, 2, 3… das áreas livres, mapa de calor e REPEM")),
    ("⛏", "Campo", tr_("mapeamento, estrutural, geoquímica e trincheiras")),
    ("🧪", tr_("Drilling e QAQC"), tr_("banco de sondagem validado e controles de qualidade")),
    ("📐", tr_("Seções e 3D"), tr_("seções em escala, interpretação e furos em 3D")),
    ("🧭", tr_("Busca SIGMINE"), tr_("processo, titular, substância, fase, evento, município e buffer")),
    ("📤", "Entregas", tr_("CSV para modelagem 3D, QField e fichas em PDF")),
]

def metadata_value(key):
    try:
        with open(os.path.join(HERE, "metadata.txt"), encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return ""
    m = re.search(rf"^{key}=(.*?)(?=^\w+=|\Z)", text, re.S | re.M)
    return m.group(1).strip() if m else ""


def latest_changes(version):
    """Linha do changelog do metadata.txt (o histórico de versões fica no Gerenciador de Complementos)."""
    log = metadata_value("changelog")
    m = re.search(rf"^\s*{re.escape(version)}\s*[–-]\s*(.+?)(?=^\s*\d+\.\d+\.\d+\s*[–-]|\Z)", log, re.S | re.M)
    return re.sub(r"\s+", " ", m.group(1)).strip() if m else ""


class AboutDialog(QDialog):

    def __init__(self, version, parent=None, first_run=False):
        super().__init__(parent)
        self.setWindowTitle(tr_("Bem-vindo ao DHARMA") if first_run else "Sobre o DHARMA")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        top = QHBoxLayout()
        logo = QLabel()
        pm = QPixmap(os.path.join(T.IMG, "dharma_logo.png"))
        if not pm.isNull():
            logo.setPixmap(pm.scaledToHeight(72, Qt.TransformationMode.SmoothTransformation))
        logo.setStyleSheet("background: #050b16; border-radius: 8px; padding: 6px;")
        top.addWidget(logo)
        title = QLabel(
            f"<div style='font-size:15px'><b>DHARMA</b> v{version}</div>"
            "<div style='color:#555'>Drill Holes, Area Ranking, Mapping &amp; Analysis</div>"
            f"<div style='color:#777; font-style:italic'>{SANSKRIT_SHORT}</div>"
            f"<div style='margin-top:8px; font-size:13px'>Developed by <b>{AUTHOR}</b></div>"
            f"<div>{ROLE}</div>")
        title.setTextFormat(Qt.TextFormat.RichText)
        title.setWordWrap(True)
        top.addWidget(title, 1)
        lay.addLayout(top)

        body = QTextBrowser()
        body.setOpenExternalLinks(True)
        body.setMinimumHeight(250)
        cells = [f"<td width='50%' valign='top' style='padding:3px 6px'>{ic} <b>{n}</b> – "
                 f"<span style='color:#444'>{d}</span></td>" for ic, n, d in TABS]
        rows = "".join("<tr>" + "".join(cells[i:i + 2]) + "</tr>" for i in range(0, len(cells), 2))
        hello = (tr_("Bem-vindo ao DHARMA!") if first_run else "DHARMA")
        body.setHtml(
            tr_("<div style='font-size:12px'><p style='font-size:14px; margin-bottom:4px'><b>{0}</b> A pesquisa mineral do direito minerário à seção geológica, num GeoPackage por projeto.</p><p style='background:#f3f6fa; border-left:3px solid #2f8fb0; padding:5px 8px'>{1}</p><table width='100%' cellspacing='0'>{2}</table><p style='margin:8px 0 2px'><b>Para começar:</b> 1 · <b>Bases</b> – baixe as bases marcadas; 2 · <b>Projeto</b> – processos ou coordenada; 3 · <b>Data Intelligence</b> – <i>Analisar vizinhança</i>. Use ◀ ▶ para passar de um módulo ao outro.</p><p style='color:#777; font-size:11px'>Resultados indicativos sobre bases públicas (ANM, SGB, USGS); não substituem a avaliação geológica. {3} · GNU GPL v2+.</p></div>").format(hello, SANSKRIT, rows, CREDIT))
        lay.addWidget(body)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.button(QDialogButtonBox.StandardButton.Close).setText(tr_("Começar") if first_run else "Fechar")
        bb.rejected.connect(self.reject)
        bb.accepted.connect(self.accept)
        lay.addWidget(bb)


def show_about(version, parent=None):
    dlg = AboutDialog(version, parent)
    dlg.exec() if hasattr(dlg, "exec") else dlg.exec_()


def maybe_show_welcome(version, parent=None):
    """Boas-vindas só na primeira vez que o plugin é instalado (atualizações não abrem a janela)."""
    st = QgsSettings()
    st.setValue(S_SEEN, version)
    if st.value(S_WELCOMED, False, type=bool):
        return False
    st.setValue(S_WELCOMED, True)
    dlg = AboutDialog(version, parent, first_run=True)
    dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dlg.show()                       # não bloqueia a abertura do painel
    return True
