# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exportação do banco de sondagem validado para modelagem geológica 3D (Leapfrog, Datamine, Micromine…).

Antes de exportar roda a auditoria do banco (core/qaqc.audit). Furos com **erro** podem ficar de fora
(padrão) – o relatório diz quais e por quê. Os arquivos saem em CSV, um por tabela, com os nomes de
coluna que cada software reconhece sozinho na importação:

| tabela | Leapfrog Geo | Datamine (Studio RM/EM) | genérico |
|---|---|---|---|
| collar | HOLEID, EAST, NORTH, RL, MAX_DEPTH | BHID, XCOLLAR, YCOLLAR, ZCOLLAR, ENDDEPTH | HOLE_ID, X, Y, Z, LENGTH |
| survey | HOLEID, DEPTH, AZIMUTH, DIP | BHID, AT, BRG, DIP | HOLE_ID, DEPTH, AZIMUTH, DIP |
| intervalos | HOLEID, FROM, TO, … | BHID, FROM, TO, … | HOLE_ID, FROM, TO, … |

Convenções:
- **mergulho:** no banco do DHARMA a inclinação abaixo da horizontal é |dip| (−60 e 60 são o mesmo furo
  descendente). Leapfrog e genérico recebem **negativo para baixo** (−90 = vertical descendente); Datamine
  recebe **positivo para baixo** (90 = vertical), a convenção do processo HOLES3D;
- furo sem survey recebe uma linha na profundidade 0 com o azimute/mergulho do collar;
- assays em formato largo (uma coluna por elemento, nome ELEMENTO_UNIDADE); amostras de controle
  (padrões, brancos, duplicatas) não entram – estão em qc_samples;
- valor ausente = célula vazia (ou o valor escolhido, ex.: −99 para o Datamine);
- coordenadas no CRS do projeto (o EPSG vai no LEIA-ME e no nome da pasta)."""
from .i18n import tr_
import csv
import datetime
import math
import os
import sqlite3

TARGETS = {
    "leapfrog": {"label": "Leapfrog Geo", "hole": "HOLEID",
                 "collar": ["HOLEID", "EAST", "NORTH", "RL", "MAX_DEPTH", "HOLE_TYPE"],
                 "survey": ["HOLEID", "DEPTH", "AZIMUTH", "DIP"], "from": "FROM", "to": "TO", "dip_down": -1,
                 "files": {"collar": "collar.csv", "survey": "survey.csv", "assay": "assay.csv",
                           "litho": "lithology.csv", "grouped": "lithology_grouped.csv"}},
    "datamine": {"label": "Datamine", "hole": "BHID",
                 "collar": ["BHID", "XCOLLAR", "YCOLLAR", "ZCOLLAR", "ENDDEPTH", "HOLETYPE"],
                 "survey": ["BHID", "AT", "BRG", "DIP"], "from": "FROM", "to": "TO", "dip_down": 1,
                 "files": {"collar": "dm_collars.csv", "survey": "dm_surveys.csv", "assay": "dm_assays.csv",
                           "litho": "dm_geology.csv", "grouped": "dm_geology_grouped.csv"}},
    "generic": {"label": "Genérico (Micromine, Vulcan, GEMS…)", "hole": "HOLE_ID",
                "collar": ["HOLE_ID", "X", "Y", "Z", "LENGTH", "HOLE_TYPE"],
                "survey": ["HOLE_ID", "DEPTH", "AZIMUTH", "DIP"], "from": "FROM", "to": "TO", "dip_down": -1,
                "files": {"collar": "collar.csv", "survey": "survey.csv", "assay": "assay.csv",
                          "litho": "litho.csv", "grouped": "litho_grouped.csv"}},
}
LITHO_COLS = [("primary_rock", "LITH"), ("unit", "UNIT"), ("alteration", "ALT"),
              ("mineralization_style", "MIN"), ("mag_sus", "MAGSUS"), ("descr", "DESCR")]


def _tables(con):
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _dip(d, sign):
    if d is None:
        return None
    return sign * abs(float(d))


def _col_name(el, unit):
    u = (unit or "").strip().replace("%", "pct").replace("/", "").replace(" ", "")
    return f"{el}_{u}" if u else el


def _fmt(v, missing=""):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return missing
    if isinstance(v, float):
        return f"{v:.6g}" if abs(v) < 1e6 else f"{v:.3f}"
    return str(v)


def export(gpkg, out_dir, target="leapfrog", exclude_errors=True, missing="", elements=None, epsg=None,
           with_grouped=True, say=None):
    """Grava os CSV + validacao.csv + LEIA-ME.txt em out_dir. Devolve um resumo."""
    from . import qaqc as Q
    from . import lithgroups as LG
    say = say or (lambda *_: None)
    T = TARGETS[target]
    os.makedirs(out_dir, exist_ok=True)
    say(tr_("Auditando o banco…"))
    issues = Q.audit(gpkg, Q.project_area(gpkg))
    bad = {}
    for it in issues:
        if it["nivel"] == "erro" and it["tabela"] in ("collar", "survey", "litho", "assays"):
            bad.setdefault(it["id"], []).append(f"{it['tabela']}: {it['msg']}")
    con = sqlite3.connect(gpkg)
    try:
        t = _tables(con)
        collars = con.execute("SELECT hole_id, x, y, z, length, azimuth, dip, hole_type FROM collar "
                              "ORDER BY hole_id").fetchall() if "collar" in t else []
        all_holes = [c[0] for c in collars]
        skip = set(bad) & set(all_holes) if exclude_errors else set()
        # collars sem coordenada não servem para modelagem
        for c in collars:
            if c[1] is None or c[2] is None or c[3] is None:
                skip.add(c[0])
                bad.setdefault(c[0], []).append(tr_("collar: sem X, Y ou Z"))
        keep = [c for c in collars if c[0] not in skip]
        kept = {c[0] for c in keep}
        files, counts = {}, {}

        def w(kind, header, rows):
            path = os.path.join(out_dir, T["files"][kind])
            with open(path, "w", newline="", encoding="utf-8") as fh:
                cw = csv.writer(fh)
                cw.writerow(header)
                n = 0
                for r in rows:
                    cw.writerow([_fmt(v, missing) for v in r])
                    n += 1
            files[kind], counts[kind] = path, n

        say("Collar…")
        w("collar", T["collar"], [(h, x, y, z, ln, ht or "") for h, x, y, z, ln, _a, _d, ht in keep])
        say("Survey…")
        surv = {}
        if "survey" in t:
            for h, d, az, dp in con.execute("SELECT hole_id, depth, azimuth, dip FROM survey ORDER BY hole_id, depth"):
                if h in kept and d is not None:
                    surv.setdefault(h, []).append((d, az, dp))
        srows = []
        for h, _x, _y, _z, _ln, az, dp, _ht in keep:
            st = surv.get(h) or []
            if not st or st[0][0] > 0:
                st = [(0.0, az if az is not None else 0.0, dp if dp is not None else -90.0)] + st
            for d, a, i in st:
                srows.append((h, d, a, _dip(i, T["dip_down"])))
        w("survey", T["survey"], srows)
        say("Assays…")
        els = []
        if "assays" in t:
            els = [(e, u) for e, u in con.execute(
                "SELECT element, MAX(units) FROM assays WHERE element IS NOT NULL GROUP BY element ORDER BY element")]
            if elements:
                els = [x for x in els if x[0] in elements]
        if els:
            idx = {e: i for i, (e, _u) in enumerate(els)}
            rows = {}
            for h, s, a, b, e, g in con.execute("SELECT hole_id, sample_id, from_m, to_m, element, grade FROM assays "
                                                "ORDER BY hole_id, from_m"):
                if h not in kept or e not in idx or a is None or b is None:
                    continue
                k = (h, round(a, 3), round(b, 3))
                r = rows.setdefault(k, [h, a, b, s or ""] + [None] * len(els))
                if g is not None:
                    r[4 + idx[e]] = g
            w("assay", [T["hole"], T["from"], T["to"], "SAMPLE"] + [_col_name(e, u) for e, u in els],
              sorted(rows.values(), key=lambda r: (r[0], r[1])))
        say("Litologia…")
        if "litho" in t:
            mp = LG.load(gpkg)
            lrows = []
            sql = ("SELECT hole_id, from_m, to_m, " + ", ".join(c for c, _ in LITHO_COLS)  # nosec B608
                   + " FROM litho ORDER BY hole_id, from_m")                                # colunas fixas
            for row in con.execute(sql):
                h, a, b, *vals = row
                if h not in kept or a is None or b is None:
                    continue
                grp = LG.group_of(mp, vals[0] or vals[1])[0] if (vals[0] or vals[1]) else ""
                lrows.append([h, a, b] + vals[:1] + [grp] + vals[1:])
            w("litho", [T["hole"], T["from"], T["to"], "LITH", "LITH_GROUP"] + [n for _c, n in LITHO_COLS[1:]], lrows)
            if with_grouped and LG.GROUPED_TABLE in t:
                g = [(h, a, b, v, n) for h, a, b, v, n in con.execute(
                    f"SELECT hole_id, from_m, to_m, valor, n_interv FROM {LG.GROUPED_TABLE} ORDER BY hole_id, from_m")  # nosec B608
                    if h in kept]
                if g:
                    w("grouped", [T["hole"], T["from"], T["to"], "GROUP", "N_INTERVALS"], g)
    finally:
        con.close()
    # relatório de validação
    vpath = os.path.join(out_dir, "validacao.csv")
    with open(vpath, "w", newline="", encoding="utf-8-sig") as fh:
        cw = csv.writer(fh, delimiter=";")
        cw.writerow(["nivel", "tabela", tr_("furo/id"), "mensagem", "exportado"])
        for it in issues:
            cw.writerow([it["nivel"], it["tabela"], it["id"], it["msg"],
                         "não" if it["id"] in skip else ("sim" if it["id"] in kept else "")])
    n_err = sum(1 for i in issues if i["nivel"] == "erro")
    n_warn = sum(1 for i in issues if i["nivel"] == "aviso")
    summary = {"target": T["label"], "out_dir": out_dir, "files": files, "counts": counts,
               "holes_total": len(all_holes), "holes_exported": len(kept), "skipped": sorted(skip),
               "reasons": {h: bad.get(h, []) for h in sorted(skip)}, "errors": n_err, "warnings": n_warn,
               "elements": [_col_name(e, u) for e, u in els], "validation": vpath}
    _readme(out_dir, summary, epsg, T, missing)
    return summary


def _readme(out_dir, s, epsg, T, missing):
    dip = (tr_("negativo para baixo (−90 = vertical descendente)") if T["dip_down"] < 0
           else tr_("positivo para baixo (90 = vertical descendente, convenção HOLES3D)"))
    lines = [
        tr_("DHARMA – exportação para {0}").format(s['target']),
        tr_("Gerado em {0:%d/%m/%Y %H:%M}").format(datetime.datetime.now()),
        "",
        tr_("Sistema de coordenadas: EPSG:{0}").format(epsg) if epsg else tr_("Sistema de coordenadas: o do projeto DHARMA"),
        tr_("Mergulho no survey: {0}").format(dip),
        tr_("Valor ausente: {0}").format('célula vazia' if missing == '' else missing),
        "",
        tr_("Furos no banco: {0} · exportados: {1} · fora: {2}").format(s['holes_total'], s['holes_exported'], len(s['skipped'])),
        tr_("Auditoria: {0} erro(s), {1} aviso(s) – detalhes em validacao.csv").format(s['errors'], s['warnings']),
        "",
        "Arquivos:",
    ]
    for k, p in s["files"].items():
        lines.append(tr_("  {0}: {1} linha(s)").format(os.path.basename(p), s['counts'][k]))
    if s["elements"]:
        lines += ["", tr_("Colunas de teor: ") + ", ".join(s["elements"])]
    if s["skipped"]:
        lines += ["", tr_("Furos que ficaram de fora (corrija no banco e exporte de novo):")]
        for h in s["skipped"]:
            lines.append(f"  {h}: " + "; ".join(s["reasons"].get(h, [])[:4]))
    if T is TARGETS["leapfrog"]:
        lines += ["", tr_("No Leapfrog: Drillhole Data → Import Drillholes → escolha collar.csv; o assistente encontra "
                  "survey.csv, assay.csv e lithology.csv na mesma pasta. Confira a convenção de mergulho na tela "
                  "de importação.")]
    elif T is TARGETS["datamine"]:
        lines += ["", tr_("No Datamine: importe os quatro CSV (Data → Import → CSV) e rode HOLES3D com COLLAR, "
                  "SURVEY e SAMPLE/GEOLOGY; os nomes de campo (BHID, XCOLLAR, AT, BRG, DIP, FROM, TO) são os "
                  "padrão do processo.")]
    with open(os.path.join(out_dir, "LEIA-ME.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
