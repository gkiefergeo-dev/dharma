# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Serviços online do catálogo (WMS, WFS, XYZ, vector tiles, ArcGIS REST) e portais.

Serviço não é baixado: vira uma conexão no Navegador do QGIS (Browser) ou uma camada ao vivo.
Para ter uma versão local datada de uma camada WFS/ArcGIS, use "Adicionar base…" na aba Bases
(tipo wfs com o typename, ou arcgis com a URL da camada) – ela entra no versionamento diário.
"""
import urllib.parse

from qgis.core import QgsProject, QgsRasterLayer, QgsSettings
from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtGui import QDesktopServices

CONNECTABLE = ("wms", "wfs", "xyz", "vectortile", "arcgis_rest")
LIVE = ("xyz", "vectortile")
TYPE_LABEL = {"wms": "WMS", "wfs": "WFS", "xyz": "XYZ", "vectortile": "Vector tiles",
              "arcgis_rest": "ArcGIS REST", "portal": "Portal / download", "api": "API"}


def conn_name(s):
    return f"DHARMA · {s['nome']}"


def _base_url(url):
    """URL de serviço OGC sem os parâmetros de GetCapabilities (o QGIS acrescenta os dele)."""
    p = urllib.parse.urlsplit(url)
    q = [(k, v) for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True)
         if k.lower() not in ("service", "request", "version")]
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, urllib.parse.urlencode(q), ""))


def _tree_set(section, keys_values, dynamic):
    """Grava pela árvore de configurações do QGIS ≥ 3.30; devolve False se ela não existir."""
    try:
        from qgis.core import QgsSettingsTree
    except ImportError:
        return False
    node = QgsSettingsTree.node("connections")
    if node is None:
        return False
    for part in section:
        node = node.childNode(part) if node is not None else None
    if node is None:
        return False
    ok = False
    for st in node.childrenSettings():
        key = st.definitionKey().rstrip("/").split("/")[-1]
        if key in keys_values:
            st.setVariantValue(keys_values[key], dynamic)
            ok = True
    return ok


def add_connection(s):
    """Cria (ou atualiza) a conexão do serviço no Navegador do QGIS. Devolve o nome da conexão."""
    name = conn_name(s)
    t = s["tipo"]
    st = QgsSettings()
    url = s["url"]
    if t in ("wms", "wfs"):
        url = _base_url(url)
        _tree_set(("ows", "connections"), {"url": url}, [t, name])
        st.setValue(f"qgis/connections-{t}/{name}/url", url)          # QGIS < 3.30
    elif t == "xyz":
        _tree_set(("xyz",), {"url": url, "zmax": int(s.get("zmax", 18)), "zmin": 0}, [name])
        st.setValue(f"qgis/connections-xyz/{name}/url", url)
        st.setValue(f"qgis/connections-xyz/{name}/zmax", int(s.get("zmax", 18)))
        st.setValue(f"qgis/connections-xyz/{name}/zmin", 0)
    elif t == "vectortile":
        _tree_set(("vector-tile",), {"url": url, "zmax": int(s.get("zmax", 14)), "zmin": 0,
                                     "service-type": "xyz"}, [name])
        st.setValue(f"qgis/connections-vector-tile/{name}/url", url)
        st.setValue(f"qgis/connections-vector-tile/{name}/zmax", int(s.get("zmax", 14)))
        st.setValue(f"qgis/connections-vector-tile/{name}/zmin", 0)
    elif t == "arcgis_rest":
        _tree_set(("arcgisfeatureserver",), {"url": url}, [name])
        st.setValue(f"qgis/connections-arcgisfeatureserver/{name}/url", url)
        st.setValue(f"qgis/connections-arcgismapserver/{name}/url", url)
    else:
        return None
    return name


def refresh_browser(iface):
    try:
        iface.reloadConnections()
    except AttributeError:
        pass


def add_live_layer(s, group=None):
    """Camada ao vivo (XYZ raster ou vector tiles) no mapa. Devolve a camada ou None."""
    url = s["url"]
    zmax = int(s.get("zmax", 14))
    enc = urllib.parse.quote(url, safe=":/{}")
    uri = f"type=xyz&url={enc}&zmax={zmax}&zmin=0"
    if s["tipo"] == "xyz":
        lyr = QgsRasterLayer(uri, s["nome"], "wms")
    elif s["tipo"] == "vectortile":
        from qgis.core import QgsVectorTileLayer
        lyr = QgsVectorTileLayer(uri, s["nome"])
    else:
        return None
    if not lyr.isValid():
        return None
    prj = QgsProject.instance()
    prj.addMapLayer(lyr, group is None)
    if group is not None:
        group.addLayer(lyr)
    return lyr


def open_page(s):
    QDesktopServices.openUrl(QUrl(s["url"]))
