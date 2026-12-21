# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Relatório HTML do tratamento geoquímico (estatística, limiares, gráficos, multielementar)."""
from .i18n import tr_
import html

from . import geochem as G
from . import svgplot as P

CSS = """body{font-family:Segoe UI,Helvetica,Arial,sans-serif;font-size:13px;color:#222;max-width:1000px;margin:24px auto}
h1{font-size:20px;margin-bottom:2px} h2{font-size:16px;border-bottom:2px solid #0f9bbd;padding-bottom:3px;margin-top:26px}
table{border-collapse:collapse;margin:8px 0} td,th{border:1px solid #ddd;padding:4px 8px;text-align:right}
th{background:#f2f6f8} td:first-child,th:first-child{text-align:left} .sel{background:#fff6d6;font-weight:bold}
.note{color:#666;font-size:12px} .grid{display:flex;flex-wrap:wrap;gap:12px}"""

REFS = ("Reimann, Filzmoser & Garrett (2005), Background and threshold: critical comparison of methods of "
        "determination, Sci. Total Environ. 346 · Tukey (1977), Exploratory Data Analysis · Cheng, Agterberg & "
        "Ballantyne (1994), The separation of geochemical anomalies from background by fractal methods, "
        "J. Geochem. Explor. 51 · Hawkes & Webb (1962), Geochemistry in Mineral Exploration · Aitchison (1986), "
        "The Statistical Analysis of Compositional Data (clr).")

STAT_ROWS = [("n", "Amostras"), ("n_cens", "< LD (gravadas como LD/2)"), ("min", "Mínimo"), ("p25", "P25"),
             ("median", "Mediana"), ("gmean", "Média geométrica"), ("mean", "Média aritmética"), ("p75", "P75"),
             ("p90", "P90"), ("p95", "P95"), ("p98", "P98"), ("max", "Máximo"), ("sd", "Desvio-padrão"),
             ("cv", "CV (%)"), ("log_sd", "DP de log10"), ("skew", "Assimetria")]


def _f(v):
    return P.fmt(v) if isinstance(v, (int, float)) else html.escape(str(v))


def element_section(col, stype_label, stats, cmp_rows, chosen, groups=None, products=()):
    unit = G.unit_of(col)
    o = [f"<h2>{html.escape(col)} – {html.escape(stype_label)}</h2>"]
    o.append(tr_("<div class='grid'><div><table><tr><th>Estatística</th><th>Valor</th></tr>"))
    for k, lab in STAT_ROWS:
        v = stats.get(k)
        o.append(f"<tr><td>{html.escape(lab)}</td><td>{_f(v)}{'' if k in ('n', 'n_cens', 'cv', 'log_sd', 'skew') else ' ' + unit}</td></tr>")
    o.append(tr_("</table></div><div><table><tr><th>Método</th><th>Limiar de anomalia</th><th>Anomalia forte</th>"
             "<th>Nº ≥ limiar</th></tr>"))
    for r in cmp_rows:
        cls = " class='sel'" if r["method"] == chosen["method"] else ""
        o.append(f"<tr{cls}><td>{html.escape(r['name'])}</td><td>{_f(r['threshold'])}</td>"
                 f"<td>{_f(r['strong'])}</td><td>{r['n_anom']}</td></tr>")
    o.append(tr_("</table><p class='note'>Em destaque, o método usado nos mapas. Limiares diferentes entre métodos são "
             "normais: compare com o gráfico de probabilidade (quebras de inclinação = mudança de população).</p>"))
    o.append(tr_("<table><tr><th>Classe</th><th>A partir de</th></tr>"))
    for i, lab in enumerate(chosen["labels"]):
        lo = chosen["breaks"][i - 1] if i else None
        o.append(f"<tr><td>{html.escape(lab)}</td><td>{_f(lo) if lo is not None else '–'}</td></tr>")
    o.append("</table></div></div>")
    lines = [(b, lab.split(" – ")[0] if " – " in lab else lab)
             for b, lab in zip(chosen["breaks"], chosen["labels"][1:])]
    vals = stats.get("_values", [])
    o.append("<div class='grid'>")
    o.append(P.histogram(vals, f"Histograma (log) – {col}", unit, lines=lines))
    o.append(P.probability_plot(vals, f"Probabilidade acumulada – {col}", unit, lines=lines))
    ca = chosen.get("ca")
    if ca:
        p = P.Plot(tr_("Concentração–área (C–A)"), tr_("teor ({0})").format(unit), tr_("área ≥ teor (m²)"), xlog=True, ylog=True)
        p.points(ca["c"], ca["a"], r=2.2)
        for x0, x1, a, b in ca["fit"]:
            p.line([10 ** x0, 10 ** x1], [10 ** (a * x0 + b), 10 ** (a * x1 + b)], P.COLORS[1])
        for t in ca["breaks"]:
            p.vline(t)
        o.append(p.svg())
    o.append("</div>")
    o.append(f"<p>{P.legend_html(lines)}</p>")
    if groups:
        o.append(tr_("<p><b>Nivelamento por grupo</b> (limiar de cada grupo com pelo menos 15 amostras; os demais usam "
                 "o limiar geral):</p><table><tr><th>Grupo</th><th>n</th><th>Limiar</th></tr>"))
        for g, (n, thr) in sorted(groups.items()):
            o.append(f"<tr><td>{html.escape(g)}</td><td>{n}</td><td>{_f(thr) if thr else 'geral'}</td></tr>")
        o.append("</table>")
    if products:
        o.append("<p><b>Produtos gerados:</b> " + " · ".join(html.escape(p) for p in products) + "</p>")
    return "".join(o)


def multi_section(cols, n, corr, pca):
    o = [tr_("<h2>Análise multielementar ({0} amostras com todos os elementos)</h2>").format(n),
         tr_("<p>Correlação de Spearman (por postos, resistente a valores extremos):</p><table><tr><th></th>")]
    o += [f"<th>{html.escape(c)}</th>" for c in cols]
    o.append("</tr>")
    for i, c in enumerate(cols):
        o.append(f"<tr><th>{html.escape(c)}</th>")
        for j in range(len(cols)):
            v = corr[i, j]
            a = min(abs(v), 1.0)
            bg = f"rgba(215,25,28,{a * 0.6:.2f})" if v > 0 else f"rgba(43,131,186,{a * 0.6:.2f})"
            o.append(f"<td style='background:{bg}'>{v:.2f}</td>")
        o.append("</tr>")
    o.append("</table>")
    if pca is not None:
        k = pca["loadings"].shape[1]
        o.append(tr_("<p>Componentes principais sobre clr (log-razão centrada), que respeita o caráter composicional "
                 "dos teores. Cargas de mesmo sinal e alta magnitude indicam associação geoquímica (ex.: Au–As–Sb "
                 "em sistemas orogênicos).</p><table><tr><th>Elemento</th>"))
        o += [f"<th>PC{i + 1} ({pca['explained'][i]:.0f}%)</th>" for i in range(k)]
        o.append("</tr>")
        for i, c in enumerate(cols):
            o.append(f"<tr><td>{html.escape(c)}</td>" + "".join(f"<td>{pca['loadings'][i, j]:+.2f}</td>"
                                                                for j in range(k)) + "</tr>")
        o.append("</table>")
    return "".join(o)


def page(title, subtitle, sections, credit):
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title><style>{CSS}</style>"
            f"</head><body><h1>{html.escape(title)}</h1><p class='note'>{html.escape(subtitle)}</p>"
            + "".join(sections) +
            tr_("<h2>Métodos</h2><p class='note'>Estatística sem os controles de QAQC (padrões, brancos e duplicatas) e separada por tipo de amostra. Valores &lt;LD entram como LD/2. Limiares por percentis, boxplot de Tukey (cerca interna Q3 + 1,5·IQR) e mediana + 2 MAD calculados em log10; a média + 2 DP é mostrada como referência histórica. A grade interpola log10 do teor (IDW, triangulação ou média móvel) dentro do raio de busca, sem extrapolar para longe das amostras. Sedimento de corrente não é interpolado: cada amostra representa a sua bacia de captação.</p><p class='note'>Referências: {0}</p><p class='note'>{1}</p></body></html>").format(html.escape(REFS), html.escape(credit)))
