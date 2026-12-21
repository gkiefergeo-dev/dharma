# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Autoteste: exercita as funções principais com dados sintéticos numa pasta temporária (com acento e espaço
no nome, de propósito) e devolve ✓/✗ por etapa. Serve para conferir uma instalação nova (Windows, macOS, Linux,
QGIS 3.22 a 4) sem tocar nos dados do usuário. Não usa internet."""
import datetime
import os
import platform
import shutil
import sys
import tempfile
import time
import traceback

from osgeo import gdal, ogr, osr

EPSG = 31982          # SIRGAS 2000 / UTM 22S
X0, Y0 = 560000.0, 8290000.0


def check(cond, msg="verificação falhou"):
    if not cond:
        raise AssertionError(msg)


def _srs(epsg):
    s = osr.SpatialReference()
    s.ImportFromEPSG(epsg)
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


class SelfTest:
    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="DHARMA autoteste ç ")
        self.gpkg = os.path.join(self.root, "projeto teste ção.gpkg")
        self.results = []          # (etapa, ok, detalhe, segundos)

    # ------------------------------------------------------------------ etapas
    def env(self):
        try:
            from qgis.core import Qgis
            qv = Qgis.QGIS_VERSION
        except Exception:  # noqa: BLE001
            qv = "sem QGIS"
        try:
            from qgis.PyQt.QtCore import QT_VERSION_STR
        except Exception:  # noqa: BLE001
            QT_VERSION_STR = "?"
        p = os.path.join(self.root, "escrita ção.txt")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("ação ✓")
        with open(p, encoding="utf-8") as fh:
            check(fh.read() == "ação ✓")
        return (f"{platform.system()} {platform.release()} · Python {sys.version.split()[0]} · QGIS {qv} · "
                f"Qt {QT_VERSION_STR} · GDAL {gdal.__version__} · pasta {self.root}")

    def database(self):
        from . import schema
        schema.ensure_schema(self.gpkg, EPSG)
        conv = schema.CoordConverter(EPSG)
        collars, survey, litho, assays = [], [], [], []
        for i in range(6):
            h = f"FT-{i + 1:02d}"
            collars.append({"hole_id": h, "hole_type": "DDH" if i < 4 else "RC", "x": X0 + i * 80, "y": Y0 + (i % 2) * 60,
                            "z": 700.0 - i, "azimuth": 135.0, "dip": -60.0, "length": 120.0, "datum": "SIRGAS 2000",
                            "utm_zone": "22S", "project_name": "Teste ção"})
            survey += [{"hole_id": h, "depth": 0.0, "azimuth": 135.0, "dip": -60.0},
                       {"hole_id": h, "depth": 120.0, "azimuth": 137.0, "dip": -58.0}]
            for k in range(12):
                f, t = k * 10.0, k * 10.0 + 10.0
                litho.append({"hole_id": h, "from_m": f, "to_m": t, "unit": "XIS" if k % 4 else "QZV",
                              "primary_rock": "xisto" if k % 4 else "veio de quartzo", "descr": "descrição ç"})
                assays.append({"hole_id": h, "sample_id": f"{h}-{k:03d}", "from_m": f, "to_m": t, "element": "Au",
                               "grade": round(0.05 + (2.5 if k in (5, 6) else 0.0) + 0.1 * i, 3), "units": "ppm"})
        w = schema.insert_rows(self.gpkg, "collar", collars, conv)
        for t, rows in (("survey", survey), ("litho", litho), ("assays", assays)):
            schema.insert_rows(self.gpkg, t, rows)
        ds = ogr.Open(self.gpkg)
        n = {t: ds.GetLayerByName(t).GetFeatureCount() for t in ("collar", "survey", "litho", "assays")}
        ds = None
        check(n["collar"] == 6 and n["assays"] == 72, n)
        return f"{n} · avisos de datum: {len(w)}"

    def audit(self):
        from . import qaqc
        probs = qaqc.audit(self.gpkg)
        errs = [p for p in probs if str(p.get("nivel", "")).lower().startswith(("erro", "error", "falha"))]
        return f"{len(probs)} apontamento(s), {len(errs)} erro(s)"

    def mineral(self):
        from . import mineralization as M
        rows = M.per_hole(self.gpkg, "Au", 0.5)
        hits = [r for r in rows if r.get("espessura") or r.get("thickness")]
        check(rows, "nenhum furo processado")
        return f"{len(rows)} furo(s), {len(hits)} com intercepção ≥ 0,5 ppm"

    def export_model(self):
        from . import export_model as E
        out = os.path.join(self.root, "exportação leapfrog")
        os.makedirs(out, exist_ok=True)
        E.export(self.gpkg, out, target="leapfrog", epsg=EPSG)
        out2 = os.path.join(self.root, "exportação datamine")
        os.makedirs(out2, exist_ok=True)
        E.export(self.gpkg, out2, target="datamine", epsg=EPSG)
        return f"{len(os.listdir(out))} + {len(os.listdir(out2))} arquivo(s)"

    def viewer3d(self):
        from . import viewer3d as V
        sc = V.build_scene(self.gpkg, elements=["Au"])
        check(sc is not None, "cena vazia")
        html = V.page(sc)
        p = os.path.join(self.root, "furos 3D.html")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(html)
        return f"{len(sc['holes'])} furo(s), página {os.path.getsize(p) // 1024} KB"

    def tables(self):
        from . import io_tables, xlsx
        p = os.path.join(self.root, "planilha ç.xlsx")
        xlsx.write(p, [{"name": "Aba ç", "headers": ["Furo", "Teor (ppm)", "Observação"],
                        "rows": [["FT-01", 1.25, "ação"], ["FT-02", 0.5, "côr"]]}])
        h, data = io_tables.read_table(p)
        check(len(data) == 2 and "Observação" in h, (h, data))
        c = os.path.join(self.root, "tabela ç.csv")
        with open(c, "w", encoding="cp1252", newline="") as fh:       # CSV salvo pelo Excel do Windows
            fh.write("Furo;Descrição\nFT-01;veio de quartzo com pirita\n")
        h2, d2 = io_tables.read_table(c)
        check(len(d2) == 1, (h2, d2))
        return f"Excel {len(data)} linhas · CSV cp1252 cabeçalhos {h2}"

    def sigmine_search(self):
        from . import sigmine_search as S
        p = os.path.join(self.root, "sigmine teste", "sigmine_20260101.gpkg")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        ds = ogr.GetDriverByName("GPKG").CreateDataSource(p)
        lyr = ds.CreateLayer("processos_minerarios", _srs(4674), ogr.wkbMultiPolygon)
        for name, t in (("PROCESSO", ogr.OFTString), ("NUMERO", ogr.OFTInteger), ("ANO", ogr.OFTInteger),
                        ("AREA_HA", ogr.OFTReal), ("FASE", ogr.OFTString), ("ULT_EVENTO", ogr.OFTString),
                        ("NOME", ogr.OFTString), ("SUBS", ogr.OFTString), ("USO", ogr.OFTString), ("UF", ogr.OFTString)):
            lyr.CreateField(ogr.FieldDefn(name, t))
        for i in range(30):
            f = ogr.Feature(lyr.GetLayerDefn())
            n = 999100 + i
            f.SetField("PROCESSO", f"{n // 1000}.{n % 1000:03d}/20{10 + i % 15}")
            f.SetField("NUMERO", n)
            f.SetField("ANO", 2010 + i % 15)
            f.SetField("AREA_HA", 100.0 + i)
            f.SetField("FASE", "AUTORIZAÇÃO DE PESQUISA" if i % 2 else "REQUERIMENTO DE PESQUISA")
            f.SetField("ULT_EVENTO", f"EVENTO TESTE EM {1 + i % 28:02d}/03/2024")
            f.SetField("NOME", "ALFA MINERAÇÃO LTDA (TESTE)" if i % 3 else "José da Silva (teste)")
            f.SetField("SUBS", "MINÉRIO DE OURO" if i % 2 else "AREIA")
            f.SetField("USO", "Industrial")
            f.SetField("UF", "GO")
            x, y = -50.4 + (i % 6) * 0.02, -15.5 + (i // 6) * 0.02
            g = ogr.CreateGeometryFromWkt(f"MULTIPOLYGON((({x} {y},{x + 0.018} {y},{x + 0.018} {y + 0.018},"
                                          f"{x} {y + 0.018},{x} {y})))")
            f.SetGeometry(g)
            lyr.CreateFeature(f)
        ds = None
        S._CACHE.clear()
        idx = S.open_index(p)
        check(len(idx.rows) == 30)
        a = S.search(idx, {"titular": "jose silva", "titular_mode": "all"})
        b = S.search(idx, {"substancias": ["OURO"], "processos": "/2011"})
        pt = ogr.Geometry(ogr.wkbPoint)
        pt.AddPoint_2D(-50.35, -15.45)
        c = S.search(idx, {"geom": S.buffer_geom(pt, idx.srs(), 3, idx.srs())})
        S._CACHE.clear()
        idx2 = S.open_index(p)                     # segunda vez: pelo cache
        out = os.path.join(self.root, "busca ç.gpkg")
        S.write_gpkg(out, "busca", idx2, c)
        S.write_xlsx(os.path.join(self.root, "busca ç.xlsx"), idx2, c, "teste", S.summary(c))
        S.write_csv(os.path.join(self.root, "busca ç.csv"), idx2, c)
        check(os.path.exists(p + ".dharma_idx.json.gz"), "cache não gravado")
        return f"titular {len(a)} · ouro/2011 {len(b)} · raio 3 km {len(c)} · cache ok"

    def qfield(self):
        from . import qfield as Q
        info = Q.export_package(self.gpkg, os.path.join(self.root, "pacote qfield"))
        rep = Q.import_package(self.gpkg, info["dir"], dry_run=True)
        return f"pacote com {sum(info['layers'].values())} registro(s) · volta sem mudanças: {Q.summary_text(rep)[:60]}"

    def structural(self):
        from . import structural as ST
        svg = ST.stereonet_svg(planes=[(135, 60), (140, 55), (320, 70)], lines=[(45, 20)], title="teste")
        check(svg.startswith("<svg") or "<svg" in svg[:200])
        return f"estereograma SVG {len(svg) // 1024} KB"

    def locked_file(self):
        """No Windows um GeoPackage aberto não pode ser apagado: a exportação deve usar outro nome."""
        from .sections import free_path
        p = os.path.join(self.root, "aberto.gpkg")
        ds = ogr.GetDriverByName("GPKG").CreateDataSource(p)
        ds.CreateLayer("x", _srs(EPSG), ogr.wkbPoint)
        ds.FlushCache()
        held = ogr.Open(p)                        # simula a camada aberta no QGIS
        q = free_path(p)
        check(held.GetLayerCount() == 1)
        held = None
        ds = None
        same = os.path.normcase(q) == os.path.normcase(p)
        return ("arquivo liberado e substituído normalmente" if same else
                f"arquivo em uso → gravaria como {os.path.basename(q)} (comportamento esperado no Windows)")

    # ------------------------------------------------------------------ execução
    STEPS = [("Ambiente e escrita com acentos", "env"), ("Banco de sondagem (GeoPackage)", "database"),
             ("Auditoria QAQC", "audit"), ("Intercepções mineralizadas", "mineral"),
             ("Exportação Leapfrog / Datamine", "export_model"), ("Visualizador 3D (HTML)", "viewer3d"),
             ("Excel e CSV (cp1252)", "tables"), ("Busca SIGMINE", "sigmine_search"), ("Pacote QField", "qfield"),
             ("Estrutural (estereograma)", "structural"), ("Arquivo em uso", "locked_file")]

    DB_STEPS = {"audit", "mineral", "export_model", "viewer3d", "qfield"}

    def run(self, progress=None):
        db_ok = True
        for i, (label, meth) in enumerate(self.STEPS):
            if progress:
                progress(i, len(self.STEPS), label)
            if meth in self.DB_STEPS and not db_ok:
                self.results.append((label, False, "pulada (o banco não foi criado)", 0.0))
                continue
            t0 = time.time()
            try:
                det = getattr(self, meth)()
                self.results.append((label, True, det, time.time() - t0))
            except Exception as e:  # noqa: BLE001 – o relatório mostra o erro e segue
                tb = traceback.format_exc(limit=6)
                self.results.append((label, False, f"{e.__class__.__name__}: {e}\n{tb}", time.time() - t0))
                if meth == "database":
                    db_ok = False
        self.cleanup()
        return self.results

    def cleanup(self):
        try:
            shutil.rmtree(self.root)
            self.cleaned = True
        except OSError:
            self.cleaned = False

    def report(self, version=""):
        ok = sum(1 for r in self.results if r[1])
        lines = [f"DHARMA {version} – autoteste {datetime.datetime.now():%d/%m/%Y %H:%M}",
                 f"Resultado: {ok} de {len(self.results)} etapas OK", ""]
        for label, good, det, sec in self.results:
            lines.append(f"{'✓' if good else '✗'} {label} ({sec:.1f} s)")
            for ln in str(det).splitlines():
                lines.append(f"    {ln}")
        lines.append("")
        lines.append("Pasta temporária apagada." if getattr(self, "cleaned", False) else
                     f"Pasta temporária não pôde ser apagada (arquivo em uso?): {self.root}")
        return "\n".join(lines)
