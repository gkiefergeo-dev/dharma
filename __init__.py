# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later


def classFactory(iface):
    from .dharma_plugin import DharmaPlugin
    return DharmaPlugin(iface)
