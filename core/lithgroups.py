# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Grupos litológicos: junta as litologias descritas (códigos ou nomes, ex.: SAP, BIF, IFR, xisto, QTZ) em
poucos grupos para as seções, o 3D e as legendas. A sugestão usa palavras-chave e códigos usuais; o usuário
confere e ajusta. Fica gravado na tabela `lith_groups` (litologia → grupo, cor do grupo) do banco do projeto."""
from .i18n import tr_
import re
import sqlite3
import unicodedata

TABLE = "lith_groups"

# (grupo, cor, padrões – palavras ou códigos; regex aplicada ao texto normalizado, sem acento)
GROUPS = [
    ("Cobertura / solo / laterita", "#c8a46e",
     r"\b(solo|soil|top ?soil|cob|cober|aluv|aluvi|coluv|eluv|canga|later|ferricret|duricrust|cgl? ?solo|ovb|"
     r"overburden|tp|tsl|cap)\w*"),
    ("Saprolito / rocha alterada", "#e3c27a",
     r"\b(sap|sapro|saprol|saprock|sprk|sprd|spr|argila|clay|alter(ad|ed)o?|weath|intemperi|oxid|ox|trans|moxd|soft)\w*"),
    ("Formação ferrífera / itabirito", "#8b1a1a",
     r"\b(bif|if|ifr|ifc|ifd|itab|itabir|hemat|hem|magnet|mag(netit)?|jaspil|ferr(ifer)?|banded iron|fe ?form|"
     r"iron ?form|goethit|limonit|hab|hcm)\w*|\b(hc|hf|hm|ic|hmt)\b"),
    ("Quartzito / arenito", "#f2e6b3",
     r"\b(qzt|qtzt|qtz?ite|quartzit|arenit|sandst|meta-?arenit|metarenit|psammit|ss)\w*"),
    ("Xisto / filito / metapelito", "#7fa36b",
     r"\b(xist|xis|schist|sch|sx|fil|filit|phyll|phy|ardos|slate|metapel|pelit|metassilt|siltit|argilit|mudst|"
     r"metassed|sericit|clorit|chl|ser)\w*"),
    ("Grafita / rocha carbonosa", "#3c3c3c", r"\b(graf|graph|gph|carbon(os|ac)|negro|black shale)\w*"),
    ("Carbonato / mármore / dolomito", "#8fc1e3",
     r"\b(dol|dolom|marm|marbl|calc(ari|ita)?|limest|carbonat|calcissilic|cs)\w*"),
    ("Máfica / ultramáfica", "#2f6b46",
     r"\b(maf|basal|bslt|bas|gab|gabr|diab|dolerit|anf|anfib|amphib|metabas|ultramaf|um|komat|peridot|dunit|"
     r"pirox|serpent|talc|esteatit|tlc|srp|greenston|xisto verde|amp|amph|anfbl|prd|prdt|perid|pxt|pxn|hbl|hbd|"
     r"horbl|hornbl|pirox|websterit|norit|troctolit)\w*|\b(px|ub|bsl|db|gb)\b"),
    ("Granitoide / gnaisse / migmatito", "#e6a1a1",
     r"\b(gran|grt|granit|granod|tonal|tonalit|ttg|gnais|gneiss|gn|migmat|ortogn|sienit|syenit|monzon|"
     r"porf|porph|felsic|felsit|riolit|rhyol|dacit|qfp|granul|enderbit|charnock|charnoc)\w*|\b(gra|gr|gnr|ton|tnl|"
     r"grd|mgt|mig|ogn)\b"),
    ("Pegmatito / aplito", "#f07ac0", r"\b(peg|pegm|pegmat|aplit|apl)\w*"),
    ("Veio / quartzo / brecha", "#ffffff",
     r"\b(qv|vq|veio|vein|veinlet|qtz|quartzo|quartz|brech|bx|bxa|stockwork|silic|silica)\w*"),
    ("Zona mineralizada / sulfeto", "#d7191c",
     r"\b(sulf|sulph|sulfet|pirit|pirrot|calcop|minz|mineraliz)\w*|\b(py|po|cpy|ms|mnz|min)\b"),
    ("Intrusiva / dique", "#555577", r"\b(dique|dike|dyke|sill|intrus|lamprof|lamproph)\w*"),
]
NO_GROUP = "Sem grupo"
NO_GROUP_RGB = "#9a9a9a"


def norm(text):
    t = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[_/;,()\[\]]+", " ", t).strip()


def suggest(rock):
    """Grupo sugerido para uma litologia (código ou nome)."""
    n = norm(rock)
    if not n:
        return NO_GROUP
    for name, _rgb, pat in GROUPS:
        if re.search(pat, n):
            return name
    return NO_GROUP


def color_of(group, mapping_colors=None):
    if mapping_colors and group in mapping_colors:
        return mapping_colors[group]
    for name, rgb, _p in GROUPS:
        if name == group:
            return rgb
    return NO_GROUP_RGB


def ensure(con):
    con.execute(f'CREATE TABLE IF NOT EXISTS "{TABLE}" (rock TEXT PRIMARY KEY, grp TEXT, color TEXT)')


def rocks(gpkg):
    """[(litologia, metros, nº de intervalos)] do banco, mais descritas primeiro."""
    con = sqlite3.connect(gpkg)
    try:
        rows = con.execute(
            "SELECT COALESCE(NULLIF(TRIM(primary_rock), ''), NULLIF(TRIM(unit), '')) AS r, "
            "SUM(COALESCE(to_m, 0) - COALESCE(from_m, 0)), COUNT(*) FROM litho GROUP BY r "
            "HAVING r IS NOT NULL ORDER BY 2 DESC").fetchall()
    except sqlite3.Error:
        rows = []
    finally:
        con.close()
    return [(r, round(m or 0, 1), n) for r, m, n in rows]


def load(gpkg):
    """{litologia: (grupo, cor)} gravado no banco (vazio se ainda não foi definido)."""
    con = sqlite3.connect(gpkg)
    try:
        ensure(con)
        return {r: (g or NO_GROUP, c or color_of(g)) for r, g, c in con.execute(f'SELECT rock, grp, color FROM "{TABLE}"')}  # nosec B608 – nome fixo
    finally:
        con.close()


def save(gpkg, mapping):
    """mapping: {litologia: (grupo, cor)} – substitui a tabela inteira."""
    con = sqlite3.connect(gpkg)
    try:
        ensure(con)
        con.execute(f'DELETE FROM "{TABLE}"')  # nosec B608 - nome de tabela interno
        con.executemany(f'INSERT INTO "{TABLE}" (rock, grp, color) VALUES (?, ?, ?)',  # nosec B608
                        [(r, g, c) for r, (g, c) in mapping.items()])
        con.commit()
    finally:
        con.close()


def suggested_mapping(gpkg):
    """Grupo sugerido para cada litologia do banco, respeitando o que já foi gravado."""
    saved = load(gpkg)
    out = {}
    for r, _m, _n in rocks(gpkg):
        if r in saved:
            out[r] = saved[r]
        else:
            g = suggest(r)
            out[r] = (g, color_of(g))
    return out


def group_of(mapping, rock):
    """(grupo, cor) da litologia; sem mapeamento gravado, usa a sugestão."""
    rock = (rock or "").strip()
    if rock in mapping:
        return mapping[rock]
    g = suggest(rock)
    return g, color_of(g)


def has_groups(gpkg):
    try:
        return bool(load(gpkg))
    except sqlite3.Error:
        return False


# ----------------------------------------------------------------------
# Funções de agrupamento
# ----------------------------------------------------------------------
GROUP_FIELDS = [("group", "Grupo litológico"), ("primary_rock", "Litologia (rocha)"), ("unit", "Unidade geológica"),
                ("alteration", "Alteração"), ("mineralization_style", "Mineralização")]
GROUPED_TABLE = "litho_grouped"


def apply_keyword(mapping, keyword, group, color=None):
    """Regra por palavra-chave: todas as litologias cujo nome contém `keyword` (sem acento, sem caixa) vão para
    `group`. Devolve (novo mapping, nº de litologias alteradas)."""
    k = norm(keyword)
    if not k:
        return dict(mapping), 0
    out, n = dict(mapping), 0
    for r, (g, c) in mapping.items():
        if k in norm(r) and g != group:
            out[r] = (group, color or color_of(group))
            n += 1
    return out, n


def _key(row, field, mapping):
    rock, unit, alt, mine = row
    if field == "group":
        return group_of(mapping, rock or unit)[0] if (rock or unit) else NO_GROUP
    v = {"primary_rock": rock, "unit": unit, "alteration": alt, "mineralization_style": mine}[field]
    return (v or "").strip() or tr_("(sem informação)")


def group_intervals(gpkg, field="group", min_len=0.0, mapping=None, gap_tol=0.05):
    """Junta intervalos contíguos do mesmo valor (grupo, rocha, unidade, alteração ou mineralização) e,
    com min_len > 0, absorve os intervalos mais curtos que min_len no vizinho mais espesso (iterativo, do mais
    fino para o mais grosso) – a "composição litológica" usual antes da modelagem.

    Retorna [{hole_id, from_m, to_m, valor, litologias, n_interv}] e o nº de intervalos originais."""
    mapping = load(gpkg) if mapping is None else mapping
    con = sqlite3.connect(gpkg)
    try:
        raw = con.execute("SELECT hole_id, from_m, to_m, primary_rock, unit, alteration, mineralization_style "
                          "FROM litho WHERE from_m IS NOT NULL AND to_m IS NOT NULL AND to_m > from_m "
                          "ORDER BY hole_id, from_m").fetchall()
    finally:
        con.close()
    holes = {}
    for h, a, b, *rest in raw:
        holes.setdefault(h, []).append({"a": float(a), "b": float(b), "v": _key(rest, field, mapping),
                                        "rocks": {(rest[0] or rest[1] or "").strip()} - {""}, "n": 1})

    def merge(iv):
        out = []
        for x in iv:
            if out and out[-1]["v"] == x["v"] and abs(out[-1]["b"] - x["a"]) <= gap_tol:
                y = out[-1]
                y["b"], y["rocks"], y["n"] = x["b"], y["rocks"] | x["rocks"], y["n"] + x["n"]
            else:
                out.append(dict(x, rocks=set(x["rocks"])))
        return out

    rows = []
    for h, iv in holes.items():
        iv = merge(iv)
        while min_len > 0 and len(iv) > 1:
            cand = [i for i in range(len(iv)) if not iv[i].get("_keep")]
            if not cand:
                break
            k = min(cand, key=lambda i: iv[i]["b"] - iv[i]["a"])
            if iv[k]["b"] - iv[k]["a"] >= min_len:
                break
            nb = [j for j in (k - 1, k + 1) if 0 <= j < len(iv) and abs(
                (iv[j]["b"] if j < k else iv[j]["a"]) - (iv[k]["a"] if j < k else iv[k]["b"])) <= gap_tol]
            if not nb:          # isolado por lacuna de amostragem: fica como está
                iv[k]["_keep"] = True
                continue
            j = max(nb, key=lambda j: iv[j]["b"] - iv[j]["a"])
            t, s = iv[j], iv[k]
            t["a"], t["b"] = min(t["a"], s["a"]), max(t["b"], s["b"])
            t["rocks"] |= s["rocks"]
            t["n"] += s["n"]
            del iv[k]
            iv = merge(iv)
        for x in iv:
            rows.append({"hole_id": h, "from_m": round(x["a"], 3), "to_m": round(x["b"], 3), "valor": x["v"],
                         "litologias": ", ".join(sorted(x["rocks"]))[:250], "n_interv": x["n"]})
    return rows, len(raw)


def write_grouped(gpkg, rows, field="group", min_len=0.0):
    """Grava a tabela `litho_grouped` (sem geometria, registrada no GeoPackage: abre em qualquer SIG ou software de modelagem)."""
    from osgeo import ogr
    ds = ogr.Open(gpkg, 1)
    if ds.GetLayerByName(GROUPED_TABLE) is not None:
        ds.DeleteLayer(GROUPED_TABLE)
    lyr = ds.CreateLayer(GROUPED_TABLE, None, ogr.wkbNone)
    for n, t in (("hole_id", ogr.OFTString), ("from_m", ogr.OFTReal), ("to_m", ogr.OFTReal), ("valor", ogr.OFTString),
                 ("campo", ogr.OFTString), ("litologias", ogr.OFTString), ("n_interv", ogr.OFTInteger),
                 ("min_len_m", ogr.OFTReal)):
        lyr.CreateField(ogr.FieldDefn(n, t))
    lyr.StartTransaction()
    for r in rows:
        f = ogr.Feature(lyr.GetLayerDefn())
        for k, v in r.items():
            f.SetField(k, v)
        f.SetField("campo", field)
        f.SetField("min_len_m", float(min_len or 0))
        lyr.CreateFeature(f)
    lyr.CommitTransaction()
    ds = None


def export_grouped_csv(path, rows):
    import csv
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["HOLE_ID", "FROM", "TO", "GRUPO", "LITOLOGIAS", "N_INTERVALOS"])
        for r in rows:
            w.writerow([r["hole_id"], str(r["from_m"]).replace(".", ","), str(r["to_m"]).replace(".", ","),
                        r["valor"], r["litologias"], r["n_interv"]])
