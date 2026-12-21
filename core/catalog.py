# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Catálogo de bases de fundo (personalizável) e localização das versões baixadas.

Tudo o que o DHARMA baixa fica concentrado na pasta de bases, com uma versão por dia:
    <pasta de bases>/<pasta>/00_raw/            downloads (ZIP)
    <pasta de bases>/<pasta>/01_unzipped/<data> extração
    <pasta de bases>/<pasta>/02_gpkg/<prefixo>_<AAAAMMDD>.gpkg   versão pronta
    <pasta de bases>/<pasta>/99_logs/atualizacoes.log
    <pasta de bases>/00_inventario_versoes.csv   uma linha por versão preparada (data, base, feições, MB, fonte)
"""
import glob
import json
import os
import re
import shutil

DEFAULT_CATALOG = os.path.join(os.path.dirname(os.path.dirname(__file__)), "bases_catalogo.json")
USER_CATALOG_NAME = "dharma_bases.json"
TYPES = ("zip", "arcgis", "wfs", "oapif", "arquivo")
INVENTORY_NAME = "00_inventario_versoes.csv"
INVENTORY_COLS = ["data", "hora", "base_id", "base", "arquivo", "camadas", "feicoes", "mb", "fonte"]
SERVICE_TYPES = ("wms", "wfs", "xyz", "vectortile", "arcgis_rest", "portal", "api")


def user_catalog_path(bases_folder):
    return os.path.join(bases_folder, USER_CATALOG_NAME) if bases_folder else None


def load(bases_folder=None):
    """Lista de bases: usa a cópia do usuário se existir, senão o catálogo padrão."""
    path = user_catalog_path(bases_folder)
    if not path or not os.path.exists(path):
        path = DEFAULT_CATALOG
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    bases = data.get("bases", [])
    if path != DEFAULT_CATALOG:
        # bases novas do catálogo padrão (versões futuras do plugin) entram na cópia do usuário,
        # salvo as que ele listou em "_ocultas"
        hidden = set(data.get("_ocultas", []))
        ids = {b.get("id") for b in bases}
        with open(DEFAULT_CATALOG, encoding="utf-8") as f:
            for b in json.load(f).get("bases", []):
                if b["id"] not in ids and b["id"] not in hidden:
                    bases.append(dict(b, _nova=True))
    for b in bases:
        b.setdefault("pasta", b["id"].upper())
        b.setdefault("prefixo", b["id"])
        b.setdefault("grupo", "Outras")
        b.setdefault("padrao", False)
    return bases


def ensure_user_catalog(bases_folder):
    """Cria a cópia editável do catálogo na pasta de bases (se ainda não existir)."""
    path = user_catalog_path(bases_folder)
    os.makedirs(bases_folder, exist_ok=True)
    if not os.path.exists(path):
        shutil.copyfile(DEFAULT_CATALOG, path)
    return path


def restore_default(bases_folder):
    path = user_catalog_path(bases_folder)
    if os.path.exists(path):
        shutil.copyfile(path, path + ".bak")
    shutil.copyfile(DEFAULT_CATALOG, path)
    return path


def add_base(bases_folder, entry):
    """Acrescenta uma base ao catálogo do usuário. Retorna o id gravado."""
    path = ensure_user_catalog(bases_folder)
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    ids = {b["id"] for b in data.get("bases", [])}
    base_id = re.sub(r"[^a-z0-9_]", "_", entry.get("id") or entry["nome"].lower())[:40].strip("_")
    candidate, n = base_id, 2
    while candidate in ids:
        candidate, n = f"{base_id}_{n}", n + 1
    entry = dict(entry, id=candidate)
    entry.setdefault("pasta", candidate.upper())
    entry.setdefault("prefixo", candidate)
    data.setdefault("bases", []).append(entry)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return candidate


def gpkg_dir(bases_folder, base):
    return os.path.join(bases_folder, base["pasta"], "02_gpkg")


def versions(bases_folder, base):
    """GeoPackages já preparados, do mais novo para o mais antigo."""
    if not bases_folder:
        return []
    pattern = os.path.join(gpkg_dir(bases_folder, base), f"{base['prefixo']}_*.gpkg")
    # só versões completas (prefixo_AAAAMMDD[_HHMMSS].gpkg): arquivos .tmp/.src de um download interrompido
    # não podem virar "a versão mais recente"
    ok = re.compile(re.escape(base["prefixo"]) + r"_\d{8}(_\d{6})?\.gpkg$", re.I)
    return sorted((p for p in glob.glob(pattern) if ok.search(os.path.basename(p))), reverse=True)


def latest(bases_folder, base):
    v = versions(bases_folder, base)
    return v[0] if v else None


def version_date(path):
    m = re.search(r"_(\d{8})(?:_\d{6})?\.gpkg$", path or "")
    if not m:
        return None
    d = m.group(1)
    return f"{d[6:8]}/{d[4:6]}/{d[0:4]}"


def by_id(bases, base_id):
    return next((b for b in bases if b["id"] == base_id), None)


def latest_sigmine(bases_folder):
    """Caminho do SIGMINE mais recente (ou None)."""
    if not bases_folder:
        return None
    try:
        b = by_id(load(bases_folder), "sigmine")
    except (OSError, ValueError):
        b = None
    b = b or {"id": "sigmine", "pasta": "SIGMINE", "prefixo": "sigmine"}
    return latest(bases_folder, b)


# ----------------------------------------------------------------------
# Versionamento: inventário central das versões diárias
# ----------------------------------------------------------------------
def inventory_path(bases_folder):
    return os.path.join(bases_folder, INVENTORY_NAME) if bases_folder else None


def gpkg_summary(path):
    """[(camada, nº de feições)] de um GeoPackage (sem layer_styles)."""
    from osgeo import ogr
    out = []
    ds = ogr.Open(path)
    if ds is None:
        return out
    for i in range(ds.GetLayerCount()):
        lyr = ds.GetLayer(i)
        if lyr.GetName() != "layer_styles":
            out.append((lyr.GetName(), lyr.GetFeatureCount()))
    ds = None
    return out


def record_version(bases_folder, base, gpkg_path):
    """Acrescenta (ou atualiza, se a mesma versão foi refeita) a linha da versão no inventário central."""
    import csv
    import datetime
    inv = inventory_path(bases_folder)
    rows = read_inventory(bases_folder)
    summ = gpkg_summary(gpkg_path)
    now = datetime.datetime.now()
    m = re.search(r"_(\d{8})(?:_\d{6})?\.gpkg$", gpkg_path)
    day = m.group(1) if m else now.strftime("%Y%m%d")
    new = {"data": f"{day[0:4]}-{day[4:6]}-{day[6:8]}", "hora": now.strftime("%H:%M"), "base_id": base["id"],
           "base": base.get("nome", base["id"]), "arquivo": os.path.relpath(gpkg_path, bases_folder),
           "camadas": "; ".join(n for n, _ in summ), "feicoes": sum(c for _, c in summ),
           "mb": f"{os.path.getsize(gpkg_path) / 1048576.0:.1f}" if os.path.exists(gpkg_path) else "",
           "fonte": base.get("_fonte_usada") or base.get("url") or base.get("caminho", "")}
    rows = [r for r in rows if r.get("arquivo") != new["arquivo"]] + [new]
    with open(inv, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=INVENTORY_COLS, delimiter=";")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in INVENTORY_COLS})
    return new


def read_inventory(bases_folder):
    import csv
    inv = inventory_path(bases_folder)
    if not inv or not os.path.exists(inv):
        return []
    with open(inv, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh, delimiter=";"))


def version_table(bases_folder, base):
    """Versões diárias de uma base, da mais nova para a mais antiga: [{arquivo, data, feicoes, mb}]."""
    inv = {r["arquivo"]: r for r in read_inventory(bases_folder)}
    out = []
    for p in versions(bases_folder, base):
        rel = os.path.relpath(p, bases_folder)
        r = inv.get(rel, {})
        out.append({"arquivo": p, "data": version_date(p), "feicoes": r.get("feicoes", ""),
                    "mb": r.get("mb") or f"{os.path.getsize(p) / 1048576.0:.1f}", "hora": r.get("hora", "")})
    return out


def services(bases_folder=None):
    """Serviços online e portais (WMS, WFS, XYZ, vector tiles, ArcGIS REST, portais) do catálogo."""
    with open(DEFAULT_CATALOG, encoding="utf-8") as f:
        out = json.load(f).get("servicos", [])
    path = user_catalog_path(bases_folder)
    if path and os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                extra = json.load(f).get("servicos", [])
            names = {s["nome"] for s in out}
            out += [s for s in extra if s.get("nome") not in names]
        except (OSError, ValueError):
            pass
    for s in out:
        s.setdefault("grupo", "Outros")
        s.setdefault("regiao", "")
    return out
