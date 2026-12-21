# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Provedor de processamento do DHARMA (aparece na Caixa de Ferramentas)."""
from ..core.i18n import tr_
import os

from qgis.core import QgsProcessingProvider
from qgis.PyQt.QtGui import QIcon

from .alg_bases import BasesDownload
from .alg_buffer import ClusterBuffer


ICON = os.path.join(os.path.dirname(os.path.dirname(__file__)), "img", "dharma_icon.svg")

ALGORITHMS = [BasesDownload, ClusterBuffer]   # download automático de GeoTIFF retirado na 0.16 (ver core/aero.py)


class DharmaProvider(QgsProcessingProvider):

    def id(self):
        return "dharma"

    def name(self):
        return "DHARMA"

    def longName(self):
        return tr_("DHARMA – bases de fundo, projetos e banco de sondagem")

    def icon(self):
        return QIcon(ICON)

    def loadAlgorithms(self):
        for alg in ALGORITHMS:
            self.addAlgorithm(alg())


def open_dialog(alg_id, params=None, provider=None):
    """Abre o diálogo de um algoritmo do DHARMA pela instância do provedor DHARMA atual – nunca pelo id do
    registro, que pode apontar para uma versão antiga instalada em paralelo (scripts/complementos antigos)."""
    from qgis import processing
    from qgis.core import QgsApplication
    name = alg_id.split(":", 1)[-1]
    if provider is None:
        p = QgsApplication.processingRegistry().providerById("dharma")
        provider = p if isinstance(p, DharmaProvider) else None
    alg = provider.algorithm(name) if provider is not None else None
    if alg is None:
        for cls in ALGORITHMS:
            inst = cls()
            if inst.name() == name:
                alg = inst.create()
                break
    return processing.execAlgorithmDialog(alg if alg is not None else alg_id, params or {})
