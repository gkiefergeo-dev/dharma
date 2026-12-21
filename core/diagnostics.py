# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Diagnóstico do ambiente (Windows, macOS e Linux): versões, bibliotecas, pastas e conflitos.

O conflito mais comum aparece em quem usou versões antigas: um complemento antigo (DARMA/DHARMA em
outra pasta) que registra o mesmo provedor de Processamento "dharma". O relatório lista o que achou e o que fazer, em texto simples para
copiar e enviar.
"""
from .i18n import tr_
import os
import platform
import re
import sys

PROVIDER_ID = "dharma"
LEGACY_NAMES = ("darma", "dharma", "drilling database interlocutor")

def _module_file(obj):
    mod = sys.modules.get(type(obj).__module__)
    return os.path.abspath(getattr(mod, "__file__", "") or "") if mod else ""


def our_plugin_dir():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def provider_conflict(registry, ours=None):
    """Outro provedor já registrado com o id "dharma" (de outro complemento). Devolve (provedor, pasta) ou None."""
    other = registry.providerById(PROVIDER_ID) if registry is not None else None
    if other is None or other is ours:
        return None
    path = _module_file(other)
    if path and os.path.abspath(path).startswith(our_plugin_dir() + os.sep):
        return None                      # é o nosso (recarregado pelo Plugin Reloader)
    return other, os.path.dirname(os.path.dirname(path)) if path else "?"


def settings_dir():
    try:
        from qgis.core import QgsApplication
        return QgsApplication.qgisSettingsDirPath()
    except Exception:  # noqa: BLE001
        return ""


def legacy_plugins(base=None):
    """Outros complementos instalados que parecem versões antigas do DHARMA/DARMA."""
    base = base or os.path.join(settings_dir(), "python", "plugins")
    ours = os.path.normcase(our_plugin_dir())
    out = []
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return out
    for n in names:
        d = os.path.join(base, n)
        if os.path.normcase(os.path.abspath(d)) == ours or not os.path.isdir(d):
            continue
        meta = os.path.join(d, "metadata.txt")
        text = ""
        try:
            with open(meta, encoding="utf-8", errors="replace") as fh:
                text = fh.read(4000)
        except OSError:
            pass
        m = re.search(r"^name\s*=\s*(.+)$", text, re.M)
        name = (m.group(1).strip() if m else n)
        v = re.search(r"^version\s*=\s*(.+)$", text, re.M)
        if any(k in (name + " " + n).lower() for k in LEGACY_NAMES):
            out.append({"pasta": d, "nome": name, "versao": v.group(1).strip() if v else "?"})
    return out


def _gdal_drivers():
    try:
        from osgeo import gdal, ogr
        need = ("GPKG", "XLSX", "ODS", "CSV", "ESRI Shapefile")
        return gdal.__version__, {d: ogr.GetDriverByName(d) is not None for d in need}
    except Exception as e:  # noqa: BLE001
        return tr_("erro: {0}").format(e), {}


def _writable(folder):
    if not folder:
        return None
    try:
        os.makedirs(folder, exist_ok=True)
        probe = os.path.join(folder, ".dharma_teste_escrita")
        with open(probe, "w", encoding="utf-8") as fh:
            fh.write("ok")
        os.remove(probe)
        return True
    except OSError:
        return False


def collect(registry=None, ours=None, bases_folder="", projects_folder=""):
    """Dicionário com o estado do ambiente e a lista de problemas (cada um com a solução)."""
    info, problems = {}, []
    info["sistema"] = f"{platform.system()} {platform.release()} ({platform.machine()})"
    info["python"] = sys.version.split()[0]
    try:
        from qgis.core import Qgis
        info["qgis"] = Qgis.version()
    except Exception:  # noqa: BLE001
        info["qgis"] = "?"
    try:
        from qgis.PyQt.QtCore import QT_VERSION_STR
        info["qt"] = QT_VERSION_STR
    except Exception:  # noqa: BLE001
        info["qt"] = "?"
    try:
        import numpy
        info["numpy"] = numpy.__version__
    except ImportError:
        info["numpy"] = tr_("não instalado")
        problems.append((tr_("numpy não encontrado"), tr_("Mapa de calor, geoquímica, REPEM e estrutural precisam do numpy, "
                         "que vem com o QGIS. Reinstale o QGIS (instalador oficial ou OSGeo4W completo).")))
    gv, drv = _gdal_drivers()
    info["gdal"] = gv
    for d, ok in drv.items():
        if not ok:
            problems.append((tr_("GDAL sem o formato {0}").format(d),
                             tr_("Leitura de planilhas/GeoPackage depende dele; atualize o QGIS.")))
    info["plugin"] = our_plugin_dir()
    c = provider_conflict(registry, ours) if registry is not None else None
    if c:
        problems.append((tr_("Outro complemento registrou o provedor de Processamento 'dharma'"),
                         f"Pasta: {c[1]}. É uma versão antiga; desative-a em Complementos → Gerenciar e "
                         "instalar complementos (aba Instalados) e reinicie o QGIS. O DHARMA atual assumiu o provedor."))
    for p in legacy_plugins():
        problems.append((f"Complemento antigo instalado: {p['nome']} v{p['versao']}",
                         tr_("Pasta: {0}. Desinstale-o em Complementos (ou apague a pasta com o QGIS fechado) para não misturar algoritmos e configurações.").format(p['pasta'])))
    for label, folder in ((tr_("pasta das bases"), bases_folder), (tr_("pasta dos projetos"), projects_folder)):
        w = _writable(folder)
        info[label] = f"{folder or '(não definida)'}" + ("" if w is None else (tr_(" – gravável") if w else tr_(" – SEM PERMISSÃO")))
        if w is False:
            problems.append((tr_("Sem permissão de escrita na {0}").format(label),
                             tr_("{0}: escolha uma pasta do usuário (ex.: Documentos). No Windows, evite pastas sincronizadas abertas em outro programa e a raiz de C:\\.").format(folder)))
        if folder and len(folder) > 150 and platform.system() == "Windows":
            problems.append((tr_("Caminho longo na {0}").format(label),
                             tr_("O Windows limita caminhos a 260 caracteres; use uma pasta mais curta (ex.: C:\\DHARMA).")))
    return {"info": info, "problems": problems}


def report_text(d):
    lines = [tr_("DHARMA – diagnóstico do ambiente"), ""]
    for k, v in d["info"].items():
        lines.append(f"{k}: {v}")
    lines.append("")
    if d["problems"]:
        lines.append(tr_("{0} ponto(s) de atenção:").format(len(d['problems'])))
        for i, (p, fix) in enumerate(d["problems"], 1):
            lines.append(f"{i}. {p}\n   → {fix}")
    else:
        lines.append(tr_("Nenhum problema encontrado."))
    return "\n".join(lines)
