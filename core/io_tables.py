# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Leitura de planilhas (CSV ou Excel .xlsx) para o import do DHARMA.

- CSV: detecta separador (',' ';' tab) e codificação (UTF-8 ou Windows-1252,
  comum em CSV salvo pelo Excel no Windows).
- XLSX: lido pelo GDAL (já vem com o QGIS), sem bibliotecas extras.
- Cabeçalhos são normalizados (sem acento/maiúsculas) e aceitam sinônimos
  em português e inglês (ex.: FURO -> hole_id, DE -> from_m, LESTE -> x).
"""
from .i18n import tr_
import csv
import io
import os
import re
import unicodedata

ALIASES = {
    "hole_id": ["holeid", "hole", "furo", "id_furo", "idfuro", "bhid", "dhid", "sondagem"],
    "hole_type": ["tipo", "tipo_furo", "tipo_sondagem", "type", "drill_type", "hole_type", "metodo_sondagem",
                  "drilling_type", "drill_method", "metodo", "method"],
    "x": ["east", "easting", "leste", "este", "coord_x", "utm_e", "e", "xcollar", "x_collar", "east_utm", "coord_e", "utme", "x_utm"],
    "y": ["north", "northing", "norte", "coord_y", "utm_n", "n", "ycollar", "y_collar", "north_utm", "coord_n", "utmn", "y_utm"],
    "z": ["elev", "elevation", "rl", "cota", "altitude", "coord_z", "zcollar", "z_collar", "collar_rl"],
    "azimuth": ["az", "azimute", "azim", "azi", "brg", "bearing", "azimuth_true", "az_true"],
    "dip": ["inclinacao", "incl", "inc", "inclination", "mergulho", "merg"],
    "length": ["eoh", "depth", "comprimento", "prof_final", "profundidade_final", "max_depth", "maxdepth", "total_depth", "totaldepth", "td", "final_depth", "hole_length", "depth_eoh", "prof", "profundidade", "prof_total"],
    "depth": ["prof", "profundidade", "at", "dist"],
    "from_m": ["from", "de", "inicio", "depth_from", "from_depth", "mfrom", "from_m"],
    "to_m": ["to", "ate", "fim", "depth_to", "to_depth", "mto", "to_m"],
    "start_date": ["date_start", "data_inicio", "inicio_furo", "started", "data_de_inicio"],
    "project_name": ["project", "projeto", "prospect"],
    "deposit_name": ["target", "alvo", "deposit", "deposito"],
    "jobid": ["workorder", "work_order", "certificate", "certificado", "lote", "batch", "job", "job_no"],
    "end_date": ["date_end", "data_fim", "fim_furo", "finished", "data_de_termino"],
    "utm_zone": ["zone", "zona", "fuso", "zona_utm"],
    "sample_id": ["sample", "amostra", "id_amostra", "sampleid", "sample_no", "sample_number", "n_amostra"],
    "grade": ["value", "teor", "valor", "result"],
    "element": ["elemento", "analito", "analyte"],
    "units": ["unit", "unidade"],
    "descr": ["description", "descricao", "obs"],
    "primary_rock": ["rock", "rocha", "litologia", "lithology", "lito", "lith", "litho", "lithcode", "lith_code", "rock_code", "rockcode", "lith1", "litho_code", "cod_lito", "codigo_litologia", "rock_type"],
    "alteration": ["alteracao"],
    "mineralization_style": ["mineralizacao", "min_style", "mineralization"],
    "mag_sus": ["magsus", "suscetibilidade", "susceptibility"],
    "anm_process": ["processo", "processo_anm"],
}


# rótulos dos campos na janela de conferência de colunas
FIELD_LABELS = {
    "hole_id": "Furo (HOLE-ID)", "hole_type": "Tipo de sondagem", "x": "X – Leste (UTM)", "y": "Y – Norte (UTM)",
    "z": "Z – cota (m)", "lat": "Latitude (graus decimais)", "lon": "Longitude (graus decimais)",
    "azimuth": "Azimute", "dip": "Mergulho (dip)", "length": "Profundidade final (EOH)", "depth": "Profundidade da leitura",
    "from_m": "De (m)", "to_m": "Até (m)", "sample_id": "Amostra", "element": "Elemento", "grade": "Teor",
    "units": "Unidade", "primary_rock": "Rocha / litologia", "unit": "Unidade geológica", "alteration": "Alteração",
    "mineralization_style": "Estilo de mineralização", "mag_sus": "Suscetibilidade magnética", "descr": "Descrição",
    "datum": "Datum", "utm_zone": "Zona UTM", "start_date": "Data de início", "end_date": "Data de término",
    "project_name": "Projeto", "anm_process": "Processo ANM", "jobid": "Lote / certificado", "comments": "Observações",
    "deposit_name": "Depósito", "permit_id": "Licença",
}

# filtro dos diálogos de arquivo (maiúsculas também: no Linux e em alguns Macs o filtro diferencia)
FILE_FILTER = ("Planilhas e tabelas (*.csv *.CSV *.txt *.TXT *.tsv *.TSV *.xlsx *.XLSX *.xls *.XLS *.ods);;"
               "CSV / texto (*.csv *.CSV *.txt *.TXT *.tsv *.TSV);;Excel (*.xlsx *.XLSX *.xls *.XLS);;Todos (*)")


def norm(text):
    t = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return t.strip().lower().replace(" ", "_").replace("-", "_").replace(".", "")


_QUALIFIER = re.compile(r"\(.*?\)|\[.*?\]")
_SUFFIX = re.compile(r"_(avg|mean|media|medio|true|real|final|deg|graus|grau|m|metros|utm)$")


def norm_loose(text):
    """Nome sem qualificadores – 'AZIMUTH (AVG)' → 'azimuth', 'DEPTH_m' → 'depth', 'DIP [deg]' → 'dip'."""
    t = norm(_QUALIFIER.sub(" ", str(text or "")))
    t = re.sub(r"_+", "_", t).strip("_")
    prev = None
    while prev != t:
        prev, t = t, _SUFFIX.sub("", t)
    return t


def map_headers(headers, wanted):
    """{cabeçalho_original: campo_dharma} para os campos de `wanted`.

    1ª passada: nome exato (ou sinônimo); 2ª: sem qualificadores entre parênteses e sufixos de unidade
    ('AZIMUTH (AVG)', 'DEPTH_m', 'DIP_deg')."""
    lookup = {}
    for field in wanted:
        lookup[norm(field)] = field
        for a in ALIASES.get(field, []):
            lookup.setdefault(norm(a), field)
    mapping = {}
    for h in headers:
        f = lookup.get(norm(h))
        if f and f not in mapping.values():
            mapping[h] = f
    for h in headers:
        if h in mapping:
            continue
        f = lookup.get(norm_loose(h))
        if f and f not in mapping.values():
            mapping[h] = f
    return mapping


def guess_delimiter(text):
    """Separador pelo cabeçalho (o que mais divide a 1ª linha e se repete nas seguintes); ';' do Excel
    brasileiro, tab, ',' ou '|'."""
    lines = [ln for ln in text.splitlines()[:30] if ln.strip()]
    if not lines:
        return ","
    best, score = ",", -1
    for d in (";", "\t", ",", "|"):
        n = lines[0].count(d)
        if not n:
            continue
        same = sum(1 for ln in lines[1:] if ln.count(d) >= n)
        sc = n * 10 + same * 3 + (5 if d in ";\t" else 0)    # ';' e tab vencem vírgula decimal
        if sc > score:
            best, score = d, sc
    if score < 0:
        try:
            return csv.Sniffer().sniff(text[:20000], delimiters=",;\t|").delimiter
        except csv.Error:
            return ","
    return best


def is_spreadsheet(path):
    return os.path.splitext(path)[1].lower() in (".xlsx", ".xls", ".ods")


def _read_csv(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    for enc in ("utf-8-sig", "cp1252"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    delim = guess_delimiter(text)
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    rows = [r for r in reader if any((c or "").strip() for c in r)]
    if not rows:
        return [], []
    headers = [h.strip() for h in rows[0]]
    data = [dict(zip(headers, [(c or "").strip() for c in r])) for r in rows[1:]]
    return headers, data


def _read_xlsx(path, sheet=None):
    from osgeo import gdal, ogr
    gdal.SetConfigOption("OGR_XLSX_HEADERS", "FORCE")
    gdal.SetConfigOption("OGR_XLSX_FIELD_TYPES", "STRING")
    ds = ogr.Open(path)
    if ds is None:
        raise ValueError(tr_("Não foi possível abrir a planilha Excel."))
    lyr = None
    if sheet:
        lyr = ds.GetLayerByName(sheet)
    if lyr is None:
        lyr = ds.GetLayer(0)
    defn = lyr.GetLayerDefn()
    headers = [defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())]
    data = []
    for f in lyr:
        row = {h: ("" if f.GetField(h) is None else str(f.GetField(h)).strip()) for h in headers}
        if any(row.values()):
            data.append(row)
    return headers, data


def sheet_names(path):
    from osgeo import ogr
    ds = ogr.Open(path)
    return [ds.GetLayer(i).GetName() for i in range(ds.GetLayerCount())] if ds else []


def read_table(path, sheet=None):
    """-> (headers, linhas como dicts de texto)."""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xls", ".ods"):
        return _read_xlsx(path, sheet)
    return _read_csv(path)


def write_report(path, problems):
    """Grava os erros num CSV ao lado do arquivo importado (abre bem no Excel)."""
    base, _ = os.path.splitext(path)
    out = base + "_dharma_erros.csv"
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["linha", "hole_id", "problema"])
        for p in problems:
            w.writerow([p.get("line", ""), p.get("hole_id", ""), p["msg"]])
    return out
