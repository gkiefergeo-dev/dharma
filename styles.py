# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Estilos padrão das bases de fundo.

- SIGMINE: só contorno, linha preta de 0,26 mm, sem preenchimento.
- Geologia (SGB): categorizado pela sigla da unidade (SIGLA_UNID), com a cor
  da idade no esquema do USGS ("American color system", USGS Techniques and
  Methods 11-B1 / FGDC-STD-013-2006): amarelo (Quaternário) → laranja/castanho
  (Terciário) → verde-oliva (Cretáceo) → verde (Jurássico) → verde-azulado
  (Triássico) → azul (Permiano/Carbonífero) → púrpuras (Devoniano, Siluriano)
  → vermelho atenuado (Ordoviciano) → castanho-avermelhado (Cambriano) →
  oliva/cinza (Pré-Cambriano). Unidades da mesma idade recebem variações leves
  de tom para continuarem distinguíveis.

O estilo é gravado como padrão dentro do próprio GeoPackage (tabela
layer_styles): a camada abre estilizada em qualquer projeto QGIS.
"""
from .core.i18n import tr_
import colorsys
import hashlib
import re

# chave de idade -> (rótulo, RGB base) em ordem do mais novo ao mais antigo
AGES = [
    ("Q", tr_("Quaternário"), (255, 247, 140)),
    ("N", tr_("Neógeno"), (255, 205, 95)),
    ("E", tr_("Paleógeno"), (238, 165, 98)),
    ("K", tr_("Cretáceo"), (168, 204, 96)),
    ("J", tr_("Jurássico"), (86, 178, 108)),
    ("T", tr_("Triássico"), (78, 178, 168)),
    ("P", "Permiano", (96, 160, 218)),
    ("C", tr_("Carbonífero"), (112, 128, 206)),
    ("D", "Devoniano", (150, 128, 178)),
    ("S", "Siluriano", (184, 112, 168)),
    ("O", "Ordoviciano", (214, 122, 134)),
    ("CM", "Cambriano", (178, 110, 86)),
    ("NP", "Neoproterozoico", (170, 150, 96)),
    ("MP", "Mesoproterozoico", (142, 158, 98)),
    ("PP", "Paleoproterozoico", (176, 136, 112)),
    ("A", "Arqueano", (148, 148, 140)),
    ("?", "Idade indefinida", (205, 205, 205)),
]
AGE_RGB = {k: rgb for k, _l, rgb in AGES}
AGE_LABEL = {k: l for k, l, _rgb in AGES}
AGE_ORDER = {k: i for i, (k, _l, _rgb) in enumerate(AGES)}

_PERIOD = {
    "quaternario": "Q", "neogeno": "N", "paleogeno": "E", "cretaceo": "K",
    "jurassico": "J", "triassico": "T", "permiano": "P", "carbonifero": "C",
    "devoniano": "D", "siluriano": "S", "ordoviciano": "O", "cambriano": "CM",
    "ediacarano": "NP", "criogeniano": "NP", "toniano": "NP",
    "esteniano": "MP", "ectasiano": "MP", "calimiano": "MP",
    "estateriano": "PP", "orosiriano": "PP", "riaciano": "PP", "sideriano": "PP",
}
_ERA = {
    "cenozoico": "N", "mesozoico": "K", "paleozoico": "D",
    "neoproterozoico": "NP", "mesoproterozoico": "MP", "paleoproterozoico": "PP",
    "neoarqueano": "A", "mesoarqueano": "A", "paleoarqueano": "A", "eoarqueano": "A",
}

SIGLA_FIELDS = ("SIGLA_UNID", "SIGLA", "SIGLA_UNIDADE", "COD_UNI", "SIGLA_UNI")
NAME_FIELDS = ("NOME_UNIDA", "NOME_UNIDADE", "NOME", "UNIDADE")


def _plain(text):
    import unicodedata
    t = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return t.strip().lower()


def age_key(sigla, periodo=None, era=None, eon=None):
    """Idade de uma unidade do SGB pelo prefixo da sigla; senão pelos campos de idade."""
    s = str(sigla or "").strip()
    if s.lower().startswith("c_cortado") or s[:1] in ("Є", "Ɛ", "€"):
        return "CM"
    for pre in ("NP", "MP", "PP"):
        if s.startswith(pre):
            return pre
    if s.startswith("A"):
        return "A"
    first = s[:1]
    if first in ("Q", "N", "E", "K", "J", "T", "P", "C", "D", "S", "O") and not s.startswith(("PZ", "PR")):
        return first
    k = _PERIOD.get(_plain(periodo))
    if k:
        return k
    k = _ERA.get(_plain(era))
    if k:
        return k
    e = _plain(eon)
    if e.startswith("arque"):
        return "A"
    if e.startswith("protero"):
        return "MP"
    return "?"


def unit_rgb(key, sigla):
    """Cor da idade com variação leve e determinística por sigla."""
    r, g, b = (c / 255.0 for c in AGE_RGB.get(key, AGE_RGB["?"]))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    d = hashlib.sha256(str(sigla).encode("utf-8")).digest()  # só varia a cor
    l = min(0.92, max(0.30, l + (d[0] / 255.0 - 0.5) * 0.22))
    s = min(1.0, max(0.15, s + (d[1] / 255.0 - 0.5) * 0.25))
    h = (h + (d[2] / 255.0 - 0.5) * 0.025) % 1.0
    r, g, b = colorsys.hls_to_rgb(h, l, s)
    return int(r * 255), int(g * 255), int(b * 255)


def is_intrusive(sigla):
    return bool(re.search(r"_(gamma|delta|beta|alfa|alpha|mu|nu|epsilon)", str(sigla), re.I))


# ----------------------------------------------------------------------
# Aplicação no QGIS
# ----------------------------------------------------------------------
def _field(layer, candidates):
    names = {f.name().upper(): f.name() for f in layer.fields()}
    return next((names[c] for c in candidates if c in names), None)


def style_sigmine(layer):
    from qgis.core import QgsFillSymbol, QgsSingleSymbolRenderer
    sym = QgsFillSymbol.createSimple({
        "style": "no", "outline_style": "solid", "outline_color": "0,0,0,255",
        "outline_width": "0.26", "outline_width_unit": "MM"})
    layer.setRenderer(QgsSingleSymbolRenderer(sym))
    return True


def style_geology(layer):
    """Categoriza pela sigla da unidade com cores USGS por idade."""
    from qgis.core import (QgsCategorizedSymbolRenderer, QgsFeatureRequest, QgsFillSymbol,
                           QgsRendererCategory)
    sig = _field(layer, SIGLA_FIELDS)
    if sig is None:
        return False
    name = _field(layer, NAME_FIELDS)
    per = _field(layer, ("PERIODO_MA", "PERIODO_MAX"))
    era = _field(layer, ("ERA_MAXIMA", "ERA_MAX"))
    eon = _field(layer, ("EON_IDAD_M", "EON_MAX"))
    attrs = [f for f in (sig, name, per, era, eon) if f]
    req = QgsFeatureRequest()
    req.setFlags(QgsFeatureRequest.Flag.NoGeometry if hasattr(QgsFeatureRequest, "Flag")
                 else QgsFeatureRequest.NoGeometry)
    req.setSubsetOfAttributes(attrs, layer.fields())
    units = {}
    for f in layer.getFeatures(req):
        s = f[sig]
        if s in (None, "") or s in units:
            continue
        units[s] = (f[name] if name else "", age_key(s, f[per] if per else None,
                                                    f[era] if era else None,
                                                    f[eon] if eon else None))
    cats = []
    for s in sorted(units, key=lambda x: (AGE_ORDER.get(units[x][1], 99), str(x))):
        nm, key = units[s]
        r, g, b = unit_rgb(key, s)
        sym = QgsFillSymbol.createSimple({
            "color": f"{r},{g},{b},255", "outline_color": "70,70,70,140",
            "outline_width": "0.06", "outline_width_unit": "MM"})
        label = f"{s} – {nm}" if nm else str(s)
        cats.append(QgsRendererCategory(s, sym, f"{label} [{AGE_LABEL.get(key, '')}]"))
    layer.setRenderer(QgsCategorizedSymbolRenderer(sig, cats))
    return True


# ----------------------------------------------------------------------
# Ocorrências minerais: cor pela substância principal
# ----------------------------------------------------------------------
SUBSTANCE_RGB = {
    "ouro": (255, 200, 0), "prata": (192, 192, 192), "platina": (229, 228, 226),
    "paladio": (210, 210, 200), "cobre": (184, 115, 51), "ferro": (139, 0, 0),
    "manganes": (128, 0, 128), "cromo": (46, 139, 87), "niquel": (0, 168, 107),
    "cobalto": (0, 71, 171), "zinco": (127, 143, 166), "chumbo": (79, 79, 79),
    "estanho": (169, 169, 169), "tungstenio": (93, 64, 55), "aluminio": (224, 123, 57),
    "litio": (255, 105, 180), "niobio": (70, 130, 180), "tantalo": (95, 158, 160),
    "berilio": (135, 206, 235), "terras raras": (153, 50, 204), "uranio": (173, 255, 47),
    "titanio": (112, 128, 144), "vanadio": (106, 90, 205), "molibdenio": (72, 61, 139),
    "diamante": (0, 230, 230), "grafita": (25, 25, 25), "fosforo": (143, 188, 143),
    "potassio": (255, 127, 80), "carvao": (0, 0, 0), "turfa": (101, 67, 33),
    "petroleo": (40, 40, 40), "gas": (60, 60, 60), "calcario": (230, 225, 200),
    "argila": (210, 180, 140), "areia": (244, 225, 161), "caulim": (245, 245, 245),
    "quartzo": (220, 220, 255), "talco": (200, 255, 200), "bario": (255, 228, 181),
    "fluor": (186, 85, 211), "gipsita": (255, 250, 205), "magnesita": (240, 230, 140),
    "esmeralda": (0, 155, 72), "agua marinha": (127, 255, 212), "ametista": (153, 102, 204),
    "turmalina": (199, 21, 133), "topazio": (255, 191, 0), "granito": (205, 170, 170),
    "marmore": (240, 240, 240), "rocha ornamental": (188, 143, 143),
}
CLASS_RGB = {
    "metais nobres": (255, 200, 0), "metais ferrosos": (165, 42, 42),
    "metais nao ferrosos e semimetais": (255, 140, 0), "gemas": (0, 206, 209),
    "rochas e minerais industriais": (150, 150, 150),
    "material de uso na construcao civil": (200, 184, 138),
    "insumos para agricultura": (107, 142, 35), "recursos minerais energeticos": (30, 30, 30),
    "agua mineral ou potavel de mesa": (30, 144, 255), "agua de uso balneario": (100, 170, 255),
}
SUBST_FIELDS = ("SUBSTANCIAS", "SUBSTANCIA", "SUBS")
MAIN_SUBST_EXPR = "trim(regexp_replace(\"{f}\", '[,;/].*$', ''))"


def main_substance(text):
    return re.split(r"\s*[,;/]", str(text or "").strip())[0].strip()


def substance_rgb(subst, classe=None):
    key = _plain(subst)
    if key in SUBSTANCE_RGB:
        return SUBSTANCE_RGB[key]
    for k, rgb in SUBSTANCE_RGB.items():       # "Quartzo hialino (Cristal...)" -> quartzo
        if key.startswith(k):
            return rgb
    base = CLASS_RGB.get(_plain(classe), (189, 189, 189))
    r, g, b = (c / 255.0 for c in base)
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    d = hashlib.sha256(key.encode()).digest()  # só varia a cor
    l = min(0.85, max(0.25, l + (d[0] / 255.0 - 0.5) * 0.3))
    r, g, b = colorsys.hls_to_rgb(h, l, s)
    return int(r * 255), int(g * 255), int(b * 255)


def style_occurrences(layer, shape="circle", size=2.4, outline="40,40,40,255"):
    from qgis.core import (QgsCategorizedSymbolRenderer, QgsFeatureRequest, QgsMarkerSymbol,
                           QgsRendererCategory)
    sub = _field(layer, SUBST_FIELDS)
    if sub is None:
        return False
    cls = _field(layer, ("CLASSES_UTILITARIAS", "CLASSE_UTILITARIA"))
    req = QgsFeatureRequest()
    req.setFlags(QgsFeatureRequest.Flag.NoGeometry if hasattr(QgsFeatureRequest, "Flag")
                 else QgsFeatureRequest.NoGeometry)
    req.setSubsetOfAttributes([a for a in (sub, cls) if a], layer.fields())
    count, classe = {}, {}
    for f in layer.getFeatures(req):
        m = main_substance(f[sub])
        if not m:
            continue
        count[m] = count.get(m, 0) + 1
        if cls and m not in classe and f[cls]:
            classe[m] = main_substance(f[cls])
    cats = []
    for m in sorted(count, key=lambda x: (-count[x], x)):
        r, g, b = substance_rgb(m, classe.get(m))
        sym = QgsMarkerSymbol.createSimple({
            "name": shape, "color": f"{r},{g},{b},255", "size": str(size),
            "outline_color": outline, "outline_width": "0.2" if shape == "circle" else "0.35"})
        cats.append(QgsRendererCategory(m, sym, f"{m} ({count[m]})"))
    layer.setRenderer(QgsCategorizedSymbolRenderer(MAIN_SUBST_EXPR.format(f=sub), cats))
    return True


# ----------------------------------------------------------------------
# Demais camadas da base SIG 1:1M do SGB
# ----------------------------------------------------------------------
GEOLOGY_VISIBLE = ("geolog", "litolog", "sistema_viario", "viario", "rodovia", "estrada", "hidrograf")


def _line(layer, color, width, style="solid"):
    from qgis.core import QgsLineSymbol, QgsSingleSymbolRenderer
    layer.setRenderer(QgsSingleSymbolRenderer(QgsLineSymbol.createSimple(
        {"line_color": color, "line_width": str(width), "line_style": style, "capstyle": "round"})))
    return True


def _fill(layer, fill, outline, width, style="solid"):
    from qgis.core import QgsFillSymbol, QgsSingleSymbolRenderer
    layer.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple(
        {"color": fill, "style": "solid" if fill else "no", "outline_color": outline,
         "outline_width": str(width), "outline_style": style})))
    return True


def _geom(layer):
    from qgis.core import QgsWkbTypes
    t = QgsWkbTypes.displayString(layer.wkbType())
    return "polygon" if "Polygon" in t else ("line" if "Line" in t else "point")


def style_sgb_layer(layer, name):
    n = name.lower()
    g = _geom(layer)
    if "hidrograf" in n:
        return _line(layer, "0,112,192,255", 0.3) if g == "line" else \
            _fill(layer, "166,206,227,255", "0,112,192,255", 0.2)
    if "viario" in n or "rodovia" in n or "estrada" in n:
        return _line(layer, "160,82,45,255", 0.3)
    if "limite_internacional" in n:
        return _fill(layer, None, "0,0,0,255", 0.5, "dash dot")
    if "limite_estadual" in n:
        return _fill(layer, None, "80,80,80,255", 0.4, "dash")
    if "limite_municipal" in n:
        return _fill(layer, None, "150,150,150,255", 0.15)
    if "area_urbana" in n or "urbana" in n:
        return _fill(layer, "190,190,190,180", "120,120,120,255", 0.1)
    if g == "polygon":
        return style_geology(layer)
    return False


def default_visible(base_id, layer_name):
    """Base 1:1M do SGB: liga só geologia, estradas e hidrografia; demais desligadas.
    Levantamentos geofísicos: carregam desligados (são polígonos grandes que cobrem o mapa)."""
    if "geofisic" in (base_id or ""):
        return False
    if base_id == "sgb_geologia_1m":
        n = (layer_name or "").lower()
        return any(k in n for k in GEOLOGY_VISIBLE)
    return True


def style_for(base_id, layer, layer_name=None):
    """Aplica o estilo padrão da base (se houver). Retorna True se estilizou."""
    name = layer_name or layer.name()
    if base_id == "sigmine":
        return style_sigmine(layer)
    if base_id == "usgs_mrds" or _field(layer, ("DEV_STAT",)):
        return style_occurrences(layer, shape="square", size=2.6, outline="0,0,0,255")   # USGS: quadrado
    if base_id == "sgb_ocorrencias" or _field(layer, ("SUBSTANCIAS",)):
        return style_occurrences(layer)
    if base_id == "sgb_geologia_1m":
        return style_sgb_layer(layer, name)
    if base_id == "sgb_geologia_1m" or _field(layer, SIGLA_FIELDS) and _field(layer, ("ERA_MAXIMA", "PERIODO_MA")):
        from qgis.core import QgsWkbTypes
        if "Polygon" in QgsWkbTypes.displayString(layer.wkbType()):
            return style_geology(layer)
    return False


def save_as_default(layer, description=tr_("Estilo padrão DHARMA")):
    """Grava o estilo atual como padrão no GeoPackage (tabela layer_styles)."""
    try:
        res = layer.saveStyleToDatabase("DHARMA", description, True, "")
    except TypeError:                                    # assinaturas novas
        res = layer.saveStyleToDatabaseV2("DHARMA", description, True, "")
    return res


def has_default_style(gpkg_path, layer_name):
    import sqlite3
    try:
        con = sqlite3.connect(f"file:{gpkg_path}?mode=ro", uri=True)
        try:
            row = con.execute("SELECT count(*) FROM layer_styles WHERE f_table_name=? AND useAsDefault",
                              (layer_name,)).fetchone()
        finally:
            con.close()
        return bool(row and row[0])
    except Exception:
        return False


def ensure_style(layer, gpkg_path, layer_name, base_id, force=False):
    """Usa o estilo gravado no GPKG; se não houver (ou force), aplica o padrão e grava."""
    if not force and has_default_style(gpkg_path, layer_name):
        return False
    if style_for(base_id, layer, layer_name):
        save_as_default(layer)
        layer.triggerRepaint()
        return True
    return False


def style_gpkg(gpkg_path, base_id):
    """Estiliza e grava o estilo padrão de todas as camadas aplicáveis de um GPKG."""
    from qgis.core import QgsVectorLayer
    from .processing.common import gpkg_layers
    done = []
    for lname in gpkg_layers(gpkg_path):
        lyr = QgsVectorLayer(f"{gpkg_path}|layername={lname}", lname, "ogr")
        if lyr.isValid() and style_for(base_id, lyr, lname):
            save_as_default(lyr)
            done.append(lname)
    return done


# ----------------------------------------------------------------------
# Ordem e visibilidade no painel de camadas
# ----------------------------------------------------------------------
def draw_rank(layer):
    """Pontos em cima, linhas, contornos (SIGMINE), polígonos; geologia no fundo."""
    try:
        g = _geom(layer)
    except Exception:
        return 5
    if g == "point":
        return 0
    if g == "line":
        return 1
    r = layer.renderer()
    if r is not None and r.type() == "categorizedSymbol" and _field(layer, SIGLA_FIELDS):
        return 4
    return 2 if r is not None and r.type() == "singleSymbol" and \
        r.symbol().symbolLayer(0).properties().get("style") == "no" else 3


def reorder_group(group):
    """Reordena as camadas de um grupo pela ordem de desenho (sem perder visibilidade)."""
    from qgis.core import QgsLayerTreeLayer
    nodes = [n for n in group.children() if isinstance(n, QgsLayerTreeLayer) and n.layer()]
    order = sorted(nodes, key=lambda n: draw_rank(n.layer()))
    if [n.layerId() for n in order] == [n.layerId() for n in nodes]:
        return
    for i, n in enumerate(order):
        clone = n.clone()
        group.insertChildNode(i, clone)
    for n in nodes:
        group.removeChildNode(n)
