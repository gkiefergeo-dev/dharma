# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Data Intelligence: cruza a vizinhança do projeto com as bases públicas e sugere potencial mineral.

Linhas de evidência, dentro de um buffer definido pelo usuário (a partir do centro ou do
limite da área do projeto):
  1. Ocorrências minerais do Geobank (SGB) e depósitos do USGS (MRDS): peso pela importância
     (depósito > ocorrência > indício), pelo status (mina, garimpo) e pela distância; o USGS pesa
     0,8 e não conta de novo o local que já está no Geobank (mesmo bem a até 1 km).
  2. Processos minerários do SIGMINE: substância requerida, peso pela fase (concessão >
     requerimento de lavra > pesquisa...) e pela distância; os processos do próprio projeto
     contam em dobro.
  3. Litologias da base 1:1M: afinidade rocha → bem mineral (tabela LITHO_AFFINITY),
     ponderada pela fração da área do buffer coberta pela unidade (dobro dentro da área do
     projeto).

As três linhas viram notas de 0 a 1 (saturação exponencial) e se combinam numa nota de 0 a
100, com bônus quando há convergência de linhas independentes. É um motor de regras
(evidências ponderadas), transparente e reproduzível: cada nota vem com as evidências que a
geraram. Serve para orientar a investigação, não substitui a avaliação geológica.

Só usa GDAL/OGR (testável fora do QGIS).
"""
from .i18n import tr_
import math
import re
import unicodedata

from osgeo import ogr, osr

from .crs import sirgas_utm_epsg_from_lonlat

ogr.UseExceptions()

DISCLAIMER = ("Sugestão automática por regras de evidência (proximidade de ocorrências do Geobank e do USGS, "
              "lavras do mesmo bem, afinidade litológica e, quando baixadas, geoquímica regional, províncias "
              "minerais e estruturas do SGB) sobre bases públicas em escala "
              "regional (geologia 1:1.000.000). Indica onde olhar; não é estimativa de recurso "
              "e não substitui a avaliação geológica.")


# ----------------------------------------------------------------------
# Nomes de substâncias
# ----------------------------------------------------------------------
def _plain(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s.lower()).strip()


# termo (sem acento, minúsculo) → bem mineral canônico; ordem importa (mais específico primeiro)
ALIASES = [
    ("agua mineral", "Água mineral"), ("agua potavel", "Água mineral"),
    ("terras raras", "Terras raras"), ("monazita", "Terras raras"), ("xenotima", "Terras raras"),
    ("ouro", "Ouro"), ("prata", "Prata"),
    ("ferro", "Ferro"), ("hematita", "Ferro"), ("magnetita", "Ferro"), ("itabirito", "Ferro"),
    ("manganes", "Manganês"), ("cobre", "Cobre"), ("calcopirita", "Cobre"),
    ("niquel", "Níquel"), ("garnierita", "Níquel"), ("cobalto", "Cobalto"),
    ("grafit", "Grafita"),
    ("litio", "Lítio"), ("espodumen", "Lítio"), ("petalita", "Lítio"), ("lepidolita", "Lítio"),
    ("ambligonita", "Lítio"),
    ("tantal", "Tântalo"), ("columbita", "Nióbio"), ("niobio", "Nióbio"), ("pirocloro", "Nióbio"),
    ("cassiterita", "Estanho"), ("estanho", "Estanho"),
    ("wolframita", "Tungstênio"), ("scheelita", "Tungstênio"), ("tungst", "Tungstênio"),
    ("beril", "Berílio"),
    ("bauxita", "Alumínio (bauxita)"), ("aluminio", "Alumínio (bauxita)"),
    ("cromo", "Cromo"), ("cromita", "Cromo"),
    ("platin", "EGP (platinoides)"), ("paladio", "EGP (platinoides)"),
    ("vanadio", "Vanádio"), ("titanio", "Titânio"), ("ilmenita", "Titânio"), ("rutilo", "Titânio"),
    ("anatasio", "Titânio"),
    ("diamante", "Diamante"),
    ("fosfat", "Fosfato"), ("apatita", "Fosfato"),
    ("potassio", "Potássio"), ("silvinita", "Potássio"), ("sal-gema", "Sal-gema"),
    ("zinco", "Zinco"), ("esfalerita", "Zinco"), ("chumbo", "Chumbo"), ("galena", "Chumbo"),
    ("fluorita", "Fluorita"), ("barita", "Barita"), ("gipsita", "Gipsita"),
    ("magnesita", "Magnesita"), ("talco", "Talco"), ("caulim", "Caulim"),
    ("feldspato", "Feldspato"), ("mica", "Mica"), ("muscovita", "Mica"),
    ("vermiculita", "Vermiculita"), ("diatomito", "Diatomito"),
    ("turmalina", "Gemas"), ("esmeralda", "Gemas"), ("agua marinha", "Gemas"),
    ("agua-marinha", "Gemas"), ("ametista", "Gemas"), ("topazio", "Gemas"), ("opala", "Gemas"),
    ("agata", "Gemas"), ("citrino", "Gemas"), ("granada", "Gemas"), ("alexandrita", "Gemas"),
    ("quartzo", "Quartzo"), ("cristal de rocha", "Quartzo"),
    ("calcario", "Calcário"), ("dolomito", "Calcário"), ("marmore", "Mármore"),
    ("ardosia", "Ardósia"), ("quartzito", "Quartzito"),
    ("granito", "Granito"), ("gnaisse", "Gnaisse"), ("basalto", "Basalto"), ("brita", "Brita"),
    ("areia", "Areia"), ("cascalho", "Cascalho"), ("saibro", "Saibro"), ("argila", "Argila"),
    ("turfa", "Turfa"), ("carvao", "Carvão"), ("xisto betuminoso", "Xisto betuminoso"),
]

# materiais de uso imediato na construção civil (fora do ranking por padrão)
CONSTRUCTION = {"Areia", "Cascalho", "Saibro", "Argila", "Brita", "Granito", "Gnaisse",
                "Basalto", "Quartzito", "Água mineral", "Ardósia", "Turfa"}

IGNORE = {"dado nao cadastrado", "nao informado", "indeterminado", ""}


def canonical(text):
    """'MINÉRIO DE OURO' → 'Ouro'; desconhecido → nome limpo com inicial maiúscula."""
    p = _plain(text)
    p = re.sub(r"^(minerio|minerios) de ", "", p)
    if p in IGNORE:
        return None
    for key, name in ALIASES:
        if key in p:
            return name
    return p[:1].upper() + p[1:]


def split_substances(text):
    """'Ouro, Prata; Cobre' → ['Ouro', 'Prata', 'Cobre'] (canônicos, sem repetição)."""
    out = []
    for part in re.split(r"[,;/]| e ", str(text or "")):
        c = canonical(part)
        if c and c not in out:
            out.append(c)
    return out


# ----------------------------------------------------------------------
# Afinidade litologia → bens minerais (pesos 0–1, conhecimento geológico geral)
# ----------------------------------------------------------------------
LITHO_AFFINITY = [
    (("itabirit", "formacao ferrifera", "jaspilit", "bif"), {"Ferro": 1.0, "Manganês": 0.4, "Ouro": 0.3}),
    (("gondit", "queluzit"), {"Manganês": 1.0}),
    (("komatiit", "greenstone", "metabasalt", "metavulcan", "xisto verde", "metakomatiit"),
     {"Ouro": 0.9, "Níquel": 0.4, "Cobre": 0.3, "Zinco": 0.2}),
    (("serpentinit", "peridotit", "dunit", "ultramafic", "piroxenit", "harzburgit", "websterit"),
     {"Níquel": 0.9, "Cromo": 0.7, "Cobalto": 0.4, "EGP (platinoides)": 0.4, "Talco": 0.4}),
    (("gabro", "norit", "anortosit", "troctolit"),
     {"Titânio": 0.5, "Vanádio": 0.4, "Cobre": 0.3, "Níquel": 0.3, "Cromo": 0.2}),
    (("magnetitit",), {"Ferro": 0.6, "Vanádio": 0.5, "Titânio": 0.4, "Cobre": 0.3}),
    (("pegmatit",), {"Lítio": 0.8, "Tântalo": 0.7, "Berílio": 0.6, "Gemas": 0.6, "Estanho": 0.4,
                     "Feldspato": 0.5, "Mica": 0.5, "Nióbio": 0.3}),
    (("carbonatit",), {"Nióbio": 1.0, "Fosfato": 0.9, "Terras raras": 0.9, "Titânio": 0.5}),
    (("kimberlit", "lamproit"), {"Diamante": 1.0}),
    (("grafit", "kinzigit"), {"Grafita": 0.9}),
    (("paragnaisse", "metapelit", "xisto aluminoso", "sillimanita"), {"Grafita": 0.3, "Gemas": 0.1}),
    (("calcario", "marmore", "dolomit", "calcissilicat", "metacalcario"),
     {"Calcário": 0.9, "Mármore": 0.6, "Zinco": 0.5, "Chumbo": 0.4, "Fluorita": 0.3, "Fosfato": 0.3}),
    (("filito carbonos", "xisto carbonos", "folhelho negro", "folhelho carbonos"),
     {"Zinco": 0.3, "Chumbo": 0.3, "Ouro": 0.3, "Grafita": 0.3}),
    (("ardosia",), {"Ardósia": 0.8}),
    (("metaconglomerad",), {"Ouro": 0.6, "Diamante": 0.4}),
    (("quartzito",), {"Quartzito": 0.6, "Ouro": 0.2}),
    (("metachert", "chert", "silexit"), {"Ouro": 0.3, "Manganês": 0.3}),
    (("bauxit",), {"Alumínio (bauxita)": 1.0}),
    (("laterit", "crosta lateritic", "canga"),
     {"Alumínio (bauxita)": 0.4, "Níquel": 0.3, "Manganês": 0.3, "Ferro": 0.3, "Ouro": 0.2, "Terras raras": 0.2}),
    (("aluvi", "aluviao", "terraco"), {"Areia": 0.8, "Cascalho": 0.6, "Ouro": 0.3, "Diamante": 0.2, "Estanho": 0.2}),
    (("areia", "cascalho"), {"Areia": 0.6, "Cascalho": 0.4}),
    (("granito", "granitoide", "monzogranito", "sienogranito"),
     {"Granito": 0.5, "Estanho": 0.2, "Tungstênio": 0.2, "Terras raras": 0.15, "Fluorita": 0.15}),
    (("granitica a", "anorogenic", "rapakivi", "amcg"),
     {"Estanho": 0.6, "Terras raras": 0.4, "Nióbio": 0.3, "Fluorita": 0.3, "Tântalo": 0.3}),
    (("greisen",), {"Estanho": 0.9, "Tungstênio": 0.6, "Berílio": 0.4}),
    (("sienit", "nefelin", "foiait"), {"Terras raras": 0.3, "Feldspato": 0.4, "Granito": 0.3}),
    (("riolit", "dacit", "vulcanica felsica", "metarriolit", "tufo"),
     {"Ouro": 0.4, "Cobre": 0.3, "Zinco": 0.3, "Chumbo": 0.2}),
    (("basalt", "diabasio"), {"Basalto": 0.6, "Gemas": 0.3, "Cobre": 0.15}),
    (("andesit",), {"Cobre": 0.3, "Ouro": 0.3}),
    (("tonalit", "trondhjemit", "ttg"), {"Ouro": 0.2}),
    (("gnaisse", "migmatit", "ortognaisse"), {"Gnaisse": 0.4}),
    (("argilito", "siltito", "folhelho", "argila"), {"Argila": 0.6}),
    (("evaporit", "halita", "gipsit", "anidrit"), {"Gipsita": 0.9, "Potássio": 0.6, "Sal-gema": 0.6}),
    (("fosforit",), {"Fosfato": 0.9}),
    (("carvao", "linhito"), {"Carvão": 0.9}),
]

LITHO_FIELDS = ("LITOTIPO1", "LITOTIPO2", "NOME_UNIDA", "ASSOC_MAGM", "AMBIENTE_T", "TIPO_DEPOS")


def litho_affinity(text):
    """Texto livre da unidade → {bem: peso, ...} e as palavras-chave que casaram."""
    p = _plain(text)
    out, hits = {}, []
    for keys, comm in LITHO_AFFINITY:
        k = next((k for k in keys if k in p), None)
        if k:
            hits.append(k)
            for c, w in comm.items():
                out[c] = max(out.get(c, 0.0), w)
    return out, hits


def _litho_detail(gpkg, fr, bucket, litho_rows, litho_geoms, say):
    """Cartas de detalhe do SGB no raio: mistura com a 1:1M pela cobertura (ver analyze)."""
    from . import geology_detail as GD
    info = {"cover": 0.0, "scales": {}, "weight": 0.0}
    lays = GD.layers(gpkg)
    if not lays:
        return info
    covered = None
    det = {}                                  # bem -> acumulado (frações da área coberta)
    feats = []
    for key, lname in lays:                   # do mais detalhado ao mais regional; cada ponto usa a melhor folha
        if covered is not None and fr.buffer_area_m2 and covered.GetArea() >= 0.97 * fr.buffer_area_m2:
            info["scales"][GD.LABEL[key]] = 0     # a folha mais detalhada já cobre o raio: não precisa desta
            continue
        say(f"Litologias ({GD.LABEL[key]})…")
        ds, lyr = _layer(gpkg, lname)
        fm = _fields(lyr)
        n, parts = 0, []
        cenv = covered.GetEnvelope() if covered is not None else None
        for f, gu in fr.candidates(lyr):
            # simplifica (10 m) antes de recortar: as cartas trazem milhares de vértices por polígono
            gs = gu.SimplifyPreserveTopology(10.0) or gu
            inter = gs.Intersection(fr.buffer_utm)
            if inter is None or inter.IsEmpty():
                continue
            if covered is not None:
                e = inter.GetEnvelope()
                if not (e[1] < cenv[0] or e[0] > cenv[1] or e[3] < cenv[2] or e[2] > cenv[3]):
                    a0 = inter.GetArea()
                    inter = inter.Difference(covered)     # já coberto por folha mais detalhada
                    if inter is None or inter.IsEmpty() or inter.GetArea() < max(1e4, 0.01 * a0):
                        continue                          # sobra só borda (lasca) entre folhas
            feats.append((key, f, fm, inter))
            parts.append(inter)
            n += 1
            if n % 50 == 0:
                say(tr_("Litologias ({0}): {1} polígonos…").format(GD.LABEL[key], n))
        del ds
        if parts:
            covered = _unary(parts + ([covered] if covered is not None else []))
        info["scales"][GD.LABEL[key]] = n
    if covered is None or covered.IsEmpty():
        return info
    cov_area = covered.GetArea()
    cover = min(cov_area / fr.buffer_area_m2, 1.0) if fr.buffer_area_m2 else 0.0
    for key, f, fm, inter in feats:
        frac = inter.GetArea() / cov_area if cov_area else 0.0
        in_proj = 0.0
        if fr.area_utm is not None and inter.Intersects(fr.area_utm):
            ip = inter.Intersection(fr.area_utm)
            in_proj = ip.GetArea() / max(fr.area_utm.GetArea(), 1.0) if ip else 0.0
        text = " ".join(str(_get(f, fm, k) or "") for k in GD.TEXT_FIELDS)
        aff, _hits = litho_affinity(text)
        sigla = str(_get(f, fm, "SIGLA") or "")
        nome = str(_get(f, fm, "NOME") or "")
        litho_geoms.append((inter, aff, f"{sigla} {nome}".strip(), GD.SCALE[key]))
        for c, w in aff.items():
            det[c] = det.get(c, 0.0) + w * (frac + 2.0 * in_proj)
            bucket(c)["units"][sigla or nome] = max(bucket(c)["units"].get(sigla or nome, 0), w)
        lit = str(_get(f, fm, "LITOTIPOS") or "")
        litho_rows.append({
            "sigla": sigla, "nome": nome, "litotipos": lit[:250],
            "idade": " / ".join(str(x) for x in (_get(f, fm, "ERA_MAX"), _get(f, fm, "SISTEMA_MAX")) if x),
            "era_maxima": _get(f, fm, "ERA_MAX"), "periodo_ma": _get(f, fm, "SISTEMA_MAX"),
            "eon_idad_m": _get(f, fm, "EON_MAX"), "escala": GD.LABEL[key],
            "pct_buffer": inter.GetArea() / fr.buffer_area_m2 * 100.0 if fr.buffer_area_m2 else 0.0,
            "pct_area": in_proj * 100.0,
            "afinidade": ", ".join(f"{c} {w:.1f}" for c, w in sorted(aff.items(), key=lambda kv: -kv[1])),
            "_aff": aff, "geom": fr.to_geo(inter)})
    w = 0.7 * cover
    for c in set(det) | {c for c, b in _ALL_BUCKETS(bucket).items() if b["litho"]}:
        b = bucket(c)
        b["litho"] = (1.0 - w) * b["litho"] + w * det.get(c, 0.0)
    info.update(cover=round(cover, 3), weight=round(w, 3))
    return info


def _unary(geoms):
    """União de muitos polígonos de uma vez (bem mais rápido que unir um a um)."""
    mp = ogr.Geometry(ogr.wkbMultiPolygon)
    for g in geoms:
        if g is None or g.IsEmpty():
            continue
        t = ogr.GT_Flatten(g.GetGeometryType())
        if t == ogr.wkbPolygon:
            mp.AddGeometry(g)
        elif t in (ogr.wkbMultiPolygon, ogr.wkbGeometryCollection):
            for i in range(g.GetGeometryCount()):
                p = g.GetGeometryRef(i)
                if ogr.GT_Flatten(p.GetGeometryType()) == ogr.wkbPolygon:
                    mp.AddGeometry(p)
    if mp.GetGeometryCount() == 0:
        return None
    u = mp.UnionCascaded()
    return u if u is not None else mp.Buffer(0)


def _ALL_BUCKETS(bucket):
    return getattr(bucket, "store", {})


# ----------------------------------------------------------------------
# Pesos das evidências
# ----------------------------------------------------------------------
IMPORTANCE_W = {"deposito": 3.0, "ocorrencia": 2.0, "indicio": 1.0}
STATUS_W = {"mina": 1.5, "garimpo": 1.3, "nao explotado": 1.0}


def phase_weight(fase):
    f = _plain(fase)
    if "concessao de lavra" in f or f == "lavra garimpeira":
        return 3.0
    if "requerimento de lavra" in f or "direito de requerer" in f:
        return 2.5
    if "autorizacao de pesquisa" in f:
        return 1.5
    if "requerimento de pesquisa" in f:
        return 1.0
    if "disponibilidade" in f:
        return 0.8
    if "licenciamento" in f or "registro de extracao" in f:
        return 0.5
    return 0.6


def mineral_weight(fase):
    """Peso de um processo como evidência GEOLÓGICA de mineralização: só conta quando há lavra
    (concessão, requerimento de lavra, garimpo, licenciamento) – isto é, minério comprovado.
    Requerimentos e autorizações de pesquisa mostram interesse, não mineralização, e não pontuam."""
    f = _plain(fase)
    if "concessao de lavra" in f or "lavra garimpeira" in f:
        return 3.0
    if "requerimento de lavra" in f or "direito de requerer" in f:
        return 2.5
    if "licenciamento" in f or "registro de extracao" in f:
        return 1.0
    return 0.0


def _decay(d_m, radius_m):
    """1 no centro, ~0,37 a meia distância do raio, ~0,14 na borda."""
    return math.exp(-d_m / max(radius_m / 2.0, 1.0))


def _sat(x, k):
    """Saturação 0–1: 1 - e^(-x/k)."""
    return 1.0 - math.exp(-x / k) if x > 0 else 0.0


# ----------------------------------------------------------------------
# Geometria
# ----------------------------------------------------------------------
def _srs(epsg):
    s = osr.SpatialReference()
    s.ImportFromEPSG(int(epsg))
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


def _layer(path, layer_name=None):
    ds = ogr.Open(path)
    if ds is None:
        raise OSError(tr_("não abriu {0}").format(path))
    if layer_name:
        lyr = ds.GetLayerByName(layer_name)
    else:
        lyr = None
        for i in range(ds.GetLayerCount()):
            cand = ds.GetLayerByIndex(i)
            if cand.GetName() != "layer_styles" and cand.GetGeomType() != ogr.wkbNone:
                lyr = cand
                break
    if lyr is None:
        raise OSError(tr_("camada não encontrada em {0}").format(path))
    return ds, lyr


def _fields(lyr):
    d = lyr.GetLayerDefn()
    return {d.GetFieldDefn(i).GetName().upper(): d.GetFieldDefn(i).GetName()
            for i in range(d.GetFieldCount())}


def _get(feat, fmap, name):
    real = fmap.get(name.upper())
    if real is None:
        return None
    v = feat.GetField(real)
    return v if v not in ("", None) else None


class Cancelled(Exception):
    """Análise interrompida pelo usuário (botão Parar)."""


class _Frame:
    tick = None

    tr_("""Referencial métrico local (SIRGAS 2000 / UTM do centro) e buffer de análise.""")

    def __init__(self, center_lonlat, radius_m, area_geo=None, from_area=False):
        lon, lat = center_lonlat
        self.epsg, self.zone = sirgas_utm_epsg_from_lonlat(lon, lat)
        self.utm = _srs(self.epsg)
        self.geo = _srs(4674)
        self.radius = float(radius_m)
        self.center = ogr.CreateGeometryFromWkt(f"POINT({lon} {lat})")
        self.center.AssignSpatialReference(self.geo)
        self.center_utm = self._to_utm(self.center)
        self.area_utm = self._to_utm(area_geo) if area_geo is not None else None
        base = self.area_utm if (from_area and self.area_utm is not None) else self.center_utm
        self.buffer_utm = base.Buffer(self.radius, 48)
        self.buffer_geo = self._to(self.buffer_utm, self.utm, self.geo)
        self.buffer_area_m2 = self.buffer_utm.GetArea()

    @staticmethod
    def _to(g, src, dst):
        g = g.Clone()
        g.AssignSpatialReference(src)
        g.TransformTo(dst)
        return g

    def _to_utm(self, g):
        src = g.GetSpatialReference() or self.geo
        src = src.Clone()
        src.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        return self._to(g, src, self.utm)

    def candidates(self, lyr):
        """Feições do layer que tocam o buffer, com geometria em UTM local."""
        lsrs = lyr.GetSpatialRef()
        if lsrs is None:
            lsrs = self.geo
        lsrs = lsrs.Clone()
        lsrs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        flt = self._to(self.buffer_utm, self.utm, lsrs)
        lyr.SetSpatialFilter(flt)
        lyr.ResetReading()
        k = 0
        for f in lyr:
            k += 1
            if self.tick is not None and k % 100 == 0:
                self.tick()                 # mantém a janela viva e permite cancelar
            g = f.GetGeometryRef()
            if g is None:
                continue
            gu = self._to(g, lsrs, self.utm)
            if not gu.Intersects(self.buffer_utm):
                continue
            yield f, gu
        lyr.SetSpatialFilter(None)

    def dist(self, gu):
        """Distância (m) ao centro, ou à área do projeto quando ela existe (0 dentro)."""
        if self.area_utm is not None:
            return gu.Distance(self.area_utm)
        return gu.Distance(self.center_utm)

    def to_geo(self, gu):
        return self._to(gu, self.utm, self.geo)


# ----------------------------------------------------------------------
# Análise
# ----------------------------------------------------------------------
def analyze(center_lonlat, radius_m, sigmine=None, occurrences=None, geology=None,
            area_geo=None, from_area=False, project_processes=(), include_construction=False,
            feedback=None, block_ha=1000.0, min_ha=20.0, usgs=None, extra=None, geology_detail=None, aero=None):
    """Executa a análise. Caminhos None são pulados (a linha de evidência fica vazia).

    center_lonlat: (lon, lat) em graus (SIRGAS 2000/WGS84).
    area_geo: polígono ogr da área do projeto (qualquer SRS atribuído; sem SRS = 4674).
    project_processes: rótulos 'NNNNNN/AAAA' dos processos do projeto (contam em dobro).
    usgs: GeoPackage (ou lista) de depósitos do USGS – MRDS, Major Deposits, minerais críticos – preparados
    pela aba Bases (core/usgs.py, camada usgs_depositos).

    geology_detail: GeoPackage com as cartas de detalhe do SGB (1:50k/1:100k/1:250k) da área
    (core/geology_detail.py). Onde houver folha de detalhe, ela pesa mais que a 1:1M na litologia:
    L = (1 − w)·L_1M + w·L_detalhe, com w = 0,7 × fração do raio coberta pela folha de detalhe.

    aero: GeoPackages de aerogeofísica do SGB recortados para a área (core/geophys.py): K/Th alto → ouro e
    cobre, eU → urânio, eTh → terras raras, campo magnético alto → ferro (e IOCG). Peso 10%, renormalizado.

    extra: {chave: GeoPackage} das bases regionais complementares do SGB (core/evidence_extra.py):
    geoquímica (bateia, pintas, sedimento, solo, rocha), províncias minerais, estruturas e diamante.

    A nota é só geológica: ocorrências/depósitos (45%), litologia favorável (30%) e mineralização
    comprovada por lavra nos processos (25%); com as bases complementares entram a geoquímica regional (12%),
    a província mineral do bem (5%) e as estruturas (8%, só bens de controle estrutural), e os pesos são
    renormalizados sobre as linhas que têm dado. Processos de pesquisa não pontuam.
    """
    fr = _Frame(center_lonlat, radius_m, area_geo, from_area)
    fr.tick = (lambda: feedback(None)) if feedback else None
    proj = {re.sub(r"\D", "", p) for p in project_processes}
    ev = {}  # bem -> {"occ": x, "claim": x, "litho": x, "notes": {...}}

    def bucket(c):
        return ev.setdefault(c, {"occ": 0.0, "claim": 0.0, "litho": 0.0, "geoq": 0.0, "n_geoq": 0, "geoq_src": {},
                                 "prov": 0.0, "prov_names": set(), "geof": 0.0, "geof_src": {},
                                 "n_occ": 0, "n_dep": 0, "n_mine": 0, "n_claim": 0,
                                 "n_usgs": 0, "n_usgs_dep": 0, "n_usgs_conf": 0,
                                 "n_claim_proj": 0, "phases": {}, "units": {}, "min_d": None})
    bucket.store = ev

    def note_d(b, d):
        b["min_d"] = d if b["min_d"] is None else min(b["min_d"], d)

    def say(msg):
        if feedback:
            feedback(msg)

    # ---- 1. ocorrências
    occ_rows = []
    if occurrences:
        say(tr_("Ocorrências minerais…"))
        ds, lyr = _layer(occurrences)
        fm = _fields(lyr)
        for f, gu in fr.candidates(lyr):
            subs = split_substances(_get(f, fm, "SUBSTANCIAS"))
            if not subs:
                continue
            d = fr.dist(gu)
            imp = _plain(_get(f, fm, "IMPORTANCIA"))
            st = _plain(_get(f, fm, "STATUS_ECONOMICO"))
            w = IMPORTANCE_W.get(imp, 1.0) * STATUS_W.get(st, 1.0) * _decay(d, fr.radius)
            for i, c in enumerate(subs):
                b = bucket(c)
                b["occ"] += w * (1.0 if i == 0 else 0.5)
                b["n_occ"] += 1
                b["n_dep"] += imp == "deposito"
                b["n_mine"] += st in ("mina", "garimpo")
                note_d(b, d)
            occ_rows.append({
                "fonte": "SGB Geobank", "confirmado_usgs": 0,
                "substancia": subs[0], "substancias": ", ".join(subs),
                "importancia": _get(f, fm, "IMPORTANCIA") or "", "status": _get(f, fm, "STATUS_ECONOMICO") or "",
                "hospedeira": _get(f, fm, "ROCHAS_HOSPEDEIRAS") or "", "morfologia": _get(f, fm, "MORFOLOGIA") or "",
                "toponimia": _get(f, fm, "TOPONIMIA") or "", "municipio": _get(f, fm, "MUNICIPIO") or "",
                "dist_km": round(d / 1000.0, 2), "geom": fr.to_geo(gu), "_gu": gu,
                "_w": IMPORTANCE_W.get(imp, 1.0) * STATUS_W.get(st, 1.0)})
        ds = None
        occ_rows.sort(key=lambda r: r["dist_km"])

    # ---- 1b. depósitos do USGS (MRDS, Major Deposits, minerais críticos): mesma regra das ocorrências,
    # com peso 0,8 (posição menos precisa); registro do mesmo bem a até 1 km de um ponto já contado
    # (Geobank ou outra base do USGS) é o mesmo local – não soma peso, só marca a confirmação
    usgs_list = [u for u in ([usgs] if isinstance(usgs, str) else (usgs or [])) if u]
    new_rows = []
    for upath in usgs_list:
        say(tr_("Depósitos minerais do USGS…"))
        ds, lyr = _layer(upath, "usgs_depositos")
        fm = _fields(lyr)
        sgb = [(r["_gu"], r) for r in occ_rows + new_rows]
        for f, gu in fr.candidates(lyr):
            subs = split_substances(_get(f, fm, "SUBSTANCIAS"))
            if not subs:
                continue
            twin = next((r for g, r in sgb if subs[0] in r["substancias"].split(", ") and g.Distance(gu) <= 1000),
                        None)
            if twin is not None:
                if not twin["confirmado_usgs"]:
                    twin["confirmado_usgs"] = 1
                    for c in subs:
                        bucket(c)["n_usgs_conf"] += 1
                continue
            d = fr.dist(gu)
            imp = _plain(_get(f, fm, "IMPORTANCIA"))
            st = _plain(_get(f, fm, "STATUS"))
            w0 = IMPORTANCE_W.get(imp, 1.0) * STATUS_W.get(st, 1.0) * 0.8
            w = w0 * _decay(d, fr.radius)
            for i, c in enumerate(subs):
                b = bucket(c)
                b["occ"] += w * (1.0 if i == 0 else 0.5)
                b["n_usgs"] += 1
                b["n_usgs_dep"] += imp == "deposito"
                b["n_mine"] += st == "mina"
                note_d(b, d)
            tipo = " · ".join(x for x in (_get(f, fm, "TIPO_DEPOSITO"), _get(f, fm, "MODELO")) if x)
            new_rows.append({
                "fonte": _get(f, fm, "FONTE") or "USGS MRDS", "confirmado_usgs": 0,
                "substancia": subs[0], "substancias": ", ".join(subs),
                "importancia": _get(f, fm, "IMPORTANCIA") or "", "status": _get(f, fm, "STATUS") or "",
                "hospedeira": _get(f, fm, "HOSPEDEIRA") or "", "morfologia": tipo,
                "toponimia": _get(f, fm, "NOME") or "", "municipio": _get(f, fm, "ESTADO") or "",
                "url": _get(f, fm, "URL") or "", "ref_id": _get(f, fm, "DEP_ID") or "",
                "dist_km": round(d / 1000.0, 2), "geom": fr.to_geo(gu), "_gu": gu, "_w": w0})
        ds = None
    occ_rows = sorted(occ_rows + new_rows, key=lambda r: r["dist_km"])

    # ---- 2. processos SIGMINE
    claim_rows = []
    if sigmine:
        say(tr_("Processos minerários (SIGMINE)…"))
        ds, lyr = _layer(sigmine)
        fm = _fields(lyr)
        for f, gu in fr.candidates(lyr):
            num = _get(f, fm, "NUMERO")
            ano = _get(f, fm, "ANO")
            proc = _get(f, fm, "PROCESSO") or (f"{int(num):06d}/{ano}" if num and ano else "")
            digits = re.sub(r"\D", "", str(proc))
            own = digits in proj
            subs = split_substances(_get(f, fm, "SUBS"))
            fase = _get(f, fm, "FASE") or ""
            d = 0.0 if own else fr.dist(gu)
            w = mineral_weight(fase) * (2.0 if own else _decay(d, fr.radius))
            for c in subs:
                b = bucket(c)
                b["claim"] += w
                b["n_claim"] += 1
                b["n_lavra"] = b.get("n_lavra", 0) + (mineral_weight(fase) > 0)
                b["n_claim_proj"] += own
                b["phases"][fase] = b["phases"].get(fase, 0) + 1
                note_d(b, d)
            claim_rows.append({
                "processo": proc, "fase": fase, "substancia": ", ".join(subs) or "não cadastrada",
                "titular": _get(f, fm, "NOME") or "", "uso": _get(f, fm, "USO") or "",
                "area_ha": _get(f, fm, "AREA_HA") or 0, "do_projeto": own,
                "ano": _get(f, fm, "ANO"), "evento": _get(f, fm, "ULT_EVENTO") or "",
                "dist_km": round(d / 1000.0, 2), "geom": fr.to_geo(gu), "_gu": gu})
        ds = None
        claim_rows.sort(key=lambda r: (not r["do_projeto"], r["dist_km"]))

    # ---- 3. litologias
    litho_rows = []
    litho_geoms = []          # (geometria UTM recortada, afinidades, "sigla nome")
    if geology:
        say("Litologias (1:1M)…")
        ds, lyr = _layer(geology, "brasil_geologico_integrado")
        fm = _fields(lyr)
        for f, gu in fr.candidates(lyr):
            inter = gu.Intersection(fr.buffer_utm)
            if inter is None or inter.IsEmpty():
                continue
            frac = inter.GetArea() / fr.buffer_area_m2 if fr.buffer_area_m2 else 0.0
            in_proj = 0.0
            if fr.area_utm is not None and gu.Intersects(fr.area_utm):
                ip = gu.Intersection(fr.area_utm)
                in_proj = ip.GetArea() / max(fr.area_utm.GetArea(), 1.0) if ip else 0.0
            text = " ".join(str(_get(f, fm, k) or "") for k in LITHO_FIELDS)
            aff, hits = litho_affinity(text)
            sigla = _get(f, fm, "SIGLA_UNID") or ""
            nome = _get(f, fm, "NOME_UNIDA") or ""
            litho_geoms.append((inter, aff, f"{sigla} {nome}".strip(), 1000000))
            for c, w in aff.items():
                b = bucket(c)
                b["litho"] += w * (frac + 2.0 * in_proj)
                b["units"][sigla or nome] = max(b["units"].get(sigla or nome, 0), w)
            litho_rows.append({
                "sigla": sigla, "nome": nome,
                "litotipos": ", ".join(x for x in (_get(f, fm, "LITOTIPO1"), _get(f, fm, "LITOTIPO2")) if x),
                "idade": " / ".join(x for x in (_get(f, fm, "ERA_MAXIMA"), _get(f, fm, "PERIODO_MA")) if x),
                "era_maxima": _get(f, fm, "ERA_MAXIMA"), "periodo_ma": _get(f, fm, "PERIODO_MA"),
                "eon_idad_m": _get(f, fm, "EON_IDAD_M"),
                "pct_buffer": frac * 100.0, "pct_area": in_proj * 100.0, "escala": "1:1.000.000",
                "afinidade": ", ".join(f"{c} {w:.1f}" for c, w in sorted(aff.items(), key=lambda kv: -kv[1])),
                "_aff": aff, "geom": fr.to_geo(inter)})
        del ds
    detail_info = _litho_detail(geology_detail, fr, bucket, litho_rows, litho_geoms, say)
    if litho_rows:
        # mesma unidade em vários polígonos → soma as porcentagens na tabela
        merged = {}
        for r in litho_rows:
            k = (r["sigla"], r["nome"], r.get("escala", ""))
            if k in merged:
                merged[k]["pct_buffer"] += r["pct_buffer"]
                merged[k]["pct_area"] += r["pct_area"]
                merged[k]["geom"] = merged[k]["geom"].Union(r["geom"])
            else:
                merged[k] = dict(r)
        litho_rows = sorted(merged.values(), key=lambda r: (-r["pct_area"], -r["pct_buffer"]))

    # ---- 4. evidências regionais complementares (SGB): geoquímica, províncias, estruturas, diamante
    from . import evidence_extra as EX
    xr = EX.collect(extra, fr, say) if extra else {"positives": [], "samples": {}, "provinces": [], "faults": [],
                                                    "available": {}, "notes": [], "detectable": set()}
    n_samp = sum(len([p for p in v if p.Intersects(fr.buffer_utm)]) for v in xr["samples"].values())
    has_geoq = n_samp >= 5 or bool(xr["positives"])
    for p in xr["positives"]:
        d = fr.dist(p["_gu"])
        b = bucket(p["bem"])
        b["geoq"] += p["w"] * _decay(d, fr.radius)
        b["n_geoq"] += 1
        b["geoq_src"][p["src"]] = b["geoq_src"].get(p["src"], 0) + 1
        note_d(b, d)
    base_geom = fr.area_utm if fr.area_utm is not None else fr.center_utm.Buffer(max(fr.radius * 0.25, 500), 16)
    for pv in xr["provinces"]:
        inside = pv["_gu"].Intersects(base_geom)
        for c in pv["bens"]:
            b = bucket(c)
            b["prov"] = max(b["prov"], 1.0 if inside else 0.6)
            b["prov_names"].add(pv["nome"])
    s_struct, near_struct = EX.struct_score(xr["faults"], fr)
    from . import geophys as GP
    gx = GP.evidence(aero, fr, say) if aero else {"positives": [], "detectable": set(), "cells": {}, "n_points": 0,
                                                  "channels": set(), "notes": []}
    for p in gx["positives"]:
        d = fr.dist(p["_gu"])
        b = bucket(p["bem"])
        b["geof"] += p["w"] * _decay(d, fr.radius)
        b["geof_src"][p["src"]] = b["geof_src"].get(p["src"], 0) + 1
        note_d(b, d)

    # ---- combinação
    potential = []
    for c, b in ev.items():
        if c in CONSTRUCTION and not include_construction:
            continue
        s_occ, s_claim, s_litho = _sat(b["occ"], 3.0), _sat(b["claim"], 3.0), _sat(b["litho"], 0.35)
        s_geoq = _sat(b["geoq"], 1.5)
        s_geof = _sat(b["geof"], 1.5)
        s_prov = b["prov"]
        s_str = s_struct if c in EX.STRUCTURAL else 0.0
        comp = {"occ": (0.45, s_occ), "claim": (0.25, s_claim), "litho": (0.30, s_litho)}
        if has_geoq and (c in xr["detectable"] or s_geoq > 0):
            comp["geoq"] = (0.12, s_geoq)
        if gx["channels"] and (c in gx["detectable"] or s_geof > 0):
            comp["geof"] = (0.10, s_geof)
        if xr["provinces"] or "provinces" in xr["available"]:
            comp["prov"] = (0.05, s_prov)
        if xr["faults"] and c in EX.STRUCTURAL:
            comp["struct"] = (0.08, s_str)
        wsum = sum(w for w, _ in comp.values())
        lines = sum(x >= 0.15 for x in (s_occ, s_claim, s_litho, s_geoq, s_geof))
        score = 100.0 * sum(w * v for w, v in comp.values()) / wsum
        score = min(100.0, score * (1.0 + 0.15 * max(lines - 1, 0)))
        if score < 3:
            continue
        conf = "Alta" if lines >= 3 else "Média" if lines == 2 else "Baixa"
        evid = []
        if b["n_occ"]:
            t = tr_("{0} ocorrência(s) no Geobank").format(b['n_occ'])
            extra = []
            if b["n_dep"]:
                extra.append(tr_("{0} depósito(s)").format(b['n_dep']))
            if b["n_mine"]:
                extra.append(f"{b['n_mine']} mina(s)/garimpo(s)")
            if b["n_usgs_conf"]:
                extra.append(tr_("{0} confirmada(s) pelo USGS").format(b['n_usgs_conf']))
            if extra:
                t += " (" + ", ".join(extra) + ")"
            evid.append(t)
        if b["n_usgs"]:
            t = tr_("{0} registro(s) só no USGS").format(b['n_usgs'])
            if b["n_usgs_dep"]:
                t += tr_(" ({0} depósito(s) ou mina(s))").format(b['n_usgs_dep'])
            evid.append(t)
        if b.get("n_lavra"):
            lav = sorted(((k, n) for k, n in b["phases"].items() if mineral_weight(k) > 0),
                         key=lambda kv: (-mineral_weight(kv[0]), -kv[1]))[:2]
            t = tr_("mineralização comprovada: {0} processo(s) com lavra").format(b['n_lavra'])
            if lav:
                t += " (" + "; ".join(f"{n}× {str(k).lower()}" for k, n in lav) + ")"
            evid.append(t)
        if b["units"]:
            us = sorted(b["units"].items(), key=lambda kv: -kv[1])[:3]
            evid.append(tr_("litologia favorável: ") + ", ".join(u for u, _ in us))
        if b["n_geoq"]:
            evid.append(tr_("geoquímica regional do SGB: ") + EX.phrase(b["geoq_src"]))
        if b["geof_src"]:
            evid.append(tr_("aerogeofísica do SGB: ") + GP.phrase(b["geof_src"]))
        if b["prov_names"]:
            evid.append(tr_("província mineral: ") + ", ".join(sorted(b["prov_names"])[:2]))
        if s_str >= 0.3 and near_struct[1] is not None:
            evid.append(f"estrutura ({near_struct[1]['tipo']}) a {_n(near_struct[0] / 1000.0, 1)} km")
        if b["min_d"] is not None:
            evid.append(tr_("evidência dentro da área do projeto") if b["min_d"] < 1
                        else tr_("evidência mais próxima a {0} km").format(_n(b['min_d'] / 1000.0, 1)))
        potential.append({"bem": c, "nota": round(score, 1), "confianca": conf, "linhas": lines,
                          "s_occ": round(s_occ, 2), "s_claim": round(s_claim, 2), "s_litho": round(s_litho, 2),
                          "s_geoq": round(s_geoq, 2), "s_prov": round(s_prov, 2), "s_struct": round(s_str, 2),
                          "s_geof": round(s_geof, 2),
                          "construcao": c in CONSTRUCTION, "evidencias": "; ".join(evid)})
    potential.sort(key=lambda r: -r["nota"])

    landscape = _landscape(fr, occ_rows, claim_rows)
    say(tr_("Alvos para requerimento…"))
    targets = find_targets(fr, potential, occ_rows, claim_rows, litho_geoms, landscape.pop("_cover", None),
                           block_ha=block_ha, min_ha=min_ha)
    for r in claim_rows + occ_rows:
        r.pop("_gu", None)
        r.pop("_w", None)
    extra_out = {
        "available": {k: v for k, v in xr["available"].items()}, "notes": xr["notes"] + gx["notes"],
        "geophysics": {"n_points": gx["n_points"], "channels": sorted(gx["channels"]), "cells": gx["cells"],
                       "detectable": sorted(gx["detectable"])},
        "n_samples": n_samp, "struct_score": round(s_struct, 2), "detectable": sorted(xr["detectable"]),
        "positives": [{"bem": p["bem"], "fonte": EX.SOURCE_LABEL.get(p["src"], p["src"]), "src": p["src"],
                       "descricao": p["desc"], "peso": round(p["w"], 2),
                       "dist_km": round(fr.dist(p["_gu"]) / 1000.0, 2), "geom": fr.to_geo(p["_gu"])}
                      for p in xr["positives"] + gx["positives"]],
        "samples": [fr.to_geo(g) for v in xr["samples"].values() for g in v if g.Intersects(fr.buffer_utm)][:20000],
        "faults": [{"tipo": x["tipo"], "peso": x["w"], "geom": fr.to_geo(x["_gu"])} for x in xr["faults"]],
        "provinces": [{"nome": x["nome"], "bens": ", ".join(x["bens"]), "geom": fr.to_geo(x["_gu"])}
                      for x in xr["provinces"]],
    }

    return {
        "landscape": landscape, "targets": targets,
        "center": tuple(center_lonlat), "radius_m": fr.radius, "from_area": bool(from_area and area_geo is not None),
        "utm_epsg": fr.epsg, "buffer_geo": fr.buffer_geo, "buffer_km2": fr.buffer_area_m2 / 1e6,
        "occurrences": occ_rows, "claims": claim_rows, "lithologies": litho_rows, "geology_detail": detail_info,
        "potential": potential, "extra": extra_out,
        "summary": summarize(fr, occ_rows, claim_rows, litho_rows, potential, landscape) + (
            tr_("<p>Geologia de detalhe do SGB ({0}) cobre <b>{1:.0f}%</b> do raio e pesa {2:.0f}% na afinidade litológica (o restante vem da 1:1M).</p>").format(', '.join(f'{k}: {n} unidades' for k, n in detail_info['scales'].items() if n), detail_info['cover'] * 100, detail_info['weight'] * 100) if detail_info.get("cover") else ""),
    }


def _landscape(fr, occ, claims):
    """Panorama fundiário e de atores: titulares, disponibilidades, área livre, minas próximas."""
    holders = {}
    for c in claims:
        if c["do_projeto"]:
            continue
        h = (c["titular"] or "—").strip()
        e = holders.setdefault(h, {"titular": h, "n": 0, "area_ha": 0.0, "subs": {}, "lavra": 0})
        e["n"] += 1
        try:
            e["area_ha"] += float(c["area_ha"] or 0)
        except (TypeError, ValueError):
            pass
        for sb in (c["substancia"] or "").split(", "):
            if sb and sb != "não cadastrada":
                e["subs"][sb] = e["subs"].get(sb, 0) + 1
        e["lavra"] += phase_weight(c["fase"]) >= 2.5
    hl = sorted(holders.values(), key=lambda e: (-e["area_ha"], -e["n"]))
    for e in hl:
        e["substancias"] = ", ".join(k for k, _ in sorted(e["subs"].items(), key=lambda kv: -kv[1])[:3])
        del e["subs"]
    avail = [c for c in claims if "disponibilidade" in _plain(c["fase"])]
    cover = None
    for c in claims:
        g = c.get("_gu")
        if g is None:
            continue
        g = g.Intersection(fr.buffer_utm)
        if g is None or g.IsEmpty():
            continue
        cover = g if cover is None else cover.Union(g)
    covered = cover.GetArea() if cover is not None else 0.0
    free_pct = max(0.0, 100.0 * (1.0 - covered / fr.buffer_area_m2)) if fr.buffer_area_m2 else 0.0
    mines = [o for o in occ if _plain(o["status"]) in ("mina", "garimpo")]
    deposits = [o for o in occ if _plain(o["importancia"]) == "deposito"]
    phases = {}
    for c in claims:
        phases[c["fase"] or "—"] = phases.get(c["fase"] or "—", 0) + 1
    return {"_cover": cover, "holders": hl, "available": avail, "free_pct": free_pct, "mines": mines[:15],
            "n_deposits": len(deposits), "phases": sorted(phases.items(), key=lambda kv: -kv[1])}


# ----------------------------------------------------------------------
# Alvos para novos requerimentos: blocos livres e áreas em disponibilidade
# ----------------------------------------------------------------------
MAX_REQ_HA = 2000.0   # limite usual por requerimento de pesquisa fora da Amazônia Legal


def _grid_cells(geom, side):
    env = geom.GetEnvelope()            # minx, maxx, miny, maxy
    x = env[0]
    while x < env[1]:
        y = env[2]
        while y < env[3]:
            ring = ogr.Geometry(ogr.wkbLinearRing)
            for px, py in ((x, y), (x + side, y), (x + side, y + side), (x, y + side), (x, y)):
                ring.AddPoint_2D(px, py)
            cell = ogr.Geometry(ogr.wkbPolygon)
            cell.AddGeometry(ring)
            yield cell
            y += side
        x += side


def _parts(g):
    if g is None or g.IsEmpty():
        return []
    t = ogr.GT_Flatten(g.GetGeometryType())
    if t == ogr.wkbPolygon:
        return [g]
    if t in (ogr.wkbMultiPolygon, ogr.wkbGeometryCollection):
        out = []
        for i in range(g.GetGeometryCount()):
            out += _parts(g.GetGeometryRef(i).Clone())
        return out
    return []


def _env_hit(it, pe):
    e = it[4] if len(it) > 4 else it[0].GetEnvelope()
    return not (e[1] < pe[0] or e[0] > pe[1] or e[3] < pe[2] or e[2] > pe[3])


def _favor(poly, bem, occ, claims, lithos):
    """Favorabilidade de um polígono (UTM) para um bem: (nota 0–1 sem peso, detalhes)."""
    a = poly.GetArea() or 1.0
    pe = poly.GetEnvelope()
    lithos = [it for it in lithos if _env_hit(it, pe)]       # prefiltro barato pelo retângulo
    # onde há folha de detalhe cobrindo o bloco, vale ela (a 1:1M só completa o que falta)
    det_cover = sum(it[0].Intersection(poly).GetArea() for it in lithos
                    if len(it) > 3 and it[3] < 1000000 and it[0].Intersects(poly)) / a
    use_det = det_cover >= 0.5
    lit, best_unit, best_share = 0.0, "", 0.0
    for it in lithos:
        g, aff, label = it[:3]
        is_det = len(it) > 3 and it[3] < 1000000
        if use_det != is_det and det_cover > 0:
            if use_det or det_cover >= 0.5:
                continue
        w = aff.get(bem)
        if not w or not g.Intersects(poly):
            continue
        share = g.Intersection(poly).GetArea() / a
        lit += w * share
        if share * w > best_share:
            best_unit, best_share = label, share * w
    occ_s, near = 0.0, None
    for o in occ:
        if bem not in o["substancias"].split(", "):
            continue
        d = o["_gu"].Distance(poly)
        occ_s += o["_w"] * math.exp(-d / 2000.0)
        near = d if near is None else min(near, d)
    cl_s = 0.0
    for c in claims:
        if bem not in c["substancia"].split(", ") or c.get("_gu") is None:
            continue
        d = c["_gu"].Distance(poly)
        if d < 3000:
            cl_s += mineral_weight(c["fase"]) * math.exp(-d / 1000.0)
    raw = 0.45 * min(lit, 1.0) + 0.40 * _sat(occ_s, 2.0) + 0.15 * _sat(cl_s, 3.0)
    return raw, {"unit": best_unit, "lit": lit, "occ": occ_s, "near": near, "claims": cl_s}


def find_targets(fr, potential, occ, claims, lithos, cover, block_ha=1000.0, min_ha=20.0, max_n=40):
    """Blocos livres (sem processo no SIGMINE) e disponibilidades, pontuados pelos bens de maior potencial."""
    bens = [p for p in potential if not p["construcao"] and p["nota"] >= 15][:5]
    if not bens:
        return []
    pot = {p["bem"]: p["nota"] for p in bens}
    lithos = [tuple(it[:4]) + (it[0].GetEnvelope(),) for it in lithos]    # retângulo para o prefiltro

    def score(poly, own_subs=()):
        if getattr(fr, "tick", None) is not None:
            fr.tick()
        best = None
        for bem, nota in pot.items():
            raw, det = _favor(poly, bem, occ, claims, lithos)
            if bem in own_subs:
                raw = min(1.0, raw + 0.15)
            sc = 100.0 * raw * (0.55 + 0.45 * nota / 100.0)
            if best is None or sc > best[0]:
                best = (sc, bem, det)
        return best

    def why(det, bem):
        t = []
        if det["unit"]:
            t.append(f"sobre {det['unit']}")
        if det["near"] is not None:
            t.append(tr_("ocorrência de {0} dentro do bloco").format(bem) if det["near"] < 50
                     else tr_("ocorrência de {0} a {1} km").format(bem, _n(det['near'] / 1000.0, 1)))
        if det["claims"] > 0.3:
            t.append(tr_("vizinho a lavra de {0}").format(bem))
        return "; ".join(t) or tr_("litologia e vizinhança pouco informativas")

    out = []
    # ---- blocos livres
    free = fr.buffer_utm.Clone()
    if cover is not None:
        free = free.Difference(cover)
    if fr.area_utm is not None:
        free = free.Difference(fr.area_utm)
    side = math.sqrt(max(block_ha, 10.0) * 10000.0)
    for part in _parts(free):
        if part.GetArea() < min_ha * 10000.0:
            continue
        cells = [part] if part.GetArea() <= block_ha * 10000.0 * 1.5 else [
            c.Intersection(part) for c in _grid_cells(part, side) if c.Intersects(part)]
        for cell in cells:
            for piece in _parts(cell):
                if piece.GetArea() < min_ha * 10000.0:
                    continue
                sc, bem, det = score(piece)
                if sc < 10:
                    continue
                ha = piece.GetArea() / 10000.0
                out.append({"tipo": "Área livre", "bem": bem, "nota": round(sc, 1), "area_ha": round(ha, 1),
                            "processo": "", "unidade": det["unit"],
                            "dist_km": round(piece.Distance(fr.area_utm if fr.area_utm is not None
                                                            else fr.center_utm) / 1000.0, 2),
                            "justificativa": why(det, bem) + (tr_("; acima de {0} ha – dividir em mais de um requerimento").format(_n(MAX_REQ_HA)) if ha > MAX_REQ_HA else ""),
                            "geom": fr.to_geo(piece), "_det": det})
    # ---- disponibilidades
    merged = {}
    for c in claims:
        if "disponibilidade" not in _plain(c["fase"]) or c.get("_gu") is None or c["do_projeto"]:
            continue
        k = c["processo"] or id(c)
        if k in merged:          # o SIGMINE pode trazer o mesmo processo em mais de um polígono
            m = merged[k]
            m["_gu"] = m["_gu"].Union(c["_gu"])
            try:
                m["area_ha"] = float(m["area_ha"] or 0) + float(c["area_ha"] or 0)
            except (TypeError, ValueError):
                pass
            m["dist_km"] = min(m["dist_km"], c["dist_km"])
        else:
            merged[k] = dict(c)
    for c in merged.values():
        sc, bem, det = score(c["_gu"], own_subs=c["substancia"].split(", "))
        if sc < 10:
            continue
        tipo = "Apta p/ disponibilidade" if "apto" in _plain(c["fase"]) else "Disponibilidade"
        out.append({"tipo": tipo, "bem": bem, "nota": round(sc, 1),
                    "area_ha": round(float(c["area_ha"] or 0), 1), "processo": c["processo"],
                    "unidade": det["unit"], "dist_km": c["dist_km"],
                    "justificativa": (tr_("processo em {0} ({1}); ").format(c['fase'].lower(), c['substancia']) + why(det, bem)),
                    "fase": c["fase"], "evento": c.get("evento", ""), "ano": c.get("ano"),
                    "substancia_processo": c["substancia"], "titular": c["titular"],
                    "geom": fr.to_geo(c["_gu"]), "_det": det})
    out.sort(key=lambda r: -r["nota"])
    out = out[:max_n]
    for i, r in enumerate(out, 1):
        r["rank"] = i
    return out


def _n(x, dec=0):
    """Número no padrão brasileiro: 12.345,6"""
    t = f"{x:,.{dec}f}"
    return t.replace(",", "X").replace(".", ",").replace("X", ".")


def _fmt_r(m):
    return f"{_n(m / 1000.0, 1 if m % 1000 else 0)} km" if m >= 1000 else f"{_n(m)} m"


def summarize(fr, occ, claims, lithos, potential, land=None):
    """Texto corrido (HTML simples) com a leitura da vizinhança."""
    ref = tr_("do limite da área do projeto") if fr.area_utm is not None else tr_("do centro do projeto")
    p = [tr_("<p>Num buffer de <b>{0}</b> {1} ({2} km²):</p><ul>").format(_fmt_r(fr.radius), ref, _n(fr.buffer_area_m2 / 1e6, 1))]
    if occ:
        cnt = {}
        for r in occ:
            cnt[r["substancia"]] = cnt.get(r["substancia"], 0) + 1
        top = ", ".join(f"{k} ({v})" for k, v in sorted(cnt.items(), key=lambda kv: -kv[1])[:5])
        near = occ[0]
        n_us = sum(1 for r in occ if r.get("fonte", "").startswith("USGS"))
        n_cf = sum(1 for r in occ if r.get("confirmado_usgs"))
        src = (tr_("no Geobank e no USGS ({0} só no USGS, {1} do Geobank confirmadas pelo USGS)").format(n_us, n_cf)
               if n_us or n_cf else tr_("no Geobank"))
        p.append(tr_("<li><b>{0}</b> ocorrência(s) mineral(is) {1} – principais: {2}. A mais próxima é de {3} a {4} km{5}.</li>").format(len(occ), src, top, near['substancias'], _n(near['dist_km'], 1), ' (' + near['importancia'].lower() + ')' if _plain(near['importancia']) not in IGNORE else ''))
    else:
        p.append(tr_("<li>Nenhuma ocorrência mineral do Geobank nem do USGS no buffer.</li>"))
    if claims:
        own = [c for c in claims if c["do_projeto"]]
        other = [c for c in claims if not c["do_projeto"]]
        cnt = {}
        for r in other:
            for s in (r["substancia"] or "").split(", "):
                if s and s != "não cadastrada":
                    cnt[s] = cnt.get(s, 0) + 1
        top = ", ".join(f"{k} ({v})" for k, v in sorted(cnt.items(), key=lambda kv: -kv[1])[:5])
        lav = sum(phase_weight(c["fase"]) >= 2.5 for c in other)
        t = tr_("<li><b>{0}</b> processo(s) ANM vizinho(s)").format(len(other))
        if top:
            t += tr_(" – substâncias: {0}").format(top)
        if lav:
            t += tr_("; {0} em fase de lavra ou requerimento de lavra").format(lav)
        t += ".</li>"
        if own:
            t += (tr_("<li>Processo(s) do projeto: ") + "; ".join(f"{c['processo']} – {c['substancia'] or '—'} "
                                                          f"({c['fase'].lower()})" for c in own) + ".</li>")
        p.append(t)
    else:
        p.append(tr_("<li>Nenhum processo do SIGMINE no buffer.</li>"))
    if lithos:
        key = lithos[:3]
        p.append("<li>Geologia: " + "; ".join(
            f"<b>{r['sigla']}</b> {r['nome']}"
            + (tr_(" ({0:.0f}% da área do projeto)").format(r['pct_area']) if r["pct_area"] >= 1 else tr_(" ({0:.0f}% do buffer)").format(r['pct_buffer']))
            + (f" – {r['litotipos']}" if r["litotipos"] else "") for r in key) + ".</li>")
    if land and claims:
        t = tr_("<li>Cerca de <b>{0:.0f}%</b> do buffer não tem processo no SIGMINE").format(land['free_pct'])
        if land["available"]:
            t += tr_("; {0} área(s) em disponibilidade").format(len(land['available']))
        if land["holders"]:
            h = land["holders"][0]
            t += f"; maior titular vizinho: {h['titular']} ({h['n']} processo(s), {_n(h['area_ha'])} ha)"
        p.append(t + ".</li>")
    p.append("</ul>")
    if potential:
        a = potential[0]
        t = (tr_("<p><b>Leitura:</b> o potencial mais sustentado pelos dados é <b>{0}</b> (nota {1:.0f}/100, confiança {2}: {3}).").format(tr_(a['bem']), a['nota'], tr_(a['confianca']).lower(), a['evidencias']))
        sec = [r for r in potential[1:4] if r["nota"] >= 20]
        if sec:
            t += tr_(" Em seguida: ") + ", ".join(f"{tr_(r['bem'])} ({r['nota']:.0f})" for r in sec) + "."
        lone = [r["bem"] for r in potential[:8] if r["linhas"] == 1 and r["s_litho"] >= 0.15 and r["s_occ"] < 0.15
                and r["s_claim"] < 0.15]
        if lone:
            t += (tr_(" Sem registro de ocorrência ou processo, mas com litologia favorável: ")
                  + ", ".join(tr_(x) for x in lone[:4]) + tr_(" – alvos conceituais para checar em campo."))
        p.append(t + "</p>")
    else:
        p.append(tr_("<p>Os dados públicos não sustentam nenhuma sugestão nesta vizinhança; "
                 "aumente o buffer ou confira se as bases foram baixadas.</p>"))
    return "".join(p)


# ----------------------------------------------------------------------
# Gravação no GeoPackage do projeto
# ----------------------------------------------------------------------
INTEL_LAYERS = ("intel_alvos", "intel_buffer", "intel_ocorrencias", "intel_processos", "intel_litologias", "intel_potencial",
                "intel_targeting", "intel_geoq_regional", "intel_estruturas", "intel_provincias")


def save(gpkg_path, res):
    """Grava (substitui) as camadas intel_* no GeoPackage do projeto, em SIRGAS 2000 (4674)."""
    ds = ogr.Open(gpkg_path, 1)
    if ds is None:
        raise OSError(tr_("não abriu {0} para escrita").format(gpkg_path))
    for name in INTEL_LAYERS:
        if ds.GetLayerByName(name) is not None:
            ds.DeleteLayer(name)
    srs = _srs(4674)

    def mk(name, gtype, fields, rows):
        lyr = ds.CreateLayer(name, srs if gtype != ogr.wkbNone else None, gtype, ["OVERWRITE=YES"])
        for fname, ftype in fields:
            lyr.CreateField(ogr.FieldDefn(fname, ftype))
        lyr.StartTransaction()
        for r in rows:
            f = ogr.Feature(lyr.GetLayerDefn())
            for fname, ftype in fields:
                v = r.get(fname)
                if v is None:
                    continue
                if ftype == ogr.OFTInteger:
                    v = int(v)
                elif ftype == ogr.OFTReal:
                    v = float(v)
                else:
                    v = str(v)
                f.SetField(fname, v)
            if "geom" in r and r["geom"] is not None:
                g = r["geom"].Clone()
                if gtype == ogr.wkbMultiPolygon:
                    g = ogr.ForceToMultiPolygon(g)
                f.SetGeometry(g)
            lyr.CreateFeature(f)
        lyr.CommitTransaction()

    S, R, I = ogr.OFTString, ogr.OFTReal, ogr.OFTInteger
    mk("intel_buffer", ogr.wkbMultiPolygon, [("raio_m", R), ("origem", S), ("area_km2", R)],
       [{"raio_m": res["radius_m"], "origem": tr_("área") if res["from_area"] else "centro",
         "area_km2": res["buffer_km2"], "geom": res["buffer_geo"]}])
    mk("intel_ocorrencias", ogr.wkbPoint,
       [("fonte", S), ("substancia", S), ("substancias", S), ("importancia", S), ("status", S), ("hospedeira", S),
        ("morfologia", S), ("toponimia", S), ("municipio", S), ("dist_km", R), ("confirmado_usgs", I),
        ("url", S), ("ref_id", S)], res["occurrences"])
    mk("intel_processos", ogr.wkbMultiPolygon,
       [("processo", S), ("fase", S), ("substancia", S), ("titular", S), ("uso", S), ("area_ha", R),
        ("do_projeto", I), ("dist_km", R)], res["claims"])
    mk("intel_litologias", ogr.wkbMultiPolygon,
       [("sigla", S), ("nome", S), ("litotipos", S), ("idade", S), ("era_maxima", S), ("periodo_ma", S),
        ("eon_idad_m", S), ("pct_buffer", R), ("pct_area", R), ("escala", S), ("afinidade", S)], res["lithologies"])
    mk("intel_alvos", ogr.wkbMultiPolygon,
       [("rank", I), ("tipo", S), ("bem", S), ("nota", R), ("area_ha", R), ("processo", S), ("unidade", S),
        ("dist_km", R), ("justificativa", S)], res.get("targets", []))
    mk("intel_potencial", ogr.wkbNone,
       [("bem", S), ("nota", R), ("confianca", S), ("linhas", I), ("s_occ", R), ("s_claim", R),
        ("s_litho", R), ("s_geoq", R), ("s_prov", R), ("s_struct", R), ("s_geof", R), ("evidencias", S)], res["potential"])
    xo = res.get("extra") or {}
    flds = [("bem", S), ("fonte", S), ("descricao", S), ("peso", R), ("dist_km", R)]
    geoq = [p for p in xo.get("positives", []) if not str(p.get("src", "")).startswith("aero_")]
    aero = [p for p in xo.get("positives", []) if str(p.get("src", "")).startswith("aero_")]
    if geoq:
        mk("intel_geoq_regional", ogr.wkbPoint, flds, geoq)
    if aero:
        mk("intel_aerogeofisica", ogr.wkbPoint, flds, aero)
    if xo.get("faults"):
        mk("intel_estruturas", ogr.wkbMultiLineString, [("tipo", S), ("peso", R)],
           [dict(x, geom=ogr.ForceToMultiLineString(x["geom"].Clone())) for x in xo["faults"]])
    if xo.get("provinces"):
        mk("intel_provincias", ogr.wkbMultiPolygon, [("nome", S), ("bens", S)], xo["provinces"])
    ds = None


def project_inputs(gpkg_path):
    """Centro (lon, lat), polígono da área (com SRS) e processos de um projeto DHARMA."""
    ds = ogr.Open(gpkg_path)
    center = area = None
    procs = []
    geo = _srs(4674)
    lyr = ds.GetLayerByName("project_center")
    if lyr is not None:
        f = lyr.GetNextFeature()
        if f and f.GetGeometryRef():
            g = f.GetGeometryRef().Clone()
            s = lyr.GetSpatialRef()
            if s:
                s = s.Clone()
                s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
                g.AssignSpatialReference(s)
                g.TransformTo(geo)
            center = (g.GetX(), g.GetY())
    lyr = ds.GetLayerByName("project_area")
    if lyr is not None:
        geoms = [f.GetGeometryRef().Clone() for f in lyr if f.GetGeometryRef()]
        if geoms:
            u = geoms[0]
            for g in geoms[1:]:
                u = u.Union(g)
            s = lyr.GetSpatialRef()
            if s:
                s = s.Clone()
                s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
                u.AssignSpatialReference(s)
            area = u
            if center is None:
                c = u.Centroid().Clone()
                c.AssignSpatialReference(u.GetSpatialReference())
                c.TransformTo(geo)
                center = (c.GetX(), c.GetY())
    lyr = ds.GetLayerByName("project_claims")
    if lyr is not None:
        d = lyr.GetLayerDefn()
        names = [d.GetFieldDefn(i).GetName() for i in range(d.GetFieldCount())]
        pf = next((n for n in names if n.lower() == "processo"), None)
        rf = next((n for n in names if n.lower() == "papel"), None)
        for f in lyr:
            if pf and (rf is None or str(f.GetField(rf) or "").lower() in ("alvo", "")):
                procs.append(str(f.GetField(pf) or ""))
    ds = None
    return center, area, procs


def next_steps(res):
    """Recomendações práticas a partir do resultado (lista de strings HTML)."""
    out = []
    pot = [p for p in res["potential"] if not p["construcao"]]
    land = res.get("landscape") or {}
    top = pot[0]["bem"] if pot else None
    if top:
        occ_top = [o for o in res["occurrences"] if top in o["substancias"].split(", ")]
        if occ_top:
            o = occ_top[0]
            loc = o["toponimia"] or o["municipio"] or tr_("sem toponímia")
            out.append(tr_("Visitar a ocorrência de <b>{0}</b> mais próxima ({1}, {2} km) e descrever a rocha hospedeira{3}.").format(top, loc, _n(o['dist_km'], 1), (' – registrada como ' + o['hospedeira'].lower()) if _plain(o['hospedeira']) not in IGNORE | {'nao identificada'} else ' (não registrada no Geobank)'))
    tg = res.get("targets") or []
    if tg:
        t0 = tg[0]
        what = (tr_("o processo {0} (disponibilidade)").format(t0['processo']) if "disponib" in _plain(t0["tipo"])
                else tr_("um bloco livre de {0} ha").format(_n(t0['area_ha'])))
        out.append(tr_("Alvo nº 1 para requerimento: {0}, favorável a <b>{1}</b> (nota {2:.0f}) – {3}. Confira a situação no SIGMINE/ANM antes de protocolar, pois a base local é um retrato da data do download.").format(what, t0['bem'], t0['nota'], t0['justificativa']))
    avail = land.get("available") or []
    if avail:
        hits = [c for c in avail if top and top in c["substancia"]]
        t = tr_("Há <b>{0}</b> área(s) em disponibilidade no entorno").format(len(avail))
        if hits:
            t += tr_(", {0} delas com {1} ({2})").format(len(hits), top, ', '.join(c['processo'] for c in hits[:4]))
        out.append(t + tr_(": acompanhar os editais de disponibilidade da ANM como oportunidade de aquisição."))
    free = land.get("free_pct")
    if free is not None and free >= 15:
        out.append(tr_("Cerca de {0:.0f}% do buffer está livre de processos: avaliar requerimento de pesquisa nas porções com litologia favorável (camada <i>litologias</i>).").format(free))
    concept = [p["bem"] for p in pot[:8] if p["linhas"] == 1 and p["s_litho"] >= 0.15
               and p["s_occ"] < 0.15 and p["s_claim"] < 0.15]
    if concept:
        out.append(tr_("Alvos conceituais (só litologia, sem registro): ") + ", ".join(concept[:4])
                   + tr_(" – confirmar com geoquímica de sedimento de corrente ou mapeamento."))
    if top:
        out.append(tr_("Baixar as imagens aerogeofísicas da área (aba Projeto → <i>Imagens geofísicas</i>) e comparar a assinatura magnética e gamaespectrométrica com o modelo de {0}.").format(top))
    holders = [h for h in (land.get("holders") or []) if h["lavra"]]
    if holders:
        out.append(tr_("Titulares vizinhos em fase de lavra: ") + ", ".join(h["titular"] for h in holders[:3])
                   + tr_(" – fonte de informação geológica e possíveis parceiros."))
    out.append(tr_("Refazer a análise com buffer maior para ver o contexto regional e com buffer menor para "
               "o entorno imediato."))
    return out
