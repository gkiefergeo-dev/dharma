# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Targeting: ranqueia as áreas livres e as disponibilidades do raio, da melhor para a pior (1, 2, 3…),
só por critérios GEOLÓGICOS.

Nota de prospectividade (0–100) — análise multicritério ponderada, do tipo "knowledge-driven"
usada em mapeamento de prospectividade mineral: cada critério vira uma nota de 0 a 1 e os pesos
são editáveis (critério sem dado sai da conta e os pesos são renormalizados):

* Geologia favorável – afinidade das litologias que ocupam o alvo com o bem (geologia 1:1M);
* Mineralização no alvo – ocorrências, depósitos, minas e garimpos do bem dentro ou a até 2 km
  (SGB Geobank e bases do USGS);
* Distrito mineral – depósitos, minas e lavras do mesmo bem a até 10 km;
* Geoquímica do projeto – amostras do projeto acima do P90 no alvo (área amostrada sem anomalia rebaixa);
* Geoquímica regional – bateia, pintas de ouro e anomalias (≥ P95 regional) de sedimento, solo e rocha do SGB
  a até 3 km do alvo; kimberlitos e indicadores para diamante;
* Estruturas – proximidade de zonas de cisalhamento, falhas e empurrões (mapa de estruturas 1:1M do SGB), só
  para bens de controle estrutural (ouro, metais-base, tungstênio…);
* Potencial regional do bem – nota do bem na leitura da vizinhança, com bônus quando o alvo está numa
  província mineral do bem.

Não há valoração monetária nem critérios de mercado, acesso ou concorrência. Situação na ANM,
restrições e tamanho aparecem só como avisos, sem mudar a nota.
Tudo é indicativo: depende das bases públicas na data do download e não substitui a verificação na ANM.
Só usa GDAL/OGR (testável fora do QGIS).
"""
from .i18n import tr_
import datetime
import math
import re
import sqlite3

from osgeo import ogr, osr

from . import intel as I

ogr.UseExceptions()

# (chave, rótulo, peso padrão, explicação)
CRITERIA = [
    ("geol", "Geologia favorável", 25,
     "Afinidade das litologias que ocupam o alvo com o bem (mapa geológico 1:1M)"),
    ("miner", "Mineralização no alvo", 25,
     "Ocorrências, depósitos, minas e garimpos do bem dentro do alvo ou a até 2 km (Geobank e USGS)"),
    ("distrito", "Distrito mineral", 15,
     "Depósitos, minas e lavras do mesmo bem a até 10 km"),
    ("geoq", "Geoquímica do projeto", 10,
     "Amostras do projeto acima do P90 no alvo; área amostrada sem anomalia rebaixa (sem dado: fora da conta)"),
    ("geoqreg", "Geoquímica regional (SGB)", 10,
     "Bateia, pintas de ouro e anomalias regionais (≥ P95) de sedimento, solo e rocha a até 3 km; kimberlitos e "
     "indicadores para diamante (sem amostras perto: fora da conta)"),
    ("geof", "Aerogeofísica (método do bem)", 8,
     "Células anômalas da aerogeofísica do SGB recortada no projeto, pelo método que responde ao bem: K/eTh para "
     "ouro, magnético para ferro, cobre IOCG, máficas e kimberlitos, eU para urânio, eTh para terras raras… "
     "(sem aerogeofísica ou bem sem resposta: fora da conta)"),
    ("estrut", "Estruturas", 8,
     "Proximidade de zonas de cisalhamento, falhas e empurrões (estruturas 1:1M do SGB); só bens de controle "
     "estrutural"),
    ("bem", "Potencial regional do bem", 7,
     "Nota do bem na leitura da vizinhança, com bônus em província mineral do bem"),
]
CRIT_KEYS = [c[0] for c in CRITERIA]
CRIT_LABEL = {c[0]: c[1] for c in CRITERIA}
DEFAULT_WEIGHTS = {c[0]: c[2] for c in CRITERIA}

PRESETS = {
    "Equilibrado": DEFAULT_WEIGHTS,
    "Mineralização primeiro": {"geol": 20, "miner": 40, "distrito": 15, "geoq": 10, "geoqreg": 8, "geof": 5,
                               "estrut": 4, "bem": 3},
    "Conceitual (geologia + estruturas)": {"geol": 35, "miner": 10, "distrito": 10, "geoq": 5, "geoqreg": 10,
                                           "geof": 12, "estrut": 18, "bem": 5},
    "Distrito produtor": {"geol": 15, "miner": 25, "distrito": 35, "geoq": 5, "geoqreg": 8, "geof": 5, "estrut": 5,
                          "bem": 7},
    "Geoquímica (projeto + regional)": {"geol": 15, "miner": 15, "distrito": 10, "geoq": 30, "geoqreg": 20,
                                        "geof": 5, "estrut": 5, "bem": 5},
    "Geofísica (aerolevantamentos)": {"geol": 25, "miner": 15, "distrito": 10, "geoq": 5, "geoqreg": 10,
                                      "geof": 25, "estrut": 5, "bem": 5},
}

# bem → símbolos de elemento usados nas colunas da tabela lab_results (Au_ppb, Cu_ppm…)
BEM_ELEMENTS = {
    "Ouro": ["Au"], "Prata": ["Ag"], "Cobre": ["Cu"], "Níquel": ["Ni"], "Cobalto": ["Co"],
    "Ferro": ["Fe"], "Manganês": ["Mn"], "Zinco": ["Zn"], "Chumbo": ["Pb"], "Lítio": ["Li"],
    "Estanho": ["Sn"], "Tungstênio": ["W"], "Nióbio": ["Nb"], "Tântalo": ["Ta"], "Cromo": ["Cr"],
    "Terras raras": ["Ce", "La", "Nd", "Y", "Pr", "Dy"], "Titânio": ["Ti"], "Vanádio": ["V"],
    "Fosfato": ["P"], "EGP (platinoides)": ["Pt", "Pd"], "Berílio": ["Be"], "Grafita": ["C"],
    "Alumínio (bauxita)": ["Al"], "Potássio": ["K"], "Barita": ["Ba"], "Fluorita": ["F"],
}

TIPO_RGB = {"Área livre": "#2e9d5b", "Disponibilidade": "#2f6fb5", "Apta p/ disponibilidade": "#7b5ea7"}

DISCLAIMER = ("Ranking indicativo, só por critérios geológicos, gerado por regras sobre bases públicas "
              "(Geobank, USGS, SIGMINE, geologia 1:1M, geoquímica, estruturas e províncias do SGB) e dados do projeto. Não é valoração econômica. "
              "Confirme a situação de cada área na ANM (SIGMINE e SOPLE) antes de protocolar ou concorrer.")


def _sat(x, k):
    return 1.0 - math.exp(-max(x, 0.0) / k)


def _clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def normalize_weights(weights):
    w = {k: max(0.0, float((weights or {}).get(k, DEFAULT_WEIGHTS[k]))) for k in CRIT_KEYS}
    s = sum(w.values())
    return {k: (v / s if s else 1.0 / len(w)) for k, v in w.items()}


# ----------------------------------------------------------------------
# Situação da disponibilidade a partir do último evento do SIGMINE
# ----------------------------------------------------------------------
_DISP_STATUS = [
    ("priorit", "Prioridade declarada a terceiro", 1.0, True),
    ("habilit", "Em habilitação (há interessado)", 1.0, False),
    ("proposta nao paga", "Retornou (lance não pago)", 0.9, False),
    ("leilao", "Passou por leilão", 0.9, False),
    ("recurso", "Em recurso", 0.7, False),
    ("defesa", "Em recurso", 0.7, False),
    ("liberada para edital", "Liberada para edital", 0.5, False),
    ("edital disponibilidade cancelado", "Edital cancelado", 0.5, False),
    ("apta para disponibilidade", "Apta (aguarda rodada)", 0.3, False),
    ("apto", "Apta (aguarda rodada)", 0.3, False),
    ("em estudo", "Em estudo na ANM", 0.3, False),
]


def disp_status(evento, fase=""):
    """(rótulo, sinal de concorrência 0–1, prioridade já declarada?)"""
    p = I._plain(evento)
    for key, label, c, taken in _DISP_STATUS:
        if key in p:
            return label, c, taken
    if "apto" in I._plain(fase):
        return "Apta (aguarda rodada)", 0.3, False
    return "Disponibilidade", 0.4, False


def event_date(evento):
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})", str(evento or ""))
    if not m:
        return None
    try:
        return datetime.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def history_score(t):
    """Indício de pesquisa anterior no processo em disponibilidade (0–1) e texto."""
    ev = I._plain(t.get("evento"))
    notes = []
    s = 0.0
    if "aut pesq" in ev or "relat" in ev:
        s = max(s, 0.7)
        notes.append(tr_("o processo chegou à autorização de pesquisa"))
    if "lavra" in ev:
        s = max(s, 0.9)
        notes.append(tr_("o histórico menciona lavra"))
    try:
        ano = int(t.get("ano") or 0)
    except (TypeError, ValueError):
        ano = 0
    if ano and ano < datetime.date.today().year - 6:
        s = max(s, 0.4)
        notes.append(tr_("processo de {0}, com histórico de anos na ANM").format(ano))
    return s, notes


# ----------------------------------------------------------------------
# Contexto espacial
# ----------------------------------------------------------------------
class _Ctx:
    def __init__(self, res):
        self.utm = osr.SpatialReference()
        self.utm.ImportFromEPSG(int(res["utm_epsg"]))
        self.utm.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        self.geo = osr.SpatialReference()
        self.geo.ImportFromEPSG(4674)
        self.geo.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        self.buffer = self.u(res["buffer_geo"])

    def u(self, g, src=None):
        g = g.Clone()
        s = src or g.GetSpatialReference() or self.geo
        s = s.Clone()
        s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        g.AssignSpatialReference(s)
        g.TransformTo(self.utm)
        return g

    def g(self, gu):
        g = gu.Clone()
        g.AssignSpatialReference(self.utm)
        g.TransformTo(self.geo)
        return g

    def read(self, path, layer, grow_m=0.0):
        """Geometrias (UTM) do layer que tocam o buffer ampliado."""
        out = []
        try:
            ds = ogr.Open(path)
        except RuntimeError:
            return out
        if ds is None:
            return out
        lyr = ds.GetLayerByName(layer)
        if lyr is None:
            return out
        ls = lyr.GetSpatialRef() or self.geo
        ls = ls.Clone()
        ls.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        area = self.buffer.Buffer(grow_m, 16) if grow_m else self.buffer.Clone()
        flt = area.Clone()
        flt.AssignSpatialReference(self.utm)
        flt.TransformTo(ls)
        lyr.SetSpatialFilter(flt)
        for f in lyr:
            gg = f.GetGeometryRef()
            if gg is None:
                continue
            gu = self.u(gg, ls)
            if gu.Intersects(area):
                out.append(gu)
        return out


def _union(geoms):
    u = None
    for g in geoms:
        u = g.Clone() if u is None else u.Union(g)
    return u


def load_geochem(gpkg, ctx):
    """{elemento: [(ponto UTM, valor, razão sobre o P90)]}, e lista de todos os pontos amostrados."""
    if not gpkg:
        return {}, []
    try:
        con = sqlite3.connect(gpkg)
        cols = [r[1] for r in con.execute('PRAGMA table_info("lab_results")')]
        con.close()
    except sqlite3.Error:
        return {}, []
    elcols = [c for c in cols if re.match(r"^[A-Z][a-z]?(_[A-Za-z]+)?$", c or "")]
    if not elcols:
        return {}, []
    try:
        ds = ogr.Open(gpkg)
    except RuntimeError:
        return {}, []
    lyr = ds.GetLayerByName("geochem_samples") if ds else None
    if lyr is None:
        return {}, []
    srs = lyr.GetSpatialRef()
    pts = {}
    for f in lyr:
        g = f.GetGeometryRef()
        if g is not None and f.GetField("sample_id"):
            pts[str(f.GetField("sample_id")).strip()] = ctx.u(g, srs)
    if not pts:
        return {}, []
    out = {}
    con = sqlite3.connect(gpkg)
    try:
        for col in elcols:
            el = col.split("_")[0]
            sql = f'SELECT sample_id, "{col}" FROM lab_results WHERE "{col}" IS NOT NULL'  # nosec B608 - coluna validada
            rows = con.execute(sql).fetchall()
            vals = [(str(s).strip(), float(v)) for s, v in rows if str(s).strip() in pts]
            if len(vals) < 5:
                continue
            srt = sorted(v for _, v in vals)
            k = (len(srt) - 1) * 0.9
            p90 = srt[int(math.floor(k))] + (srt[int(math.ceil(k))] - srt[int(math.floor(k))]) * (k - math.floor(k))
            if p90 <= 0:
                continue
            out.setdefault(el, [])
            for s, v in vals:
                if v >= p90:
                    out[el].append((pts[s], v, v / p90))
    finally:
        con.close()
    return out, list(pts.values())


# ----------------------------------------------------------------------
# Ranking
# ----------------------------------------------------------------------
def rank(res, weights=None, geology=None, project_gpkg=None, restrictions=None, include_apta=True,
         feedback=None, **_ignored):
    """Ranqueia os candidatos de res['targets'] (saída de intel.analyze), do melhor (1) para o pior.

    weights: {critério: peso}; geology: GPKG da geologia 1:1M (só para avisar sobre área urbana);
    project_gpkg: banco do projeto (geoquímica); restrictions: geometrias ogr com SRS (UC, TI…) – só aviso.
    """
    def say(m):
        if feedback:
            feedback(m)

    W = normalize_weights(weights)
    ctx = _Ctx(res)
    pot = {p["bem"]: p["nota"] for p in res.get("potential", [])}

    say(tr_("Preparando camadas de apoio…"))
    occ = [(ctx.u(o["geom"]), o) for o in res.get("occurrences", []) if o.get("geom") is not None]
    claims = [(ctx.u(c["geom"]), c) for c in res.get("claims", []) if c.get("geom") is not None]
    lithos = []
    for x in res.get("lithologies", []):
        if x.get("geom") is None:
            continue
        g = ctx.u(x["geom"])
        sc = int(re.sub(r"\D", "", str(x.get("escala") or "")) or 1000000)
        lithos.append((g, x.get("_aff") or _parse_aff(x.get("afinidade")), sc, g.GetEnvelope()))
    urban = ctx.read(geology, "area_urbana") if geology else []
    restr = [ctx.u(g) for g in (restrictions or []) if g is not None]
    conflict = _union([g for g in urban + restr if g is not None and not g.IsEmpty()])
    say(tr_("Geoquímica do projeto…"))
    anomalies, sampled = load_geochem(project_gpkg, ctx)
    from . import evidence_extra as EX
    xo = res.get("extra") or {}
    reg_pos = [(ctx.u(p["geom"]), p) for p in xo.get("positives", []) if p.get("geom") is not None
               and not str(p.get("src", "")).startswith("aero_")]
    from . import geophys as GP
    aero_cells = {}                    # célula anômala única (a mesma célula aparece para vários bens)
    for p in xo.get("positives", []):
        if str(p.get("src", "")).startswith("aero_") and p.get("geom") is not None:
            gu = ctx.u(p["geom"])
            k = (p["src"], round(gu.GetX()), round(gu.GetY()))
            if k not in aero_cells or aero_cells[k][1] < p["peso"]:
                aero_cells[k] = (gu, p["peso"])
    aero_ch = set((xo.get("geophysics") or {}).get("channels", []))
    reg_samples = [ctx.u(g) for g in xo.get("samples", []) if g is not None]
    detectable = set(xo.get("detectable", []))
    faults = [(ctx.u(x["geom"]), x) for x in xo.get("faults", []) if x.get("geom") is not None]
    provinces = [(ctx.u(x["geom"]), x) for x in xo.get("provinces", []) if x.get("geom") is not None]
    sampled_u = _union([p.Buffer(150, 4) for p in sampled]) if sampled else None

    rows = []
    say("Pontuando alvos…")
    for t in res.get("targets", []):
        disp = "disponib" in I._plain(t["tipo"])
        if disp and not include_apta and "apta" in I._plain(t["tipo"]):
            continue
        P = ctx.u(t["geom"])
        A = P.GetArea() or 1.0
        ha = A / 10000.0
        bem = t["bem"]
        why, alerts = [], []
        crit = {}

        # --- geologia favorável
        lit = 0.0
        pe = P.GetEnvelope()
        near = [(g, aff, sc) for g, aff, sc, e in lithos
                if not (e[1] < pe[0] or e[0] > pe[1] or e[3] < pe[2] or e[2] > pe[3])]
        # folha de detalhe cobrindo ≥ 50% do alvo: vale ela (a 1:1M só completa onde não há detalhe)
        det_cov = sum(g.Intersection(P).GetArea() for g, _a, sc in near if sc < 1000000 and g.Intersects(P)) / A
        for g, aff, sc in near:
            if det_cov >= 0.5 and sc >= 1000000:
                continue
            w = aff.get(bem)
            if not w or not g.Intersects(P):
                continue
            lit += w * g.Intersection(P).GetArea() / A
        lit = min(lit, 1.0)
        crit["geol"] = lit
        if t.get("unidade") and lit > 0.15:
            why.append(f"sobre {t['unidade']}")

        # --- mineralização no alvo (ocorrências/depósitos a até 2 km, peso pela importância)
        occ_s, occ_in, near = 0.0, [], None
        for g, o in occ:
            if bem not in o["substancias"].split(", "):
                continue
            d = g.Distance(P)
            near = d if near is None else min(near, d)
            if d > 2000:
                continue
            iw = I.IMPORTANCE_W.get(I._plain(o["importancia"]), 1.0) * I.STATUS_W.get(I._plain(o["status"]), 1.0)
            occ_s += iw * math.exp(-d / 700.0)
            if d <= 100:
                occ_in.append(o)
        crit["miner"] = _sat(occ_s, 2.5)
        if occ_in:
            kinds = sorted({(o["importancia"] or tr_("ocorrência")).lower() for o in occ_in})
            why.append(tr_("{0} registro(s) de {1} dentro do alvo ({2})").format(len(occ_in), bem, ', '.join(kinds)))
        elif near is not None and near <= 5000:
            why.append(tr_("ocorrência de {0} a {1} km").format(bem, I._n(near / 1000.0, 1)))

        # --- distrito mineral (depósitos, minas e lavras do bem a até 10 km)
        vz, prod = 0.0, []
        for g, o in occ:
            if bem not in o["substancias"].split(", "):
                continue
            d = g.Distance(P)
            if d > 10000:
                continue
            imp, st = I._plain(o["importancia"]), I._plain(o["status"])
            w = {"deposito": 1.0, "ocorrencia": 0.35, "indicio": 0.15}.get(imp, 0.2)
            if st in ("mina", "garimpo"):
                w *= 1.6
                prod.append(f"{st} a {I._n(d / 1000.0, 1)} km")
            vz += w * math.exp(-d / 4000.0)
        n_lavra = 0
        for g, c in claims:
            if bem in c["substancia"].split(", ") and I.mineral_weight(c["fase"]) >= 2.5 and not c.get("do_projeto"):
                d = g.Distance(P)
                if d <= 10000:
                    vz += 0.8 * math.exp(-d / 3000.0)
                    n_lavra += 1
        crit["distrito"] = _sat(vz, 2.0)
        if n_lavra:
            why.append(tr_("{0} lavra(s) de {1} a até 10 km").format(n_lavra, bem))
        if prod:
            why.append(prod[0])

        # --- geoquímica do projeto (só quando há amostras no entorno do alvo)
        els = BEM_ELEMENTS.get(bem, [])
        an_in = [a for el in els for a in anomalies.get(el, []) if a[0].Distance(P) <= 250]
        cov = 0.0
        if sampled_u is not None and sampled_u.Intersects(P):
            cov = _clamp(sampled_u.Intersection(P).GetArea() / A * 4.0)
        if an_in:
            crit["geoq"] = _clamp(0.5 + 0.25 * len(an_in) + 0.1 * sum(min(a[2], 5.0) - 1.0 for a in an_in))
            why.append(tr_("{0} amostra(s) anômala(s) em {1} (≥ P90 do projeto)").format(len(an_in), '/'.join(els)))
        elif cov > 0.2:
            crit["geoq"] = 0.15            # amostrado e sem anomalia: rebaixa
            why.append(tr_("área amostrada sem anomalia do bem"))

        # --- geoquímica regional do SGB (bateia, pintas, anomalias de sedimento/solo/rocha, kimberlitos)
        gsum, gin, gsrc = 0.0, 0, {}
        for g, p in reg_pos:
            if p["bem"] != bem:
                continue
            d = g.Distance(P)
            if d > 3000:
                continue
            gsum += p["peso"] * math.exp(-d / 1200.0)
            gin += d <= 100
            gsrc[p.get("src", "heavy")] = gsrc.get(p.get("src", "heavy"), 0) + 1
        if gsum > 0:
            crit["geoqreg"] = _sat(gsum, 1.2)
            why.append(tr_("geoquímica regional: ") + EX.phrase(gsrc)
                       + (tr_(" ({0} dentro do alvo)").format(gin) if gin else tr_(" a até 3 km")))
        elif reg_samples and bem in detectable and any(q.Distance(P) <= 1000 for q in reg_samples):
            crit["geoqreg"] = 0.1          # amostrado pelo SGB e sem resposta do bem: rebaixa

        # --- aerogeofísica pelo método que responde ao bem
        meth = GP.methods_for(bem)
        if meth and aero_ch and GP.covered(meth[1], aero_ch):
            asum, asrc = 0.0, {}
            for (src, _x, _y), (g, w) in aero_cells.items():
                rel = meth[1].get(src)
                if not rel:
                    continue
                d = g.Distance(P)
                if d > 1500:
                    continue
                asum += min(w, 1.0) * rel * math.exp(-d / 600.0)
                asrc[src] = asrc.get(src, 0) + 1
            crit["geof"] = _sat(asum, 1.5) if asum > 0 else 0.15
            if asum > 0:
                why.append(tr_("aerogeofísica: ") + GP.phrase(asrc) + tr_(" no alvo ou a até 1,5 km"))

        # --- estruturas (só bens de controle estrutural)
        if faults and bem in EX.STRUCTURAL:
            best, near = 0.0, None
            for g, x in faults:
                d = g.Distance(P)
                v = x["peso"] * math.exp(-d / 1500.0)
                if v > best:
                    best, near = v, (d, x["tipo"])
            crit["estrut"] = best
            if near and near[0] <= 2000 and best >= 0.3:
                why.append(f"{near[1]} {'cortando o alvo' if near[0] < 1 else f'a {I._n(near[0] / 1000.0, 1)} km'}")

        # --- potencial regional do bem (+ província mineral do bem)
        crit["bem"] = pot.get(bem, 0.0) / 100.0
        prov = next((x["nome"] for g, x in provinces if bem in x["bens"].split(", ") and g.Intersects(P)), None)
        if prov:
            crit["bem"] = min(1.0, crit["bem"] + 0.2)
            why.append(tr_("na província mineral {0}").format(prov))

        # --- nota ponderada (critério sem dado sai e os pesos são renormalizados)
        used = {k: W[k] for k in CRIT_KEYS if k in crit}
        tot = sum(used.values()) or 1.0
        nota = 100.0 * sum(crit[k] * w for k, w in used.items()) / tot
        lines = sum((lit > 0.1, crit["miner"] > 0.15, crit["distrito"] > 0.15, bool(an_in),
                     crit.get("geoqreg", 0) > 0.3, crit.get("geof", 0) > 0.4))
        conf = "Alta" if lines >= 3 else "Média" if lines == 2 else "Baixa"

        # --- avisos (não mudam a nota)
        situacao, available = tr_("Livre no SIGMINE"), True
        if disp:
            situacao, _c, taken = disp_status(t.get("evento"), t.get("fase"))
            dt = event_date(t.get("evento"))
            if dt:
                situacao += f" ({dt:%d/%m/%Y})"
            if taken:
                available = False
                alerts.append(tr_("prioridade já declarada a terceiro – área indisponível no momento"))
            hist, hnotes = history_score(t)
            why += hnotes
        frac = 0.0
        if conflict is not None and conflict.Intersects(P):
            frac = _clamp(conflict.Intersection(P).GetArea() / A)
            if frac > 0.01:
                alerts.append(tr_("{0:.0f}% sobre área urbana/restrição").format(frac * 100))
        if not disp:
            per = P.Boundary().Length() or 1.0
            width = 2.0 * A / per
            if width < 250:
                alerts.append(tr_("faixa estreita entre processos (largura média ≈ {0} m) – pode ser só diferença de traçado; confirme no SIGMINE").format(I._n(width)))
            if ha > I.MAX_REQ_HA:
                alerts.append(tr_("{0} ha – dividir em mais de um requerimento").format(I._n(ha)))

        rows.append({
            "tipo": t["tipo"], "bem": bem, "processo": t.get("processo", ""), "situacao": situacao,
            "titular_anterior": t.get("titular", "") if disp else "", "disponivel": available,
            "area_ha": round(ha, 1), "nota": round(nota, 1), "confianca": conf,
            "unidade": t.get("unidade", ""), "dist_km": t.get("dist_km"),
            "restricao_pct": round(frac * 100.0, 1),
            "motivos": "; ".join(dict.fromkeys(why)) or tr_("evidência apenas regional"),
            "alertas": "; ".join(alerts),
            **{f"c_{k}": (round(crit[k], 3) if k in crit else None) for k in CRIT_KEYS},
            "geom": ctx.g(P),
        })

    # 1, 2, 3…: melhor nota primeiro; indisponíveis (prioridade de terceiro) vão para o fim da lista
    rows.sort(key=lambda r: (not r["disponivel"], -r["nota"], -r["area_ha"]))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return {
        "rows": rows,
        "weights": W,
        "params": {"urban": bool(urban), "restrictions": len(restr), "geochem": sorted(anomalies),
                   "aero": sorted(aero_ch), "aero_cells": len(aero_cells),
                   "when": datetime.datetime.now().strftime("%d/%m/%Y %H:%M")},
        "summary": summarize(rows),
    }


def _parse_aff(text):
    out = {}
    for part in str(text or "").split(", "):
        m = re.match(r"^(.*)\s([\d.]+)$", part.strip())
        if m:
            out[m.group(1)] = float(m.group(2))
    return out


def summarize(rows, *_ignored):
    if not rows:
        return tr_("<p>Nenhum alvo candidato – aumente o raio ou reduza o tamanho mínimo dos blocos.</p>")
    free = [r for r in rows if r["tipo"] == "Área livre"]
    disp = [r for r in rows if r["tipo"] != "Área livre"]
    t = [tr_("<p><b>{0}</b> alvos em ordem de prospectividade geológica (1 = melhor): {1} área(s) livre(s) e {2} em disponibilidade.</p><ol>").format(len(rows), len(free), len(disp))]
    for r in rows[:3]:
        lab = r["tipo"].lower() + (f" {r['processo']}" if r["processo"] else "")
        t.append(tr_("<li><b>{0}</b> – {1}, {2} ha, nota <b>{3:.0f}</b> (confiança {4}): {5}.</li>").format(r['bem'], lab, I._n(r['area_ha']), r['nota'], r['confianca'].lower(), r['motivos']))
    t.append("</ol>")
    out = [r for r in rows if not r["disponivel"]]
    if out:
        t.append(tr_("<p>{0} disponibilidade(s) com prioridade já declarada a terceiro ficam no fim da lista.</p>").format(len(out)))
    return "".join(t)


TARGETING_LAYER = "intel_targeting"
FIELDS = [("rank", ogr.OFTInteger), ("tipo", ogr.OFTString), ("bem", ogr.OFTString),
          ("processo", ogr.OFTString), ("situacao", ogr.OFTString), ("area_ha", ogr.OFTReal),
          ("nota", ogr.OFTReal), ("confianca", ogr.OFTString), ("restricao_pct", ogr.OFTReal),
          ("unidade", ogr.OFTString), ("motivos", ogr.OFTString), ("alertas", ogr.OFTString)] + \
         [(f"c_{k}", ogr.OFTReal) for k in CRIT_KEYS]


def save(gpkg_path, result):
    """Grava (substitui) a camada intel_targeting em SIRGAS 2000 (4674)."""
    ds = ogr.Open(gpkg_path, 1)
    if ds is None:
        raise OSError(tr_("não abriu {0} para escrita").format(gpkg_path))
    if ds.GetLayerByName(TARGETING_LAYER) is not None:
        ds.DeleteLayer(TARGETING_LAYER)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4674)
    lyr = ds.CreateLayer(TARGETING_LAYER, srs, ogr.wkbMultiPolygon)
    for n, t in FIELDS:
        lyr.CreateField(ogr.FieldDefn(n, t))
    lyr.StartTransaction()
    for r in result["rows"]:
        f = ogr.Feature(lyr.GetLayerDefn())
        for n, t in FIELDS:
            v = r.get(n)
            if v is None:
                continue
            f.SetField(n, int(v) if t == ogr.OFTInteger else float(v) if t == ogr.OFTReal else str(v))
        f.SetGeometry(ogr.ForceToMultiPolygon(r["geom"].Clone()))
        lyr.CreateFeature(f)
    lyr.CommitTransaction()
    ds = None
