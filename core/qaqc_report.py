# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Relatório HTML de QAQC: lotes, padrões (gráfico de controle), brancos e duplicatas."""
from .i18n import tr_
import html

from . import qaqc as Q
from . import svgplot as P
from .geochem_report import CSS

STATUS_COLOR = {"aprovado": "#1a9641", "atenção": "#e08a00", "reprovado": "#d7191c"}


def _f(v):
    return P.fmt(v) if isinstance(v, (int, float)) else html.escape(str(v or "–"))


def crm_chart(sid, ser, unit):
    rows = [r for r in ser["rows"] if r["z"] is not None]
    if not rows:
        return ""
    cert, sd = ser["cert"], ser["sd"]
    p = P.Plot(tr_("{0} – certificado {1} ± {2} {3}").format(sid, _f(cert), _f(sd), unit), tr_("ordem de análise"), unit, w=560, h=260)
    xs = list(range(1, len(rows) + 1))
    p.line(xs, [r["v"] for r in rows], "#9ecae1", 1.0)
    for st, col in (("ok", P.COLORS[0]), ("aviso", "#e08a00"), ("falha", P.COLORS[1])):
        sel = [(x, r["v"]) for x, r in zip(xs, rows) if r["status"] == st]
        if sel:
            p.points([a for a, _ in sel], [b for _, b in sel], col, 3.0)
    p.hline(cert, "#1a9641", None, tr_("certificado"))
    for k, col in ((2, "#e08a00"), (3, P.COLORS[1])):
        p.hline(cert + k * sd, col, "4,3", tr_("+{0} DP").format(k))
        p.hline(cert - k * sd, col, "4,3", tr_("−{0} DP").format(k))
    lo = min(min(r["v"] for r in rows), cert - 3.5 * sd)
    hi = max(max(r["v"] for r in rows), cert + 3.5 * sd)
    p.yr = (lo, hi)
    return p.svg()


def blank_chart(rows, dl, warn, fail, unit):
    if not rows:
        return ""
    p = P.Plot(tr_("Brancos"), tr_("ordem de análise"), unit, w=560, h=240)
    xs = list(range(1, len(rows) + 1))
    for st, col in (("ok", P.COLORS[0]), ("aviso", "#e08a00"), ("falha", P.COLORS[1])):
        sel = [(x, r["v"]) for x, r in zip(xs, rows) if r["status"] == st]
        if sel:
            p.points([a for a, _ in sel], [b for _, b in sel], col, 3.0)
    if dl:
        p.hline(dl, "#636363", "2,2", "LD")
        p.hline(warn * dl, "#e08a00", "4,3", f"{warn:g}× LD")
        p.hline(fail * dl, P.COLORS[1], "4,3", f"{fail:g}× LD")
        p.yr = (0, max(max(r["v"] for r in rows), fail * dl) * 1.1)
    return p.svg()


def dup_charts(t, d, unit):
    rows = d["rows"]
    if not rows:
        return ""
    lim = d["limit"]
    vals = [v for r in rows for v in (r["a"], r["b"]) if v > 0]
    lo, hi = min(vals), max(vals)
    p = P.Plot(f"{tr_(Q.TYPE_NAMES[t])} – " + tr_("original × duplicata"), f"original ({unit})", tr_("duplicata ({0})").format(unit),
               w=360, h=320, xlog=True, ylog=True)
    p.points([r["a"] for r in rows if r["used"]], [r["b"] for r in rows if r["used"]], P.COLORS[0], 3.0)
    p.points([r["a"] for r in rows if not r["used"]], [r["b"] for r in rows if not r["used"]], "#aaaaaa", 2.6,
             hollow=True)
    p.line([lo, hi], [lo, hi], "#333", 1.0, label="1:1")
    k = (1 + lim / 100.0) / (1 - lim / 100.0)       # HARD = lim  ⇔  b/a = (1+h)/(1−h)
    p.line([lo, hi], [lo * k, hi * k], P.COLORS[1], 1.0, "4,3", f"HARD {lim:g}%")
    p.line([lo, hi], [lo / k, hi / k], P.COLORS[1], 1.0, "4,3")
    out = p.svg()
    used = sorted(r["hard"] for r in rows if r["used"])
    if used:
        q = P.Plot(tr_("HARD por posto"), tr_("% dos pares"), "HARD (%)", w=360, h=320)
        q.line([100.0 * (i + 1) / len(used) for i in range(len(used))], used, P.COLORS[0], 1.6)
        q.hline(lim, P.COLORS[1], "4,3", f"limite {lim:g}%")
        q.vline(90.0, "#636363", "2,2")
        q.xr = (0, 100)
        out += q.svg()
    return out


CRM_COLORS = ["#1f6f8b", "#7b3294", "#e08a00", "#2b83ba", "#1a9641", "#c51b7d", "#636363"]


def crm_zscore_chart(res):
    """Gráfico de controle normalizado: z = (obtido − certificado)/DP de todos os padrões em sequência."""
    allr = sorted(((sid, r) for sid, ser in res["crm"].items() if ser.get("cert") for r in ser["rows"]
                   if r["z"] is not None), key=lambda t: t[1]["seq"])
    if not allr:
        return ""
    p = P.Plot(tr_("Padrões – escore z em sequência (todos os padrões)"), tr_("ordem de análise"), tr_("z (desvios-padrão)"),
               w=560, h=260)
    xs = {id(r): i for i, (_s, r) in enumerate(allr, 1)}
    for k, sid in enumerate(sorted({s for s, _ in allr})):
        sel = [(xs[id(r)], max(-6.0, min(6.0, r["z"]))) for s, r in allr if s == sid]
        p.points([a for a, _ in sel], [b for _, b in sel], CRM_COLORS[k % len(CRM_COLORS)], 3.0, label=sid)
    p.hline(0, "#1a9641", None)
    for k, col in ((2, "#e08a00"), (3, P.COLORS[1])):
        p.hline(k, col, "4,3", f"+{k}")
        p.hline(-k, col, "4,3", f"−{k}")
    p.yr = (-6, 6)
    return p.svg()


def crm_bias_chart(res):
    """Viés médio de cada padrão (%), com a faixa de ±5%."""
    sers = [(sid, ser) for sid, ser in res["crm"].items() if ser.get("bias") is not None]
    if not sers:
        return ""
    p = P.Plot(tr_("Padrões – viés médio por padrão"), "", tr_("viés (%)"), w=360, h=260)
    xs = list(range(1, len(sers) + 1))
    for x, (_sid, ser) in zip(xs, sers):
        col = P.COLORS[1] if abs(ser["bias"]) > 5 else P.COLORS[0]
        p.line([x, x], [0, ser["bias"]], col, 9.0)
    p.hline(0, "#333", None)
    p.hline(5, "#e08a00", "4,3", "+5%")
    p.hline(-5, "#e08a00", "4,3", "−5%")
    p.xticks, p.xtick_labels = xs, [sid[:10] for sid, _ in sers]
    p.xr = (0.3, len(sers) + 0.7)
    lim = max(8.0, max(abs(ser["bias"]) for _, ser in sers) * 1.2)
    p.yr = (-lim, lim)
    return p.svg()


def blank_carry_chart(rows, dl, fail, unit):
    """Arraste (carry-over): teor do branco contra o teor da amostra analisada logo antes."""
    pts = [(r["prev_v"], r["v"], r["status"]) for r in rows if r.get("prev_v") and r["prev_v"] > 0 and r["v"] > 0]
    if not pts:
        return ""
    p = P.Plot(tr_("Brancos – arraste da amostra anterior"), tr_("amostra anterior ({0})").format(unit), tr_("branco ({0})").format(unit),
               w=360, h=260, xlog=True, ylog=True)
    for st, col in (("ok", P.COLORS[0]), ("aviso", "#e08a00"), ("falha", P.COLORS[1])):
        sel = [(a, b) for a, b, s in pts if s == st]
        if sel:
            p.points([a for a, _ in sel], [b for _, b in sel], col, 3.0)
    if dl:
        p.hline(fail * dl, P.COLORS[1], "4,3", f"{fail:g}× LD")
    return p.svg()


def thompson_howarth(t, d, unit):
    """Thompson–Howarth: diferença absoluta do par contra a média do par (log-log), com a linha da meta HARD."""
    rows = [r for r in d["rows"] if r["mean"] > 0 and abs(r["a"] - r["b"]) > 0]
    if not rows:
        return ""
    lim = d["limit"]
    p = P.Plot(f"{tr_(Q.TYPE_NAMES[t])} – Thompson–Howarth", tr_("média do par ({0})").format(unit), tr_("|diferença| ({0})").format(unit),
               w=360, h=300, xlog=True, ylog=True)
    p.points([r["mean"] for r in rows if r["used"]], [abs(r["a"] - r["b"]) for r in rows if r["used"]],
             P.COLORS[0], 3.0)
    p.points([r["mean"] for r in rows if not r["used"]], [abs(r["a"] - r["b"]) for r in rows if not r["used"]],
             "#aaaaaa", 2.6, hollow=True)
    lo, hi = min(r["mean"] for r in rows), max(r["mean"] for r in rows)
    k = 2.0 * lim / 100.0                       # HARD = |a−b|/(a+b) → |a−b| = 2 · média · HARD
    p.line([lo, hi], [lo * k, hi * k], P.COLORS[1], 1.0, "4,3", f"HARD {lim:g}%")
    return p.svg()


def rd_chart(t, d, unit, title=None, tol=None):
    """Diferença relativa (%) do par contra a média do par, com o viés médio."""
    rows = [r for r in d["rows"] if r["mean"] > 0]
    if not rows:
        return ""
    p = P.Plot(title or tr_("{0} – diferença relativa").format(tr_(Q.TYPE_NAMES[t])), tr_("média do par ({0})").format(unit),
               tr_("diferença relativa (%)"), w=360, h=300, xlog=True)
    p.points([r["mean"] for r in rows if r["used"]], [r["rd"] for r in rows if r["used"]], P.COLORS[0], 3.0)
    p.points([r["mean"] for r in rows if not r["used"]], [r["rd"] for r in rows if not r["used"]], "#aaaaaa", 2.6,
             hollow=True)
    p.hline(0, "#333", None)
    lim = tol if tol is not None else d["limit"] * 2.0
    p.hline(lim, P.COLORS[1], "4,3", f"+{lim:g}%")
    p.hline(-lim, P.COLORS[1], "4,3", f"−{lim:g}%")
    if d.get("bias_pct") is not None:
        p.hline(d["bias_pct"], "#e08a00", "2,2", tr_("viés {0:+.1f}%").format(d['bias_pct']))
    p.yr = (-max(lim * 2.2, 50), max(lim * 2.2, 50))
    return p.svg()


def check_charts(d, unit, tol=10.0):
    """Check assays (2º laboratório): dispersão com 1:1, ±tol% e RMA; Q-Q; diferença relativa."""
    rows = [r for r in d["rows"] if r["a"] > 0 and r["b"] > 0]
    if not rows:
        return ""
    vals = [v for r in rows for v in (r["a"], r["b"])]
    lo, hi = min(vals), max(vals)
    p = P.Plot(tr_("Check assays – principal × 2º laboratório"), f"principal ({unit})",
               tr_("2º laboratório ({0})").format(unit), w=360, h=320, xlog=True, ylog=True)
    p.points([r["a"] for r in rows if r["used"]], [r["b"] for r in rows if r["used"]], P.COLORS[0], 3.0)
    p.points([r["a"] for r in rows if not r["used"]], [r["b"] for r in rows if not r["used"]], "#aaaaaa", 2.6,
             hollow=True)
    p.line([lo, hi], [lo, hi], "#333", 1.0, label="1:1")
    p.line([lo, hi], [lo * (1 + tol / 100), hi * (1 + tol / 100)], P.COLORS[1], 1.0, "4,3", f"±{tol:g}%")
    p.line([lo, hi], [lo * (1 - tol / 100), hi * (1 - tol / 100)], P.COLORS[1], 1.0, "4,3")
    if d.get("rma_slope"):
        ys = [d["rma_int"] + d["rma_slope"] * x for x in (lo, hi)]
        if min(ys) > 0:
            p.line([lo, hi], ys, "#7b3294", 1.4, None, f"RMA y = {d['rma_slope']:.3f}x {d['rma_int']:+.3g}")
    out = p.svg()
    a = sorted(r["a"] for r in rows)
    b = sorted(r["b"] for r in rows)
    q = P.Plot("Check assays – Q-Q", f"principal ({unit})", tr_("2º laboratório ({0})").format(unit), w=360, h=320,
               xlog=True, ylog=True)
    q.points(a, b, P.COLORS[3], 2.8)
    q.line([lo, hi], [lo, hi], "#333", 1.0, label="1:1")
    out += q.svg()
    out += rd_chart("umpire", d, unit, tr_("Check assays – diferença relativa"), tol=tol)
    return out


def charts(res, params, unit):
    """[(título, svg)] de todos os gráficos de QAQC – usados no painel e no relatório."""
    out = []
    if res["crm"]:
        out.append((tr_("Padrões – escore z (todos)"), crm_zscore_chart(res)))
        out.append((tr_("Padrões – viés por padrão"), crm_bias_chart(res)))
        for sid, ser in res["crm"].items():
            if ser.get("cert"):
                out.append((tr_("Padrão {0} – gráfico de controle").format(sid), crm_chart(sid, ser, unit)))
    if res["blank"]:
        out.append((tr_("Brancos – sequência"), blank_chart(res["blank"], res["dl"], params["blank_warn"],
                                                      params["blank_fail"], unit)))
        out.append((tr_("Brancos – arraste"), blank_carry_chart(res["blank"], res["dl"], params["blank_fail"], unit)))
    for t, d in res["dups"].items():
        if t == "umpire":
            svg = check_charts(d, unit, d["limit"])
            parts = svg.split("</svg>")
            for name, part in zip((tr_("dispersão e RMA"), "Q-Q", tr_("diferença relativa")), parts):
                if part.strip():
                    out.append((f"Check assays – {name}", part + "</svg>"))
            continue
        both = dup_charts(t, d, unit).split("</svg>")
        for name, part in zip((tr_("original × duplicata"), tr_("HARD por posto")), both):
            if part.strip():
                out.append((f"{tr_(Q.TYPE_NAMES[t])} – {name}", part + "</svg>"))
        out.append((f"{tr_(Q.TYPE_NAMES[t])} – Thompson–Howarth", thompson_howarth(t, d, unit)))
        out.append((tr_("{0} – diferença relativa").format(tr_(Q.TYPE_NAMES[t])), rd_chart(t, d, unit)))
    return [(n, svg) for n, svg in out if svg]


def page(gpkg_name, res, params, credit, when):
    unit = Q.split_key(res["key"])[1] or ""
    u = {"pct": "%", "gt": "g/t"}.get(unit, unit)
    o = [tr_("<!DOCTYPE html><html><head><meta charset='utf-8'><title>QAQC – {0}</title><style>{1}</style></head><body><h1>Relatório de QAQC – {2}</h1><p class='note'>{3} · {4}</p>").format(html.escape(res['key']), CSS, html.escape(res['key']), html.escape(gpkg_name), html.escape(when))]
    c = res["counts"]
    o.append(tr_("<p>{0} amostras regulares e {1} controles (taxa de inserção {2:.1f}%; recomendado ≈ 15–20% no total, cerca de 1 em 20 de cada tipo): ").format(res['n_regular'], sum(c.values()), res['insertion']) + ", ".join(f"{n} {tr_(Q.TYPE_NAMES[k]).lower()}" for k, n in c.items()) +
             f". LD = {_f(res['dl'])} {u} ({html.escape(res['dl_src'])}).</p>")
    o.append(tr_("<h2>Lotes</h2><table><tr><th>Lote / certificado</th><th>Controles</th><th>Falhas</th>"
             "<th>Avisos</th><th>Situação</th></tr>"))
    for b, st in sorted(res["batches"].items()):
        o.append(f"<tr><td>{html.escape(b)}</td><td>{st['n_qc']}</td><td>{st['fail']}</td><td>{st['warn']}</td>"
                 f"<td style='color:{STATUS_COLOR[st['status']]};font-weight:bold'>{tr_(st['status'])}</td></tr>")
    o.append(tr_("</table><p class='note'>Lote reprovado: reanalisar (padrão fora de 3 DP, regra 2-2s ou branco "
             "contaminado). Atenção: investigar antes de usar os dados.</p>"))
    if res["issues"]:
        o.append(tr_("<h2>Ocorrências</h2><table><tr><th>Lote</th><th>Nível</th><th>Amostra</th><th>Descrição</th></tr>"))
        for i in res["issues"]:
            col = STATUS_COLOR["reprovado" if i["nivel"] == "falha" else "atenção"]
            o.append(f"<tr><td>{html.escape(i['lote'])}</td><td style='color:{col}'>{tr_(i['nivel'])}</td>"
                     f"<td>{html.escape(i['amostra'])}</td><td style='text-align:left'>{html.escape(i['msg'])}</td></tr>")
        o.append("</table>")
    if res["crm"]:
        o.append(tr_("<h2>Padrões certificados (exatidão)</h2><table><tr><th>Padrão</th><th>n</th><th>Certificado</th>"
                 "<th>DP</th><th>Média obtida</th><th>Viés</th><th>Avisos</th><th>Falhas</th></tr>"))
        for sid, ser in res["crm"].items():
            o.append(f"<tr><td>{html.escape(sid)}</td><td>{len(ser['rows'])}</td><td>{_f(ser.get('cert'))}</td>"
                     f"<td>{_f(ser.get('sd'))}</td><td>{_f(ser.get('mean'))}</td>"
                     f"<td>{'%+.1f%%' % ser['bias'] if ser.get('bias') is not None else '–'}</td>"
                     f"<td>{ser.get('n_warn', '–')}</td><td>{ser.get('n_fail', '–')}</td></tr>")
        o.append("</table><div class='grid'>")
        o.append(crm_zscore_chart(res))
        o.append(crm_bias_chart(res))
        o += [crm_chart(sid, ser, u) for sid, ser in res["crm"].items() if ser.get("cert")]
        o.append("</div>")
    if res["blank"]:
        o.append(tr_("<h2>Brancos (contaminação)</h2><div class='grid'>"))
        o.append(blank_chart(res["blank"], res["dl"], params["blank_warn"], params["blank_fail"], u))
        o.append(blank_carry_chart(res["blank"], res["dl"], params["blank_fail"], u))
        o.append("</div>")
    if res["dups"]:
        o.append(tr_("<h2>Duplicatas e check assays (precisão e viés entre laboratórios)</h2><table><tr><th>Tipo</th><th>Pares</th><th>Usados (≥ {0:g}× LD)</th><th>Limite HARD</th><th>% dentro</th><th>CV médio</th><th>Viés</th><th>RMA</th><th>r</th><th>Resultado</th></tr>").format(params['dup_min_x']))
        for t, d in res["dups"].items():
            ok = d.get("pass")
            rma = (f"{d['rma_slope']:.3f}x {d['rma_int']:+.3g}" if d.get("rma_slope") is not None else "–")
            o.append(f"<tr><td>{tr_(Q.TYPE_NAMES[t])}</td><td>{d['n']}</td><td>{d['n_used']}</td><td>{d['limit']:g}%</td>"
                     f"<td>{_f(d.get('pct_ok'))}%</td><td>{_f(d.get('cv_avg'))}%</td>"
                     f"<td>{'%+.1f%%' % d['bias_pct'] if d.get('bias_pct') is not None else '–'}</td><td>{rma}</td>"
                     f"<td>{'%.3f' % d['r'] if d.get('r') is not None else '–'}</td>"
                     f"<td style='color:{STATUS_COLOR['aprovado' if ok else 'atenção']}'>"
                     f"{tr_('atende (≥ 90%)') if ok else (tr_('abaixo da meta') if ok is False else '–')}</td></tr>")
        o.append("</table>")
        for t, d in res["dups"].items():
            if t == "umpire":
                o.append(tr_("<h3>Check assays (2º laboratório)</h3><div class='grid'>{0}</div>").format(check_charts(d, u, d['limit'])))
            else:
                o.append(f"<h3>{tr_(Q.TYPE_NAMES[t])}</h3><div class='grid'>{dup_charts(t, d, u)}"
                         f"{thompson_howarth(t, d, u)}{rd_chart(t, d, u)}</div>")
    o.append(tr_("<h2>Critérios</h2><p class='note'>Padrões: ±2 DP ok, 2–3 DP aviso, &gt;3 DP falha; regra 2-2s (Westgard); viés &gt; ±5% aviso. Brancos: aviso acima de {0:g}× LD, falha acima de {1:g}× LD. Duplicatas: HARD = 100·|a−b|/(a+b); 90% dos pares abaixo de 30% (campo), 20% (preparação), 10% (polpa e 2º laboratório); pares com média abaixo de {2:g}× LD não entram. Check assays: viés entre laboratórios pela média e pela regressão RMA (eixo maior reduzido), Q-Q e diferença relativa. Thompson–Howarth: |diferença| × média do par. Referências: Thompson e Howarth (1976, 1978); Long (1998, 2000); Sinclair e Bentzen (1998); Abzalov (2008); Westgard (1981); Dominy et al. (2024).</p>").format(params['blank_warn'], params['blank_fail'], params['dup_min_x']))
    o.append(f"<p class='note'>{html.escape(credit)}</p></body></html>")
    return "".join(o)
