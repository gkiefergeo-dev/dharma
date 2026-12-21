# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Gráficos SVG simples para os relatórios HTML (geoquímica e QAQC), em Python puro.

Sem matplotlib: o QGIS do Mac e do Windows nem sempre traz a mesma versão, e um SVG embutido
no HTML abre em qualquer navegador e pode ser impresso em PDF.
"""
from .i18n import tr_
import html
import math

COLORS = ["#1f6f8b", "#d7191c", "#fdae61", "#2b83ba", "#7b3294", "#1a9641", "#636363"]


def _nice(lo, hi, n=5):
    """Marcas "redondas" entre lo e hi."""
    if hi <= lo:
        hi = lo + 1.0
    span = hi - lo
    step = 10 ** math.floor(math.log10(span / max(n, 1)))
    for m in (1, 2, 2.5, 5, 10):
        if span / (step * m) <= n:
            step *= m
            break
    first = math.ceil(lo / step) * step
    out = []
    v = first
    while v <= hi + step * 1e-9:
        out.append(round(v, 12))
        v += step
    return out


def fmt(v):
    if v is None:
        return "–"
    a = abs(v)
    if a == 0:
        return "0"
    if a >= 1000:
        return f"{v:,.0f}".replace(",", ".")
    if a >= 10:
        return f"{v:.1f}".rstrip("0").rstrip(".")
    if a >= 0.01:
        return f"{v:.3g}"
    return f"{v:.2g}"


class Plot:
    """Eixos x/y lineares ou logarítmicos (base 10) e camadas de pontos, linhas e barras."""

    def __init__(self, title="", xlabel="", ylabel="", w=560, h=300, xlog=False, ylog=False):
        self.title, self.xlabel, self.ylabel = title, xlabel, ylabel
        self.w, self.h = w, h
        self.xlog, self.ylog = xlog, ylog
        self.items = []
        self.xr = None
        self.yr = None
        self.xticks = None
        self.xtick_labels = None
        self.m = (56, 16, 30, 44)   # esquerda, direita, topo, base

    # ---------------------------------------------------------------- dados
    def _tx(self, v):
        return math.log10(v) if self.xlog else v

    def _ty(self, v):
        return math.log10(v) if self.ylog else v

    def _ok(self, x, y):
        return (x is not None and y is not None and not (self.xlog and x <= 0) and not (self.ylog and y <= 0)
                and math.isfinite(x) and math.isfinite(y))

    def points(self, xs, ys, color=COLORS[0], r=2.6, label=None, hollow=False):
        self.items.append(("pts", [(x, y) for x, y in zip(xs, ys) if self._ok(x, y)], color, r, label, hollow))
        return self

    def line(self, xs, ys, color=COLORS[1], width=1.4, dash=None, label=None):
        self.items.append(("line", [(x, y) for x, y in zip(xs, ys) if self._ok(x, y)], color, width, dash, label))
        return self

    def hline(self, y, color=COLORS[1], dash="4,3", label=None, width=1.1):
        if y is not None and (not self.ylog or y > 0):
            self.items.append(("h", y, color, dash, label, width))
        return self

    def vline(self, x, color=COLORS[1], dash="4,3", label=None, width=1.1):
        if x is not None and (not self.xlog or x > 0):
            self.items.append(("v", x, color, dash, label, width))
        return self

    def bars(self, edges, counts, color="#9ecae1"):
        self.items.append(("bars", list(edges), list(counts), color))
        return self

    # ---------------------------------------------------------------- escala
    def _ranges(self):
        xs, ys = [], []
        for it in self.items:
            if it[0] in ("pts", "line"):
                xs += [self._tx(x) for x, _ in it[1]]
                ys += [self._ty(y) for _, y in it[1]]
            elif it[0] == "h":
                ys.append(self._ty(it[1]))
            elif it[0] == "v":
                xs.append(self._tx(it[1]))
            elif it[0] == "bars":
                xs += [self._tx(e) for e in it[1] if not self.xlog or e > 0]
                ys += [0.0] + list(it[2])
        if self.xr is None:
            self.xr = (min(xs), max(xs)) if xs else (0.0, 1.0)
        if self.yr is None:
            self.yr = (min(ys), max(ys)) if ys else (0.0, 1.0)

        def pad(r):
            lo, hi = r
            if hi - lo < 1e-12:
                lo, hi = lo - 0.5, hi + 0.5
            d = (hi - lo) * 0.04
            return lo - d, hi + d
        self.xr, self.yr = pad(self.xr), pad(self.yr)

    def _px(self, tx):
        L, R, _, _ = self.m
        return L + (tx - self.xr[0]) / (self.xr[1] - self.xr[0]) * (self.w - L - R)

    def _py(self, ty):
        _, _, T, B = self.m
        return self.h - B - (ty - self.yr[0]) / (self.yr[1] - self.yr[0]) * (self.h - T - B)

    def _ticks(self, r, log):
        if log:
            lo, hi = math.floor(r[0]), math.ceil(r[1])
            ts = [float(e) for e in range(int(lo), int(hi) + 1) if r[0] <= e <= r[1]]
            if len(ts) < 3:     # faixa estreita: 1-2-5
                ts = sorted({math.log10(m * 10 ** e) for e in range(int(lo) - 1, int(hi) + 1) for m in (1, 2, 5)
                             if r[0] <= math.log10(m * 10 ** e) <= r[1]})
            return [(t, fmt(10 ** t)) for t in ts]
        return [(t, fmt(t)) for t in _nice(r[0], r[1])]

    # ---------------------------------------------------------------- saída
    def svg(self):
        self._ranges()
        L, R, T, B = self.m
        o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
             f'viewBox="0 0 {self.w} {self.h}" style="font-family:Segoe UI,Helvetica,Arial,sans-serif;font-size:10px">',
             f'<rect x="{L}" y="{T}" width="{self.w - L - R}" height="{self.h - T - B}" fill="#fff" stroke="#bbb"/>']
        if self.title:
            o.append(f'<text x="{L}" y="{T - 10}" font-size="12" font-weight="bold" fill="#222">'
                     f'{html.escape(self.title)}</text>')
        xt = [(t if not self.xlog else t, lab) for t, lab in (
            [(self._tx(v), lab) for v, lab in zip(self.xticks, self.xtick_labels)] if self.xticks is not None
            else self._ticks(self.xr, self.xlog))]
        for t, lab in xt:
            if not (self.xr[0] <= t <= self.xr[1]):
                continue
            x = self._px(t)
            o.append(f'<line x1="{x:.1f}" y1="{T}" x2="{x:.1f}" y2="{self.h - B}" stroke="#eee"/>')
            o.append(f'<text x="{x:.1f}" y="{self.h - B + 13}" text-anchor="middle" fill="#444">{html.escape(lab)}</text>')
        for t, lab in self._ticks(self.yr, self.ylog):
            y = self._py(t)
            o.append(f'<line x1="{L}" y1="{y:.1f}" x2="{self.w - R}" y2="{y:.1f}" stroke="#eee"/>')
            o.append(f'<text x="{L - 4}" y="{y + 3:.1f}" text-anchor="end" fill="#444">{html.escape(lab)}</text>')
        legend = []
        for it in self.items:
            k = it[0]
            if k == "bars":
                _, edges, counts, color = it
                for i, c in enumerate(counts):
                    if self.xlog and (edges[i] <= 0 or edges[i + 1] <= 0):
                        continue
                    x0, x1 = self._px(self._tx(edges[i])), self._px(self._tx(edges[i + 1]))
                    y0, y1 = self._py(0.0), self._py(c)
                    o.append(f'<rect x="{x0:.1f}" y="{y1:.1f}" width="{max(x1 - x0 - 0.6, 0.5):.1f}" '
                             f'height="{max(y0 - y1, 0):.1f}" fill="{color}" stroke="#6baed6" stroke-width="0.4"/>')
            elif k == "line":
                _, pts, color, width, dash, label = it
                if len(pts) >= 2:
                    d = " ".join(f"{self._px(self._tx(x)):.1f},{self._py(self._ty(y)):.1f}" for x, y in pts)
                    da = f' stroke-dasharray="{dash}"' if dash else ""
                    o.append(f'<polyline points="{d}" fill="none" stroke="{color}" stroke-width="{width}"{da}/>')
                if label:
                    legend.append((color, label, "line", dash))
            elif k == "pts":
                _, pts, color, r, label, hollow = it
                fill = "none" if hollow else color
                for x, y in pts:
                    o.append(f'<circle cx="{self._px(self._tx(x)):.1f}" cy="{self._py(self._ty(y)):.1f}" r="{r}" '
                             f'fill="{fill}" fill-opacity="0.8" stroke="{color}" stroke-width="0.6"/>')
                if label:
                    legend.append((color, label, "pt", None))
            elif k == "h":
                _, yv, color, dash, label, width = it
                y = self._py(self._ty(yv))
                if T <= y <= self.h - B:
                    o.append(f'<line x1="{L}" y1="{y:.1f}" x2="{self.w - R}" y2="{y:.1f}" stroke="{color}" '
                             f'stroke-width="{width}" stroke-dasharray="{dash or ""}"/>')
                    if label:
                        o.append(f'<text x="{self.w - R - 3}" y="{y - 3:.1f}" text-anchor="end" fill="{color}">'
                                 f'{html.escape(label)}</text>')
            elif k == "v":
                _, xv, color, dash, label, width = it
                x = self._px(self._tx(xv))
                if L <= x <= self.w - R:
                    o.append(f'<line x1="{x:.1f}" y1="{T}" x2="{x:.1f}" y2="{self.h - B}" stroke="{color}" '
                             f'stroke-width="{width}" stroke-dasharray="{dash or ""}"/>')
                    if label:
                        o.append(f'<text x="{x + 3:.1f}" y="{T + 11}" fill="{color}" '
                                 f'transform="rotate(0)">{html.escape(label)}</text>')
        for i, (color, label, kind, dash) in enumerate(legend):
            y = T + 12 + i * 13
            x = L + 8
            if kind == "line":
                da = f' stroke-dasharray="{dash}"' if dash else ""
                o.append(f'<line x1="{x}" y1="{y - 3}" x2="{x + 16}" y2="{y - 3}" stroke="{color}" stroke-width="1.6"{da}/>')
            else:
                o.append(f'<circle cx="{x + 8}" cy="{y - 3}" r="3" fill="{color}"/>')
            o.append(f'<text x="{x + 20}" y="{y}" fill="#333">{html.escape(label)}</text>')
        if self.xlabel:
            o.append(f'<text x="{(L + self.w - R) / 2:.0f}" y="{self.h - 6}" text-anchor="middle" fill="#333">'
                     f'{html.escape(self.xlabel)}</text>')
        if self.ylabel:
            cy = (T + self.h - B) / 2
            o.append(f'<text x="12" y="{cy:.0f}" text-anchor="middle" fill="#333" '
                     f'transform="rotate(-90 12 {cy:.0f})">{html.escape(self.ylabel)}</text>')
        o.append("</svg>")
        return "".join(o)


# ----------------------------------------------------------------------
# Estatística de apoio (sem scipy)
# ----------------------------------------------------------------------
def norm_ppf(p):
    """Inversa da normal padrão (aproximação de Acklam, erro < 1e-9)."""
    if p <= 0:
        return -8.0
    if p >= 1:
        return 8.0
    a = (-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02, 1.383577518672690e+02,
         -3.066479806614716e+01, 2.506628277459239e+00)
    b = (-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02, 6.680131188771972e+01,
         -1.328068155288572e+01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00, -2.549732539343734e+00,
         4.374664141464968e+00, 2.938163982698783e+00)
    d = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00, 3.754408661907416e+00)
    lo, hi = 0.02425, 1 - 0.02425
    if p < lo:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
               ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    if p > hi:
        q = math.sqrt(-2 * math.log(1 - p))
        return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
            ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / \
           (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)


PROB_TICKS = [(0.01, "1"), (0.05, "5"), (0.1, "10"), (0.25, "25"), (0.5, "50"), (0.75, "75"), (0.9, "90"),
              (0.95, "95"), (0.99, "99"), (0.999, "99,9")]


def probability_plot(values, title, unit="", lines=()):
    """Gráfico de probabilidade acumulada (valor em log × percentil em escala normal)."""
    v = sorted(x for x in values if x is not None and x > 0)
    n = len(v)
    if n < 3:
        return ""
    q = [norm_ppf((i + 0.5) / n) for i in range(n)]
    p = Plot(title, "probabilidade acumulada (%)", unit, ylog=True)
    p.points(q, v, r=2.0)
    p.xticks = [norm_ppf(t) for t, _ in PROB_TICKS]
    p.xtick_labels = [lab for _, lab in PROB_TICKS]
    for i, (val, lab) in enumerate(lines):
        p.hline(val, COLORS[1 + i % (len(COLORS) - 1)], label=lab)
    return p.svg()


def histogram(values, title, unit="", nbins=24, lines=()):
    """Histograma em escala log10 (dados geoquímicos são assimétricos)."""
    v = [x for x in values if x is not None and x > 0]
    if len(v) < 3:
        return ""
    lo, hi = math.log10(min(v)), math.log10(max(v))
    if hi - lo < 1e-9:
        hi = lo + 0.5
    edges = [10 ** (lo + (hi - lo) * i / nbins) for i in range(nbins + 1)]
    counts = [0] * nbins
    for x in v:
        k = min(int((math.log10(x) - lo) / (hi - lo) * nbins), nbins - 1)
        counts[k] += 1
    p = Plot(title, unit, tr_("nº de amostras"), xlog=True)
    p.bars(edges, counts)
    for i, (val, lab) in enumerate(lines):
        p.vline(val, COLORS[1 + i % (len(COLORS) - 1)], label=None)
    return p.svg()


def legend_html(lines):
    return "".join(f'<span style="color:{COLORS[1 + i % (len(COLORS) - 1)]};margin-right:12px">— '
                   f'{html.escape(lab)} ({fmt(val)})</span>' for i, (val, lab) in enumerate(lines))
