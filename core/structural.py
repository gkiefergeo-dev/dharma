# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tratamento de dados estruturais (medidas do Mapping): estereogramas, rosetas e estatística.

* Projeção de igual área (rede de Schmidt), hemisfério inferior; planos pela regra da mão direita
  em azimute do mergulho / mergulho (dip direction / dip).
* Polos e grandes círculos; densidade de polos por Kamb exponencial (Vollmer 1995) em % por 1% da
  área, em múltiplos de 2σ.
* Tensor de orientação (Scheidegger 1965; Woodcock 1977): autovalores e autovetores. O autovetor
  maior dá a atitude média (cluster); o menor, o polo da guirlanda – para polos de S0/Sn é o eixo
  construído β/π de dobra cilíndrica. Forma (K) e força (C) de Woodcock indicam cluster × guirlanda.
* Roseta de direções (strike) bidirecional, ou de rumos de lineações, em classes de 10°.
Só usa numpy e Python (testável fora do QGIS).
"""
from .i18n import tr_
import html
import math
import sqlite3

import numpy as np

from . import svgplot as P

KINDS = [("planes", "Planos (S0, foliação, fraturas, veios, falhas, contatos…)"),
         ("lineations", "Lineações e eixos (rumo/caimento)")]


# ----------------------------------------------------------------------
# Vetores (x = leste, y = norte, z = para baixo)
# ----------------------------------------------------------------------
def line_vec(trend, plunge):
    t, p = math.radians(trend), math.radians(plunge)
    return np.array([math.cos(p) * math.sin(t), math.cos(p) * math.cos(t), math.sin(p)])


def pole_of(dipdir, dip):
    """Polo do plano (linha) – rumo oposto ao mergulho, caimento 90 − mergulho."""
    return (dipdir + 180.0) % 360.0, 90.0 - dip


def plane_of_pole(trend, plunge):
    return (trend + 180.0) % 360.0, 90.0 - plunge


def vec_to_line(v):
    v = np.asarray(v, float)
    if v[2] < 0:
        v = -v
    v = v / np.linalg.norm(v)
    plunge = math.degrees(math.asin(max(-1.0, min(1.0, v[2]))))
    trend = math.degrees(math.atan2(v[0], v[1])) % 360.0
    return trend, plunge


def project(trend, plunge, R=1.0):
    """Igual área, hemisfério inferior → (x, y) no círculo de raio R (norte para cima)."""
    t, p = math.radians(trend), math.radians(plunge)
    r = R * math.sqrt(2.0) * math.sin((math.pi / 2 - p) / 2.0)
    return r * math.sin(t), r * math.cos(t)


def great_circle(dipdir, dip, n=90):
    """Pontos (trend, plunge) do grande círculo do plano."""
    strike = (dipdir - 90.0) % 360.0
    s, d = math.radians(strike), math.radians(dip)
    out = []
    for k in range(n + 1):
        a = math.pi * k / n          # 0..180° ao longo do plano a partir da direção
        v = np.array([math.cos(a) * math.sin(s) + math.sin(a) * math.cos(d) * math.sin(s + math.pi / 2),
                      math.cos(a) * math.cos(s) + math.sin(a) * math.cos(d) * math.cos(s + math.pi / 2),
                      math.sin(a) * math.sin(d)])
        out.append(vec_to_line(v))
    return out


# ----------------------------------------------------------------------
# Leitura
# ----------------------------------------------------------------------
def read(gpkg, kind="planes", types=None, unit=None):
    """Medidas do Mapping: [{'id','type','a','b','unit'}] – a/b = dipdir/dip (planos) ou trend/plunge."""
    con = sqlite3.connect(gpkg)
    try:
        cols = [r[1] for r in con.execute('PRAGMA table_info("map_points")')]
        if not cols:
            return []
        if kind == "planes":
            sql = "SELECT point_id, structure_type, dip_dir, dip, unit FROM map_points WHERE dip_dir IS NOT NULL AND dip IS NOT NULL"
        else:
            sql = ("SELECT point_id, structure_type, lin_trend, lin_plunge, unit FROM map_points "
                   "WHERE lin_trend IS NOT NULL AND lin_plunge IS NOT NULL")
        rows = con.execute(sql).fetchall()  # nosec B608 - SQL fixo
    finally:
        con.close()
    out = []
    for pid, st, a, b, u in rows:
        st = st or tr_("(sem tipo)")
        if types and st not in types:
            continue
        if unit and (u or "") != unit:
            continue
        try:
            a, b = float(a) % 360.0, float(b)
        except (TypeError, ValueError):
            continue
        if not 0 <= b <= 90:
            continue
        out.append({"id": pid, "type": st, "a": a, "b": b, "unit": u or ""})
    return out


def types_available(gpkg):
    con = sqlite3.connect(gpkg)
    try:
        r = con.execute("SELECT structure_type, count(*) FROM map_points WHERE (dip IS NOT NULL OR lin_plunge IS NOT NULL) "
                        "GROUP BY structure_type ORDER BY count(*) DESC").fetchall()
    except sqlite3.Error:
        r = []
    finally:
        con.close()
    return [(t or tr_("(sem tipo)"), n) for t, n in r]


# ----------------------------------------------------------------------
# Estatística
# ----------------------------------------------------------------------
def orientation_tensor(lines):
    """lines: [(trend, plunge)] → dict com autovalores normalizados, autovetores e parâmetros."""
    V = np.array([line_vec(t, p) for t, p in lines])
    n = len(V)
    T = V.T @ V / n
    w, U = np.linalg.eigh(T)          # crescente
    order = np.argsort(w)[::-1]
    w, U = w[order], U[:, order]
    e1, e2, e3 = [max(x, 1e-9) for x in w]
    C = math.log(e1 / e3)
    K = math.log(e1 / e2) / math.log(e2 / e3) if e2 / e3 > 1.0000001 else float("inf")
    # resultante (média vetorial) com vetores no hemisfério inferior
    Vl = np.where(V[:, 2:3] < 0, -V, V)
    Rv = Vl.sum(axis=0)
    R = np.linalg.norm(Rv)
    kappa = (n - 1) / (n - R) if n > R else float("inf")
    a95 = math.degrees(math.acos(max(-1.0, 1 - (n - R) / R * (20 ** (1 / (n - 1)) - 1)))) if n > 1 and R > 0 else None
    return {"n": n, "e": (e1, e2, e3), "v1": vec_to_line(U[:, 0]), "v2": vec_to_line(U[:, 1]),
            "v3": vec_to_line(U[:, 2]), "C": C, "K": K, "mean": vec_to_line(Rv) if R > 0 else None,
            "R_bar": R / n, "kappa": kappa, "a95": a95}


def describe_fabric(t):
    if t["C"] < 1.0:
        return tr_("distribuição quase uniforme (sem orientação preferencial clara)")
    if t["K"] > 1:
        return "agrupamento (cluster) – atitude bem definida"
    return tr_("guirlanda – planos girando em torno de um eixo (dobra cilíndrica ou zona de fraturas)")


def kamb_grid(lines, n=60, sigma=3.0):
    """Densidade de Kamb exponencial numa grade da rede (−1..1); NaN fora do círculo.
    Retorna (grade, xs, ys, densidade esperada uniforme, σ da contagem)."""
    V = np.array([line_vec(t, p) for t, p in lines])
    N = len(V)
    k = 2.0 * (1.0 + N / sigma ** 2)
    xs = np.linspace(-1, 1, n)
    X, Y = np.meshgrid(xs, xs[::-1])
    r = np.hypot(X, Y)
    inside = r <= 1.0
    # inverso da projeção de igual área (raio 1): r = √2·sen(θ/2), θ = 90° − caimento
    theta = 2 * np.arcsin(np.clip(r / math.sqrt(2.0), 0, 1))
    plunge = math.pi / 2 - theta
    trend = np.arctan2(X, Y)
    G = np.stack([np.cos(plunge) * np.sin(trend), np.cos(plunge) * np.cos(trend), np.sin(plunge)], axis=-1)
    c = np.abs(G @ V.T)                       # axial: |cos|
    dens = np.exp(k * (c - 1)).sum(axis=-1)
    # normaliza para "múltiplos da densidade uniforme" (%/1% área ≈ média 1)
    expected = N / k                           # integral aproximada de exp(k(cos−1)) no hemisfério ≈ 1/k por medida
    sd = math.sqrt(expected) if expected > 0 else 1.0
    dens = np.where(inside, dens, np.nan)
    return dens, xs, expected, sd


def rose(values, bidirectional=True, bin_deg=10):
    """Frequência por classe de 10° (0–360). Bidirecional soma a direção e a oposta."""
    nb = int(360 / bin_deg)
    counts = [0] * nb
    for v in values:
        for a in ((v, (v + 180) % 360) if bidirectional else (v,)):
            counts[int((a % 360) // bin_deg) % nb] += 1
    return counts


# ----------------------------------------------------------------------
# SVG
# ----------------------------------------------------------------------
def _fmt_line(tp):
    return f"{tp[0]:03.0f}/{tp[1]:02.0f}"


def stereonet_svg(planes=(), lines=(), title="", size=360, circles=True, contours=True, extra_planes=(),
                  extra_lines=()):
    """planes: [(dipdir, dip)]; lines: [(trend, plunge)] (polos ou lineações)."""
    R = size / 2 - 26
    cx, cy = size / 2, size / 2 + 8
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size + 30}" viewBox="0 0 {size} {size + 30}" '
         'style="font-family:Segoe UI,Helvetica,Arial,sans-serif;font-size:10px">']
    if title:
        o.append(f'<text x="6" y="13" font-weight="bold" font-size="12">{html.escape(title)}</text>')
    pts = list(lines)
    if contours and len(pts) >= 6:
        dens, xs, expected, sd = kamb_grid(pts, 48)
        step = (xs[1] - xs[0]) * R
        mx = np.nanmax(dens)
        levels = [expected + k * 2 * sd for k in range(1, 8)]
        cols = ["#fff5b0", "#fed976", "#feb24c", "#fd8d3c", "#f03b20", "#bd0026", "#800026"]
        for i in range(dens.shape[0]):
            for j in range(dens.shape[1]):
                d = dens[i, j]
                if not np.isfinite(d) or d < levels[0]:
                    continue
                lev = sum(d >= lv for lv in levels) - 1
                x = cx + xs[j] * R - step / 2
                y = cy - xs[::-1][i] * R - step / 2
                o.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{step + 0.6:.1f}" height="{step + 0.6:.1f}" '
                         f'fill="{cols[min(lev, 6)]}" stroke="none"/>')
        o.append(tr_("<text x=\"6\" y=\"{0}\" fill=\"#666\">Kamb: contornos a cada 2σ (máx {1:.1f}σ)</text>").format(size + 25, (mx - expected) / sd))
    o.append(f'<circle cx="{cx}" cy="{cy}" r="{R}" fill="none" stroke="#333" stroke-width="1.2"/>')
    o.append(f'<line x1="{cx - 5}" y1="{cy}" x2="{cx + 5}" y2="{cy}" stroke="#999"/>'
             f'<line x1="{cx}" y1="{cy - 5}" x2="{cx}" y2="{cy + 5}" stroke="#999"/>')
    for a, lab in ((0, "N"), (90, "E"), (180, "S"), (270, "W")):
        x = cx + (R + 10) * math.sin(math.radians(a))
        y = cy - (R + 10) * math.cos(math.radians(a)) + 4
        o.append(f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="middle" font-weight="bold">{lab}</text>')

    def poly(gc, color, width, dash=""):
        d = " ".join(f"{cx + x * R:.1f},{cy - y * R:.1f}" for x, y in (project(t, p) for t, p in gc))
        da = f' stroke-dasharray="{dash}"' if dash else ""
        o.append(f'<polyline points="{d}" fill="none" stroke="{color}" stroke-width="{width}"{da}/>')
    if circles:
        for dd, dp in list(planes)[:400]:
            poly(great_circle(dd, dp), "#5a8fb0", 0.5)
    for dd, dp, color, lab in extra_planes:
        poly(great_circle(dd, dp), color, 1.8, "5,3")
    for t, p in pts:
        x, y = project(t, p)
        o.append(f'<circle cx="{cx + x * R:.1f}" cy="{cy - y * R:.1f}" r="2.2" fill="#1f3f5b" stroke="white" '
                 'stroke-width="0.4"/>')
    for t, p, color, lab in extra_lines:
        x, y = project(t, p)
        X, Y = cx + x * R, cy - y * R
        o.append(f'<rect x="{X - 4:.1f}" y="{Y - 4:.1f}" width="8" height="8" fill="{color}" stroke="white" '
                 f'transform="rotate(45 {X:.1f} {Y:.1f})"/><text x="{X + 7:.1f}" y="{Y - 5:.1f}" fill="{color}" '
                 f'font-weight="bold">{html.escape(lab)}</text>')
    o.append(f'<text x="6" y="{size + 12}" fill="#666">n = {len(pts) or len(planes)} · Schmidt, hemisf. inferior</text>')
    o.append("</svg>")
    return "".join(o)


def rose_svg(values, title="", bidirectional=True, size=300):
    counts = rose(values, bidirectional)
    mx = max(counts) or 1
    R = size / 2 - 24
    cx, cy = size / 2, size / 2 + 8
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size + 16}" viewBox="0 0 {size} {size + 16}" '
         'style="font-family:Segoe UI,Helvetica,Arial,sans-serif;font-size:10px">']
    if title:
        o.append(f'<text x="6" y="13" font-weight="bold" font-size="12">{html.escape(title)}</text>')
    for f in (0.25, 0.5, 0.75, 1.0):
        o.append(f'<circle cx="{cx}" cy="{cy}" r="{R * math.sqrt(f):.1f}" fill="none" stroke="#ddd"/>')
    for i, c in enumerate(counts):
        if not c:
            continue
        r = R * math.sqrt(c / mx)              # área proporcional à frequência
        a0, a1 = math.radians(i * 10), math.radians(i * 10 + 10)
        p0 = (cx + r * math.sin(a0), cy - r * math.cos(a0))
        p1 = (cx + r * math.sin(a1), cy - r * math.cos(a1))
        o.append(f'<path d="M{cx},{cy} L{p0[0]:.1f},{p0[1]:.1f} A{r:.1f},{r:.1f} 0 0 1 {p1[0]:.1f},{p1[1]:.1f} Z" '
                 'fill="#2b83ba" fill-opacity="0.75" stroke="#1f5f8b" stroke-width="0.5"/>')
    for a, lab in ((0, "N"), (90, "E"), (180, "S"), (270, "W")):
        x = cx + (R + 11) * math.sin(math.radians(a))
        y = cy - (R + 11) * math.cos(math.radians(a)) + 4
        o.append(f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="middle" font-weight="bold">{lab}</text>')
    o.append(tr_("<text x=\"6\" y=\"{0}\" fill=\"#666\">n = {1} · classes de 10° · área ∝ frequência (máx {2})</text></svg>").format(size + 12, len(values), mx))
    return "".join(o)


# ----------------------------------------------------------------------
# Relatório
# ----------------------------------------------------------------------
def analyze_planes(rows):
    planes = [(r["a"], r["b"]) for r in rows]
    poles = [pole_of(a, b) for a, b in planes]
    t = orientation_tensor(poles) if len(poles) >= 3 else None
    out = {"planes": planes, "poles": poles, "tensor": t}
    if t:
        out["mean_plane"] = plane_of_pole(*t["v1"])         # máximo de polos → plano médio
        out["girdle_plane"] = plane_of_pole(*t["v3"])       # guirlanda dos polos (plano perfil π)
        out["beta"] = t["v3"]                               # eixo β/π
    return out


def report_section(label, rows, kind):
    if kind == "planes":
        a = analyze_planes(rows)
        t = a["tensor"]
        extra_p, extra_l = [], []
        if t:
            extra_p.append((*a["mean_plane"], "#d7191c", tr_("médio")))
            if t["K"] < 1:
                extra_p.append((*a["girdle_plane"], "#1a9641", "guirlanda π"))
                extra_l.append((*a["beta"], "#1a9641", "β"))
            extra_l.append((*t["v1"], "#d7191c", tr_("polo médio")))
        svgs = [stereonet_svg(a["planes"], a["poles"], tr_("{0} – polos e Kamb").format(label), circles=False,
                              extra_planes=extra_p, extra_lines=extra_l),
                stereonet_svg(a["planes"], [], tr_("{0} – grandes círculos").format(label), contours=False,
                              extra_planes=extra_p[:1]),
                rose_svg([(d - 90) % 360 for d, _ in a["planes"]], tr_("{0} – roseta das direções").format(label))]
        o = [f"<h2>{html.escape(label)}</h2><div class='grid'>{''.join(svgs)}</div>"]
        if t:
            o.append(tr_("<table><tr><th>Parâmetro</th><th>Valor</th></tr><tr><td>Medidas</td><td>{0}</td></tr><tr><td>Plano médio (do máximo de polos)</td><td>{1:03.0f}/{2:02.0f}</td></tr><tr><td>Polo médio (autovetor maior)</td><td>{3}</td></tr><tr><td>Eixo β/π (autovetor menor)</td><td>{4}</td></tr><tr><td>Plano da guirlanda (perfil)</td><td>{5:03.0f}/{6:02.0f}</td></tr><tr><td>Autovalores S1 · S2 · S3</td><td>{7:.3f} · {8:.3f} · {9:.3f}</td></tr><tr><td>Woodcock K (forma) · C (força)</td><td>{10:.2f} · {11:.2f}</td></tr><tr><td>Leitura</td><td style='text-align:left'>{12}</td></tr></table>").format(t['n'], a['mean_plane'][0], a['mean_plane'][1], _fmt_line(t['v1']), _fmt_line(t['v3']), a['girdle_plane'][0], a['girdle_plane'][1], t['e'][0], t['e'][1], t['e'][2], t['K'], t['C'], describe_fabric(t)))
        return "".join(o), a
    lines = [(r["a"], r["b"]) for r in rows]
    t = orientation_tensor(lines) if len(lines) >= 3 else None
    extra = [(*t["v1"], "#d7191c", tr_("média"))] if t else []
    svgs = [stereonet_svg([], lines, tr_("{0} – lineações e Kamb").format(label), circles=False, extra_lines=extra),
            rose_svg([r["a"] for r in rows], tr_("{0} – roseta dos rumos").format(label), bidirectional=False)]
    o = [f"<h2>{html.escape(label)}</h2><div class='grid'>{''.join(svgs)}</div>"]
    if t:
        rows_t = [("Medidas", t["n"]), (tr_("Lineação média (autovetor maior)"), _fmt_line(t["v1"]))]
        if t.get("a95") is not None and t.get("mean"):
            rows_t.append((tr_("Média vetorial · cone α95"), f"{_fmt_line(t['mean'])} · {t['a95']:.1f}°"))
        rows_t.append(("Woodcock K · C", f"{t['K']:.2f} · {t['C']:.2f}"))
        o.append(tr_("<table><tr><th>Parâmetro</th><th>Valor</th></tr>")
                 + "".join(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in rows_t) + "</table>")
    return "".join(o), {"lines": lines, "tensor": t}


def page(title, subtitle, sections, credit):
    from .geochem_report import CSS
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title><style>{CSS}</style>"
            f"</head><body><h1>{html.escape(title)}</h1><p class='note'>{html.escape(subtitle)}</p>"
            + "".join(sections) +
            tr_("<h2>Métodos</h2><p class='note'>Rede de Schmidt (igual área), hemisfério inferior. Planos em azimute do mergulho/mergulho. Densidade de polos por Kamb exponencial (Vollmer 1995), contornos a cada 2σ acima da densidade uniforme. Tensor de orientação (Scheidegger 1965) e parâmetros de forma/força de Woodcock (1977): K &gt; 1 cluster, K &lt; 1 guirlanda; em guirlanda, o autovetor menor dos polos é o eixo β/π da dobra cilíndrica. α95 pela estatística de Fisher (1953).</p><p class='note'>{0}</p></body></html>").format(html.escape(credit)))


_ = P  # svgplot fica disponível para futuras figuras
