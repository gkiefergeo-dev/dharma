# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Busca nos processos minerários do SIGMINE (ANM).

Filtros combináveis (todos com E lógico entre si; dentro de um mesmo campo, vírgula/";"/linha = OU):
- **processo**: "999.123/2015", "999123/2015", só o número ("999123") ou só "/2015"; lista colada de qualquer jeito;
- **titular**: contém / todas as palavras / começa com, sem diferenciar acentos e maiúsculas;
- **CPF/CNPJ**: o SIGMINE público não traz o documento do titular. O filtro funciona quando a base tem uma coluna
  de documento (CNPJ, CPF_CNPJ…) ou quando o usuário carrega uma tabela própria processo → CPF/CNPJ
  (`load_documents`). O CNPJ é conferido pelos dígitos verificadores;
- **substância, fase, uso, UF**: listas (OU dentro da lista);
- **último evento**: texto contido e/ou data mínima do evento (a data vem do próprio texto "… EM dd/mm/aaaa");
- **ano** e **área (ha)**: faixas;
- **espacial**: qualquer geometria (ponto, área do projeto, feições de uma camada, extensão do mapa, processo,
  município) com buffer em km; modo "toca" ou "dentro".

O índice de atributos (sem geometria) é lido uma vez por versão do SIGMINE e guardado em cache ao lado do
GeoPackage (`<arquivo>.dharma_idx.json.gz`); as geometrias só são lidas para o filtro espacial e para os resultados.
Só GDAL/OGR e biblioteca padrão.
"""
from .i18n import tr_
import datetime
import math
import os
import gzip
import json
import re
import unicodedata

from osgeo import ogr, osr

ogr.UseExceptions()

LAYER = "processos_minerarios"
FIELDS = [("processo", "PROCESSO"), ("numero", "NUMERO"), ("ano", "ANO"), ("area_ha", "AREA_HA"),
          ("fase", "FASE"), ("ult_evento", "ULT_EVENTO"), ("titular", "NOME"), ("substancia", "SUBS"),
          ("uso", "USO"), ("uf", "UF")]
DOC_FIELDS = ("CNPJ", "CPF_CNPJ", "CPFCNPJ", "CPF/CNPJ", "DOCUMENTO", "CNPJ_TITULAR", "CPF_CNPJ_TITULAR")
IDX_VERSION = 3
_RE_DATE = re.compile(r"(\d{2})/(\d{2})/(\d{4})")
_CACHE = {}


def norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().upper()
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9/ ]", " ", s)).strip()


def digits(s):
    return re.sub(r"\D", "", str(s or ""))


def cnpj_ok(d):
    d = digits(d)
    if len(d) != 14 or d == d[0] * 14:
        return False
    def dv(base, pesos):
        s = sum(int(a) * b for a, b in zip(base, pesos)) % 11
        return "0" if s < 2 else str(11 - s)
    p1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    p2 = [6] + p1
    return d[12] == dv(d[:12], p1) and d[13] == dv(d[:13], p2)


def cpf_ok(d):
    d = digits(d)
    if len(d) != 11 or d == d[0] * 11:
        return False
    for n in (9, 10):
        s = sum(int(d[i]) * (n + 1 - i) for i in range(n)) * 10 % 11
        if s % 10 != int(d[n]):
            return False
    return True


def fmt_doc(d):
    d = digits(d)
    if len(d) == 14:
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    if len(d) == 11:
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    return d


def event_date(txt):
    m = _RE_DATE.search(str(txt or ""))
    if not m:
        return None
    try:
        return datetime.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def parse_process_terms(text):
    """Texto livre → [(numero ou None, ano ou None)]. '999.123/2015' · '999123' · '/2015' · '9991232015'."""
    out = []
    for tok in re.split(r"[,;\n\t]+|\s{2,}", str(text or "")):
        tok = tok.strip()
        if not tok:
            continue
        m = re.match(r"^\s*([\d.\s]*)\s*[/\-]\s*(\d{4})\s*$", tok)
        if m:
            num = digits(m.group(1))
            out.append((int(num) if num else None, int(m.group(2))))
            continue
        d = digits(tok)
        if len(d) == 10 and d[-4:].startswith(("19", "20")):
            out.append((int(d[:-4]), int(d[-4:])))
        elif d:
            out.append((int(d), None))
    return out


# ----------------------------------------------------------------------
# Índice de atributos
# ----------------------------------------------------------------------
class Index:
    def __init__(self, path, layer=None):
        self.path = path
        self.layer_name = layer
        self.rows = []          # [dict]
        self.doc_field = None
        self.docs = {}          # processo normalizado → (doc, titular) de tabela externa
        self.srs_wkt = None
        self._load()

    # --- leitura / cache
    def _cache_path(self):
        return self.path + ".dharma_idx.json.gz"

    def _load(self):
        st = os.stat(self.path)
        key = [IDX_VERSION, st.st_size, int(st.st_mtime)]
        cp = self._cache_path()
        try:
            with gzip.open(cp, "rt", encoding="utf-8") as fh:
                data = json.load(fh)
            if data.get("key") == key:
                self.rows, self.doc_field, self.srs_wkt = data["rows"], data["doc_field"], data["srs"]
                return
        except (OSError, EOFError, ValueError, KeyError, AttributeError):
            pass
        ds = ogr.Open(self.path)
        lyr = ds.GetLayerByName(self.layer_name or LAYER) or ds.GetLayer(0)
        d = lyr.GetLayerDefn()
        names = {d.GetFieldDefn(i).GetName().upper(): d.GetFieldDefn(i).GetName() for i in range(d.GetFieldCount())}
        if "PROCESSO" not in names and not {"NUMERO", "ANO"} <= set(names):
            raise ValueError(tr_("a camada não parece ser o SIGMINE (sem PROCESSO / NUMERO e ANO)"))
        self.doc_field = next((names[k] for k in DOC_FIELDS if k in names), None)
        srs = lyr.GetSpatialRef()
        self.srs_wkt = srs.ExportToWkt() if srs else None
        lyr.SetIgnoredFields(["OGR_GEOMETRY"])
        get = {k: names.get(src) for k, src in FIELDS}
        rows = []
        for f in lyr:
            r = {"fid": f.GetFID()}
            for k, src in get.items():
                r[k] = f.GetField(src) if src else None
            if not r["processo"] and r["numero"] is not None:
                r["processo"] = f"{r['numero']}/{r['ano']}"
            if r["numero"] is None or r["ano"] is None:
                m = re.match(r"^\s*([\d.]+)\s*/\s*(\d{4})", str(r["processo"] or ""))
                if m:
                    r["numero"], r["ano"] = int(digits(m.group(1))), int(m.group(2))
            r["doc"] = digits(f.GetField(self.doc_field)) if self.doc_field else ""
            r["n_tit"] = norm(r["titular"])
            r["n_sub"] = norm(r["substancia"])
            r["n_evt"] = norm(r["ult_evento"])
            ed = event_date(r["ult_evento"])
            r["evt_date"] = ed.toordinal() if ed else None
            rows.append(r)
        self.rows = rows
        try:
            with gzip.open(cp, "wt", encoding="utf-8", compresslevel=3) as fh:
                json.dump({"key": key, "rows": rows, "doc_field": self.doc_field, "srs": self.srs_wkt}, fh,
                          ensure_ascii=False, separators=(",", ":"))
        except OSError:
            pass                                # pasta só de leitura: segue sem cache

    def srs(self):
        s = osr.SpatialReference()
        if self.srs_wkt:
            s.ImportFromWkt(self.srs_wkt)
        else:
            s.ImportFromEPSG(4674)
        s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        return s

    # --- listas para os filtros
    def distinct(self, key, split_subs=False):
        vals = {}
        for r in self.rows:
            v = r.get(key)
            if not v:
                continue
            parts = re.split(r"\s*[,;]\s*", v) if split_subs else [v]
            for p in parts:
                vals[p] = vals.get(p, 0) + 1
        return sorted(vals.items(), key=lambda kv: (-kv[1], kv[0]))

    def has_documents(self):
        return bool(self.doc_field or self.docs)

    def load_documents(self, headers, data):
        """Tabela própria processo → CPF/CNPJ (e titular opcional). Devolve nº de linhas lidas."""
        hn = {norm(h).replace(" ", "_"): h for h in headers}
        kp = next((hn[k] for k in hn if k.startswith("PROCESSO") or k in ("PROC", "NUMERO_PROCESSO")), None)
        kd = next((hn[k] for k in hn if any(x in k for x in ("CNPJ", "CPF", "DOCUMENTO"))), None)
        kt = next((hn[k] for k in hn if k in ("TITULAR", "NOME", "RAZAO_SOCIAL")), None)
        if not kp or not kd:
            raise ValueError(tr_("a tabela precisa das colunas PROCESSO e CNPJ (ou CPF/CNPJ)"))
        n = 0
        for row in data:
            terms = parse_process_terms(row.get(kp))
            if not terms or terms[0][0] is None or terms[0][1] is None:
                continue
            self.docs[terms[0]] = (digits(row.get(kd)), row.get(kt) if kt else "")
            n += 1
        return n

    def doc_of(self, r):
        if r.get("doc"):
            return r["doc"]
        d = self.docs.get((r.get("numero"), r.get("ano")))
        return d[0] if d else ""


def open_index(path, layer=None):
    st = os.stat(path)
    k = (os.path.abspath(path), st.st_size, int(st.st_mtime))
    if k not in _CACHE:
        _CACHE.clear()
        _CACHE[k] = Index(path, layer)
    return _CACHE[k]


# ----------------------------------------------------------------------
# Filtros
# ----------------------------------------------------------------------
def _terms(text):
    return [t.strip() for t in re.split(r"[;\n]+|\s*,\s*", str(text or "")) if t.strip()]


def match_titular(r, terms, mode):
    if not terms:
        return True
    t = r["n_tit"]
    for q in terms:
        nq = norm(q)
        if not nq:
            continue
        if mode == "starts" and t.startswith(nq):
            return True
        if mode == "all" and all(w in t.split() or w in t for w in nq.split()):
            return True
        if mode == "contains" and nq in t:
            return True
        if mode == "exact" and t == nq:
            return True
    return False


def spatial_fids(idx, geom, mode="intersects"):
    """FIDs dos processos que tocam (ou estão dentro de) geom (no SRS do SIGMINE)."""
    ds = ogr.Open(idx.path)
    lyr = ds.GetLayerByName(idx.layer_name or LAYER) or ds.GetLayer(0)
    lyr.SetSpatialFilter(geom)
    out = set()
    prep = geom
    for f in lyr:
        g = f.GetGeometryRef()
        if g is None:
            continue
        ok = g.Within(prep) if mode == "within" else g.Intersects(prep)
        if ok:
            out.add(f.GetFID())
    lyr.SetSpatialFilter(None)
    return out


def search(idx, q, limit=None):
    """q: dict com chaves processos, titular, titular_mode, documento, substancias, fases, usos, ufs, evento,
    evento_desde (date), ano_min, ano_max, area_min, area_max, geom (ogr, SRS do SIGMINE), geom_mode."""
    procs = parse_process_terms(q.get("processos"))
    tit = _terms(q.get("titular"))
    tmode = q.get("titular_mode") or "contains"
    doc = digits(q.get("documento"))
    subs = [norm(s) for s in q.get("substancias") or []]
    fases = set(q.get("fases") or [])
    usos = set(q.get("usos") or [])
    ufs = set(q.get("ufs") or [])
    evt = norm(q.get("evento"))
    evt_from = q.get("evento_desde")
    evt_from = evt_from.toordinal() if evt_from else None
    a0, a1 = q.get("ano_min"), q.get("ano_max")
    h0, h1 = q.get("area_min"), q.get("area_max")
    fids = spatial_fids(idx, q["geom"], q.get("geom_mode") or "intersects") if q.get("geom") is not None else None
    out = []
    for r in idx.rows:
        if fids is not None and r["fid"] not in fids:
            continue
        if procs:
            ok = False
            for n, a in procs:
                if (n is None or r["numero"] == n) and (a is None or r["ano"] == a):
                    ok = True
                    break
            if not ok:
                continue
        if tit and not match_titular(r, tit, tmode):
            continue
        if doc:
            d = idx.doc_of(r)
            if not (d and (d.startswith(doc) if len(doc) < 11 else d == doc)):
                continue
        if subs and not any(s in r["n_sub"] for s in subs):
            continue
        if fases and r["fase"] not in fases:
            continue
        if usos and r["uso"] not in usos:
            continue
        if ufs and r["uf"] not in ufs:
            continue
        if evt and evt not in r["n_evt"]:
            continue
        if evt_from and (r["evt_date"] is None or r["evt_date"] < evt_from):
            continue
        if a0 and (r["ano"] or 0) < a0 or a1 and (r["ano"] or 9999) > a1:
            continue
        a = r["area_ha"] or 0
        if h0 and a < h0 or h1 and a > h1:
            continue
        out.append(r)
    return merge_parts(out)[:limit] if limit else merge_parts(out)


def merge_parts(rows):
    """Um processo com vários polígonos vira uma linha (área somada; 'fids' com todas as partes)."""
    out, seen = [], {}
    for r in rows:
        k = (r["numero"], r["ano"]) if r["numero"] is not None else ("fid", r["fid"])
        if k in seen:
            m = seen[k]
            m["fids"].append(r["fid"])
            m["area_ha"] = (m["area_ha"] or 0) + (r["area_ha"] or 0)
            m["partes"] += 1
            continue
        m = dict(r)
        m["fids"], m["partes"] = [r["fid"]], 1
        seen[k] = m
        out.append(m)
    return out


def fmt_proc(numero, ano):
    return f"{numero // 1000}.{numero % 1000:03d}/{ano}" if numero is not None and ano else ""


def summary(rows, idx=None, top=8):
    def count(key):
        c = {}
        for r in rows:
            c[r.get(key) or "—"] = c.get(r.get(key) or "—", 0) + 1
        return sorted(c.items(), key=lambda kv: -kv[1])[:top]
    area = sum(r["area_ha"] or 0 for r in rows)
    tit = {}
    for r in rows:
        t = r.get("titular") or "—"
        n, a = tit.get(t, (0, 0.0))
        tit[t] = (n + 1, a + (r["area_ha"] or 0))
    return {"n": len(rows), "area_ha": area, "titulares": sorted(tit.items(), key=lambda kv: -kv[1][1])[:top],
            "n_titulares": len(tit), "substancias": count("substancia"), "fases": count("fase"), "ufs": count("uf")}


# ----------------------------------------------------------------------
# Geometrias auxiliares
# ----------------------------------------------------------------------
def utm_for(lon, lat):
    zone = int((lon + 180) // 6) + 1
    return (31960 + zone) if lat < 0 and 17 <= zone <= 25 else (32700 + zone if lat < 0 else 32600 + zone)


def buffer_geom(geom, src_srs, km, out_srs):
    """Buffer em km calculado num UTM (SIRGAS 2000 quando couber) e devolvido em out_srs."""
    g = geom.Clone()
    g.AssignSpatialReference(src_srs)
    geo = osr.SpatialReference()
    geo.ImportFromEPSG(4674)
    geo.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    c = g.Centroid()
    c.AssignSpatialReference(src_srs)
    c.TransformTo(geo)
    utm = osr.SpatialReference()
    utm.ImportFromEPSG(utm_for(c.GetX(), c.GetY()))
    utm.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    g.TransformTo(utm)
    if km and km > 0:
        g = g.Buffer(km * 1000.0, 24)
        g.AssignSpatialReference(utm)
    elif g.GetGeometryType() in (ogr.wkbPoint, ogr.wkbPoint25D):
        g = g.Buffer(1.0, 8)
        g.AssignSpatialReference(utm)
    g.TransformTo(out_srs)
    return g


def process_geom(idx, numero, ano):
    ds = ogr.Open(idx.path)
    lyr = ds.GetLayerByName(idx.layer_name or LAYER) or ds.GetLayer(0)
    fids = [r["fid"] for r in idx.rows if r["numero"] == numero and r["ano"] == ano]
    geoms = []
    for fid in fids:
        f = lyr.GetFeature(fid)
        if f and f.GetGeometryRef():
            geoms.append(f.GetGeometryRef().Clone())
    if not geoms:
        return None
    u = geoms[0]
    for g in geoms[1:]:
        u = u.Union(g)
    return u


def geometries(idx, rows):
    ds = ogr.Open(idx.path)
    lyr = ds.GetLayerByName(idx.layer_name or LAYER) or ds.GetLayer(0)
    out = {}
    for r in rows:
        g = None
        for fid in r.get("fids") or [r["fid"]]:
            f = lyr.GetFeature(fid)
            if f and f.GetGeometryRef():
                gg = f.GetGeometryRef().Clone()
                g = gg if g is None else g.Union(gg)
        if g is not None:
            out[r["fid"]] = g
    return out


# ----------------------------------------------------------------------
# Saídas
# ----------------------------------------------------------------------
COLS = [("processo", "Processo"), ("titular", "Titular"), ("doc", "CPF/CNPJ"), ("substancia", "Substância"),
        ("fase", "Fase"), ("area_ha", "Área (ha)"), ("ano", "Ano"), ("uf", "UF"), ("uso", "Uso"),
        ("ult_evento", "Último evento")]


def table_rows(idx, rows):
    out = []
    for r in rows:
        d = idx.doc_of(r) if idx else r.get("doc")
        out.append([r.get("processo"), r.get("titular"), fmt_doc(d) if d else "", r.get("substancia"), r.get("fase"),
                    round(r["area_ha"], 2) if r.get("area_ha") is not None else None, r.get("ano"), r.get("uf"),
                    r.get("uso"), r.get("ult_evento")])
    return out


def write_csv(path, idx, rows):
    import csv
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow([lab for _k, lab in COLS])
        w.writerows(table_rows(idx, rows))
    return path


def write_xlsx(path, idx, rows, query_text="", summ=None):
    from . import xlsx
    sheets = [{"name": tr_("Processos"), "headers": [lab for _k, lab in COLS], "rows": table_rows(idx, rows),
               "widths": [14, 40, 20, 28, 26, 11, 7, 6, 18, 60], "title": tr_("Busca SIGMINE – {0}").format(query_text)}]
    if summ:
        sheets.append({"name": "Titulares", "headers": ["Titular", tr_("Processos"), tr_("Área (ha)")],
                       "rows": [[t, n, round(a, 2)] for t, (n, a) in summ["titulares"]], "widths": [50, 12, 14]})
        sheets.append({"name": "Resumo", "headers": ["Item", tr_("Valor")], "widths": [24, 80],
                       "rows": [[tr_("Busca"), query_text], [tr_("Processos"), summ["n"]],
                                [tr_("Área total (ha)"), round(summ["area_ha"], 2)],
                                ["Titulares distintos", summ["n_titulares"]],
                                [tr_("Gerado em"), datetime.datetime.now().strftime("%d/%m/%Y %H:%M")]]})
    xlsx.write(path, sheets)
    return path


def write_gpkg(path, layer_name, idx, rows):
    geoms = geometries(idx, rows)
    drv = ogr.GetDriverByName("GPKG")
    ds = ogr.Open(path, 1) if os.path.exists(path) else drv.CreateDataSource(path)
    if ds.GetLayerByName(layer_name) is not None:
        ds.DeleteLayer(layer_name)
    lyr = ds.CreateLayer(layer_name, idx.srs(), ogr.wkbMultiPolygon, options=["GEOMETRY_NAME=geom"])
    types = {"area_ha": ogr.OFTReal, "ano": ogr.OFTInteger}
    for k, _lab in COLS:
        lyr.CreateField(ogr.FieldDefn(k, types.get(k, ogr.OFTString)))
    lyr.StartTransaction()
    for r, vals in zip(rows, table_rows(idx, rows)):
        f = ogr.Feature(lyr.GetLayerDefn())
        for (k, _l), v in zip(COLS, vals):
            if v is not None and v != "":
                f.SetField(k, v)
        g = geoms.get(r["fid"])
        if g is not None:
            f.SetGeometry(ogr.ForceToMultiPolygon(g))
        lyr.CreateFeature(f)
    lyr.CommitTransaction()
    ds = None
    return path


def describe(q):
    """Texto curto da busca (para relatório e título da camada)."""
    parts = []
    if q.get("processos"):
        parts.append(tr_("processo: {0}").format(q['processos']))
    if q.get("titular"):
        parts.append(f"titular: {q['titular']}")
    if q.get("documento"):
        parts.append(f"CPF/CNPJ: {fmt_doc(q['documento'])}")
    for k, lab in (("substancias", tr_("substância")), ("fases", "fase"), ("ufs", "UF"), ("usos", "uso")):
        if q.get(k):
            parts.append(f"{lab}: {', '.join(q[k])}")
    if q.get("evento"):
        parts.append(f"evento: {q['evento']}")
    if q.get("evento_desde"):
        parts.append(f"evento desde {q['evento_desde']:%d/%m/%Y}")
    if q.get("ano_min") or q.get("ano_max"):
        parts.append(f"ano {q.get('ano_min') or '…'}–{q.get('ano_max') or '…'}")
    if q.get("area_min") or q.get("area_max"):
        parts.append(tr_("área {0}–{1} ha").format(q.get('area_min') or 0, q.get('area_max') or '…'))
    if q.get("geom_label"):
        parts.append(q["geom_label"])
    return " · ".join(parts) or tr_("todos os processos")


def km_between(lon1, lat1, lon2, lat2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))
