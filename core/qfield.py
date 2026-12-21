# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Pacote de campo para o QField (celular/tablet) e volta dos dados ao banco do projeto.

Ida (`export_package`): cria a pasta `<projeto>_QField/` com
- `campo.gpkg` – cópia das camadas editáveis (pontos de mapeamento, amostras, trincheiras, furos) com o campo
  `dharma_fid` (fid no banco do projeto; vazio = registro novo feito no campo) e as camadas de referência
  (área, processos, alvos do ranking) só para leitura;
- `DCIM/` – fotos tiradas no QField (o campo `photo` guarda o caminho relativo);
- `dharma_qfield.json` – manifesto: quando, de que banco, e um resumo (hash) de cada registro exportado.
O `.qgs` com formulários é montado pela interface (ui_qfield.py), que precisa da API do QGIS.

Volta (`import_package`): compara o `campo.gpkg` que voltou com o manifesto –
- registros sem `dharma_fid` → **novos**: entram no banco (coordenadas lidas da geometria, no CRS do projeto);
- registros com `dharma_fid` e hash diferente → **alterados no campo**: atualizam o registro do banco, a menos
  que o banco também tenha mudado depois da exportação (aí é **conflito** e nada é sobrescrito);
- registros exportados que sumiram → **apagados no campo**: só listados, nunca apagados do banco.
`dry_run=True` só conta (prévia na interface). Só GDAL/OGR.
"""
from .i18n import tr_
import datetime
import hashlib
import json
import os
import shutil

from osgeo import ogr, osr

from . import fieldwork as F
from .schema import project_epsg

ogr.UseExceptions()

FIELD_GPKG = "campo.gpkg"
MANIFEST = "dharma_qfield.json"
PHOTO_DIR = "DCIM"
UID = "dharma_fid"
# camadas editáveis: (tabela, campo-chave, rótulo no QField)
EDITABLE = [("map_points", "point_id", "Pontos de mapeamento"),
            ("geochem_samples", "sample_id", "Amostras geoquímicas"),
            ("trenches", "trench_id", "Trincheiras"),
            ("collar", "hole_id", "Furos (collar)")]
# referência (só leitura no campo)
REFERENCE = [("project_area", "Área do projeto"), ("project_claims", "Processos ANM"),
             ("intel_targeting", "Alvos do ranking"), ("intel_alvos", "Alvos (Data Intelligence)")]
SKIP_HASH = {UID, "lat", "lon"}


def package_dir(project_gpkg, out_dir=None):
    name = os.path.splitext(os.path.basename(project_gpkg))[0]
    return os.path.join(out_dir or os.path.dirname(project_gpkg), f"{name}_QField")


def _fields(lyr):
    d = lyr.GetLayerDefn()
    return [d.GetFieldDefn(i).GetName() for i in range(d.GetFieldCount())]


def _row_hash(f, names):
    vals = []
    for n in names:
        if n in SKIP_HASH:
            continue
        v = f.GetField(n)
        if isinstance(v, float):
            v = round(v, 3)
        vals.append(f"{n}={'' if v is None else v}")
    g = f.GetGeometryRef()
    if g is not None and not g.IsEmpty():
        if g.GetGeometryType() in (ogr.wkbPoint, ogr.wkbPoint25D):
            vals.append(f"g={round(g.GetX(), 2)},{round(g.GetY(), 2)}")
        else:
            vals.append("g=" + ";".join(f"{round(p[0], 2)},{round(p[1], 2)}" for p in g.GetPoints() or []))
    return hashlib.sha1("|".join(vals).encode("utf-8"), usedforsecurity=False).hexdigest()[:16]  # nosec B324


def export_package(project_gpkg, out_dir=None, tables=None, overwrite=False):
    """Cria a pasta do pacote. Devolve {"dir", "gpkg", "layers": {tabela: n}, "reference": [...]}."""
    if not project_epsg(project_gpkg):
        raise ValueError(tr_("banco sem CRS do projeto"))
    F.ensure_schema(project_gpkg)
    tables = tables or [t for t, _k, _l in EDITABLE]
    pdir = package_dir(project_gpkg, out_dir)
    gp = os.path.join(pdir, FIELD_GPKG)
    if os.path.exists(gp):
        if not overwrite:
            raise FileExistsError(tr_("já existe um pacote em {0} – importe os dados dele antes ou exporte por cima").format(pdir))
        os.remove(gp)
    os.makedirs(os.path.join(pdir, PHOTO_DIR), exist_ok=True)
    src = ogr.Open(project_gpkg)
    dst = ogr.GetDriverByName("GPKG").CreateDataSource(gp)
    manifest = {"created": datetime.datetime.now().isoformat(timespec="seconds"),
                "project_gpkg": os.path.abspath(project_gpkg), "epsg": project_epsg(project_gpkg),
                "tables": {}, "reference": []}
    counts = {}
    for t, key, _lab in EDITABLE:
        if t not in tables:
            continue
        sl = src.GetLayerByName(t)
        if sl is None:
            continue
        names = _fields(sl)
        dl = dst.CreateLayer(t, sl.GetSpatialRef(), sl.GetGeomType(), options=["FID=fid", "GEOMETRY_NAME=geom"])
        for i in range(sl.GetLayerDefn().GetFieldCount()):
            dl.CreateField(sl.GetLayerDefn().GetFieldDefn(i))
        dl.CreateField(ogr.FieldDefn(UID, ogr.OFTInteger64))
        hashes = {}
        dl.StartTransaction()
        for f in sl:
            o = ogr.Feature(dl.GetLayerDefn())
            for n in names:
                v = f.GetField(n)
                if v is not None:
                    o.SetField(n, v)
            o.SetField(UID, f.GetFID())
            g = f.GetGeometryRef()
            if g is not None:
                o.SetGeometry(g.Clone())
            dl.CreateFeature(o)
            hashes[str(f.GetFID())] = _row_hash(f, names)
        dl.CommitTransaction()
        manifest["tables"][t] = {"key": key, "hashes": hashes}
        counts[t] = len(hashes)
    for t, _lab in REFERENCE:
        sl = src.GetLayerByName(t)
        if sl is None or sl.GetFeatureCount() == 0:
            continue
        dst.CopyLayer(sl, t)
        manifest["reference"].append(t)
    # picklists vão junto: o .qgs usa os valores nas listas dos formulários
    pk = src.GetLayerByName("picklists")
    if pk is not None:
        dst.CopyLayer(pk, "picklists")
    src = dst = None
    with open(os.path.join(pdir, MANIFEST), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=1)
    return {"dir": pdir, "gpkg": gp, "layers": counts, "reference": manifest["reference"]}


def picklists(gpkg):
    ds = ogr.Open(gpkg)
    lyr = ds.GetLayerByName("picklists") if ds else None
    out = {}
    if lyr is not None:
        for f in lyr:
            out.setdefault(f.GetField("picklist_name"), []).append(f.GetField("value"))
    return out


def _load_manifest(pdir):
    p = os.path.join(pdir, MANIFEST)
    if not os.path.exists(p):
        raise FileNotFoundError(tr_("{0} não encontrado em {1}: escolha a pasta do pacote exportado pelo DHARMA").format(MANIFEST, pdir))
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)


def datum_label(srs):
    """Rótulo do datum como o DHARMA grava (SIRGAS2000, WGS84, SAD69…)."""
    code = srs.GetAuthorityCode("DATUM") or ""
    named = {"6674": "SIRGAS2000", "6326": "WGS84", "6618": "SAD69", "6248": "PSAD56", "6322": "WGS72",
             "6269": "NAD83", "6267": "NAD27"}
    if code in named:
        return named[code]
    dat = (srs.GetAttrValue("DATUM") or "").upper()
    return "SIRGAS2000" if "SIRGAS" in dat or "AMERICAS_2000" in dat else "WGS84" if "WGS" in dat else dat


def _xy_fields(g, srs, lonlat_tr):
    """x/y/z/datum/zona/lat/lon a partir da geometria (no CRS do projeto). Trincheira: ponto inicial."""
    x, y = g.GetPoint_2D(0) if g.GetGeometryType() not in (ogr.wkbPoint, ogr.wkbPoint25D) else (g.GetX(), g.GetY())
    lon, lat, _ = lonlat_tr.TransformPoint(x, y)
    out = {"x": round(x, 3), "y": round(y, 3), "lat": round(lat, 8), "lon": round(lon, 8)}
    if g.GetCoordinateDimension() == 3:
        z = g.GetPoint(0)[2] if g.GetGeometryType() not in (ogr.wkbPoint, ogr.wkbPoint25D) else g.GetZ()
        if z:
            out["z"] = round(z, 2)
    zone = srs.GetUTMZone()
    if zone:
        out["utm_zone"] = f"{abs(zone)}{'N' if zone > 0 else 'S'}"
        out["datum"] = datum_label(srs)
    return out


def import_package(project_gpkg, pdir, dry_run=False, update_changed=True):
    """Traz o que foi feito no campo. Devolve {tabela: {"novos": [...], "alterados": [...], "conflitos": [...],
    "apagados": [...], "duplicados": [...]}} e grava (se não for dry_run)."""
    man = _load_manifest(pdir)
    gp = os.path.join(pdir, FIELD_GPKG)
    if not os.path.exists(gp):
        raise FileNotFoundError(tr_("{0} não encontrado em {1}").format(FIELD_GPKG, pdir))
    epsg = project_epsg(project_gpkg)
    if int(man.get("epsg") or 0) != int(epsg or 0):
        raise ValueError(tr_("o pacote está em EPSG:{0} e o projeto em EPSG:{1}").format(man.get('epsg'), epsg))
    s = osr.SpatialReference()
    s.ImportFromEPSG(int(epsg))
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    geo = osr.SpatialReference()
    geo.ImportFromEPSG(4674)
    geo.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    lonlat = osr.CoordinateTransformation(s, geo)
    field = ogr.Open(gp)
    db = ogr.Open(project_gpkg, 0 if dry_run else 1)
    report = {}
    for t, info in man["tables"].items():
        fl, dl = field.GetLayerByName(t), db.GetLayerByName(t)
        if fl is None or dl is None:
            continue
        key = info["key"]
        hashes = info["hashes"]
        names = [n for n in _fields(dl)]
        fnames = set(_fields(fl))
        rep = {"novos": [], "alterados": [], "conflitos": [], "apagados": [], "duplicados": []}
        done_keys = set(man.get("imported", {}).get(t, []))
        common = [n for n in names if n in fnames]
        seen = set()
        existing_keys = {f.GetField(key) for f in dl if f.GetField(key)}
        dl.ResetReading()
        if not dry_run:
            dl.StartTransaction()
        try:
            for f in fl:
                uid = f.GetField(UID) if UID in fnames else None
                label = f.GetField(key) if key in fnames else None
                g = f.GetGeometryRef()
                if uid is None:
                    if label and label in done_keys:
                        continue                       # já veio numa importação anterior deste pacote
                    if label and label in existing_keys:
                        rep["duplicados"].append(label)
                        continue
                    rep["novos"].append(label or tr_("(sem {0})").format(key))
                    if dry_run:
                        continue
                    o = ogr.Feature(dl.GetLayerDefn())
                    vals = {n: f.GetField(n) for n in names if n in fnames}
                    if g is not None and not g.IsEmpty():
                        vals.update({k: v for k, v in _xy_fields(g, s, lonlat).items()
                                     if k in names and (vals.get(k) in (None, "") or k in ("x", "y", "lat", "lon"))})
                        o.SetGeometry(g.Clone())
                    for n, v in vals.items():
                        if v is not None and v != "":
                            o.SetField(n, v)
                    dl.CreateFeature(o)
                    if label:
                        existing_keys.add(label)
                        done_keys.add(label)
                    continue
                seen.add(str(uid))
                old = hashes.get(str(uid))
                now = _row_hash(f, common)
                if old is None or now == old:
                    continue
                dbf = dl.GetFeature(int(uid))
                if dbf is None:
                    rep["conflitos"].append(tr_("{0}: apagado no banco depois da exportação").format(label))
                    continue
                in_db = _row_hash(dbf, common)
                if in_db == now:
                    continue                           # o banco já tem esta versão (importação anterior)
                if in_db != old:
                    rep["conflitos"].append(tr_("{0}: alterado no banco e no campo").format(label))
                    continue
                rep["alterados"].append(label)
                if dry_run or not update_changed:
                    continue
                for n in names:
                    if n in fnames:
                        v = f.GetField(n)
                        if v is None:
                            dbf.SetFieldNull(n)
                        else:
                            dbf.SetField(n, v)
                if g is not None:
                    dbf.SetGeometry(g.Clone())
                    for k, v in _xy_fields(g, s, lonlat).items():
                        if k in ("x", "y", "lat", "lon") and k in names:
                            dbf.SetField(k, v)
                dl.SetFeature(dbf)
            rep["apagados"] = sorted(set(hashes) - seen, key=int)
            if not dry_run:
                dl.CommitTransaction()
                man.setdefault("imported", {})[t] = sorted(done_keys)
        except Exception:
            if not dry_run:
                dl.RollbackTransaction()
            raise
        report[t] = rep
    field = db = None
    if not dry_run:
        _archive_photos(project_gpkg, pdir)
        man["last_import"] = datetime.datetime.now().isoformat(timespec="seconds")
        with open(os.path.join(pdir, MANIFEST), "w", encoding="utf-8") as fh:
            json.dump(man, fh, ensure_ascii=False, indent=1)
    return report


def _archive_photos(project_gpkg, pdir):
    """Copia as fotos do pacote para <projeto>/fotos_campo (mesmo nome relativo, sem sobrescrever)."""
    src = os.path.join(pdir, PHOTO_DIR)
    if not os.path.isdir(src):
        return 0
    dst = os.path.join(os.path.dirname(project_gpkg), "fotos_campo")
    n = 0
    for root, _dirs, files in os.walk(src):
        for fn in files:
            rel = os.path.relpath(os.path.join(root, fn), src)
            out = os.path.join(dst, rel)
            if os.path.exists(out):
                continue
            os.makedirs(os.path.dirname(out), exist_ok=True)
            shutil.copy2(os.path.join(root, fn), out)
            n += 1
    return n


def summary_text(report):
    names = {t: lab for t, _k, lab in EDITABLE}
    lines = []
    for t, r in report.items():
        parts = [tr_("{0} novo(s)").format(len(r['novos'])), f"{len(r['alterados'])} alterado(s)"]
        if r["conflitos"]:
            parts.append(f"{len(r['conflitos'])} conflito(s)")
        if r["duplicados"]:
            parts.append(tr_("{0} com código já existente (ignorados)").format(len(r['duplicados'])))
        if r["apagados"]:
            parts.append(tr_("{0} apagado(s) no campo (mantidos no banco)").format(len(r['apagados'])))
        lines.append(f"{names.get(t, t)}: " + ", ".join(parts))
        for c in r["conflitos"][:5]:
            lines.append(f"   conflito – {c}")
        if r["duplicados"]:
            lines.append(tr_("   código repetido: ") + ", ".join(map(str, r["duplicados"][:8])))
    return "\n".join(lines)
