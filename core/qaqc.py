# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""QAQC: auditoria do banco, planejamento da amostragem e controle de qualidade analítica.

Regras usuais da indústria mineral (configuráveis na interface):
  * Padrões certificados (CRM): dentro de ±2 DP = ok; entre 2 e 3 DP = aviso (investigar);
    fora de ±3 DP = falha (reanalisar o lote). Dois resultados seguidos do mesmo padrão além
    de 2 DP do mesmo lado também reprovam (regra 2-2s de Westgard). Viés médio > ±5% = aviso.
    Resultado muito longe do padrão esperado mas dentro de 2 DP de outro padrão = provável
    troca de etiqueta.
  * Brancos: acima de 3× o LD = aviso; acima de 5× o LD = falha (contaminação), com a amostra
    anterior da sequência indicada (arraste).
  * Duplicatas: HARD = 100·|a−b|/(a+b). Aceite quando 90% dos pares ficam abaixo de 30% (campo),
    20% (preparação/grossa), 10% (polpa) e 10% (reanálise em 2º laboratório). Pares com média
    abaixo de 10× o LD ficam fora (precisão ruim perto do limite). Também o CV% médio (RMS).
  * Taxa de inserção recomendada: cerca de 1 em 20 para cada tipo de controle.

Referências: Long (1998, 2000); Abzalov (2008, 2011); Westgard (1981); Dominy et al. (2024).
Só usa GDAL/OGR e sqlite (testável fora do QGIS).
"""
from .i18n import tr_
import math
import random
import re
import sqlite3

from osgeo import ogr

from .validation import to_float

ogr.UseExceptions()

TYPES = [("crm", "Padrão (CRM)"), ("blank", "Branco"), ("field_dup", "Duplicata de campo"),
         ("coarse_dup", "Duplicata de preparação (grossa)"), ("pulp_dup", "Duplicata de polpa"),
         ("umpire", "Reanálise em 2º laboratório")]
TYPE_NAMES = dict(TYPES)
HARD_LIMIT = {"field_dup": 30.0, "coarse_dup": 20.0, "pulp_dup": 10.0, "umpire": 10.0}

UNIT_PPM = {"ppb": 0.001, "ppm": 1.0, "gt": 1.0, "g/t": 1.0, "pct": 10000.0, "%": 10000.0, "mg/kg": 1.0,
            "": 1.0}


def canon_type(text):
    t = re.sub(r"\s+", " ", str(text or "").strip().lower())
    if not t or t in ("original", "orig", "normal", "regular", "amostra"):
        return None
    if "padr" in t or "crm" in t or "std" in t or "standard" in t or "referência" in t or "referencia" in t:
        return "crm"
    if "branc" in t or "blank" in t or "blk" in t:
        return "blank"
    if "polpa" in t or "pulp" in t:
        return "pulp_dup"
    if "grossa" in t or "prepara" in t or "coarse" in t or "reject" in t or "britad" in t:
        return "coarse_dup"
    if "rean" in t or "umpire" in t or "2º" in t or "segundo lab" in t or "check" in t:
        return "umpire"
    if "dup" in t or "campo" in t or "field" in t:
        return "field_dup"
    return None


def norm_unit(u):
    u = str(u or "").strip().lower().replace(" ", "")
    return {"%": "pct", "g/t": "gt", "gpt": "gt", "mg/kg": "ppm"}.get(u, u)


def factor(from_unit, to_unit):
    a, b = UNIT_PPM.get(norm_unit(from_unit)), UNIT_PPM.get(norm_unit(to_unit))
    if a is None or b is None:
        return None
    return a / b


def split_key(key):
    el, _, unit = key.partition("_")
    return el, unit


def _tables(con):
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _cols(con, table):
    return [r[1] for r in con.execute(f'PRAGMA table_info("{table}")')]


# ----------------------------------------------------------------------
# Leitura
# ----------------------------------------------------------------------
def element_keys(gpkg):
    """Elementos disponíveis: colunas do lab_results (Au_ppb…) e elemento_unidade dos assays."""
    con = sqlite3.connect(gpkg)
    try:
        t = _tables(con)
        keys = []
        if "lab_results" in t:
            keys += [c for c in _cols(con, "lab_results") if c not in ("fid", "sample_id", "lab", "certificate")]
        if "assays" in t:
            for el, un in con.execute("SELECT DISTINCT element, units FROM assays WHERE element IS NOT NULL"):
                e = str(el).strip()
                e = e if any(c.isupper() for c in e[1:]) or any(c.isdigit() for c in e) else e.capitalize()
                k = f"{e}_{norm_unit(un)}" if norm_unit(un) else e
                if k.lower() in {x.lower() for x in keys}:
                    continue
                if k not in keys:
                    keys.append(k)
    finally:
        con.close()
    return keys


def values(gpkg, key):
    """{sample_id: {'v','seq','batch','src'}} – última análise; seq = ordem de importação."""
    el, unit = split_key(key)
    out = {}
    con = sqlite3.connect(gpkg)
    try:
        t = _tables(con)
        if "lab_results" in t and key in _cols(con, "lab_results") and re.match(r"^[A-Za-z][A-Za-z0-9_]*$", key):
            for fid, s, v, cert in con.execute(
                    f'SELECT fid, sample_id, "{key}", certificate FROM lab_results WHERE "{key}" IS NOT NULL ORDER BY fid'):  # nosec B608 - coluna validada
                out[str(s)] = {"v": float(v), "seq": fid, "batch": cert or "", "src": "lab_results"}
        if "assays" in t:
            for fid, s, h, e, g, u, job in con.execute(
                    "SELECT fid, sample_id, hole_id, element, grade, units, jobid FROM assays "
                    "WHERE grade IS NOT NULL AND sample_id IS NOT NULL ORDER BY fid"):
                if str(e or "").strip().lower() != el.lower():
                    continue
                f = factor(u, unit) if unit else 1.0
                if f is None:
                    continue
                out[str(s)] = {"v": float(g) * f, "seq": 1_000_000 + fid, "batch": job or "", "src": "assays",
                               "hole": h}
    finally:
        con.close()
    return out


def qc_registry(gpkg):
    """{sample_id: {'type','parent','standard','batch'}} – geoquímica (qc_type) + tabela qc_samples."""
    reg = {}
    con = sqlite3.connect(gpkg)
    try:
        t = _tables(con)
        if "geochem_samples" in t:
            cols = _cols(con, "geochem_samples")
            std = "standard_id" if "standard_id" in cols else "NULL"
            for s, q, p, sd, b in con.execute(
                    f"SELECT sample_id, qc_type, parent_id, {std}, batch FROM geochem_samples"):  # nosec B608 - coluna fixa
                ct = canon_type(q)
                if ct:
                    reg[str(s)] = {"type": ct, "parent": (p or "").strip(), "standard": (sd or "").strip(),
                                   "batch": b or "", "origin": tr_("geoquímica")}
        if "qc_samples" in t:
            for s, q, p, sd, b, src in con.execute(
                    "SELECT sample_id, qc_type, parent_id, standard_id, batch, source FROM qc_samples"):
                ct = canon_type(q) or (q if q in TYPE_NAMES else None)
                if ct and s:
                    reg[str(s)] = {"type": ct, "parent": (p or "").strip(), "standard": (sd or "").strip(),
                                   "batch": b or "", "origin": src or "qc_samples"}
    finally:
        con.close()
    return reg


def standards(gpkg):
    """{(standard_id, elemento): {'value','sd','units'}}"""
    out = {}
    con = sqlite3.connect(gpkg)
    try:
        if "qc_standards" not in _tables(con):
            return out
        for sid, el, v, sd, u in con.execute("SELECT standard_id, element, value, sd, units FROM qc_standards"):
            if sid and el and v is not None and sd:
                out[(str(sid).strip(), str(el).strip().capitalize())] = {"value": float(v), "sd": float(sd),
                                                                          "units": norm_unit(u)}
    finally:
        con.close()
    return out


def detection_limit(gpkg, key, vals=None):
    """LD: do certificado (lab_censored); senão 2 × o menor valor (os <LD entram como LD/2)."""
    con = sqlite3.connect(gpkg)
    try:
        if "lab_censored" in _tables(con):
            r = con.execute("SELECT min(limit_value) FROM lab_censored WHERE element = ? AND flag = 'lt'",
                            (key,)).fetchone()
            if r and r[0]:
                return float(r[0]), "certificado"
    finally:
        con.close()
    vs = [d["v"] for d in (vals or values(gpkg, key)).values() if d["v"] > 0]
    return (2.0 * min(vs), tr_("estimado (2 × menor valor)")) if vs else (None, "")


# ----------------------------------------------------------------------
# Controles
# ----------------------------------------------------------------------
def analyze(gpkg, key, dl=None, blank_warn=3.0, blank_fail=5.0, dup_min_x=10.0, hard_limits=None,
            bias_tol=5.0):
    """Avalia padrões, brancos e duplicatas de um elemento. Retorna um dicionário com séries,
    resumos, falhas e a situação de cada lote."""
    hard_limits = dict(HARD_LIMIT, **(hard_limits or {}))
    vals = values(gpkg, key)
    reg = qc_registry(gpkg)
    stds = standards(gpkg)
    el, unit = split_key(key)
    if dl is None:
        dl, dl_src = detection_limit(gpkg, key, vals)
    else:
        dl_src = "informado"
    seq_order = sorted(vals.items(), key=lambda kv: kv[1]["seq"])
    prev = {}
    for i, (s, d) in enumerate(seq_order):
        prev[s] = seq_order[i - 1] if i else None
    res = {"key": key, "unit": unit, "dl": dl, "dl_src": dl_src, "crm": {}, "blank": [], "dups": {},
           "issues": [], "batches": {}, "n_regular": 0, "counts": {}}

    def batch_of(s):
        return vals[s]["batch"] or reg.get(s, {}).get("batch") or tr_("(sem lote)")

    def flag(batch, level, msg, sample):
        b = res["batches"].setdefault(batch, {"fail": 0, "warn": 0, "n_qc": 0})
        b[level] += 1
        res["issues"].append({"lote": batch, "nivel": "falha" if level == "fail" else "aviso",
                              "amostra": sample, "msg": msg})

    res["n_regular"] = sum(1 for s in vals if s not in reg)
    for s, info in reg.items():
        res["counts"][info["type"]] = res["counts"].get(info["type"], 0) + (1 if s in vals else 0)
    # ---- padrões
    std_val = {}
    for (sid, e), sv in stds.items():
        if e.lower() != el.lower():
            continue
        f = factor(sv["units"], unit) if unit else 1.0
        if f is None:
            continue
        std_val[sid] = (sv["value"] * f, sv["sd"] * f)
    for s, d in seq_order:
        info = reg.get(s)
        if not info or info["type"] != "crm":
            continue
        b = batch_of(s)
        res["batches"].setdefault(b, {"fail": 0, "warn": 0, "n_qc": 0})["n_qc"] += 1
        sid = info["standard"]
        if sid not in std_val:
            res["crm"].setdefault(sid or tr_("(sem padrão)"), {"cert": None, "sd": None, "rows": []})["rows"].append(
                {"sample": s, "seq": d["seq"], "batch": b, "v": d["v"], "z": None, "status": tr_("sem valor certificado")})
            continue
        cert, sd = std_val[sid]
        z = (d["v"] - cert) / sd if sd else 0.0
        st = "ok"
        if abs(z) > 3:
            st = "falha"
            other = next((o for o, (c2, s2) in std_val.items() if o != sid and abs(d["v"] - c2) <= 2 * s2), None)
            if other:
                flag(b, "fail", f"{sid}: {d['v']:.4g} fora de 3 DP (z = {z:+.1f}); valor bate com o padrão {other} – "
                                f"provável troca de etiqueta", s)
            elif dl and d["v"] < 3 * dl:
                flag(b, "fail", tr_("{0}: {1:.4g} perto do LD – provável branco no lugar do padrão").format(sid, d['v']), s)
            else:
                flag(b, "fail", f"{sid}: {d['v']:.4g} fora de 3 DP (z = {z:+.1f}; certificado {cert:.4g})", s)
        elif abs(z) > 2:
            st = "aviso"
            flag(b, "warn", tr_("{0}: {1:.4g} entre 2 e 3 DP (z = {2:+.1f})").format(sid, d['v'], z), s)
        ser = res["crm"].setdefault(sid, {"cert": cert, "sd": sd, "rows": []})
        if ser["rows"] and st != "falha":
            last = ser["rows"][-1]
            if last["z"] is not None and abs(last["z"]) > 2 and abs(z) > 2 and (last["z"] > 0) == (z > 0):
                st = "falha"
                flag(b, "fail", tr_("{0}: dois resultados seguidos além de 2 DP do mesmo lado (regra 2-2s)").format(sid), s)
        ser["rows"].append({"sample": s, "seq": d["seq"], "batch": b, "v": d["v"], "z": z, "status": st})
    for sid, ser in res["crm"].items():
        zs = [r for r in ser["rows"] if r["z"] is not None]
        good = [r for r in zs if r["status"] != "falha"] or zs      # viés sem as trocas/falhas grosseiras
        if zs and ser["cert"]:
            m = sum(r["v"] for r in good) / len(good)
            ser["mean"] = m
            ser["bias"] = 100.0 * (m / ser["cert"] - 1.0)
            ser["n_fail"] = sum(r["status"] == "falha" for r in zs)
            ser["n_warn"] = sum(r["status"] == "aviso" for r in zs)
            if len(zs) >= 5 and abs(ser["bias"]) > bias_tol:
                res["issues"].append({"lote": tr_("(todos)"), "nivel": "aviso", "amostra": sid,
                                      "msg": tr_("{0}: viés médio de {1:+.1f}% em {2} análises").format(sid, ser['bias'], len(zs))})
    # ---- brancos
    for s, d in seq_order:
        info = reg.get(s)
        if not info or info["type"] != "blank":
            continue
        b = batch_of(s)
        res["batches"].setdefault(b, {"fail": 0, "warn": 0, "n_qc": 0})["n_qc"] += 1
        x = d["v"] / dl if dl else None
        st = "ok"
        pv = prev.get(s)
        carry = tr_("; amostra anterior {0} = {1:.4g}").format(pv[0], pv[1]['v']) if pv else ""
        if x is not None and x > blank_fail:
            st = "falha"
            flag(b, "fail", tr_("branco com {0:.4g} ({1:.1f}× LD) – contaminação{2}").format(d['v'], x, carry), s)
        elif x is not None and x > blank_warn:
            st = "aviso"
            flag(b, "warn", tr_("branco com {0:.4g} ({1:.1f}× LD){2}").format(d['v'], x, carry), s)
        res["blank"].append({"sample": s, "seq": d["seq"], "batch": b, "v": d["v"], "x_dl": x, "status": st,
                             "prev": pv[0] if pv else "", "prev_v": pv[1]["v"] if pv else None})
    # ---- duplicatas
    for s, info in reg.items():
        t = info["type"]
        if t not in HARD_LIMIT or s not in vals:
            continue
        p = info["parent"]
        if not p or p not in vals:
            res["issues"].append({"lote": batch_of(s), "nivel": "aviso", "amostra": s,
                                  "msg": tr_("{0} sem a amostra original com resultado ({1})").format(TYPE_NAMES[t].lower(), p or '—')})
            continue
        a, b = vals[p]["v"], vals[s]["v"]
        mean = (a + b) / 2.0
        hard = 100.0 * abs(a - b) / (a + b) if a + b > 0 else 0.0
        used = not (dl and mean < dup_min_x * dl)
        res["dups"].setdefault(t, {"rows": []})["rows"].append(
            {"sample": s, "parent": p, "a": a, "b": b, "hard": hard, "used": used, "batch": batch_of(s),
             "cv": math.sqrt(2.0) * abs(a - b) / (a + b) if a + b > 0 else 0.0})
    for t, d in res["dups"].items():
        used = [r for r in d["rows"] if r["used"]]
        for r in d["rows"]:
            m = (r["a"] + r["b"]) / 2.0
            r["mean"] = m
            r["rd"] = 100.0 * (r["b"] - r["a"]) / m if m > 0 else 0.0
        d.update(pair_stats([r["a"] for r in used], [r["b"] for r in used]))
        if t == "umpire" and len(used) >= 5 and d.get("bias_pct") is not None and abs(d["bias_pct"]) > bias_tol:
            res["issues"].append({"lote": tr_("(todos)"), "nivel": "aviso", "amostra": TYPE_NAMES[t],
                                  "msg": tr_("check assays: viés de {0:+.1f}% do 2º laboratório em relação ao principal (RMA {1:.3f}x) – investigar calibração/método").format(d['bias_pct'], d['rma_slope'])})
        lim = hard_limits[t]
        d["limit"] = lim
        d["n"] = len(d["rows"])
        d["n_used"] = len(used)
        if used:
            d["pct_ok"] = 100.0 * sum(r["hard"] <= lim for r in used) / len(used)
            d["cv_avg"] = 100.0 * math.sqrt(sum(r["cv"] ** 2 for r in used) / len(used))
            d["pass"] = d["pct_ok"] >= 90.0
            if not d["pass"]:
                res["issues"].append({"lote": tr_("(todos)"), "nivel": "aviso", "amostra": TYPE_NAMES[t],
                                      "msg": tr_("{0}: só {1:.0f}% dos pares com HARD ≤ {2:.0f}% (meta: 90%) – precisão abaixo do esperado").format(TYPE_NAMES[t], d['pct_ok'], lim)})
    # ---- lotes
    for b, st in res["batches"].items():
        st["status"] = "reprovado" if st["fail"] else ("atenção" if st["warn"] else "aprovado")
    n_qc = sum(res["counts"].values())
    res["insertion"] = 100.0 * n_qc / max(res["n_regular"] + n_qc, 1)
    return res


def pair_stats(a, b):
    """Estatística de pares (original × repetição/2º laboratório): viés médio (%), correlação de Pearson e
    regressão de eixo maior reduzido (RMA), que não supõe erro só em uma das análises (Sinclair e Bentzen, 1998)."""
    n = len(a)
    if n < 2:
        return {"bias_pct": None, "r": None, "rma_slope": None, "rma_int": None}
    ma, mb = sum(a) / n, sum(b) / n
    sa = math.sqrt(sum((x - ma) ** 2 for x in a) / (n - 1))
    sb = math.sqrt(sum((y - mb) ** 2 for y in b) / (n - 1))
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (n - 1)
    r = cov / (sa * sb) if sa and sb else None
    slope = (sb / sa) * (1 if (r or 0) >= 0 else -1) if sa else None
    return {"bias_pct": 100.0 * (mb - ma) / ma if ma else None, "r": r, "rma_slope": slope,
            "rma_int": mb - slope * ma if slope is not None else None}


# ----------------------------------------------------------------------
# Auditoria do banco
# ----------------------------------------------------------------------
def audit(gpkg, project_area=None, dogleg_limit=10.0):
    """Verificações de consistência do banco inteiro. Retorna [{'nivel','tabela','id','msg'}].

    project_area: geometria ogr (no CRS do projeto) para conferir se os collars e amostras estão
    dentro (com 5 km de folga). dogleg_limit: graus por 30 m entre leituras de survey."""
    out = []

    def add(level, table, ident, msg):
        out.append({"nivel": level, "tabela": table, "id": str(ident), "msg": msg})
    con = sqlite3.connect(gpkg)
    try:
        t = _tables(con)
        holes = {}
        if "collar" in t:
            seen = {}
            for h, le, az, dip in con.execute("SELECT hole_id, length, azimuth, dip FROM collar"):
                if h in seen:
                    add("erro", "collar", h, "HOLE-ID duplicado")
                seen[h] = 1
                holes[h] = le
                if le is None or le <= 0:
                    add("erro", "collar", h, tr_("comprimento do furo ausente ou zero"))
                if az is not None and not 0 <= az <= 360:
                    add("erro", "collar", h, tr_("azimute {0} fora de 0–360°").format(az))
                if dip is not None and not -90 <= dip <= 90:
                    add("erro", "collar", h, tr_("mergulho {0} fora de −90–90°").format(dip))
        data_holes = {}
        for table in ("survey", "litho", "assays"):
            if table in t:
                for (h,) in con.execute(f"SELECT DISTINCT hole_id FROM {table}"):  # nosec B608 - tabela fixa
                    data_holes.setdefault(h, set()).add(table)
        for h, tabs in data_holes.items():
            if h not in holes:
                add("erro", "/".join(sorted(tabs)), h, tr_("dados de furo sem collar cadastrado"))
        for h in holes:
            tabs = data_holes.get(h, set())
            if not tabs & {"litho", "assays"}:
                add("info", "collar", h, tr_("furo sem descrição nem análises"))
            if "survey" not in tabs:
                add("info", "survey", h, tr_("furo sem survey (usa azimute/mergulho do collar)"))
        # survey: profundidade e dogleg
        if "survey" in t:
            cur = {}
            for h, d, az, dip in con.execute("SELECT hole_id, depth, azimuth, dip FROM survey ORDER BY hole_id, depth"):
                le = holes.get(h)
                if le and d is not None and d > le + 0.5:
                    add("erro", "survey", h, tr_("leitura a {0} m além do comprimento ({1} m)").format(d, le))
                last = cur.get(h)
                if last and az is not None and dip is not None and last[1] is not None and last[2] is not None:
                    dd = d - last[0]
                    if dd > 0:
                        ang = _angle(last[1], last[2], az, dip)
                        dls = ang * 30.0 / dd
                        if dls > dogleg_limit:
                            add("aviso", "survey", h, tr_("desvio brusco de {0:.1f}° entre {1} e {2} m ({3:.1f}°/30 m) – conferir leitura").format(ang, last[0], d, dls))
                cur[h] = (d, az, dip)
        # intervalos
        for table, grp in (("litho", None), ("assays", "element")):
            if table not in t:
                continue
            sql = (f"SELECT hole_id, {grp or 'NULL'}, from_m, to_m FROM {table} "  # nosec B608 - nomes fixos
                   f"ORDER BY hole_id, {grp or 'hole_id'}, from_m")
            prev = {}
            last_to = {}
            for h, g, a, b in con.execute(sql):
                if a is None or b is None:
                    add("erro", table, h, tr_("intervalo sem de/até"))
                    continue
                if b <= a:
                    add("erro", table, h, f"intervalo invertido {a}–{b}")
                le = holes.get(h)
                if le and b > le + 0.5:
                    add("erro", table, h, tr_("intervalo {0}–{1} passa do comprimento ({2} m)").format(a, b, le))
                k = (h, g)
                if k in prev:
                    pa, pb = prev[k]
                    if a < pb - 1e-6:
                        add("erro", table, h, tr_("sobreposição {0}–{1} × {2}–{3}").format(pa, pb, a, b) + (f" ({g})" if g else ""))
                    elif table == "litho" and a > pb + 0.01:
                        add("aviso", table, h, tr_("lacuna de {0} a {1} m sem descrição").format(pb, a))
                prev[k] = (a, b)
                last_to[h] = max(last_to.get(h, 0), b)
            if table == "litho":
                for h, b in last_to.items():
                    le = holes.get(h)
                    if le and b < le - 0.5:
                        add("info", "litho", h, tr_("descrição termina em {0} m (furo com {1} m)").format(b, le))
        if "assays" in t:
            for h, s, e, g in con.execute("SELECT hole_id, sample_id, element, grade FROM assays WHERE grade < 0 AND upper(element) NOT IN ('LOI', 'PPC', 'PF')"):
                add("erro", "assays", h, tr_("teor negativo em {0} ({1} = {2})").format(s, e, g))
            units = {}
            for e, u in con.execute("SELECT element, units FROM assays WHERE element IS NOT NULL"):
                units.setdefault(str(e).lower(), set()).add(norm_unit(u))
            for e, us in units.items():
                if len(us) > 1:
                    add("aviso", "assays", e, tr_("elemento com mais de uma unidade: {0}").format(', '.join(sorted(x or '—' for x in us))))
            dup = con.execute("SELECT sample_id, element, count(*) FROM assays WHERE sample_id IS NOT NULL "
                              "GROUP BY sample_id, element HAVING count(*) > 1 LIMIT 200").fetchall()
            for s, e, n in dup:
                add("aviso", "assays", s, tr_("amostra com {0} resultados de {1} (reanálise? confirme qual vale)").format(n, e))
        # geoquímica
        if "geochem_samples" in t and "lab_results" in t:
            camp = {r[0] for r in con.execute("SELECT sample_id FROM geochem_samples")}
            lab = {r[0] for r in con.execute("SELECT sample_id FROM lab_results")}
            qc = set()
            if "qc_samples" in t:
                qc = {r[0] for r in con.execute("SELECT sample_id FROM qc_samples")}
            trench = set()
            if "trench_intervals" in t:
                trench = {r[0] for r in con.execute("SELECT sample_id FROM trench_intervals WHERE sample_id IS NOT NULL")}
            drill = set()
            if "assays" in t:
                drill = {r[0] for r in con.execute("SELECT DISTINCT sample_id FROM assays WHERE sample_id IS NOT NULL")}
            def many(level, table, ids, msg):
                ids = sorted(str(i) for i in ids)
                if len(ids) > 15:
                    add(level, table, tr_("{0} amostras").format(len(ids)), f"{msg} (ex.: {', '.join(ids[:5])}…)")
                else:
                    for i in ids:
                        add(level, table, i, msg)
            many("info", "geochem_samples", camp - lab, tr_("amostra de campo ainda sem resultado de laboratório"))
            many("aviso", "lab_results", lab - camp - qc - trench - drill,
                 tr_("resultado sem amostra cadastrada (campo, trincheira, furo ou controle)"))
            cols = _cols(con, "geochem_samples")
            if "standard_id" in cols:
                for s, q in con.execute("SELECT sample_id, qc_type FROM geochem_samples WHERE qc_type IS NOT NULL "
                                        "AND (standard_id IS NULL OR standard_id = '')"):
                    if canon_type(q) == "crm":
                        add("aviso", "geochem_samples", s, tr_("padrão (CRM) sem o código do padrão"))
            for s, q in con.execute("SELECT sample_id, qc_type FROM geochem_samples WHERE qc_type IS NOT NULL "
                                    "AND (parent_id IS NULL OR parent_id = '')"):
                if canon_type(q) in HARD_LIMIT:
                    add("aviso", "geochem_samples", s, tr_("duplicata sem a amostra original"))
            for col in [c for c in _cols(con, "lab_results") if c not in ("fid", "sample_id", "lab", "certificate")]:
                if not re.match(r"^[A-Za-z][A-Za-z0-9_]*$", col) or col.split("_")[0].upper() in ("LOI", "PPC", "PF"):
                    continue
                n = con.execute(f'SELECT count(*) FROM lab_results WHERE "{col}" < 0').fetchone()[0]  # nosec B608 - coluna validada
                if n:
                    add("erro", "lab_results", col, tr_("{0} valor(es) negativo(s)").format(n))
        if "qc_samples" in t and "qc_standards" in t:
            known = {r[0] for r in con.execute("SELECT DISTINCT standard_id FROM qc_standards")}
            for s, sd in con.execute("SELECT sample_id, standard_id FROM qc_samples WHERE standard_id IS NOT NULL "
                                     "AND standard_id <> ''"):
                if sd not in known:
                    add("aviso", "qc_samples", s, tr_("padrão {0} não está na biblioteca de padrões").format(sd))
        if "trench_intervals" in t and "trenches" in t:
            lens = {r[0]: r[1] for r in con.execute("SELECT trench_id, length_m FROM trenches")}
            prev = {}
            for tr, a, b in con.execute("SELECT trench_id, from_m, to_m FROM trench_intervals ORDER BY trench_id, from_m"):
                if a is None or b is None or b <= a:
                    add("erro", "trench_intervals", tr, tr_("intervalo inválido {0}–{1}").format(a, b))
                    continue
                if tr not in lens:
                    add("erro", "trench_intervals", tr, tr_("intervalo de trincheira não cadastrada"))
                elif lens[tr] and b > lens[tr] + 0.5:
                    add("erro", "trench_intervals", tr, tr_("intervalo {0}–{1} passa do comprimento ({2} m)").format(a, b, lens[tr]))
                if tr in prev and a < prev[tr] - 1e-6:
                    add("erro", "trench_intervals", tr, tr_("sobreposição em {0} m").format(a))
                prev[tr] = b
    finally:
        con.close()
    if project_area is not None:
        out += _outside(gpkg, project_area)
    order = {"erro": 0, "aviso": 1, "info": 2}
    out.sort(key=lambda r: (order[r["nivel"]], r["tabela"], r["id"]))
    return out


def _outside(gpkg, area, margin=5000.0):
    out = []
    zone = area.Buffer(margin)
    ds = ogr.Open(gpkg)
    for table, idf in (("collar", "hole_id"), ("geochem_samples", "sample_id"), ("map_points", "point_id")):
        lyr = ds.GetLayerByName(table)
        if lyr is None or lyr.GetGeomType() == ogr.wkbNone:
            continue
        for f in lyr:
            g = f.GetGeometryRef()
            if g is None:
                out.append({"nivel": "erro", "tabela": table, "id": str(f.GetField(idf)), "msg": tr_("sem coordenadas")})
            elif not g.Within(zone):
                d = g.Distance(area)
                out.append({"nivel": "aviso", "tabela": table, "id": str(f.GetField(idf)),
                            "msg": tr_("a {0:.1f} km da área do projeto – conferir datum/zona e coordenadas").format(d / 1000)})
    ds = None
    return out


def _angle(az1, dip1, az2, dip2):
    def vec(az, dip):
        a, d = math.radians(az), math.radians(dip)
        return (math.cos(d) * math.sin(a), math.cos(d) * math.cos(a), math.sin(d))
    v1, v2 = vec(az1, dip1), vec(az2, dip2)
    c = max(-1.0, min(1.0, sum(x * y for x, y in zip(v1, v2))))
    return math.degrees(math.acos(c))


def project_area(gpkg):
    ds = ogr.Open(gpkg)
    lyr = ds.GetLayerByName("project_area")
    g = None
    if lyr is not None:
        for f in lyr:
            if f.GetGeometryRef() is not None:
                gg = f.GetGeometryRef().Clone()
                g = gg if g is None else g.Union(gg)
    ds = None
    return g


# ----------------------------------------------------------------------
# Planejamento da amostragem
# ----------------------------------------------------------------------
def sampling_plan(prefix, start, n_regular, digits=5, crm_every=20, blank_every=20, dup_every=20,
                  dup_type="field_dup", crms=(), randomize=False, seed=1, first_blank=True):
    """Sequência de numeração com os controles já nas posições. Cada bloco de `crm_every` amostras
    recebe um padrão; idem branco e duplicata. Com randomize, a posição dentro do bloco varia (o
    laboratório não consegue prever onde estão os controles). Padrões alternam na ordem de `crms`."""
    rnd = random.Random(seed)  # nosec B311 - só sorteia posições de controle no lote, sem uso criptográfico
    rows = []
    num = int(start)
    regular_done = 0
    crm_i = 0
    last_regular = None

    def nid():
        nonlocal num
        s = f"{prefix}{num:0{int(digits)}d}"
        num += 1
        return s

    def slot(every, offset):
        return rnd.randint(2, max(every, 3)) if randomize else offset

    if first_blank and blank_every:
        rows.append({"sample_id": nid(), "qc_type": "blank", "parent_id": "", "standard_id": ""})
    block = max(crm_every or 0, blank_every or 0, dup_every or 0, 1)
    pos = {"crm": slot(crm_every, crm_every), "blank": slot(blank_every, max(blank_every // 2, 1)),
           "dup": slot(dup_every, max(dup_every // 4, 1))}
    k = 0
    while regular_done < n_regular:
        k += 1
        placed = False
        if crm_every and k % crm_every == pos["crm"] % crm_every:
            sd = crms[crm_i % len(crms)] if crms else ""
            crm_i += 1
            rows.append({"sample_id": nid(), "qc_type": "crm", "parent_id": "", "standard_id": sd})
            placed = True
        if not placed and blank_every and k % blank_every == pos["blank"] % blank_every:
            rows.append({"sample_id": nid(), "qc_type": "blank", "parent_id": "", "standard_id": ""})
            placed = True
        if not placed and dup_every and last_regular and k % dup_every == pos["dup"] % dup_every:
            rows.append({"sample_id": nid(), "qc_type": dup_type, "parent_id": last_regular, "standard_id": ""})
            placed = True
        if not placed:
            sid = nid()
            rows.append({"sample_id": sid, "qc_type": "", "parent_id": "", "standard_id": ""})
            last_regular = sid
            regular_done += 1
        if randomize and k % block == 0:
            pos = {"crm": slot(crm_every, crm_every), "blank": slot(blank_every, blank_every // 2),
                   "dup": slot(dup_every, dup_every // 4)}
    for i, r in enumerate(rows, 1):
        r["seq"] = i
    return rows


def save_plan(gpkg, rows, batch="", source="plano"):
    """Grava os controles do plano em qc_samples (as amostras normais não entram)."""
    ds = ogr.Open(gpkg, 1)
    lyr = ds.GetLayerByName("qc_samples")
    have = {f.GetField("sample_id") for f in lyr}
    n = 0
    lyr.StartTransaction()
    for r in rows:
        if not r["qc_type"] or r["sample_id"] in have:
            continue
        f = ogr.Feature(lyr.GetLayerDefn())
        for k in ("sample_id", "qc_type", "parent_id", "standard_id"):
            if r.get(k):
                f.SetField(k, r[k])
        f.SetField("seq", int(r["seq"]))
        f.SetField("batch", batch)
        f.SetField("source", source)
        lyr.CreateFeature(f)
        n += 1
    lyr.CommitTransaction()
    ds = None
    return n


def import_table(gpkg, table, headers, data):
    """Importa qc_samples ou qc_standards de uma planilha (cabeçalhos em PT ou EN)."""
    from . import io_tables
    wanted = {"qc_samples": ["sample_id", "qc_type", "parent_id", "standard_id", "batch", "source", "descr"],
              "qc_standards": ["standard_id", "element", "value", "sd", "units", "provider", "method"]}[table]
    io_tables.ALIASES.setdefault("standard_id", [])
    for a in ("padrao", "crm", "standard", "std", "id_padrao"):
        if a not in io_tables.ALIASES["standard_id"]:
            io_tables.ALIASES["standard_id"].append(a)
    for k, al in (("value", ["valor", "valor_certificado", "certified", "certified_value", "expected", "media"]),
                  ("sd", ["dp", "desvio", "desvio_padrao", "std_dev", "stdev", "1sd"]),
                  ("qc_type", ["tipo", "controle", "qc", "type"]), ("parent_id", ["original", "parent"]),
                  ("provider", ["fornecedor", "fabricante"]), ("method", ["metodo"]),
                  ("source", ["origem"])):
        io_tables.ALIASES.setdefault(k, [])
        for a in al:
            if a not in io_tables.ALIASES[k]:
                io_tables.ALIASES[k].append(a)
    mapping = io_tables.map_headers(headers, wanted)
    req = {"qc_samples": ["sample_id", "qc_type"], "qc_standards": ["standard_id", "element", "value", "sd"]}[table]
    miss = [r for r in req if r not in mapping.values()]
    if miss:
        raise ValueError(tr_("colunas obrigatórias não encontradas: ") + ", ".join(miss))
    ds = ogr.Open(gpkg, 1)
    lyr = ds.GetLayerByName(table)
    n, bad = 0, []
    lyr.StartTransaction()
    for i, r in enumerate(data, 2):
        row = {mapping[h]: v for h, v in r.items() if h in mapping}
        f = ogr.Feature(lyr.GetLayerDefn())
        ok = True
        for k, v in row.items():
            if v in (None, ""):
                continue
            if k in ("value", "sd"):
                try:
                    v = to_float(v)
                except ValueError:
                    bad.append(tr_("linha {0}: {1} não numérico ({2})").format(i, k, v))
                    ok = False
                    break
                if v is None:
                    continue
                f.SetField(k, float(v))
            elif k == "qc_type":
                ct = canon_type(v)
                if not ct:
                    bad.append(tr_("linha {0}: tipo de controle não reconhecido ({1})").format(i, v))
                    ok = False
                    break
                f.SetField(k, ct)
            elif k == "units":
                f.SetField(k, norm_unit(v))
            else:
                f.SetField(k, str(v).strip())
        if ok and table == "qc_standards" and not (row.get("sd") and row.get("value")):
            bad.append(tr_("linha {0}: valor e desvio-padrão são obrigatórios").format(i))
            ok = False
        if ok:
            lyr.CreateFeature(f)
            n += 1
    lyr.CommitTransaction()
    ds = None
    return n, bad
