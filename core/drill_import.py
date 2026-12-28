# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Importação do banco de sondagem completo: as quatro tabelas usuais (Collar, Survey, Litho e
Assay) de uma vez, como saem de bancos de sondagem, softwares de modelagem, Excel ou outra fonte.

- reconhece cada arquivo (ou aba do Excel) pelo nome e pelos cabeçalhos;
- aceita o Assay no formato longo (uma linha por elemento) ou largo (uma coluna por elemento:
  Au_ppm, Cu_pct, "Au (g/t)", Fe%…), que é convertido para o longo do DHARMA;
- trata códigos de "sem análise" (-99, -999, NS, IS…) e, se pedido, valor negativo como abaixo do
  limite de detecção (-0,005 → <0,005, convenção de bancos antigos);
- valida o conjunto na ordem collar → survey → litho → assay, com as tabelas do próprio lote:
  furo sem collar, profundidade além do comprimento, intervalos invertidos e sobrepostos.

Só usa a biblioteca padrão (e o GDAL para ler .xlsx, via io_tables).
"""
from .i18n import tr_
import os
import re

from . import io_tables, validation

TABLES = ("collar", "survey", "litho", "assays")
LABEL = {"collar": "Collar", "survey": "Survey", "litho": "Litho", "assays": "Assay"}

# palavras no nome do arquivo/aba → tabela
NAME_HINTS = {
    "collar": ("collar", "colar", "boca", "furos", "holes", "header", "cabec"),
    "survey": ("survey", "desvio", "downhole", "srv", "inclin"),
    "litho": ("lith", "lito", "geol", "logging", "descricao", "log_"),
    "assays": ("assay", "analis", "teor", "quim", "sample", "amostra", "lab", "geoq", "chem"),
}
REQUIRED = {"collar": ["hole_id", "x", "y"], "survey": ["hole_id", "depth"],
            "litho": ["hole_id", "from_m", "to_m"], "assays": ["hole_id", "from_m", "to_m"]}
MISSING_CODES = {"", "-", "-99", "-999", "-9999", "-99.0", "-999.0", "ns", "n/a", "na", "is", "lnr", "nr",
                 "nan", "null", "x", "sem amostra", "nao analisado", "not analysed", "not analyzed"}

ELEMENTS = {"Ag", "Al", "As", "Au", "B", "Ba", "Be", "Bi", "C", "Ca", "Cd", "Ce", "Co", "Cr", "Cs", "Cu", "Dy", "Er",
            "Eu", "F", "Fe", "Ga", "Gd", "Ge", "Hf", "Hg", "Ho", "In", "Ir", "K", "La", "Li", "Lu", "Mg", "Mn",
            "Mo", "Na", "Nb", "Nd", "Ni", "Os", "P", "Pb", "Pd", "Pr", "Pt", "Rb", "Re", "Rh", "Ru", "S", "Sb",
            "Sc", "Se", "Si", "Sm", "Sn", "Sr", "Ta", "Tb", "Te", "Th", "Ti", "Tl", "Tm", "U", "V", "W", "Y",
            "Yb", "Zn", "Zr", "Fe2O3", "Al2O3", "SiO2", "P2O5", "MnO", "TiO2", "CaO", "MgO", "K2O", "Na2O",
            "Cr2O3", "Li2O", "Nb2O5", "Ta2O5", "TREO", "LOI", "Cg", "TGC", "FeT",
            "FeO", "V2O5", "U3O8", "ThO2", "BaO", "SrO", "ZrO2", "SO3", "CO2", "H2O", "PbO", "ZnO", "CuO", "NiO",
            "Mn3O4", "Mn2O3", "MnO2", "WO3", "SnO2", "La2O3", "CeO2", "Y2O3", "Nd2O3", "Pr6O11", "HfO2", "Rb2O",
            "Cs2O", "BeO", "B2O3", "F", "Cl", "MREO", "HREO", "LREO", "Ct", "Corg", "St"}
# colunas de controle de qualidade numa aba de amostras (QAQC, tipo de controle, duplicata, original)
QC_COLS = {
    "flag": ("qaqc", "qc", "is_qc", "controle", "qaqc_flag", "qc_flag"),
    "type": ("qaqc_type", "qc_type", "tipo_controle", "tipo_qaqc", "control_type", "standard", "padrao", "crm",
             "qaqc_tipo"),
    "dup": ("dup_type", "tipo_duplicata", "duplicate_type", "dup_tipo"),
    "parent": ("original_sample", "parent_id", "parent", "amostra_original", "original", "orig_sample",
               "original_sample_id"),
    "batch": ("workorder", "work_order", "certificate", "certificado", "lote", "batch", "job", "po_number"),
}
_ELEM_LOW = {e.lower(): e for e in ELEMENTS}
UNITS = {"ppm": "ppm", "ppb": "ppb", "pct": "%", "perc": "%", "percent": "%", "%": "%", "gt": "g/t", "g/t": "g/t",
         "gpt": "g/t", "g_t": "g/t", "opt": "oz/t", "ppt": "ppt", "pc": "%"}
_UNIT_RE = r"(ppm|ppb|pct|perc|percent|%|g/t|g_t|gt|gpt|opt|ppt|pc)"
_COL_RE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9]*?)\s*[_\-\s\(\[]*" + _UNIT_RE + r"?\s*[\)\]]?(?:[_\-\s]+([A-Za-z0-9]+))?\s*$")


def guess_table(name, headers):
    """Tabela mais provável para um arquivo/aba: pelo nome e, se ambíguo, pelos cabeçalhos."""
    n = io_tables.norm(os.path.splitext(os.path.basename(name or ""))[0])
    by_name = [t for t, keys in NAME_HINTS.items() if any(k in n for k in keys)]
    if len(by_name) == 1:
        return by_name[0]
    fields = set(io_tables.map_headers(headers, _all_fields()).values())
    if {"x", "y"} <= fields:
        return "collar"
    if "depth" in fields and "from_m" not in fields:
        return "survey"
    if {"from_m", "to_m"} <= fields:
        if element_columns(headers) or "grade" in fields or "element" in fields:
            return "assays"
        return "litho"
    return by_name[0] if by_name else None


def _all_fields():
    from .schema import TABLES as T
    out = []
    for t in TABLES:
        out += [n for n, _ in T[t]]
    return list(dict.fromkeys(out))


def table_fields(table):
    from .schema import TABLES as T
    return [n for n, _ in T[table]]


def element_columns(headers, taken=()):
    """Colunas de teor no formato largo: [(cabeçalho, elemento, unidade)]."""
    out = []
    for h in headers:
        if h in taken:
            continue
        m = _COL_RE.match(str(h))
        if not m:
            continue
        el = _ELEM_LOW.get(m.group(1).lower())
        if not el:
            continue
        # um símbolo de uma letra só vale com unidade (evita colunas "B", "C", "S" que não são teor)
        unit = UNITS.get((m.group(2) or "").lower(), "")
        if len(el) == 1 and not unit:
            continue
        out.append((h, el, unit, m.group(3) or ""))
    return out


def clean_value(raw, neg_as_bdl=False):
    """Texto do teor → texto aceito pela validação, ou None para 'sem análise'."""
    t = str(raw if raw is not None else "").strip()
    if t.lower() in MISSING_CODES:
        return None
    t2 = t.replace(",", ".")
    if neg_as_bdl and re.match(r"^-\d", t2):
        try:
            if float(t2) in (-99.0, -999.0, -9999.0):
                return None
        except ValueError:
            pass
        return "<" + t2[1:]
    return t


def plan_file(path, sheet=None, table=None):
    """Lê um arquivo/aba e monta o plano de importação (sem gravar nada)."""
    headers, data = io_tables.read_table(path, sheet)
    name = f"{os.path.basename(path)}" + (f" [{sheet}]" if sheet else "")
    t = table or guess_table(sheet or path, headers)
    p = {"path": path, "sheet": sheet, "name": name, "table": t, "headers": headers, "data": data}
    describe(p)
    return p


def qc_columns(headers):
    """{papel: cabeçalho} das colunas de controle de qualidade (vazio se a aba não tem QAQC)."""
    by = {io_tables.norm(h): h for h in headers}
    out = {}
    for role, names in QC_COLS.items():
        h = next((by[n] for n in names if n in by), None)
        if h:
            out[role] = h
    return out if ("flag" in out or "type" in out or "dup" in out) else {}


def _truthy(v):
    t = str(v if v is not None else "").strip().lower()
    return t not in ("", "0", "0.0", "n", "nao", "não", "no", "false", "f", "-", "none")


def is_qc_row(p, raw):
    q = p.get("qc") or {}
    if not q:
        return False
    if "flag" in q and _truthy(raw.get(q["flag"])):
        return True
    return any(str(raw.get(q[k]) or "").strip() and str(raw.get(q[k])).strip().lower() not in ("na", "n/a", "-")
               for k in ("type", "dup") if k in q)


def qc_kind(p, raw):
    """(tipo canônico, padrão) de uma linha de controle: crm/blank/pulp_dup/coarse_dup/field_dup."""
    from .qaqc import canon_type
    q = p["qc"]
    t = str(raw.get(q.get("type", "")) or "").strip()
    d = str(raw.get(q.get("dup", "")) or "").strip()
    if d and d.lower() not in ("na", "n/a"):
        return canon_type(d) or "field_dup", ""
    if t:
        ct = canon_type(t)
        if ct == "crm":
            return "crm", ("" if io_tables.norm(t) in ("crm", "std", "standard", "padrao", "padrão") else t)
        if ct:
            return ct, ""
        return "crm", t                      # nome do padrão (ex.: OREAS 45e)
    if _truthy(raw.get(q.get("flag", ""))) and str(raw.get(q.get("parent", "")) or "").strip():
        return "field_dup", ""
    return None, ""


def describe(p):
    """Atualiza mapeamento, colunas de elemento e pendências do plano (chamar ao mudar a tabela)."""
    t = p["table"]
    p["mapping"], p["wide"], p["missing"], p["dup_cols"], p["qc"] = {}, [], [], [], {}
    if t not in TABLES:
        return p
    fields = table_fields(t)
    if t == "assays":
        fields = [f for f in fields if f != "units"]
    if p.get("manual") is not None:               # colunas conferidas pelo usuário
        p["mapping"] = {h: f for h, f in p["manual"].items() if f in fields and h in p["headers"]}
    else:
        p["mapping"] = io_tables.map_headers(p["headers"], fields)
    if t == "assays":
        mapped = set(p["mapping"])
        p["qc"] = qc_columns(p["headers"])
        wide = element_columns(p["headers"], taken=mapped | set(p["qc"].values()))
        seen, keep = set(), []
        for w in wide:                        # mesma análise em duas colunas (TiO2_pct e TiO2_pct2): vale a 1ª
            k = w[1]
            if k in seen:
                p["dup_cols"].append(w[0])
                continue
            seen.add(k)
            keep.append(w)
        if keep and "grade" not in p["mapping"].values():
            p["wide"] = keep
    p["missing"] = [f for f in REQUIRED[t] if f not in p["mapping"].values()]
    if t == "assays" and not p["wide"] and "grade" not in p["mapping"].values():
        p["missing"].append(tr_("teor (coluna grade ou colunas por elemento, ex.: Au_ppm)"))
    return p


def rows_of(p, neg_as_bdl=False, default_unit=""):
    """Linhas no esquema do DHARMA (o Assay largo vira longo: uma linha por elemento)."""
    m = p["mapping"]
    base = [{m[h]: v for h, v in r.items() if h in m} for r in p["data"]]
    if p["table"] != "assays":
        return base, [i + 2 for i in range(len(base))]
    out, lines = [], []
    if p["wide"]:
        for i, (r, raw) in enumerate(zip(base, p["data"])):
            if is_qc_row(p, raw):             # controles vão para o QAQC (qc_rows), não para o assay
                continue
            for h, el, unit, method in p["wide"]:
                v = clean_value(raw.get(h), neg_as_bdl)
                if v is None:
                    continue
                row = dict(r, element=el, grade=v, units=unit or default_unit)
                if method and not row.get("jobid"):
                    row["jobid"] = method
                out.append(row)
                lines.append(i + 2)
        return out, lines
    for i, (r, raw) in enumerate(zip(base, p["data"])):
        if is_qc_row(p, raw):
            continue
        v = clean_value(r.get("grade"), neg_as_bdl)
        if v is None:
            continue
        out.append(dict(r, grade=v))
        lines.append(i + 2)
    return out, lines


def _fl(v):
    try:
        return validation.to_float(v)
    except (ValueError, TypeError):
        return None


def qc_rows(p):
    """Linhas de controle (padrões, brancos, duplicatas) da aba: (cabeçalhos e dados para lab_results,
    registros para qc_samples). As análises vão para lab_results; o tipo e o original, para qc_samples."""
    if not p.get("qc") or p.get("table") != "assays":
        return [], [], []
    sid = next((h for h, f in p["mapping"].items() if f == "sample_id"), None)
    if sid is None:
        return [], [], []
    q = p["qc"]
    cols = [h for h, _el, _u, _m in p["wide"]]
    lab_h = ["SAMPLE_ID"] + (["CERTIFICATE"] if "batch" in q else []) + cols
    lab, regs = [], []
    for raw in p["data"]:
        if not is_qc_row(p, raw):
            continue
        s = str(raw.get(sid) or "").strip()
        if s.endswith(".0"):
            s = s[:-2]
        if not s:
            continue
        kind, std = qc_kind(p, raw)
        if not kind:
            continue
        par = str(raw.get(q.get("parent", "")) or "").strip()
        par = par[:-2] if par.endswith(".0") else par
        batch = str(raw.get(q.get("batch", "")) or "").strip()
        regs.append({"sample_id": s, "qc_type": kind, "parent_id": par if kind.endswith("dup") else "",
                     "standard_id": std, "batch": batch, "hole_id": str(raw.get(next(
                         (h for h, f in p["mapping"].items() if f == "hole_id"), "")) or "").strip()})
        row = {"SAMPLE_ID": s, "CERTIFICATE": batch}
        for h in cols:
            v = clean_value(raw.get(h))
            if v is not None:
                row[h] = v
        if len(row) > 2:
            lab.append(row)
    return lab_h, lab, regs


def write_qc(gpkg, plans):
    """Grava os controles de todas as abas: análises em lab_results, tipos em qc_samples. Devolve contagens."""
    from osgeo import ogr
    from . import fieldwork
    out = {"controles": 0, "analises": 0, "tipos": {}}
    for p in plans:
        if p.get("table") != "assays" or p.get("missing"):
            continue
        lab_h, lab, regs = qc_rows(p)
        if not regs:
            continue
        if lab:
            rep = fieldwork.import_lab(gpkg, lab_h, lab)
            out["analises"] += rep["rows"]
        ds = ogr.Open(gpkg, 1)
        try:
            lyr = ds.GetLayerByName("qc_samples")
            if lyr is None:
                continue
            have = {f.GetField("sample_id") for f in lyr}
            lyr.StartTransaction()
            for i, r in enumerate(regs, 1):
                if r["sample_id"] in have:
                    continue
                f = ogr.Feature(lyr.GetLayerDefn())
                for k in ("sample_id", "qc_type", "parent_id", "standard_id", "batch"):
                    if r.get(k):
                        f.SetField(k, r[k])
                f.SetField("source", "importação do banco" + (f" ({r['hole_id']})" if r["hole_id"] else ""))
                lyr.CreateFeature(f)
                out["controles"] += 1
                out["tipos"][r["qc_type"]] = out["tipos"].get(r["qc_type"], 0) + 1
            lyr.CommitTransaction()
        finally:
            ds = None
    return out


def validate_all(plans, db_holes=None, db_survey=(), db_litho=(), db_assays=(), datum="", zone="",
                 neg_as_bdl=False):
    """Valida o lote inteiro em ordem. Retorna {tabela: {'valid': [...], 'problems': [...], 'read': n}}.

    db_holes: {hole_id: comprimento} já no banco; os furos novos do lote entram na validação das
    outras tabelas. db_*: registros já gravados (para detectar sobreposição e leitura repetida).
    """
    holes = dict(db_holes or {})
    out = {}
    by_t = {}
    for p in plans:
        if p.get("table") in TABLES and not p.get("missing"):
            by_t.setdefault(p["table"], []).append(p)
    for t in TABLES:
        valid, problems, n = [], [], 0
        for p in by_t.get(t, []):
            rows, lines = rows_of(p, neg_as_bdl)
            n += len(rows)
            if t == "collar":
                v, pr = validation.validate_collars(rows, set(holes), datum, zone)
            elif t == "survey":
                v, pr = validation.validate_survey(rows, holes, list(db_survey) + [(r["hole_id"], r["depth"])
                                                                                 for r in valid])
            elif t == "litho":
                v, pr = validation.validate_intervals(rows, holes, list(db_litho) +
                                                      [(r["hole_id"], None, r["from_m"], r["to_m"]) for r in valid],
                                                      extra_numeric=("mag_sus",))
            else:
                done = {(r["hole_id"], r.get("element"), r["from_m"], r["to_m"]) for r in valid}
                if done:                       # a mesma análise em duas abas (SAMPLES e ASSAY): vale a 1ª
                    keep = [(r, ln) for r, ln in zip(rows, lines)
                            if (validation.clean_hole(r.get("hole_id")), r.get("element"),
                                _fl(r.get("from_m")), _fl(r.get("to_m"))) not in done]
                    p["skipped_dup"] = len(rows) - len(keep)
                    rows, lines = [k[0] for k in keep], [k[1] for k in keep]
                v, pr = validation.validate_intervals(rows, holes, list(db_assays) +
                                                      [(r["hole_id"], r.get("element"), r["from_m"], r["to_m"])
                                                       for r in valid],
                                                      group_field="element", extra_numeric=("grade",))
            for q in pr:                       # linha da planilha original (o Assay largo vira várias)
                k = q.get("line", 2) - 2
                if 0 <= k < len(lines):
                    q["line"] = lines[k]
                q["arquivo"] = p["name"]
            valid += v
            problems += pr
            if t == "collar":
                for r in v:
                    holes[r["hole_id"]] = r.get("length")
        out[t] = {"valid": valid, "problems": problems, "read": n}
    # furos novos sem nenhuma outra tabela: só aviso
    return out
