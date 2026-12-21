# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Trabalhos de pesquisa de superfície: mapeamento, geoquímica (sedimento de corrente, solo,
sedimento, rocha) e trincheiras. Tabelas no mesmo GeoPackage do projeto, no CRS do projeto.

Cada registro guarda as coordenadas como foram medidas (X/Y + datum + zona) e a geometria já
convertida para o CRS do projeto, igual ao collar de sondagem.

Só usa GDAL/OGR (testável fora do QGIS).
"""
from .i18n import tr_
import math
import re
import sqlite3

from osgeo import ogr

from . import io_tables, validation
from .crs import parse_zone, utm_epsg
from .schema import CoordConverter, _srs, project_epsg

ogr.UseExceptions()

COORD = [("x", "real"), ("y", "real"), ("z", "real"), ("datum", "str"), ("utm_zone", "str"),
         ("lat", "real"), ("lon", "real")]

SAMPLE_TYPES = [("stream_sediment", "Stream sediments", "Sedimento de corrente"),
                ("soil", "Soil", "Solo"),
                ("sediment", "Sediments", "Sedimento"),
                ("rock", "Rocks", "Rocha")]

# campo: (tipo, rótulo, widget) — widget: text | real | int | date | memo | pick:<lista>
FIELDS = {
    "map_points": [
        ("point_id", "str", "Ponto *", "text"),
        ("date", "str", "Data", "date"), ("geologist", "str", "Geólogo(a)", "pick:people"),
        ("outcrop_type", "str", "Tipo de exposição", "pick:outcrop_type"),
        ("unit", "str", "Unidade / formação", "text"),
        ("lithology", "str", "Litologia principal", "pick:primary_rock"),
        ("lithology_2", "str", "Litologia secundária", "pick:primary_rock"),
        ("weathering", "str", "Intemperismo", "pick:weathering"),
        ("structure_type", "str", "Estrutura", "pick:structure_type"),
        ("dip_dir", "real", "Az. do mergulho (°)", "real"), ("dip", "real", "Mergulho (°)", "real"),
        ("lin_trend", "real", "Lineação – rumo (°)", "real"),
        ("lin_plunge", "real", "Lineação – caimento (°)", "real"),
        ("alteration", "str", "Alteração", "pick:alteration"),
        ("mineralization", "str", "Mineralização", "pick:mineralization_style"),
        ("minerals", "str", "Minerais-minério / indicadores", "text"),
        ("mag_sus", "real", "Susc. magnética (×10⁻³ SI)", "real"),
        ("sample_id", "str", "Amostra coletada", "text"),
        ("photo", "str", "Foto(s)", "text"),
        ("descr", "str", "Descrição", "memo"),
        ("anm_process", "str", "Processo ANM (automático pelo SIGMINE)", "text"),
    ],
    "geochem_samples": [
        ("sample_id", "str", "Amostra *", "text"),
        ("sample_type", "str", "Tipo", "hidden"),
        ("date", "str", "Data", "date"), ("sampler", "str", "Amostrador(a)", "pick:people"),
        ("qc_type", "str", "Controle (QA/QC)", "pick:qc_type"),
        ("parent_id", "str", "Amostra original (se duplicata)", "text"),
        ("standard_id", "str", "Padrão (CRM), se for padrão", "text"),
        # sedimento de corrente
        ("drainage_order", "int", "Ordem da drenagem", "int"),
        ("channel_width_m", "real", "Largura do canal (m)", "real"),
        ("flow", "str", "Fluxo", "pick:flow"),
        ("material", "str", "Material", "pick:stream_material"),
        ("fraction", "str", "Fração peneirada", "pick:fraction"),
        ("pan_concentrate", "str", "Concentrado de bateia", "pick:yes_no"),
        ("catchment", "str", "Rochas da bacia", "text"),
        # solo / sedimento
        ("line_id", "str", "Linha", "text"), ("station", "str", "Estação", "text"),
        ("horizon", "str", "Horizonte", "pick:soil_horizon"),
        ("depth_cm", "real", "Profundidade (cm)", "real"),
        ("color", "str", "Cor", "text"), ("texture", "str", "Textura", "pick:soil_texture"),
        ("environment", "str", "Ambiente", "pick:sediment_env"),
        # rocha
        ("rock_sample_type", "str", "Tipo de amostra", "pick:rock_sample_type"),
        ("lithology", "str", "Litologia", "pick:primary_rock"),
        ("alteration", "str", "Alteração", "pick:alteration"),
        ("mineralization", "str", "Mineralização", "pick:mineralization_style"),
        ("length_m", "real", "Comprimento (m)", "real"),
        ("weight_kg", "real", "Peso (kg)", "real"),
        ("lab", "str", "Laboratório", "text"), ("batch", "str", "Lote / remessa", "text"),
        ("descr", "str", "Observações", "memo"),
        ("anm_process", "str", "Processo ANM (automático pelo SIGMINE)", "text"),
    ],
    "trenches": [
        ("trench_id", "str", "Trincheira *", "text"),
        ("azimuth", "real", "Azimute (°) *", "real"), ("length_m", "real", "Comprimento (m) *", "real"),
        ("width_m", "real", "Largura (m)", "real"), ("depth_m", "real", "Profundidade (m)", "real"),
        ("start_date", "str", "Início", "date"), ("end_date", "str", "Término", "date"),
        ("geologist", "str", "Geólogo(a)", "pick:people"),
        ("status", "str", "Situação", "pick:trench_status"),
        ("target", "str", "Alvo", "text"),
        ("descr", "str", "Observações", "memo"),
        ("anm_process", "str", "Processo ANM (automático pelo SIGMINE)", "text"),
    ],
    "trench_intervals": [
        ("trench_id", "str", "Trincheira *", "pick:trenches"),
        ("from_m", "real", "De (m) *", "real"), ("to_m", "real", "Até (m) *", "real"),
        ("sample_id", "str", "Amostra (canal)", "text"),
        ("lithology", "str", "Litologia", "pick:primary_rock"),
        ("alteration", "str", "Alteração", "pick:alteration"),
        ("mineralization", "str", "Mineralização", "pick:mineralization_style"),
        ("structure", "str", "Estrutura", "text"),
        ("descr", "str", "Descrição", "memo"),
    ],
    "lab_results": [
        ("sample_id", "str", "Amostra", "text"), ("lab", "str", "Laboratório", "text"),
        ("certificate", "str", "Certificado", "text"),
    ],
    # valores informados como <LD / >LS no certificado (o resultado grava LD/2 ou LS)
    "lab_censored": [
        ("sample_id", "str", "Amostra", "text"), ("element", "str", "Elemento", "text"),
        ("flag", "str", "lt / gt", "text"), ("limit_value", "real", "Limite", "real"),
        ("certificate", "str", "Certificado", "text"),
    ],
    # QAQC: amostras de controle inseridas na sequência (sondagem, trincheira, geoquímica)
    "qc_samples": [
        ("sample_id", "str", "Amostra *", "text"), ("qc_type", "str", "Controle *", "text"),
        ("parent_id", "str", "Amostra original", "text"), ("standard_id", "str", "Padrão (CRM)", "text"),
        ("batch", "str", "Lote / remessa", "text"), ("source", "str", "Origem", "text"),
        ("seq", "int", "Posição na sequência", "int"), ("descr", "str", "Observações", "text"),
    ],
    # QAQC: biblioteca de padrões certificados (valor e desvio-padrão por elemento)
    "qc_standards": [
        ("standard_id", "str", "Padrão *", "text"), ("element", "str", "Elemento *", "text"),
        ("value", "real", "Valor certificado *", "real"), ("sd", "real", "Desvio-padrão *", "real"),
        ("units", "str", "Unidade *", "text"), ("provider", "str", "Fornecedor", "text"),
        ("method", "str", "Método", "text"),
    ],
}

# campos de cada tipo de amostra (além dos comuns); a interface mostra só os do tipo
COMMON_SAMPLE = ["sample_id", "date", "sampler", "qc_type", "parent_id", "standard_id", "lab", "batch", "descr"]
TYPE_FIELDS = {
    "stream_sediment": ["drainage_order", "channel_width_m", "flow", "material", "fraction",
                        "weight_kg", "pan_concentrate", "catchment"],
    "soil": ["line_id", "station", "horizon", "depth_cm", "color", "texture", "fraction", "weight_kg"],
    "sediment": ["environment", "material", "depth_cm", "color", "fraction", "weight_kg"],
    "rock": ["rock_sample_type", "lithology", "alteration", "mineralization", "length_m", "weight_kg"],
}

GEOM = {"map_points": "point", "geochem_samples": "point", "trenches": "line"}
ID_FIELD = {"map_points": "point_id", "geochem_samples": "sample_id", "trenches": "trench_id"}
FIELD_TABLES = list(FIELDS)

PICKLISTS = {
    "outcrop_type": ["afloramento", "lajedo", "corte de estrada", "blocos rolados", "saprolito",
                     "solo", "cava / garimpo", "galeria", "trincheira"],
    "weathering": ["fresca", "pouco alterada", "alterada", "muito alterada", "saprolito", "laterita"],
    "structure_type": ["S0 (acamamento)", "S1 (xistosidade/foliação)", "S2", "Sn (foliação)",
                       "bandamento", "fratura", "junta", "veio", "falha", "zona de cisalhamento",
                       "dique", "contato", "lineação mineral", "lineação de estiramento", "eixo de dobra"],
    "people": [],
    "qc_type": ["original", "duplicata de campo", "duplicata de preparação", "duplicata de polpa", "padrão (CRM)",
                "branco", "reanálise (2º laboratório)"],
    "flow": ["seco", "fluxo fraco", "fluxo moderado", "fluxo forte", "intermitente"],
    "stream_material": ["silte/argila", "areia fina", "areia grossa", "cascalho", "matéria orgânica"],
    "fraction": ["-80# (<177 µm)", "-150# (<106 µm)", "-200# (<75 µm)", "-10# (<2 mm)", "total"],
    "yes_no": ["não", "sim"],
    "soil_horizon": ["A", "B", "C", "saprolito", "laterita / canga", "colúvio"],
    "soil_texture": ["argilosa", "argilo-arenosa", "areno-argilosa", "arenosa", "siltosa", "cascalhenta"],
    "sediment_env": ["aluvionar (planície)", "terraço", "lacustre", "de várzea / overbank", "coluvionar",
                     "marinho / costeiro"],
    "rock_sample_type": ["grab (pontual)", "chip", "canal", "bloco rolado (float)", "afloramento composto",
                         "testemunho de garimpo"],
    "trench_status": ["planejada", "aberta", "descrita", "amostrada", "fechada / recuperada"],
}

ALIASES = {
    "point_id": ["ponto", "id_ponto", "station_id", "estacao_id", "stn", "pt"],
    "date": ["data"], "geologist": ["geologo", "geologa", "autor"],
    "sampler": ["amostrador", "coletor", "geologo"],
    "outcrop_type": ["tipo_exposicao", "exposicao", "tipo_aflor"],
    "unit": ["unidade", "formacao"], "lithology": ["litologia", "rocha", "rock", "lito"],
    "lithology_2": ["litologia_2", "lito2"], "dip_dir": ["dipdir", "dip_direction", "az_mergulho", "sentido_mergulho"],
    "dip": ["mergulho"], "structure_type": ["estrutura", "tipo_estrutura"],
    "lin_trend": ["trend", "rumo"], "lin_plunge": ["plunge", "caimento"],
    "mineralization": ["mineralizacao"], "minerals": ["minerais"],
    "sample_type": ["tipo_amostra", "type"], "qc_type": ["qc", "controle"],
    "parent_id": ["original", "amostra_original"], "drainage_order": ["ordem", "strahler"],
    "channel_width_m": ["largura_canal", "largura"], "flow": ["fluxo"], "material": ["material"],
    "fraction": ["fracao", "mesh"], "pan_concentrate": ["bateia", "concentrado"],
    "catchment": ["bacia"], "line_id": ["linha", "line"], "station": ["estacao"],
    "horizon": ["horizonte"], "depth_cm": ["profundidade_cm", "prof_cm", "depth"],
    "color": ["cor"], "texture": ["textura"], "environment": ["ambiente"],
    "rock_sample_type": ["tipo_amostra_rocha"], "length_m": ["comprimento", "length"],
    "weight_kg": ["peso", "peso_kg", "weight"], "lab": ["laboratorio"], "batch": ["lote", "remessa"],
    "trench_id": ["trincheira", "trench", "id_trincheira", "tr"], "width_m": ["largura"],
    "depth_m": ["profundidade"], "status": ["situacao"], "target": ["alvo"],
    "certificate": ["certificado", "job", "jobid"],
}
for k, v in ALIASES.items():
    io_tables.ALIASES.setdefault(k, [])
    for a in v:
        if a not in io_tables.ALIASES[k]:
            io_tables.ALIASES[k].append(a)


def names(table):
    base = [n for n, *_ in FIELDS[table]]
    if table in GEOM:
        idf = ID_FIELD[table]
        return [idf] + [n for n, _ in COORD] + [n for n in base if n != idf]
    return base


def ftype(table, field):
    for n, t, *_ in FIELDS[table]:
        if n == field:
            return t
    return dict(COORD).get(field, "str")


# ----------------------------------------------------------------------
# Schema
# ----------------------------------------------------------------------
_OGR = {"str": ogr.OFTString, "real": ogr.OFTReal, "int": ogr.OFTInteger}


def ensure_schema(path):
    """Cria/completa as tabelas de campo no banco do projeto (usa o CRS do projeto)."""
    epsg = project_epsg(path)
    if not epsg:
        raise ValueError(tr_("Banco sem CRS do projeto: crie ou conecte o projeto primeiro."))
    ds = ogr.Open(path, 1)
    for table in FIELD_TABLES:
        lyr = ds.GetLayerByName(table)
        if lyr is None:
            g = GEOM.get(table)
            gt = ogr.wkbPoint25D if g == "point" else ogr.wkbLineString25D if g == "line" else ogr.wkbNone
            lyr = ds.CreateLayer(table, _srs(epsg) if g else None, gt,
                                 options=["FID=fid"] + (["GEOMETRY_NAME=geom"] if g else []))
        have = {lyr.GetLayerDefn().GetFieldDefn(i).GetName().lower()
                for i in range(lyr.GetLayerDefn().GetFieldCount())}
        for n in names(table):
            if n not in have:
                lyr.CreateField(ogr.FieldDefn(n, _OGR[ftype(table, n)]))
    pk = ds.GetLayerByName("picklists")
    if pk is not None:
        present = {f.GetField("picklist_name") for f in pk}
        pk.StartTransaction()
        for pname, values in PICKLISTS.items():
            if pname in present:
                continue
            for v in values:
                f = ogr.Feature(pk.GetLayerDefn())
                f.SetField("picklist_name", pname)
                f.SetField("value", v)
                pk.CreateFeature(f)
        pk.CommitTransaction()
    for sql in ("CREATE UNIQUE INDEX IF NOT EXISTS ux_map_points_id ON map_points(point_id)",
                "CREATE UNIQUE INDEX IF NOT EXISTS ux_geochem_id ON geochem_samples(sample_id)",
                "CREATE UNIQUE INDEX IF NOT EXISTS ux_trenches_id ON trenches(trench_id)",
                "CREATE INDEX IF NOT EXISTS ix_trench_int ON trench_intervals(trench_id)",
                "CREATE INDEX IF NOT EXISTS ix_lab_sample ON lab_results(sample_id)"):
        ds.ExecuteSQL(sql)
    ds = None
    return epsg


def existing_ids(path, table):
    idf = ID_FIELD.get(table, "sample_id")
    con = sqlite3.connect(path)
    try:
        return {str(r[0]).strip() for r in con.execute(f'SELECT "{idf}" FROM "{table}"') if r[0] is not None}  # nosec B608 - nomes de tabela/coluna internos; valores via parâmetros
    except sqlite3.OperationalError:
        return set()
    finally:
        con.close()


def query(path, sql, params=()):
    con = sqlite3.connect(path)
    try:
        return con.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        con.close()


# ----------------------------------------------------------------------
# Validação
# ----------------------------------------------------------------------
def validate(table, rows, path, default_datum, default_zone, sample_type=None, first_line=2):
    """-> (válidas, problemas). Linhas = dicts de texto (formulário ou planilha)."""
    valid, problems = [], []
    idf = ID_FIELD.get(table)
    seen = existing_ids(path, table) if idf else set()
    trenches = {}
    if table == "trench_intervals":
        trenches = dict(query(path, "SELECT trench_id, length_m FROM trenches"))
        done = {}
        for t, a, b in query(path, "SELECT trench_id, from_m, to_m FROM trench_intervals"):
            done.setdefault(t, []).append((a, b))
    for i, raw in enumerate(rows):
        line = first_line + i
        r = {k: (str(v).strip() if v is not None else "") for k, v in raw.items()}
        out, bad = {}, []
        key = r.get(idf, "") if idf else r.get("trench_id", "")
        if idf:
            if not key:
                bad.append(f"{idf} vazio")
            elif key in seen:
                bad.append(tr_("{0}: já existe no banco").format(key))
        if table in GEOM:
            for c in ("x", "y"):
                try:
                    v = validation.to_float(r.get(c))
                except ValueError:
                    v = None
                if v is None:
                    bad.append(tr_("{0} inválido ou vazio").format(c.upper()))
                out[c] = v
            try:
                out["z"] = validation.to_float(r.get("z"))
            except ValueError:
                bad.append(tr_("Z inválido"))
            out["datum"] = r.get("datum") or default_datum
            out["utm_zone"] = r.get("utm_zone") or default_zone
            try:
                parse_zone(out["utm_zone"])
            except ValueError as e:
                bad.append(str(e))
            if out["x"] is not None and not (100000 <= out["x"] <= 900000):
                bad.append(tr_("X={0} fora da faixa UTM (100.000–900.000)").format(out['x']))
            if out["y"] is not None and not (0 <= out["y"] <= 10000000):
                bad.append(tr_("Y={0} fora da faixa UTM (0–10.000.000)").format(out['y']))
        for n, t, *_ in FIELDS[table]:
            if n in out:
                continue
            v = r.get(n, "")
            if v == "":
                continue
            if t in ("real", "int"):
                try:
                    num = validation.to_float(v)
                except ValueError:
                    bad.append(tr_("{0}: '{1}' não é número").format(n, v))
                    continue
                out[n] = int(num) if t == "int" else num
            elif n in ("date", "start_date", "end_date"):
                try:
                    out[n] = validation.to_date(v)
                except ValueError:
                    bad.append(tr_("{0}: data inválida '{1}'").format(n, v))
            else:
                out[n] = v
        if sample_type and table == "geochem_samples":
            out["sample_type"] = out.get("sample_type") or sample_type
        for n, lo, hi in (("dip", 0, 90), ("dip_dir", 0, 360), ("lin_trend", 0, 360), ("lin_plunge", 0, 90),
                          ("azimuth", 0, 360)):
            if out.get(n) is not None and not lo <= out[n] <= hi:
                bad.append(tr_("{0}={1} fora de {2}–{3}").format(n, out[n], lo, hi))
        if table == "trenches":
            if out.get("azimuth") is None:
                bad.append(tr_("azimute obrigatório"))
            if not out.get("length_m") or out["length_m"] <= 0:
                bad.append(tr_("comprimento obrigatório (> 0)"))
        if table == "trench_intervals":
            t = out.get("trench_id", "")
            a, b = out.get("from_m"), out.get("to_m")
            if t not in trenches:
                bad.append(tr_("trincheira '{0}' não cadastrada").format(t))
            if a is None or b is None:
                bad.append(tr_("De/Até obrigatórios"))
            elif a >= b:
                bad.append(tr_("De ({0}) deve ser menor que Até ({1})").format(a, b))
            else:
                ln = trenches.get(t)
                if ln and b > ln + 1e-6:
                    bad.append(tr_("Até ({0}) passa do comprimento da trincheira ({1} m)").format(b, ln))
                for x, y in done.get(t, []):
                    if x is not None and y is not None and a < y and b > x:
                        bad.append(tr_("sobrepõe o intervalo {0}–{1}").format(x, y))
                        break
        if bad:
            problems.append({"line": line, "id": key, "msg": "; ".join(bad)})
            continue
        if idf:
            seen.add(key)
        if table == "trench_intervals" and a is not None and b is not None:
            done.setdefault(out["trench_id"], []).append((a, b))
        valid.append(out)
    return valid, problems


# ----------------------------------------------------------------------
# Gravação
# ----------------------------------------------------------------------
def _end_point(x, y, az, length):
    a = math.radians(az)
    return x + length * math.sin(a), y + length * math.cos(a)


def insert(path, table, rows):
    """Grava linhas validadas numa transação. Retorna avisos."""
    epsg = project_epsg(path)
    conv = CoordConverter(epsg) if table in GEOM else None
    ds = ogr.Open(path, 1)
    lyr = ds.GetLayerByName(table)
    defn = lyr.GetLayerDefn()
    fields = {defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())}
    warnings = []
    lyr.StartTransaction()
    try:
        for r in rows:
            f = ogr.Feature(defn)
            v = dict(r)
            if conv:
                c = conv.convert(v["x"], v["y"], v["datum"], v["utm_zone"])
                v["lat"], v["lon"] = round(c["lat"], 8), round(c["lon"], 8)
                if not c["exact"]:
                    warnings.append(f"{v.get(ID_FIELD[table])}: datum '{v['datum']}' sem tabela EPSG; "
                                    f"usado WGS84 UTM (EPSG:{c['src_epsg']}).")
                z = float(v.get("z") or 0.0)
                if GEOM[table] == "point":
                    g = ogr.Geometry(ogr.wkbPoint25D)
                    g.AddPoint(c["px"], c["py"], z)
                else:
                    ex, ey = _end_point(v["x"], v["y"], v["azimuth"], v["length_m"])
                    e = conv.convert(ex, ey, v["datum"], v["utm_zone"])
                    g = ogr.Geometry(ogr.wkbLineString25D)
                    g.AddPoint(c["px"], c["py"], z)
                    g.AddPoint(e["px"], e["py"], z)
                f.SetGeometry(g)
            for n, val in v.items():
                if val is None or val == "" or n not in fields:
                    continue
                f.SetField(n, val)
            lyr.CreateFeature(f)
        lyr.CommitTransaction()
    except Exception:
        lyr.RollbackTransaction()
        raise
    finally:
        ds = None
    return warnings


def delete(path, table, key):
    idf = ID_FIELD.get(table)
    con = sqlite3.connect(path)
    try:
        n = con.execute(f'DELETE FROM "{table}" WHERE "{idf}" = ?', (key,)).rowcount  # nosec B608 - nomes de tabela/coluna internos; valores via parâmetros
        if table == "trenches":
            con.execute('DELETE FROM trench_intervals WHERE trench_id = ?', (key,))
        con.commit()
        return n
    finally:
        con.close()


# ----------------------------------------------------------------------
# Resultados de laboratório (formato largo: uma coluna por elemento)
# ----------------------------------------------------------------------
_UNIT_RE = re.compile(r"(ppb|ppm|pct|%|g/t|gpt|ppt|mg/kg)", re.I)


def element_column(header):
    """'Au (ppb)' / 'Au_ppb' / 'AU-PPB' / 'Cu %' → 'Au_ppb' / 'Cu_pct'. None se não parecer elemento."""
    h = re.sub(r"[\[\]()]", " ", str(header)).strip()
    # óxidos e compostos (SiO2_pct, Fe2O3 %, V2O5_pct2, LOI_pct): mesmo nome do assay do banco de sondagem
    mo = re.match(r"^((?:[A-Z][a-z]?\d*){2,4}|LOI|PPC|TREO|MREO|HREO|LREO)(?:[\s_\-:]+(.*))?$", h)
    if mo and re.search(r"\d|^(LOI|PPC|TREO|MREO|HREO|LREO)$", mo.group(1)):
        el, unit = mo.group(1), (mo.group(2) or "").strip()
        u = _UNIT_RE.search(unit or "")
        unit = {"%": "pct", "gpt": "gt", "g/t": "gt", "mg/kg": "ppm"}.get(u.group(1).lower() if u else "",
                                                                     u.group(1).lower() if u else "")
        return f"{el}_{unit}" if unit else el
    m = re.match(r"^([A-Za-z]{1,2})(?:[\s_\-:]+(.*))?$", h)
    if not m:
        m2 = re.match(r"^([A-Za-z]{1,2})(ppb|ppm|pct|%)$", h, re.I)
        if not m2:
            return None
        el, unit = m2.group(1), m2.group(2)
    else:
        el, unit = m.group(1), (m.group(2) or "").strip()
    el = el[0].upper() + el[1:].lower()
    if el.upper() in ("ID", "NO", "N", "X", "Y", "Z", "DE", "AT"):
        return None
    u = _UNIT_RE.search(unit or "")
    unit = (u.group(1).lower() if u else "")
    unit = {"%": "pct", "gpt": "gt", "g/t": "gt", "mg/kg": "ppm"}.get(unit, unit)
    return f"{el}_{unit}" if unit else el


def parse_value(text):
    """'<0.005' → (0.0025, 'lt'); '>10000' → (10000, 'gt'); '12,5' → (12.5, ''). Vazio → (None, '')."""
    t = str(text or "").strip()
    if t == "" or t.lower() in ("na", "n/a", "ns", "is", "-", "--", "nr"):
        return None, ""
    flag = ""
    if t[0] in "<>":
        flag = "lt" if t[0] == "<" else "gt"
        t = t[1:].strip()
    try:
        v = validation.to_float(t)
    except ValueError:
        return None, "bad"
    if v is None:
        return None, ""
    return (v / 2.0 if flag == "lt" else v), flag


def import_lab(path, headers, data):
    """Importa resultados em formato largo. Retorna relatório."""
    sid = io_tables.map_headers(headers, ["sample_id"])
    sid_col = next(iter(sid), None)
    if sid_col is None:
        raise ValueError(tr_("Coluna da amostra não encontrada (SAMPLE_ID / Amostra)."))
    meta = io_tables.map_headers(headers, ["lab", "certificate"])
    elements = {}
    for h in headers:
        if h == sid_col or h in meta:
            continue
        col = element_column(h)
        if col:
            elements[h] = col
    if not elements:
        raise ValueError(tr_("Nenhuma coluna de elemento reconhecida (ex.: Au_ppb, Cu ppm, Fe %)."))
    known = set(existing_ids(path, "geochem_samples")) | {r[0] for r in query(
        path, "SELECT sample_id FROM trench_intervals WHERE sample_id IS NOT NULL")}
    ds = ogr.Open(path, 1)
    lyr = ds.GetLayerByName("lab_results")
    defn = lyr.GetLayerDefn()
    have = {defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())}
    for col in sorted(set(elements.values())):
        if col not in have:
            lyr.CreateField(ogr.FieldDefn(col, ogr.OFTReal))
    defn = lyr.GetLayerDefn()
    cl = ds.GetLayerByName("lab_censored")
    rep = {"rows": 0, "elements": sorted(set(elements.values())), "below_dl": 0, "unknown": [], "bad": 0}
    lyr.StartTransaction()          # no GeoPackage a transação vale para o banco todo (inclui lab_censored)
    try:
        for r in data:
            s = str(r.get(sid_col) or "").strip()
            if not s:
                continue
            f = ogr.Feature(defn)
            f.SetField("sample_id", s)
            for h, fld in meta.items():
                if r.get(h):
                    f.SetField(fld, str(r[h]))
            for h, col in elements.items():
                v, flag = parse_value(r.get(h))
                if flag == "bad":
                    rep["bad"] += 1
                if v is not None:
                    f.SetField(col, v)
                    rep["below_dl"] += flag == "lt"
                    if flag in ("lt", "gt") and cl is not None:
                        c = ogr.Feature(cl.GetLayerDefn())
                        c.SetField("sample_id", s)
                        c.SetField("element", col)
                        c.SetField("flag", flag)
                        c.SetField("limit_value", v * 2.0 if flag == "lt" else v)
                        if meta:
                            cert = next((str(r[h]) for h, fld in meta.items() if fld == "certificate" and r.get(h)), "")
                            if cert:
                                c.SetField("certificate", cert)
                        cl.CreateFeature(c)
            lyr.CreateFeature(f)
            rep["rows"] += 1
            if s not in known:
                rep["unknown"].append(s)
        lyr.CommitTransaction()
    except Exception:
        lyr.RollbackTransaction()
        raise
    finally:
        ds = None
    return rep


def lab_elements(path):
    con = sqlite3.connect(path)
    try:
        cols = [r[1] for r in con.execute('PRAGMA table_info("lab_results")')]
    finally:
        con.close()
    return [c for c in cols if c not in ("fid", "sample_id", "lab", "certificate")]


def element_stats(path, col, sample_type=None):
    """Percentis do elemento (usa a última análise de cada amostra)."""
    if not re.match(r"^[A-Za-z][A-Za-z0-9_]*$", col or ""):
        raise ValueError(tr_("nome de coluna inválido: {0}").format(col))
    sql = (f'SELECT l."{col}" FROM lab_results l JOIN geochem_samples g ON g.sample_id = l.sample_id '  # nosec B608 - nomes de tabela/coluna internos; valores via parâmetros
           f'WHERE l."{col}" IS NOT NULL' + (" AND g.sample_type = ?" if sample_type else ""))
    vals = sorted(r[0] for r in query(path, sql, (sample_type,) if sample_type else ()))
    if not vals:
        return None

    def pct(p):
        k = (len(vals) - 1) * p / 100.0
        lo, hi = int(math.floor(k)), int(math.ceil(k))
        return vals[lo] + (vals[hi] - vals[lo]) * (k - lo)
    return {"n": len(vals), "min": vals[0], "max": vals[-1], "p50": pct(50), "p75": pct(75),
            "p90": pct(90), "p95": pct(95), "p98": pct(98)}


def utm_default(epsg):
    """Datum/zona padrão do projeto a partir do EPSG (SIRGAS/SAD69/WGS84 UTM)."""
    from .crs import _UTM_TABLE
    for (d, h), (base, zmin, zmax) in _UTM_TABLE.items():
        z = int(epsg) - base
        if zmin <= z <= zmax and utm_epsg(d, f"{z}{h}") == (int(epsg), True):
            return d, f"{z}{h}"
    return None
