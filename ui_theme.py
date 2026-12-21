# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Aparência do painel DHARMA: cabeçalho com logo, abas com ícones, botões com
ícones nativos do QGIS e destaque para a ação principal de cada etapa.

Usa só cores de destaque fixas (azul-petróleo do logo); fundos e textos seguem a
paleta do QGIS, então funciona nos temas claro e escuro.
"""
from .core.i18n import tr_
import os

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import Qt, QSize
from qgis.PyQt.QtGui import QPixmap
from qgis.PyQt.QtWidgets import QComboBox, QHBoxLayout, QLabel, QSizePolicy, QToolButton, QVBoxLayout, QWidget

ACCENT = "#0f9bbd"
ACCENT_DARK = "#0b7c97"
ACCENT_LIGHT = "#5fd3ee"
GOLD = "#e8a93a"
IMG = os.path.join(os.path.dirname(__file__), "img")

QSS = f"""
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{
    padding: 7px 12px; margin-right: 2px; border: none;
    border-bottom: 3px solid transparent;
}}
QTabBar::tab:selected {{ border-bottom: 3px solid {ACCENT}; font-weight: bold; }}
QTabBar::tab:hover:!selected {{ border-bottom: 3px solid {ACCENT_LIGHT}; }}

QGroupBox {{
    border: 1px solid palette(mid); border-radius: 8px;
    margin-top: 14px; padding: 10px 8px 8px 8px;
}}
QGroupBox::title {{
    subcontrol-origin: margin; left: 10px; padding: 0 4px;
    color: {ACCENT}; font-weight: bold;
}}

QPushButton, QToolButton {{
    border: 1px solid palette(mid); border-radius: 6px;
    padding: 5px 10px; background: palette(button);
}}
QPushButton:hover, QToolButton:hover {{ border-color: {ACCENT}; }}
QPushButton:pressed, QToolButton:pressed {{ background: palette(midlight); }}
QPushButton:disabled {{ color: palette(mid); }}

QPushButton[role="primary"] {{
    background: {ACCENT}; color: white; border: 1px solid {ACCENT_DARK};
    font-weight: bold; padding: 7px 12px;
}}
QPushButton[role="primary"]:hover {{ background: {ACCENT_DARK}; }}
QPushButton[role="primary"]:disabled {{ background: palette(mid); border-color: palette(mid); }}

QPushButton[role="accent"] {{
    background: {GOLD}; color: #222; border: 1px solid #c88a1f; font-weight: bold;
}}
QPushButton[role="accent"]:hover {{ background: #d9971f; }}

QLabel[role="hint"] {{ color: palette(dark); font-size: 12px; }}
QLabel[role="step"] {{ color: {ACCENT}; font-weight: bold; font-size: 13px; margin-top: 4px; }}

QLineEdit, QComboBox, QPlainTextEdit, QTextEdit, QDoubleSpinBox, QSpinBox, QDateEdit {{
    border: 1px solid palette(mid); border-radius: 5px; padding: 3px 5px;
}}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{
    border: 1px solid {ACCENT};
}}
QTreeWidget, QTableWidget {{ border: 1px solid palette(mid); border-radius: 6px; }}
QHeaderView::section {{ padding: 4px; border: none; border-bottom: 1px solid palette(mid); }}

QFrame#tipbox {{
    border: 1px solid {ACCENT_LIGHT}; border-left: 4px solid {ACCENT}; border-radius: 6px;
    background: palette(base);
}}
QToolButton[role="nav"] {{
    border: 1px solid palette(mid); border-radius: 8px; padding: 4px 2px; font-size: 11px;
}}
QToolButton[role="nav"]:checked {{
    border: 2px solid {ACCENT}; background: palette(midlight); font-weight: bold;
}}
QToolButton[role="nav"]:disabled {{ color: palette(mid); }}
"""


def icon(name):
    return QgsApplication.getThemeIcon(f"/{name}")


def style_button(btn, icon_name=None, role=None, tooltip=None, min_h=None):
    if icon_name:
        btn.setIcon(icon(icon_name))
        btn.setIconSize(QSize(18, 18))
    if role:
        btn.setProperty("role", role)
        btn.style().unpolish(btn)
        btn.style().polish(btn)
    if tooltip:
        btn.setToolTip(tooltip)
    if min_h:
        btn.setMinimumHeight(min_h)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    return btn


def hint(text):
    lbl = QLabel(text)
    lbl.setProperty("role", "hint")
    lbl.setWordWrap(True)
    return lbl


def tip_box(title, text, outputs=None):
    """Quadro de dica: o que a página faz e o que ela gera."""
    from qgis.PyQt.QtWidgets import QFrame
    fr = QFrame()
    fr.setObjectName("tipbox")
    lay = QVBoxLayout(fr)
    lay.setContentsMargins(10, 6, 10, 8)
    lay.setSpacing(3)
    t = QLabel(f"<b style='color:{ACCENT}'>{title}</b>")
    lay.addWidget(t)
    body = QLabel(text)
    body.setWordWrap(True)
    body.setTextFormat(Qt.TextFormat.RichText)
    lay.addWidget(body)
    if outputs:
        out = QLabel(tr_("<b>O que você obtém:</b><ul style='margin-left:-20px; margin-top:2px'>")
                     + "".join(f"<li>{o}</li>" for o in outputs) + "</ul>")
        out.setWordWrap(True)
        out.setTextFormat(Qt.TextFormat.RichText)
        out.setProperty("role", "hint")
        lay.addWidget(out)
    return fr


def step(text):
    lbl = QLabel(text)
    lbl.setProperty("role", "step")
    return lbl


def header(version, on_about=None):
    """Faixa do topo: logo DHARMA, autor, versão e botão "Sobre"."""
    w = QWidget()
    w.setObjectName("dharmaHeader")
    w.setStyleSheet("#dharmaHeader { background: #050b16; border-radius: 8px; }")
    lay = QHBoxLayout(w)
    lay.setContentsMargins(10, 6, 10, 6)
    logo = QLabel()
    pm = QPixmap(os.path.join(IMG, "dharma_logo.png"))
    if not pm.isNull():
        logo.setPixmap(pm.scaledToHeight(54, Qt.TransformationMode.SmoothTransformation))
    else:
        logo.setText("DHARMA")
        logo.setStyleSheet(f"color: {ACCENT_LIGHT}; font-size: 20px; font-weight: bold;")
    lay.addWidget(logo)
    lay.addStretch(1)
    right = QVBoxLayout()
    right.setSpacing(1)
    author = QLabel("by <b>Gustavo Kiefer</b><br>Geologist · Belo Horizonte, Brazil")
    author.setTextFormat(Qt.TextFormat.RichText)
    author.setStyleSheet("color: #cfeff7; font-size: 10px;")
    author.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    author.setToolTip("DHARMA – developed by Gustavo Kiefer, Geologist (Belo Horizonte, Brazil)")
    right.addWidget(author)
    row = QHBoxLayout()
    row.addStretch(1)
    ver = QLabel(f"v{version}")
    ver.setStyleSheet("color: #7fd8ec; font-size: 10px;")
    row.addWidget(ver)
    if on_about is not None:
        btn = QToolButton()
        btn.setIcon(QgsApplication.getThemeIcon("mActionHelpContents.svg"))
        btn.setIconSize(QSize(14, 14))
        btn.setAutoRaise(True)
        btn.setToolTip("About DHARMA")
        btn.setStyleSheet("QToolButton { border: none; }")
        btn.clicked.connect(on_about)
        row.addWidget(btn)
    right.addLayout(row)
    lay.addLayout(right)
    return w


def footer(version, on_about=None):
    """Rodapé fixo (fora das abas, sempre visível) com o crédito do autor em inglês."""
    w = QWidget()
    w.setObjectName("dharmaFooter")
    w.setStyleSheet("#dharmaFooter { background: #050b16; border-radius: 6px; }")
    lay = QHBoxLayout(w)
    lay.setContentsMargins(8, 3, 8, 3)
    lbl = QLabel(f"DHARMA v{version} · Developed by <b>Gustavo Kiefer</b>, Geologist · "
                 "Belo Horizonte, Brazil · © 2026")
    lbl.setObjectName("dharmaCredit")
    lbl.setTextFormat(Qt.TextFormat.RichText)
    lbl.setWordWrap(True)
    lbl.setStyleSheet("color: #cfeff7; font-size: 10px;")
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lay.addWidget(lbl, 1)
    if on_about is not None:
        w.mousePressEvent = lambda _e: on_about()
        w.setCursor(Qt.CursorShape.PointingHandCursor)
        w.setToolTip("About DHARMA")
    return w


class NavBar(QWidget):
    """Navegação entre os módulos: ◀ anterior · lista de módulos · próximo ▶ (o painel é estreito e as
    abas rolam; a barra deixa qualquer módulo a um clique). Fica sincronizada com as abas."""

    def __init__(self, tabs, extra=None):
        super().__init__()
        self.tabs = tabs
        self.setObjectName("dharmaNav")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.btnPrev = QToolButton()
        self.btnPrev.setText("◀")
        self.btnPrev.setToolTip(tr_("Módulo anterior"))
        self.btnNext = QToolButton()
        self.btnNext.setText("▶")
        self.btnNext.setToolTip(tr_("Próximo módulo"))
        self.combo = QComboBox()
        self.combo.setToolTip(tr_("Ir para o módulo"))
        self.combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for i in range(tabs.count()):
            self.combo.addItem(tabs.tabIcon(i), tabs.tabText(i))
        lay.addWidget(self.btnPrev)
        lay.addWidget(self.combo, 1)
        lay.addWidget(self.btnNext)
        for w in (extra or ()):
            lay.addWidget(w)
        self.btnPrev.clicked.connect(lambda: self.go(-1))
        self.btnNext.clicked.connect(lambda: self.go(+1))
        self.combo.activated.connect(tabs.setCurrentIndex)
        tabs.currentChanged.connect(self.sync)
        self.sync(tabs.currentIndex())

    def go(self, step):
        i = self.tabs.currentIndex() + step
        if 0 <= i < self.tabs.count():
            self.tabs.setCurrentIndex(i)

    def sync(self, i):
        self.combo.blockSignals(True)
        self.combo.setCurrentIndex(i)
        self.combo.blockSignals(False)
        self.btnPrev.setEnabled(i > 0)
        self.btnNext.setEnabled(i < self.tabs.count() - 1)
        nxt = self.tabs.tabText(i + 1) if i + 1 < self.tabs.count() else ""
        prv = self.tabs.tabText(i - 1) if i > 0 else ""
        self.btnNext.setToolTip(tr_("Próximo: {0}").format(nxt) if nxt else tr_("Último módulo"))
        self.btnPrev.setToolTip(f"Anterior: {prv}" if prv else tr_("Primeiro módulo"))


def wrap_with_header(tabs, version, on_about=None, nav_extra=None):
    root = QWidget()
    lay = QVBoxLayout(root)
    lay.setContentsMargins(6, 6, 6, 6)
    lay.setSpacing(6)
    lay.addWidget(header(version, on_about))
    root.nav = NavBar(tabs, nav_extra)
    lay.addWidget(root.nav)
    lay.addWidget(tabs, 1)
    lay.addWidget(footer(version, on_about))
    root.setStyleSheet(QSS)
    return root
