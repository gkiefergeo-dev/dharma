# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Datum + zona UTM -> código EPSG.

Retorna (epsg, exato). "exato" = False quando o datum não tem tabela
conhecida e o DHARMA usa WGS84 UTM como aproximação (o usuário é avisado).
"""
from .i18n import tr_

# Datums oferecidos na interface (mesma lista da v0.5)
DATUMS_GLOBAL = [
    "SIRGAS2000", "WGS84", "SAD69", "PSAD56", "WGS72", "NAD83", "NAD27",
    "ETRS89", "ED50", "GDA94", "GDA2020",
    "RGF93", "OSGB36", "CH1903+", "TWD97", "TWD67", "JGD2000",
    "Pulkovo 1942", "Beijing 1954", "Hong Kong 1980", "NZGD2000",
    "AGD66", "AGD84", "POSGAR94", "Amersfoort", "Hito XVIII 1963",
    "Campo Inchauspe", "Nahrwan 1967", "Kandawala", "Indian 1975",
    "Guyane Francaise 1995", "Dealul Piscului 1970",
]

# (datum, hemisfério) -> (base EPSG, zona mínima, zona máxima); EPSG = base + zona
_UTM_TABLE = {
    ("SIRGAS2000", "S"): (31960, 17, 25),   # 31977 (17S) ... 31985 (25S)
    ("SIRGAS2000", "N"): (31954, 17, 22),   # 31971 (17N) ... 31976 (22N)
    ("SAD69", "S"): (29170, 17, 25),        # 29187 (17S) ... 29195 (25S)
    # (a v0.5 usava 29100+zona, que não existe para o sul -> caía em WGS84)
    ("SAD69", "N"): (29150, 18, 22),        # 29168 (18N) ... 29172 (22N)
    ("PSAD56", "S"): (24860, 17, 22),       # 24877 (17S) ... 24882 (22S)
    ("PSAD56", "N"): (24800, 17, 21),       # 24817 (17N) ... 24821 (21N)
    ("WGS84", "N"): (32600, 1, 60),
    ("WGS84", "S"): (32700, 1, 60),
    ("WGS72", "N"): (32200, 1, 60),
    ("WGS72", "S"): (32300, 1, 60),
    ("NAD83", "N"): (26900, 1, 23),
    ("NAD27", "N"): (26700, 1, 22),
    ("ETRS89", "N"): (25800, 28, 38),
    ("ED50", "N"): (23000, 28, 38),
    ("GDA94", "S"): (28300, 48, 58),
    ("GDA2020", "S"): (7800, 46, 59),
}


def _norm_datum(datum):
    return (datum or "").upper().replace(" ", "").replace("-", "").replace("_", "")


def parse_zone(zone):
    """'23S' -> (23, 'S'). Aceita '23 S', '23s', '-23' (sul). Lança ValueError."""
    z = (zone or "").strip().upper().replace(" ", "")
    if not z:
        raise ValueError("zona UTM vazia")
    if z.startswith("-"):
        num, hemi = int(z[1:]), "S"
    elif z[-1] in ("N", "S"):
        num, hemi = int(z[:-1]), z[-1]
    else:
        raise ValueError(tr_("zona UTM sem hemisfério (N/S): '{0}'").format(zone))
    if not 1 <= num <= 60:
        raise ValueError(tr_("zona UTM fora de 1–60: '{0}'").format(zone))
    return num, hemi


def utm_epsg(datum, zone):
    """Retorna (epsg, exato)."""
    num, hemi = parse_zone(zone)
    key = _norm_datum(datum)
    for (d, h), (base, zmin, zmax) in _UTM_TABLE.items():
        if _norm_datum(d) == key and h == hemi and zmin <= num <= zmax:
            return base + num, True
    # sem tabela: WGS84 UTM como aproximação
    return (32700 if hemi == "S" else 32600) + num, False


def all_utm_zones():
    return [f"{z}{h}" for h in ("S", "N") for z in range(1, 61)]


def utm_zone_from_lonlat(lon, lat):
    """Zona UTM de um ponto geográfico -> (número, 'N'/'S')."""
    num = int((lon + 180.0) // 6.0) + 1
    return max(1, min(60, num)), ("S" if lat < 0 else "N")


def sirgas_utm_epsg_from_lonlat(lon, lat):
    """EPSG SIRGAS 2000 / UTM para um ponto no Brasil (sul ou norte do Equador)."""
    num, hemi = utm_zone_from_lonlat(lon, lat)
    epsg, _ = utm_epsg("SIRGAS2000", f"{num}{hemi}")
    return epsg, f"{num}{hemi}"
