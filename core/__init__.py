# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Núcleo do DHARMA: schema do GeoPackage, CRS, leitura de tabelas e validações.

Os módulos daqui não dependem da interface do QGIS (apenas de GDAL/OGR,
que acompanha o QGIS no Windows e no macOS), por isso podem ser testados
fora do QGIS.
"""
