# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Bases de fundo: baixa e prepara (GeoPackage datado) as bases do catálogo."""
from ..core.i18n import tr_
import os
import re
from datetime import datetime

from qgis.core import (
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingMultiStepFeedback,
    QgsProcessingOutputString,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterEnum,
    QgsProcessingParameterFile,
    QgsProcessingParameterNumber,
    QgsSettings,
    QgsVectorLayer,
)

from . import common
from ..core import catalog

SETTINGS_BASES = "DHARMA/bases_folder"


def _layer_name(text):
    t = re.sub(r"[^0-9a-zA-Z_]", "_", os.path.splitext(os.path.basename(text))[0]).strip("_").lower()
    return t or "camada"


class BasesDownload(QgsProcessingAlgorithm):
    BASES = "BASES"
    FOLDER = "BASE_FOLDER"
    KEEP = "KEEP_VERSIONS"
    KEEP_GPKG = "KEEP_GPKG"
    FORCE = "FORCE"
    LOAD = "LOAD"
    OUTPUT = "OUTPUT"

    def __init__(self):
        super().__init__()
        self._bases = []

    def name(self):
        return "bases_download"

    def displayName(self):
        return tr_("1 · Baixar / atualizar bases de fundo")

    def group(self):
        return tr_("Bases de fundo")

    def groupId(self):
        return "bases"

    def shortHelpString(self):
        lines = [tr_("Baixa e prepara as bases públicas escolhidas (cada uma vira um GeoPackage "
                 "datado em <pasta das bases>/<BASE>/02_gpkg)."), "",
                 tr_("O catálogo é personalizável no painel DHARMA → aba Bases "
                 "(arquivo dharma_bases.json na pasta das bases)."), "", tr_("Bases do catálogo:")]
        lines += [f"• {b['nome']} [{b['tipo']}]" for b in self._bases]
        return "\n".join(lines)

    def createInstance(self):
        return BasesDownload()

    def _catalog(self):
        folder = QgsSettings().value(SETTINGS_BASES, "", type=str)
        try:
            return catalog.load(folder or None)
        except (OSError, ValueError):
            return catalog.load(None)

    def initAlgorithm(self, config=None):
        self._bases = self._catalog()
        folder = QgsSettings().value(SETTINGS_BASES, "", type=str)
        self.addParameter(QgsProcessingParameterEnum(
            self.BASES, tr_("Bases"), options=[b["nome"] for b in self._bases], allowMultiple=True,
            defaultValue=[i for i, b in enumerate(self._bases) if b.get("padrao")]))
        self.addParameter(QgsProcessingParameterFile(
            self.FOLDER, tr_("Pasta das bases de fundo"), behavior=common.folder_behavior(),
            defaultValue=folder or None))
        self.addParameter(QgsProcessingParameterBoolean(
            self.LOAD, tr_("Carregar no mapa ao terminar"), defaultValue=True))
        self.addParameter(QgsProcessingParameterBoolean(
            self.FORCE, tr_("Baixar de novo mesmo se já houver a versão de hoje"), defaultValue=False))
        self.addParameter(common.set_advanced(QgsProcessingParameterNumber(
            self.KEEP, tr_("Downloads brutos (ZIP/extração) a manter por base (0 = todos)"),
            type=common.number_type("int"), defaultValue=2, minValue=0)))
        self.addParameter(common.set_advanced(QgsProcessingParameterNumber(
            self.KEEP_GPKG, tr_("Versões de GeoPackage a manter por base (0 = todas)"),
            type=common.number_type("int"), defaultValue=0, minValue=0)))
        self.addOutput(QgsProcessingOutputString(self.OUTPUT, "Resumo"))

    # ------------------------------------------------------------------
    def processAlgorithm(self, parameters, context, feedback):
        idx = self.parameterAsEnums(parameters, self.BASES, context)
        folder = self.parameterAsFile(parameters, self.FOLDER, context)
        if not folder:
            raise QgsProcessingException(tr_("Escolha a pasta das bases de fundo."))
        os.makedirs(folder, exist_ok=True)
        bases = catalog.load(folder)
        keep = self.parameterAsInt(parameters, self.KEEP, context)
        keep_gpkg = self.parameterAsInt(parameters, self.KEEP_GPKG, context)
        force = self.parameterAsBool(parameters, self.FORCE, context)
        load = self.parameterAsBool(parameters, self.LOAD, context)
        chosen = [bases[i] for i in idx if i < len(bases)]
        if not chosen:
            raise QgsProcessingException(tr_("Escolha pelo menos uma base."))

        ok, failed = [], []
        multi = QgsProcessingMultiStepFeedback(len(chosen), feedback)
        for n, base in enumerate(chosen):
            if feedback.isCanceled():
                break
            feedback.pushInfo(f"\n=== {base['nome']} ===")
            multi.setCurrentStep(n)
            sub = multi
            try:
                path, layers = self._prepare(base, folder, force, keep, keep_gpkg, context, sub)
                ok.append(base["nome"])
                try:
                    v = catalog.record_version(folder, base, path)
                    feedback.pushInfo(tr_("Versão {0} registrada no inventário ({1} feições, {2} MB): {3}").format(v['data'], v['feicoes'], v['mb'], catalog.INVENTORY_NAME))
                except Exception as e:                # noqa: BLE001 – inventário nunca derruba o download
                    feedback.reportError(tr_("Inventário de versões não atualizado: {0}").format(e))
                if load:
                    from .. import styles
                    for lname in layers:
                        if lname == "layer_styles":
                            continue
                        title = base["nome"] if len(layers) == 1 else f"{base['nome']} – {lname}"
                        common.load_on_completion(context, f"{path}|layername={lname}", title,
                                                  group=tr_("Bases de fundo"),
                                                  visible=styles.default_visible(base["id"], lname))
            except QgsProcessingException as e:
                if feedback.isCanceled():
                    raise
                failed.append(f"{base['nome']}: {e}")
                feedback.reportError(f"FALHOU: {e}")
            except Exception as e:                    # uma base com problema não derruba as outras
                failed.append(f"{base['nome']}: {e}")
                feedback.reportError(f"FALHOU: {e}")
        feedback.setProgress(100)
        summary = tr_("Prontas: {0}. Com falha: {1}.").format(len(ok), len(failed))
        if failed:
            summary += "\n" + "\n".join(failed)
        feedback.pushInfo("\n" + summary)
        if failed and not ok:
            raise QgsProcessingException(tr_("Nenhuma base foi preparada.\n") + "\n".join(failed))
        return {self.OUTPUT: summary}

    def _style(self, gpkg, base, feedback):
        from .. import styles
        try:
            done = styles.style_gpkg(gpkg, base["id"])
            if done:
                feedback.pushInfo(tr_("Estilo padrão gravado: {0}").format(', '.join(done)))
        except Exception as e:                       # estilo nunca derruba o download
            feedback.reportError(tr_("Não foi possível gravar o estilo: {0}").format(e))

    # ------------------------------------------------------------------
    def _usgs_source(self, base, raw, tmp, today, force, context, feedback):
        """Arquivo de origem de uma base de pontos do USGS: ZIP/CSV baixado ou serviço ArcGIS gravado num
        GeoPackage temporário (só a caixa do país). Se a fonte principal falhar, tenta a alternativa do catálogo.
        Retorna (caminho, descrição da fonte usada)."""
        from ..core import usgs
        tries = [base] + ([dict(base, **base["alternativa"])] if isinstance(base.get("alternativa"), dict) else [])
        bbox = usgs.COUNTRY_BBOX.get(usgs.I._plain(base.get("pais", "Brazil")))
        fails = []
        for i, b in enumerate(tries, 1):
            tipo = b.get("tipo", "zip")
            label = {"zip": tr_("arquivo ZIP"), "csv": tr_("arquivo CSV"), "arcgis": tr_("serviço ArcGIS REST"),
                     "arquivo": tr_("arquivo local")}.get(tipo, tipo)
            where = b.get("caminho") or b.get("url", "")
            feedback.pushInfo(tr_("Fonte {0} de {1} ({2}): {3}").format(i, len(tries), label, where))
            try:
                if tipo == "arquivo":
                    if not os.path.exists(where):
                        raise QgsProcessingException(tr_("arquivo não encontrado: {0}").format(where))
                    return where, where
                if tipo == "arcgis":
                    lyr = QgsVectorLayer(f"url='{b['url']}' crs='EPSG:4326'", base["prefixo"], "arcgisfeatureserver")
                    if not lyr.isValid():
                        err = lyr.dataProvider().error().summary() if lyr.dataProvider() else ""
                        raise QgsProcessingException(tr_("o serviço não respondeu ou o endereço mudou")
                                                     + (f" ({err.strip()})" if err.strip() else ""))
                    src = tmp + ".src.gpkg"
                    common.remove(src)
                    if bbox:
                        feedback.pushInfo(tr_("  consultando só a caixa de {0} (lon {1} a {2}, lat {3} a {4})...").format(base.get('pais', 'Brazil'), bbox[0], bbox[2], bbox[1], bbox[3]))
                    common.write_gpkg(lyr, src, "origem", context, append=False, bbox_wgs84=bbox)
                    from osgeo import ogr
                    ds = ogr.Open(src)
                    nf = ds.GetLayer(0).GetFeatureCount() if ds is not None and ds.GetLayerCount() else 0
                    ds = None
                    if not nf:
                        common.remove(src)
                        raise QgsProcessingException(tr_("o serviço respondeu, mas não devolveu nenhum registro na área"))
                    feedback.pushInfo(tr_("  {0} registro(s) recebidos do serviço.").format(nf))
                    return src, b["url"]
                ext = ".csv" if b["url"].lower().split("?")[0].endswith(".csv") else ".zip"
                src = os.path.join(raw, f"{base['prefixo']}_{today}{ext}")
                if force or not os.path.exists(src):
                    common.download(b["url"], src, feedback, timeout=600, expect_zip=(ext == ".zip"))
                else:
                    feedback.pushInfo(tr_("  usando o arquivo já baixado hoje: {0}").format(os.path.basename(src)))
                return src, b["url"]
            except QgsProcessingException as e:
                if feedback.isCanceled():
                    raise
                msg = str(e).split("\nVerifique")[0].replace("\n", " ")
                fails.append(f"fonte {i} ({label}): {msg}")
            except Exception as e:                    # noqa: BLE001 – tenta a próxima fonte
                fails.append(f"fonte {i} ({label}): {e}")
            if i < len(tries):
                feedback.pushWarning(tr_("  {0} – tentando a próxima fonte.").format(fails[-1]))
        raise QgsProcessingException(tr_("nenhuma fonte do USGS respondeu. ") + " | ".join(fails)
                                     + tr_(". Se o site estiver fora do ar, tente mais tarde; se a internet passa por "
                                       "proxy, confira em QGIS → Configurações → Opções → Rede. Também dá para baixar "
                                       "o arquivo no navegador e apontar a base para ele em Editar catálogo."))

    def _prepare_usgs(self, base, root, raw, gpkg, tmp, today, force, keep, keep_gpkg, context, feedback):
        """Pontos do USGS (MRDS, Major Deposits, minerais críticos, minas, VMS) → recorte do país → GeoPackage."""
        from ..core import usgs
        preset = base.get("preset") or "mrds"
        src, used = self._usgs_source(base, raw, tmp, today, force, context, feedback)
        base["_fonte_usada"] = used
        pais = base.get("pais", "Brazil")
        feedback.pushInfo(tr_("Lendo os registros, recortando {0} e traduzindo as substâncias...").format(pais))
        import tempfile
        try:
            with tempfile.TemporaryDirectory(prefix="dharma_usgs_") as tdir:
                st = usgs.prepare(src, tmp, country=pais, feedback=feedback.pushInfo, preset=preset, tmpdir=tdir,
                                  stats=True)
        except (ValueError, OSError) as e:
            raise QgsProcessingException(tr_("o arquivo do USGS não pôde ser lido: {0}").format(e))
        finally:
            if src.endswith(".src.gpkg"):
                common.remove(src)
        for line in usgs.stats_lines(st, pais):
            feedback.pushInfo("  " + line)
        n = st["gravados"]
        if not n:
            common.remove(tmp)
            raise QgsProcessingException(tr_("a fonte foi lida ({0} registros), mas nenhum é de {1} com coordenada e substância válidas.").format(st['lidos'], pais))
        gpkg = common.publish(tmp, gpkg, feedback)
        self._style(gpkg, base, feedback)
        common.keep_latest(os.path.join(raw, f"{base['prefixo']}_*.*"), keep, feedback)
        common.keep_latest(os.path.join(os.path.dirname(gpkg), f"{base['prefixo']}_*.gpkg"), keep_gpkg, feedback)
        common.append_log(os.path.join(root, "99_logs", "atualizacoes.log"),
                          f"{base['id']}: {usgs.LAYER} ({n} de {st['lidos']} registros; fonte {used}) -> {gpkg}")
        feedback.pushInfo(f"Pronta: {gpkg}")
        return gpkg, [usgs.LAYER]

    # ------------------------------------------------------------------
    def _prepare(self, base, folder, force, keep, keep_gpkg, context, feedback):
        today = datetime.now().strftime("%Y%m%d")
        root = os.path.join(folder, base["pasta"])
        raw, unz, gdir = (os.path.join(root, d) for d in ("00_raw", "01_unzipped", "02_gpkg"))
        for d in (raw, unz, gdir, os.path.join(root, "99_logs")):
            os.makedirs(d, exist_ok=True)
        gpkg = os.path.join(gdir, f"{base['prefixo']}_{today}.gpkg")
        if os.path.exists(gpkg) and not force:
            feedback.pushInfo(tr_("Versão de hoje já preparada; usando a existente."))
            self._style(gpkg, base, feedback)
            return gpkg, common.gpkg_layers(gpkg)
        tmp = gpkg + ".tmp.gpkg"
        common.remove(tmp)

        tipo = base.get("tipo", "zip")
        if base.get("processar") in ("usgs_mrds", "usgs_pontos"):
            return self._prepare_usgs(base, root, raw, gpkg, tmp, today, force, keep, keep_gpkg, context, feedback)
        sources = []                      # [(QgsVectorLayer, nome_da_camada)]
        if tipo in ("zip", "arquivo"):
            src = base.get("url") or base.get("caminho", "")
            if tipo == "arquivo" and not src.lower().endswith(".zip"):
                sources = [(QgsVectorLayer(src, "src", "ogr"), base["prefixo"])]
            else:
                if tipo == "arquivo":
                    zip_path = src
                else:
                    zip_path = os.path.join(raw, f"{base['prefixo']}_{today}.zip")
                    if force or not os.path.exists(zip_path):
                        feedback.pushInfo("Baixando...")
                        common.download(src, zip_path, feedback, timeout=300)
                ex_dir = os.path.join(unz, today)
                common.extract(zip_path, ex_dir, feedback)
                shps = common.find_all(ex_dir, (".shp", ".gpkg", ".geojson", ".kml"))
                if not shps:
                    raise QgsProcessingException(tr_("Nenhuma camada vetorial dentro do ZIP."))
                names = base.get("camadas") or {}
                used = set()
                for shp in shps:
                    fname = os.path.basename(shp)
                    lname = (names.get(fname) or (names.get("*") if len(shps) == 1 else None)
                             or _layer_name(shp))
                    base_name, k = lname, 2
                    while lname in used:
                        lname, k = f"{base_name}_{k}", k + 1
                    used.add(lname)
                    sources.append((QgsVectorLayer(shp, lname, "ogr"), lname))
        elif tipo == "arcgis":
            feedback.pushInfo(tr_("Consultando serviço ArcGIS REST (pode levar alguns minutos): {0}").format(base['url']))
            lyr = QgsVectorLayer(f"url='{base['url']}'", base["prefixo"], "arcgisfeatureserver")
            alt = base.get("alternativa") if isinstance(base.get("alternativa"), dict) else None
            if not lyr.isValid() and alt and alt.get("tipo", "arcgis") == "arcgis":
                feedback.pushWarning(tr_("  o serviço principal não respondeu; tentando a alternativa: ") + alt["url"])
                lyr = QgsVectorLayer(f"url='{alt['url']}'", base["prefixo"], "arcgisfeatureserver")
                base["_fonte_usada"] = alt["url"]
            if lyr.isValid():
                feedback.pushInfo(f"  {lyr.featureCount() if lyr.featureCount() >= 0 else '?'} feição(ões) no "
                                  f"serviço; campos: {', '.join(lyr.fields().names()[:25])}")
            sources = [(lyr, base["prefixo"])]
        elif tipo == "wfs":
            sources = [(QgsVectorLayer(f"url='{base['url']}' typename='{base['typename']}'",
                                       base["prefixo"], "WFS"), base["prefixo"])]
        elif tipo == "oapif":
            sources = [(QgsVectorLayer(f"url='{base['url']}' typename='{base['collection']}'",
                                       base["prefixo"], "OAPIF"), base["prefixo"])]
        else:
            raise QgsProcessingException(tr_("tipo '{0}' não suportado ({1})").format(tipo, ', '.join(catalog.TYPES)))

        written = []
        for i, (lyr, lname) in enumerate(sources):
            if feedback.isCanceled():
                raise QgsProcessingException(tr_("Cancelado pelo usuário."))
            if not lyr.isValid():
                feedback.reportError(tr_("Camada inválida, ignorada: {0}").format(lname))
                continue
            feedback.pushInfo(tr_("Gravando camada '{0}'...").format(lname))
            common.write_gpkg(lyr, tmp, lname, context, append=bool(written))
            written.append(lname)
            feedback.setProgress(100.0 * (i + 1) / len(sources))
        if not written:
            common.remove(tmp)
            raise QgsProcessingException(tr_("Nenhuma camada válida (serviço fora do ar ou endereço mudou?)."))
        gpkg = common.publish(tmp, gpkg, feedback)
        self._style(gpkg, base, feedback)

        if tipo == "zip":
            common.keep_latest(os.path.join(raw, f"{base['prefixo']}_*.zip"), keep, feedback)
        common.keep_latest(os.path.join(unz, "[0-9]" * 8), keep, feedback)
        common.keep_latest(os.path.join(gdir, f"{base['prefixo']}_*.gpkg"), keep_gpkg, feedback)
        common.append_log(os.path.join(root, "99_logs", "atualizacoes.log"),
                          f"{base['id']}: {', '.join(written)} -> {gpkg}")
        feedback.pushInfo(f"Pronta: {gpkg}")
        return gpkg, written
