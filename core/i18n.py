# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Idioma da interface: português (texto original no código) ou inglês (dicionário i18n/en.json).

O idioma é escolhido ao carregar o plugin: DHARMA/language = "auto" (segue o idioma do QGIS: português se o
QGIS estiver em português, inglês nos demais), "pt" ou "en". Trocar pede reiniciar o QGIS. Só textos de
interface são traduzidos; dados gravados nos bancos e nomes internos ficam iguais nos dois idiomas."""
import json
import os

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHOICES = [("auto", "Automático (idioma do QGIS) / Automatic (QGIS language)"),
           ("pt", "Português"), ("en", "English")]
_state = {"lang": None, "en": None}


def setting():
    try:
        from qgis.core import QgsSettings
        return QgsSettings().value("DHARMA/language", "auto") or "auto"
    except Exception:  # noqa: BLE001 – fora do QGIS
        return os.environ.get("DHARMA_LANG", "auto")


def set_setting(value):
    from qgis.core import QgsSettings
    QgsSettings().setValue("DHARMA/language", value)


def qgis_language():
    """'pt' se o QGIS (ou o sistema, quando o QGIS segue o sistema) está em português; senão 'en'."""
    try:
        from qgis.core import QgsSettings
        from qgis.PyQt.QtCore import QLocale
        st = QgsSettings()
        override = str(st.value("locale/overrideFlag", False)).lower() in ("true", "1")
        loc = (st.value("locale/userLocale", "") if override else "") or QLocale.system().name()
    except Exception:  # noqa: BLE001
        loc = os.environ.get("LANG", "")
    return "pt" if str(loc).lower().startswith("pt") else "en"


def lang():
    if _state["lang"] is None:
        env = os.environ.get("DHARMA_LANG")             # testes
        v = env or setting()
        _state["lang"] = v if v in ("pt", "en") else qgis_language()
    return _state["lang"]


def en():
    if _state["en"] is None:
        try:
            with open(os.path.join(HERE, "i18n", "en.json"), encoding="utf-8") as fh:
                _state["en"] = json.load(fh)
        except (OSError, ValueError):
            _state["en"] = {}
    return _state["en"]


def tr_(text):
    """Texto de interface no idioma escolhido (o original em português é a chave)."""
    if not isinstance(text, str) or lang() == "pt":
        return text
    return en().get(text, text)


def field_expr(field, values=()):
    """Expressão QGIS que mostra um campo de vocabulário (ex.: bens minerais) no idioma escolhido.
    values = valores que aparecem na camada (só esses entram no mapa de tradução)."""
    f = '"' + field + '"'
    if lang() == "pt":
        return f
    d = en()
    pairs = [(v, d[v]) for v in sorted({str(x) for x in values if x is not None})
             if isinstance(d.get(v), str) and "'" not in v + d[v]]
    if not pairs:
        return f
    body = ", ".join(f"'{k}', '{v}'" for k, v in pairs)
    return f"coalesce(map_get(map({body}), {f}), {f})"


def html_(text):
    """Páginas HTML/JS geradas com rótulos em português: troca cada rótulo conhecido (mais longos primeiro)."""
    if lang() == "pt":
        return text
    pairs = en().get("__html__", {})
    for pt in sorted(pairs, key=len, reverse=True):
        text = text.replace(pt, pairs[pt])
    return text


def translate_tree(root):
    """Traduz, pelo dicionário, os textos fixos de uma janela já montada: rótulos, botões, caixas de grupo,
    abas, dicas, textos de exemplo e cabeçalhos de tabela. Listas suspensas ficam de fora (o texto escolhido
    às vezes é o valor gravado no banco). Só troca textos que existem no dicionário."""
    if lang() == "pt" or root is None:
        return 0
    from qgis.PyQt import QtWidgets
    d = en()
    n = 0

    def t(s):
        return d.get(s) if s and s in d else None
    for w in [root] + root.findChildren(QtWidgets.QWidget):
        try:
            if isinstance(w, (QtWidgets.QLabel, QtWidgets.QAbstractButton)):
                v = t(w.text())
                if v:
                    w.setText(v)
                    n += 1
            if isinstance(w, QtWidgets.QGroupBox):
                v = t(w.title())
                if v:
                    w.setTitle(v)
                    n += 1
            if isinstance(w, QtWidgets.QLineEdit):
                v = t(w.placeholderText())
                if v:
                    w.setPlaceholderText(v)
            if isinstance(w, QtWidgets.QTabWidget):
                for i in range(w.count()):
                    v = t(w.tabText(i))
                    if v:
                        w.setTabText(i, v)
                    v = t(w.tabToolTip(i))
                    if v:
                        w.setTabToolTip(i, v)
            if hasattr(w, "defaultText") and hasattr(w, "setDefaultText"):      # QgsCheckableComboBox
                v = t(w.defaultText())
                if v:
                    w.setDefaultText(v)
            if isinstance(w, QtWidgets.QComboBox) and not isinstance(w, QtWidgets.QFontComboBox):
                # só itens com valor guardado à parte (itemData): o texto é só exibição
                for i in range(w.count()):
                    if w.itemData(i) is not None:
                        v = t(w.itemText(i))
                        if v:
                            w.setItemText(i, v)
            if isinstance(w, QtWidgets.QTableWidget):
                for i in range(w.columnCount()):
                    it = w.horizontalHeaderItem(i)
                    if it is not None and t(it.text()):
                        it.setText(t(it.text()))
            v = t(w.toolTip())
            if v:
                w.setToolTip(v)
        except RuntimeError:          # widget apagado no meio do caminho
            continue
    return n


_PKG = __name__.rsplit(".", 2)[0]          # "dharma" (ou o nome da pasta do plugin)
_hook = {"on": False, "slot": None}

# Por que não um eventFilter no QApplication: ele faz o PyQt converter TODO objeto que recebe evento
# (inclusive timers de objetos sendo destruídos) e isso derruba o QGIS no macOS (SIGSEGV em
# sip convertSubClass). Aqui só tocamos nos diálogos do próprio DHARMA.


def _translate_once(dlg):
    try:
        if not dlg.property("dharma_tr"):
            dlg.setProperty("dharma_tr", True)
            translate_tree(dlg)
    except RuntimeError:
        pass


def _patch_dialog_classes():
    """Embrulha showEvent de cada QDialog definido nos módulos do DHARMA já importados."""
    import sys
    from qgis.PyQt.QtWidgets import QDialog
    for name, mod in list(sys.modules.items()):
        if mod is None or not (name == _PKG or name.startswith(_PKG + ".")):
            continue
        for obj in list(vars(mod).values()):
            if not isinstance(obj, type) or not issubclass(obj, QDialog) or obj.__module__ != name:
                continue
            if obj.__dict__.get("_dharma_tr_hooked"):
                continue
            orig = obj.__dict__.get("showEvent")

            def showEvent(self, ev, _orig=orig, _cls=obj):
                _translate_once(self)
                if _orig is not None:
                    return _orig(self, ev)
                return super(_cls, self).showEvent(ev)
            obj.showEvent = showEvent
            obj._dharma_tr_hooked = True


def _on_focus(_old, new):
    """Reserva: diálogo de um módulo importado depois do gancho – traduz ao receber o foco."""
    try:
        if new is None:
            return
        w = new.window()
        mod = type(w).__module__
        if mod.startswith(_PKG + ".") and not w.property("dharma_tr"):
            from qgis.PyQt.QtWidgets import QDialog
            if isinstance(w, QDialog):
                _translate_once(w)
        _patch_dialog_classes()
    except RuntimeError:
        pass


def install_dialog_filter():
    """Traduz cada diálogo do DHARMA na primeira vez que aparece (inglês). Chamado ao carregar o plugin."""
    if lang() == "pt" or _hook["on"]:
        return
    from qgis.PyQt.QtWidgets import QApplication
    _patch_dialog_classes()
    _hook["slot"] = _on_focus
    QApplication.instance().focusChanged.connect(_hook["slot"])
    _hook["on"] = True


def hook_new_dialogs():
    """Chamar depois de importar módulos com diálogos (ex.: ao criar o painel)."""
    if _hook["on"]:
        _patch_dialog_classes()


def remove_dialog_filter():
    if _hook["on"]:
        from qgis.PyQt.QtWidgets import QApplication
        try:
            QApplication.instance().focusChanged.disconnect(_hook["slot"])
        except (TypeError, RuntimeError):
            pass
        _hook["on"] = False
        _hook["slot"] = None
