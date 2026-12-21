# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Validações do banco de sondagem (puro Python, sem QGIS).

Cada função recebe linhas como dicts de texto (formulário ou planilha) e
devolve (linhas_validas, problemas). Um problema é
{"line": n, "hole_id": h, "msg": texto}.
"""
from .i18n import tr_
import re
from datetime import date, datetime

from .crs import parse_zone

DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d.%m.%Y")
# análises que podem ser negativas (perda ao fogo negativa = ganho de massa por oxidação do Fe2+)
NEG_OK = {"LOI", "PPC", "PF"}
LENGTH_TOL = 0.5   # m de tolerância entre profundidade e comprimento do furo


def to_float(value):
    """'1.234,5' / '1234,5' / '1,234.5' / '1234.5' -> float. Vazio -> None."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().replace(" ", "")
    if s == "" or s.lower() in ("na", "n/a", "null", "none", "-"):
        return None
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")    # 1.234,5
        else:
            s = s.replace(",", "")                      # 1,234.5
    elif "," in s:
        s = s.replace(",", ".")
    return float(s)          # ValueError se não for número


def to_date(value):
    """Data em texto -> 'AAAA-MM-DD'. Vazio -> None. ValueError se inválida."""
    if value is None or str(value).strip() == "":
        return None
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y-%m-%d")
    s = str(value).strip().split(" ")[0].split("T")[0]
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise ValueError(tr_("data inválida '{0}' (use AAAA-MM-DD ou DD/MM/AAAA)").format(value))


def clean_hole(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _num(row, field, problems, line, hole, required=False, lo=None, hi=None, label=None):
    label = label or field
    raw = row.get(field)
    try:
        v = to_float(raw)
    except ValueError:
        problems.append({"line": line, "hole_id": hole, "msg": tr_("{0} não numérico: '{1}'").format(label, raw)})
        return None, False
    if v is None:
        if required:
            problems.append({"line": line, "hole_id": hole, "msg": tr_("{0} obrigatório").format(label)})
            return None, False
        return None, True
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        problems.append({"line": line, "hole_id": hole,
                         "msg": tr_("{0} = {1} fora do intervalo [{2}, {3}]").format(label, v, lo, hi)})
        return v, False
    return v, True


# ----------------------------------------------------------------------
def validate_collars(rows, existing_holes=(), default_datum="", default_zone="",
                     first_line=2):
    """Valida furos. `existing_holes` = HOLE-IDs já no banco."""
    valid, problems = [], []
    seen = set(existing_holes)
    for i, row in enumerate(rows):
        line = first_line + i
        hole = clean_hole(row.get("hole_id"))
        ok = True
        if not hole:
            problems.append({"line": line, "hole_id": "", "msg": "HOLE-ID vazio"})
            continue
        if hole in seen:
            problems.append({"line": line, "hole_id": hole, "msg": tr_("HOLE-ID duplicado (já existe)")})
            continue
        x, o1 = _num(row, "x", problems, line, hole, required=True, label="X")
        y, o2 = _num(row, "y", problems, line, hole, required=True, label="Y")
        z, o3 = _num(row, "z", problems, line, hole, label="Z")
        az, o4 = _num(row, "azimuth", problems, line, hole, lo=0, hi=360, label="Azimute")
        dip, o5 = _num(row, "dip", problems, line, hole, lo=-90, hi=90, label="Dip")
        le, o6 = _num(row, "length", problems, line, hole, lo=0, label="Comprimento")
        ok = all((o1, o2, o3, o4, o5, o6))
        if le is not None and le == 0:
            problems.append({"line": line, "hole_id": hole, "msg": "Comprimento = 0"})
            ok = False

        datum = (row.get("datum") or default_datum or "").strip()
        zone = (row.get("utm_zone") or default_zone or "").strip().upper()
        try:
            parse_zone(zone)
        except ValueError as e:
            problems.append({"line": line, "hole_id": hole, "msg": f"Zona UTM: {e}"})
            ok = False
        if not datum:
            problems.append({"line": line, "hole_id": hole, "msg": "Datum vazio"})
            ok = False
        if ok and x is not None and not (100000 <= x <= 900000):
            problems.append({"line": line, "hole_id": hole,
                             "msg": tr_("X = {0} não parece UTM (esperado 100 000–900 000)").format(x)})
            ok = False
        if ok and y is not None and not (0 <= y <= 10000000):
            problems.append({"line": line, "hole_id": hole,
                             "msg": tr_("Y = {0} não parece UTM (esperado 0–10 000 000)").format(y)})
            ok = False

        # data inválida (ex.: 31/06) não barra o furo: fica vazia e vira aviso
        dates = []
        for fld, label in (("start_date", tr_("início")), ("end_date", tr_("término"))):
            try:
                dates.append(to_date(row.get(fld)))
            except ValueError as e:
                dates.append(None)
                problems.append({"line": line, "hole_id": hole, "level": "aviso",
                                 "msg": tr_("Aviso: data de {0} ignorada – {1}").format(label, e)})
        d0, d1 = dates
        if d0 and d1 and d1 < d0:
            problems.append({"line": line, "hole_id": hole, "level": "aviso",
                             "msg": tr_("Aviso: data final antes da inicial (datas mantidas)")})

        if not ok:
            continue
        seen.add(hole)
        out = {k: (str(v).strip() if v is not None else None) for k, v in row.items()}
        from .schema import hole_type
        out["hole_type"] = hole_type(row.get("hole_type"))
        out.update({"hole_id": hole, "x": x, "y": y, "z": z, "azimuth": az, "dip": dip,
                    "length": le, "datum": datum, "utm_zone": zone,
                    "start_date": d0, "end_date": d1})
        valid.append(out)
    return valid, problems


# ----------------------------------------------------------------------
def validate_survey(rows, holes, existing=(), first_line=2):
    """`holes` = {hole_id: length}; `existing` = [(hole_id, depth)] já no banco."""
    valid, problems = [], []
    seen = {(h, round(d, 3)) for h, d in existing if d is not None}
    for i, row in enumerate(rows):
        line = first_line + i
        hole = clean_hole(row.get("hole_id"))
        if hole not in holes:
            problems.append({"line": line, "hole_id": hole, "msg": tr_("HOLE-ID não cadastrado no collar")})
            continue
        depth, o1 = _num(row, "depth", problems, line, hole, required=True, lo=0, label="Profundidade")
        az, o2 = _num(row, "azimuth", problems, line, hole, lo=0, hi=360, label="Azimute")
        dip, o3 = _num(row, "dip", problems, line, hole, lo=-90, hi=90, label="Dip")
        if not (o1 and o2 and o3):
            continue
        le = holes.get(hole)
        if le and depth > le + LENGTH_TOL:
            problems.append({"line": line, "hole_id": hole,
                             "msg": tr_("Profundidade {0} maior que o comprimento do furo ({1})").format(depth, le)})
            continue
        key = (hole, round(depth, 3))
        if key in seen:
            problems.append({"line": line, "hole_id": hole, "msg": tr_("Leitura repetida em {0} m").format(depth)})
            continue
        seen.add(key)
        valid.append({"hole_id": hole, "depth": depth, "azimuth": az, "dip": dip})
    return valid, problems


# ----------------------------------------------------------------------
def validate_intervals(rows, holes, existing=(), group_field=None, first_line=2,
                       extra_numeric=()):
    """Valida intervalos de/até (litho ou assays).

    - HOLE-ID cadastrado; from < to; to <= comprimento do furo
    - sem sobreposição dentro do mesmo furo (e do mesmo `group_field`,
      ex.: 'element' nos assays) — inclusive com o que já está no banco.
    `existing` = [(hole_id, group, from, to)].
    """
    valid, problems = [], []
    taken = {}
    for h, g, a, b in existing:
        if a is not None and b is not None:
            taken.setdefault((h, g), []).append((a, b, "banco"))

    for i, row in enumerate(rows):
        line = first_line + i
        hole = clean_hole(row.get("hole_id"))
        if hole not in holes:
            problems.append({"line": line, "hole_id": hole, "msg": tr_("HOLE-ID não cadastrado no collar")})
            continue
        a, o1 = _num(row, "from_m", problems, line, hole, required=True, lo=0, label=tr_("De (from)"))
        b, o2 = _num(row, "to_m", problems, line, hole, required=True, lo=0, label=tr_("Até (to)"))
        oks = [o1, o2]
        extras = {}
        for fld in extra_numeric:
            raw = str(row.get(fld) or "").strip()
            if fld == "grade" and raw[:1] in "<>":
                # '<0,005' → metade do limite de detecção; '>10000' → o limite superior
                try:
                    lim = to_float(raw[1:])
                except ValueError:
                    lim = None
                if lim is not None:
                    row = dict(row, **{fld: lim / 2.0 if raw[0] == "<" else lim})
            v, o = _num(row, fld, problems, line, hole, label=fld)
            if fld == "grade" and v is not None and v < 0 and str(row.get("element") or "").upper() not in NEG_OK:
                problems.append({"line": line, "hole_id": hole,
                                 "msg": tr_("teor negativo ({0}) – use '<LD' para valores abaixo do limite de detecção").format(v)})
                o = False
            extras[fld] = v
            oks.append(o)
        if not all(oks):
            continue
        if b <= a:
            problems.append({"line": line, "hole_id": hole, "msg": f"Intervalo invertido/nulo: {a}–{b}"})
            continue
        le = holes.get(hole)
        if le and b > le + LENGTH_TOL:
            problems.append({"line": line, "hole_id": hole,
                             "msg": tr_("Até = {0} passa do comprimento do furo ({1})").format(b, le)})
            continue
        g = (row.get(group_field) or "").strip() if group_field else None
        clash = next((t for t in taken.get((hole, g), []) if a < t[1] - 1e-6 and b > t[0] + 1e-6), None)
        if clash:
            where = tr_("no banco") if clash[2] == "banco" else tr_("na linha {0}").format(clash[2])
            problems.append({"line": line, "hole_id": hole,
                             "msg": tr_("Intervalo {0}–{1} sobrepõe {2}–{3} {4}").format(a, b, clash[0], clash[1], where)})
            continue
        taken.setdefault((hole, g), []).append((a, b, line))
        out = {k: (str(v).strip() if v is not None else None) for k, v in row.items()}
        out.update({"hole_id": hole, "from_m": a, "to_m": b})
        out.update(extras)
        valid.append(out)
    return valid, problems
