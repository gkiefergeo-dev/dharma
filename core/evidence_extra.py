# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Evidências regionais complementares da Data Intelligence (bases públicas do SGB):

* Geoquímica regional – concentrado de bateia (minerais pesados: ouro, cassiterita, scheelita, columbita,
  monazita, cromita, platina, diamante…), contagem de pintas de ouro e amostras analisadas de sedimento de
  corrente, solo e rocha (anomalia = valor ≥ P95 das amostras da região, por elemento e tipo de amostra);
* Províncias minerais – polígonos com as substâncias da província;
* Estruturas 1:1M – zonas de cisalhamento, falhas, empurrões e lineamentos (controle estrutural de ouro,
  metais-base, tungstênio…);
* Diamante – kimberlitos e minerais indicadores.

Os serviços do SGB mudam de esquema com o tempo, então a leitura não depende de nomes fixos de campo:
minerais e elementos são reconhecidos pelo nome das colunas (Au_ppb, Cu_ppm, OURO, N_PINTAS, CASSITERITA…)
e pelo conteúdo dos campos de texto; o tipo de estrutura, pelo texto dos atributos.
Só usa GDAL/OGR (testável fora do QGIS)."""
from .i18n import tr_
import math
import re

from osgeo import ogr

from . import intel as I

# (id da base no catálogo, chave, rótulo)
BASES = [
    ("sgb_geoq_bateia", "heavy", "Concentrado de bateia (SGB)"),
    ("sgb_geoq_pintas", "gold_count", "Contagem de pintas de ouro (SGB)"),
    ("sgb_geoq_sedimento", "stream", "Sedimento de corrente (SGB)"),
    ("sgb_geoq_solo", "soil", "Solo (SGB)"),
    ("sgb_geoq_rocha", "rock", "Rocha (SGB)"),
    ("sgb_provincias", "provinces", "Províncias minerais (SGB)"),
    ("sgb_distritos_auriferos", "gold_districts", "Províncias e distritos auríferos (SGB)"),
    ("sgb_estruturas", "faults", "Estruturas 1:1M (SGB)"),
    ("sgb_kimberlitos", "kimb", "Kimberlitos (SGB)"),
    ("sgb_minerais_indicadores", "indic", "Minerais indicadores de diamante (SGB)"),
]
GEOCHEM_KEYS = ("heavy", "gold_count", "stream", "soil", "rock", "kimb", "indic")
SOURCE_LABEL = {k: lab.replace(" (SGB)", "") for _b, k, lab in BASES}
SOURCE_LABEL.update({"aero_k": "Aerogeofísica – K/Th", "aero_u": "Aerogeofísica – urânio",
                     "aero_th": "Aerogeofísica – tório", "aero_mag": "Aerogeofísica – magnético"})

# bens de controle estrutural (zonas de cisalhamento, falhas): a proximidade a estruturas conta
STRUCTURAL = {"Ouro", "Prata", "Cobre", "Chumbo", "Zinco", "Tungstênio", "Antimônio", "Fluorita", "Barita",
              "Molibdênio", "Urânio", "Estanho", "Quartzo", "Cobalto", "Bismuto"}
# como cada fonte aparece no texto das evidências
PHRASE = {"aero_k": "célula(s) de K/Th alto (aerogeofísica)", "aero_u": "célula(s) de urânio alto (aerogeofísica)",
          "aero_th": "célula(s) de tório alto (aerogeofísica)", "aero_mag": "célula(s) de magnético alto (aerogeofísica)",
          "aero_kd": "célula(s) de potássio anômalo Kd (aerogeofísica)",
          "aero_lin": "célula(s) de densidade alta de lineamentos magnéticos",
          "heavy": "concentrado(s) de bateia com o mineral", "gold_count": "amostra(s) com pintas de ouro",
          "stream": "anomalia(s) em sedimento de corrente", "soil": "anomalia(s) em solo",
          "rock": "anomalia(s) em rocha", "kimb": "kimberlito(s)", "indic": "ponto(s) com minerais indicadores"}


def phrase(counts):
    """{src: n} → '3 concentrado(s) de bateia com o mineral, 2 anomalia(s) em sedimento de corrente'"""
    return ", ".join(f"{n} {PHRASE.get(k, k)}" for k, n in sorted(counts.items(), key=lambda kv: -kv[1]))

# minerais pesados / termos → bem (chave normalizada, sem acento)
MINERAL_BEM = [
    ("pinta", "Ouro"), ("ouro", "Ouro"), ("gold", "Ouro"), ("cassiterit", "Estanho"), ("scheelit", "Tungstênio"),
    ("wolframit", "Tungstênio"), ("columbit", "Nióbio"), ("pirocloro", "Nióbio"), ("tantalit", "Tântalo"),
    ("coltan", "Tântalo"), ("monazit", "Terras raras"), ("xenotim", "Terras raras"), ("cromit", "Cromo"),
    ("platin", "EGP (platinoides)"), ("diamant", "Diamante"), ("cinabr", "Mercúrio"), ("galena", "Chumbo"),
    ("esfalerit", "Zinco"), ("calcopirit", "Cobre"), ("malaquit", "Cobre"), ("berilo", "Berílio"),
    ("espodum", "Lítio"), ("lepidolit", "Lítio"), ("barit", "Barita"), ("fluorit", "Fluorita"),
    ("molibdenit", "Molibdênio"), ("topazio", "Gemas"), ("esmeralda", "Gemas"), ("agua-marinha", "Gemas"),
]
# minerais pesados comuns em quase todo concentrado: não são evidência de mineralização
COMMON_HEAVY = ("magnetit", "ilmenit", "hematit", "martit", "rutilo", "anatasio", "zircao", "granada", "turmalin",
                "epidoto", "estaurolit", "cianit", "silimanit", "leucoxen", "limonit", "goethit", "pirit")
# elemento → bem (geoquímica analítica); ignora elementos maiores pouco indicativos
ELEMENT_BEM = {
    "Au": "Ouro", "Ag": "Prata", "Cu": "Cobre", "Ni": "Níquel", "Co": "Cobalto", "Zn": "Zinco", "Pb": "Chumbo",
    "Li": "Lítio", "Sn": "Estanho", "W": "Tungstênio", "Nb": "Nióbio", "Ta": "Tântalo", "Cr": "Cromo",
    "Ce": "Terras raras", "La": "Terras raras", "Nd": "Terras raras", "Y": "Terras raras",
    "Pt": "EGP (platinoides)", "Pd": "EGP (platinoides)", "Be": "Berílio", "Mo": "Molibdênio", "Sb": "Antimônio",
    "U": "Urânio", "V": "Vanádio", "Ba": "Barita", "F": "Fluorita", "Mn": "Manganês", "Ti": "Titânio",
    "P": "Fosfato", "Bi": "Bismuto", "As": "Ouro",       # As: farejador clássico de ouro orogênico
}
# símbolos aceitos em listas de substâncias (províncias): inclui os maiores, que na geoquímica são ignorados
SYMBOL_BEM = dict(ELEMENT_BEM, Fe="Ferro", Al="Alumínio (bauxita)", K="Potássio", C="Grafita", As="Arsênio",
                  EGP="EGP (platinoides)", ETR="Terras raras", REE="Terras raras", PGE="EGP (platinoides)")
_NEG = {"", "0", "0.0", "-", "--", "nd", "n.d.", "n.d", "na", "n/a", "ausente", "nao", "não", "no", "none",
        "nulo", "null", "-99", "-999", "-9999", "sem"}

STRUCT_KINDS = [
    ("cisalh", "zona de cisalhamento", 1.0), ("shear", "zona de cisalhamento", 1.0),
    ("empurr", "empurrão", 0.85), ("cavalg", "empurrão", 0.85), ("thrust", "empurrão", 0.85),
    ("transcorr", "falha transcorrente", 0.85), ("strike", "falha transcorrente", 0.85),
    ("normal", "falha normal", 0.7), ("falha", "falha", 0.75), ("fault", "falha", 0.75),
    ("dobra", "eixo de dobra", 0.5), ("antiform", "eixo de dobra", 0.5), ("sinform", "eixo de dobra", 0.5),
    ("anticl", "eixo de dobra", 0.5), ("sincl", "eixo de dobra", 0.5),
    ("fratur", "fratura / lineamento", 0.4), ("lineam", "fratura / lineamento", 0.4),
]


def _norm(s):
    return I._plain(s)


def _layers(path):
    ds = ogr.Open(path)
    if ds is None:
        return None, []
    out = []
    for i in range(ds.GetLayerCount()):
        lyr = ds.GetLayer(i)
        if lyr.GetName() in ("layer_styles",) or lyr.GetGeomType() == ogr.wkbNone:
            continue
        out.append(lyr)
    return ds, out


def _names(lyr):
    d = lyr.GetLayerDefn()
    return [(d.GetFieldDefn(i).GetName(), d.GetFieldDefn(i).GetType()) for i in range(d.GetFieldCount())]


def _num(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    t = str(v).strip().replace(",", ".")
    if not t or t.startswith("<"):
        return None
    t = t.lstrip(">")
    try:
        return float(t)
    except ValueError:
        return None


def _features(lyr, fr, grow=0.0):
    """Feições do layer na janela (buffer da análise ampliado em `grow` m), geometria em UTM local."""
    from osgeo import osr
    src = lyr.GetSpatialRef()
    src = src.Clone() if src is not None else fr.geo.Clone()
    src.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    area = fr.buffer_utm.Buffer(grow, 16) if grow else fr.buffer_utm
    flt = fr._to(area, fr.utm, src)
    lyr.SetSpatialFilter(flt)
    lyr.ResetReading()
    for f in lyr:
        g = f.GetGeometryRef()
        if g is None or g.IsEmpty():
            continue
        gu = fr._to(g, src, fr.utm)
        if gu.Intersects(area):
            yield f, gu
    lyr.SetSpatialFilter(None)


def bens_from_text(text):
    """'Au, Cu, Ouro; cassiterita' → {'Ouro', 'Cobre', 'Estanho'} (símbolos e nomes)."""
    known = {name for _k, name in I.ALIASES}
    out = {c for c in I.split_substances(text) if c in known}
    for tok in re.split(r"[,;/+|()\-]|\s+e\s+|\s+", str(text or "")):
        t = tok.strip()
        if not t:
            continue
        if t[:1].isupper() and len(t) <= 3 and t in SYMBOL_BEM:
            out.add(SYMBOL_BEM[t])
            continue
        n = _norm(t)
        hit = next((b for k, b in MINERAL_BEM if k in n), None)
        if hit:
            out.add(hit)
            continue
        if len(n) >= 4:
            c = I.canonical(t)
            if c in known:
                out.add(c)
    return out


# ----------------------------------------------------------------------
# Leitura por tipo de base
# ----------------------------------------------------------------------
def _read_heavy(lyr, fr, src):
    """Concentrado de bateia / mineralometria / pintas: mineral presente (coluna do mineral com valor ou
    mineral citado num campo de texto) → positivo para o bem."""
    names = _names(lyr)
    mcols = []
    for n, t in names:
        nn = _norm(n)
        if any(c in nn for c in COMMON_HEAVY):
            continue
        for key, bem in MINERAL_BEM:
            if key in nn:
                mcols.append((n, bem, t))
                break
    tcols = [n for n, t in names if t == ogr.OFTString and
             any(k in _norm(n) for k in ("miner", "pesad", "descr", "obs", "resultado", "conteudo", "amostra_min"))]
    au_count = [n for n, t in names if any(k in _norm(n) for k in ("pinta", "n_au", "qtd_au", "num_au"))]
    # formato longo (uma linha por mineral: MINERAL + VALOR/QUANTIDADE): valor 0 = ausente
    vcols = [n for n, t in names if t in (ogr.OFTInteger, ogr.OFTInteger64, ogr.OFTReal) and
             any(k in _norm(n) for k in ("valor", "quant", "qtd", "result", "teor", "contagem", "percent"))]
    pos, pts = [], []
    for f, gu in _features(lyr, fr):
        pts.append(gu)
        found = {}
        if vcols and all((_num(f.GetField(n)) or 0) <= 0 for n in vcols):
            continue
        for n, bem, _t in mcols:
            v = f.GetField(n)
            num = _num(v)
            if num is not None and num > 0:
                found[bem] = max(found.get(bem, 0), num)
            elif num is None and v is not None and _norm(v) not in _NEG:
                found.setdefault(bem, 1.0)
        for n in tcols:
            txt = ", ".join(t for t in re.split(r"[,;/|]", str(f.GetField(n) or ""))
                            if not any(c in _norm(t) for c in COMMON_HEAVY))
            for bem in bens_from_text(txt):
                found.setdefault(bem, 1.0)
        for n in au_count:
            num = _num(f.GetField(n))
            if num and num > 0:
                found["Ouro"] = max(found.get("Ouro", 0), num)
        for bem, v in found.items():
            w = min(1.0, 0.5 + 0.12 * math.log1p(v)) if v > 1 else 0.6
            desc = tr_("{0} no concentrado").format(bem.lower()) if src == "heavy" else tr_("{0} pinta(s) de ouro").format(int(v) if v >= 1 else v)
            pos.append({"bem": bem, "w": w, "src": src, "desc": desc, "_gu": gu})
    return pos, pts


def _read_assay(lyr, fr, src, pct=95.0, min_n=20):
    """Amostras analisadas: anomalia ≥ P95 regional (amostras num raio ampliado de 25 km)."""
    from .drill_import import element_columns
    names = [n for n, _t in _names(lyr)]
    cols = [(h, el) for h, el, _u, _m in element_columns(names) if el in ELEMENT_BEM]
    if not cols:
        return _read_assay_long(lyr, fr, src, pct, min_n)
    feats = list(_features(lyr, fr, grow=25000.0))
    pos, pts = [], [gu for _f, gu in feats if gu.Intersects(fr.buffer_utm)]
    for h, el in cols:
        vals = [(_num(f.GetField(h)), gu) for f, gu in feats]
        vals = [(v, gu) for v, gu in vals if v is not None and v > 0]
        if len(vals) < min_n:
            continue
        srt = sorted(v for v, _ in vals)
        thr = srt[min(len(srt) - 1, int(round((len(srt) - 1) * pct / 100.0)))]
        if thr <= 0:
            continue
        for v, gu in vals:
            if v >= thr and gu.Intersects(fr.buffer_utm):
                ratio = v / thr
                pos.append({"bem": ELEMENT_BEM[el], "w": min(1.0, 0.55 + 0.2 * math.log2(max(ratio, 1.0))),
                            "src": src, "desc": f"{el} {v:g} (≥ P{pct:g} regional {thr:g})", "_gu": gu})
    return pos, pts, ""


def _read_assay_long(lyr, fr, src, pct=95.0, min_n=20):
    """Formato longo (uma linha por análise: ELEMENTO/ANALITO + VALOR/RESULTADO)."""
    names = _names(lyr)
    ecol = next((n for n, t in names if t == ogr.OFTString and
                 any(k in _norm(n) for k in ("elemento", "analito", "element", "analyte", "parametro"))), None)
    vcol = next((n for n, t in names if any(k in _norm(n) for k in ("valor", "result", "teor", "value"))), None)
    if not ecol or not vcol:
        return [], [], tr_("sem colunas de teor reconhecíveis (nem uma por elemento, nem elemento + valor)")
    by_el = {}
    pts = []
    for f, gu in _features(lyr, fr, grow=25000.0):
        if gu.Intersects(fr.buffer_utm):
            pts.append(gu)
        el = str(f.GetField(ecol) or "").strip()
        el = el[:1].upper() + el[1:2].lower() if el else ""
        if el not in ELEMENT_BEM:
            continue
        v = _num(f.GetField(vcol))
        if v is not None and v > 0:
            by_el.setdefault(el, []).append((v, gu))
    pos = []
    for el, vals in by_el.items():
        if len(vals) < min_n:
            continue
        srt = sorted(v for v, _ in vals)
        thr = srt[min(len(srt) - 1, int(round((len(srt) - 1) * pct / 100.0)))]
        for v, gu in vals:
            if thr > 0 and v >= thr and gu.Intersects(fr.buffer_utm):
                pos.append({"bem": ELEMENT_BEM[el], "w": min(1.0, 0.55 + 0.2 * math.log2(max(v / thr, 1.0))),
                            "src": src, "desc": f"{el} {v:g} (≥ P{pct:g} regional {thr:g})", "_gu": gu})
    return pos, pts, ""


def _read_provinces(lyr, fr, default_bem=None):
    names = _names(lyr)
    scol = [n for n, t in names if t == ogr.OFTString and any(k in _norm(n) for k in ("subs", "bem", "commod",
                                                                                         "minera", "recurso"))]
    ncol = [n for n, t in names if t == ogr.OFTString and any(k in _norm(n) for k in ("prov", "nome", "name",
                                                                                         "local", "distrito"))]
    out = []
    for f, gu in _features(lyr, fr):
        bens = set()
        for n in scol:
            bens |= bens_from_text(f.GetField(n) or "")
        if not bens and default_bem:
            bens = {default_bem}           # camada temática (ex.: distritos auríferos): o bem é o do tema
        if not bens:
            continue
        nome = next((str(f.GetField(n)) for n in ncol if f.GetField(n)),
                    tr_("distrito aurífero") if default_bem == "Ouro" else tr_("província mineral"))
        out.append({"nome": nome.strip(), "bens": sorted(bens), "_gu": gu})
    return out


def _read_faults(lyr, fr):
    names = [n for n, t in _names(lyr) if t == ogr.OFTString]
    out = []
    for f, gu in _features(lyr, fr, grow=3000.0):
        text = _norm(" ".join(str(f.GetField(n) or "") for n in names))
        kind, w = next(((k, w) for key, k, w in STRUCT_KINDS if key in text), ("estrutura", 0.5))
        clip = gu.Intersection(fr.buffer_utm.Buffer(3000.0, 8))
        if clip is None or clip.IsEmpty():
            continue
        out.append({"tipo": kind, "w": w, "_gu": clip})
    return out


def _heavy_detectable(lyr):
    """Bens que o concentrado pode revelar: colunas de mineral, ou todos os da lista se houver texto livre."""
    names = _names(lyr)
    cols = {b for n, _t in names for k, b in MINERAL_BEM if k in _norm(n)}
    has_text = any(t == ogr.OFTString and any(k in _norm(n) for k in ("miner", "pesad", "descr", "resultado"))
                   for n, t in names)
    return cols | ({b for _k, b in MINERAL_BEM} if has_text else set())


def _assay_detectable(lyr):
    from .drill_import import element_columns
    names = [n for n, _t in _names(lyr)]
    els = {el for _h, el, _u, _m in element_columns(names) if el in ELEMENT_BEM}
    if not els:                                  # formato longo: considera os elementos usuais
        els = set(ELEMENT_BEM)
    return {ELEMENT_BEM[e] for e in els}


def _read_points(lyr, fr, bem, w, desc, src):
    pos, pts = [], []
    for _f, gu in _features(lyr, fr):
        pts.append(gu)
        pos.append({"bem": bem, "w": w, "src": src, "desc": desc, "_gu": gu})
    return pos, pts


def collect(paths, fr, say=None):
    """Lê as bases disponíveis ({chave: gpkg}) na janela da análise. Retorna:
    {"positives": [...], "samples": {src: [pts]}, "provinces": [...], "faults": [...], "available": {...},
     "notes": [...]}"""
    def tell(m):
        if say:
            say(m)

    out = {"positives": [], "samples": {}, "provinces": [], "faults": [], "available": {}, "notes": [],
           "detectable": set()}
    label = {k: lab for _b, k, lab in BASES}
    for key, path in (paths or {}).items():
        if not path:
            continue
        try:
            ds, layers = _layers(path)
        except RuntimeError:
            ds, layers = None, []
        if not layers:
            continue
        tell(f"{label.get(key, key)}…")
        for lyr in layers:
            try:
                if key in ("heavy", "gold_count"):
                    pos, pts = _read_heavy(lyr, fr, key)
                    if pts:
                        out["detectable"] |= {"Ouro"} if key == "gold_count" else _heavy_detectable(lyr)
                    out["positives"] += pos
                    out["samples"].setdefault(key, []).extend(pts)
                elif key in ("stream", "soil", "rock"):
                    pos, pts, note = _read_assay(lyr, fr, key)
                    if pts and not note:
                        out["detectable"] |= _assay_detectable(lyr)
                    out["positives"] += pos
                    out["samples"].setdefault(key, []).extend(pts)
                    if note:
                        out["notes"].append(f"{label[key]}: {note}")
                elif key == "provinces":
                    out["provinces"] += _read_provinces(lyr, fr)
                elif key == "gold_districts":
                    out["provinces"] += _read_provinces(lyr, fr, default_bem="Ouro")
                elif key == "faults":
                    out["faults"] += _read_faults(lyr, fr)
                elif key == "kimb":
                    pos, pts = _read_points(lyr, fr, "Diamante", 1.0, "kimberlito", key)
                    out["detectable"].add("Diamante")
                    out["positives"] += pos
                    out["samples"].setdefault(key, []).extend(pts)
                elif key == "indic":
                    pos, pts = _read_points(lyr, fr, "Diamante", 0.6, tr_("minerais indicadores de diamante"), key)
                    out["positives"] += pos
                    out["samples"].setdefault(key, []).extend(pts)
            except (RuntimeError, ValueError, TypeError) as e:
                out["notes"].append(tr_("{0}: não lida ({1})").format(label.get(key, key), e))
        out["available"][key] = path
        del ds                                  # mantém o arquivo aberto até ler as camadas
    return out


def struct_score(faults, fr):
    """Nota 0–1 da estruturação da área: densidade ponderada de estruturas no buffer e distância da área/centro
    à estrutura importante mais próxima."""
    if not faults:
        return 0.0, None
    km2 = fr.buffer_area_m2 / 1e6 or 1.0
    dens = sum(x["w"] * x["_gu"].Intersection(fr.buffer_utm).Length() / 1000.0 for x in faults
               if x["_gu"].Intersects(fr.buffer_utm)) / km2
    near = min(((fr.dist(x["_gu"]), x) for x in faults if x["w"] >= 0.7), default=(None, None), key=lambda t:
               t[0] if t[0] is not None else 1e18)
    s_near = math.exp(-near[0] / 3000.0) if near[0] is not None else 0.0
    s = 0.5 * (1.0 - math.exp(-dens / 0.12)) + 0.5 * s_near
    return min(1.0, s), near
