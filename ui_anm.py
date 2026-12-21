# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Vínculo automático dos dados de exploração com o processo ANM (SIGMINE) – parte de interface."""
from .core.i18n import tr_
from qgis.core import Qgis, QgsProject
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QApplication, QMessageBox

from .core import anm_link, catalog
import logging
_LOG = logging.getLogger("dharma")


def sigmine_path():
    try:
        from .ui_bases import bases_folder
        return catalog.latest_sigmine(bases_folder())
    except Exception:  # noqa: BLE001 – sem pasta de bases: usa só os processos do projeto
        return None


def link(widget, gpkg, tables, only_empty=True, auto_values=(), quiet=True):
    """Roda o vínculo, atualiza as camadas abertas e avisa na barra de mensagens (ou numa janela)."""
    if not gpkg:
        return None
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        res = anm_link.assign(gpkg, tables, sigmine_path(), only_empty=only_empty, auto_values=auto_values)
    except Exception as e:  # noqa: BLE001 – o vínculo nunca impede o cadastro
        QApplication.restoreOverrideCursor()
        if not quiet:
            QMessageBox.warning(widget, "DHARMA", tr_("Não foi possível consultar o SIGMINE:\n{0}").format(e))
        return None
    QApplication.restoreOverrideCursor()
    names = set(tables) | ({"project_claims"} if res.get("added") else set())
    for lyr in QgsProject.instance().mapLayers().values():
        src = lyr.source()
        if gpkg in src and any(f"layername={n}" in src for n in names):
            lyr.reload()
            lyr.triggerRepaint()
    text = anm_link.summary(res)
    if not text:
        return res
    if quiet:
        try:
            from qgis.utils import iface
            iface.messageBar().pushMessage(tr_("DHARMA · Processo ANM"), text,
                                           Qgis.MessageLevel.Warning if res.get("added") else Qgis.MessageLevel.Info,
                                           12)
        except Exception as exc:  # noqa: BLE001 – sem iface (testes)
            _LOG.debug("ui_anm.py:50: %r", exc)
    else:
        QMessageBox.information(widget, tr_("DHARMA · Processo ANM"), text)
    return res
