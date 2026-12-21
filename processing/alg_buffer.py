# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Buffer de processo minerário e vizinhos para screening.

Mudanças em relação ao script v0.5:
- busca EXATA do processo (só dígitos: '999.123/2015' == '9991232015');
- camada SIGMINE e campo do processo escolhidos como parâmetros;
- recorta primeiro (buffer -> extrair por localização) e só então corrige
  geometrias e reprojeta: não processa mais o Brasil inteiro;
- marca o processo principal (is_main_claim) e calcula distância (km) e área (ha);
- zona UTM SIRGAS 2000 correta também ao norte do Equador;
- camadas carregadas de forma segura ao fim do algoritmo.
"""
from ..core.i18n import tr_
import os
import re
from datetime import datetime

from qgis import processing
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeature,
    QgsGeometry,
    QgsFields,
    QgsMemoryProviderUtils,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingOutputFile,
    QgsProcessingOutputFolder,
    QgsProcessingParameterField,
    QgsProcessingParameterFile,
    QgsProcessingParameterNumber,
    QgsProcessingParameterString,
    QgsProcessingParameterVectorLayer,
)

from . import common
from ..core.crs import sirgas_utm_epsg_from_lonlat


def digits(text):
    return re.sub(r"\D", "", str(text or ""))


class ClusterBuffer(QgsProcessingAlgorithm):
    SIGMINE = "SIGMINE"
    FIELD = "PROCESS_FIELD"
    BASE = "BASE_FOLDER"
    PROJECT = "PROJECT_NAME"
    PROCESSO = "PROCESSO"
    BUFFER_KM = "BUFFER_KM"
    OUT_DIR = "OUTPUT_FOLDER"
    OUT_CSV = "OUTPUT_CSV"

    def name(self):
        return "cluster_buffer"

    def displayName(self):
        return tr_("3 · Buffer do processo e vizinhos (BI ready, UTM automático)")

    def group(self):
        return tr_("Processos minerários")

    def groupId(self):
        return "processos"

    def shortHelpString(self):
        return (tr_("Localiza um processo ANM no SIGMINE, cria um buffer em km (UTM SIRGAS 2000 "
                "automático) e lista todos os processos que tocam o buffer.\n\n"
                "Saída em <pasta>/Buffer Projects/<projeto>/<data_hora>: GeoPackages do "
                "processo, do buffer e dos vizinhos + CSV para BI com is_main_claim, "
                "dist_km (distância ao processo principal) e area_ha.\n\n"
                "Número do processo: aceita '999.123/2015', '999123/2015' ou '9991232015'."))

    def createInstance(self):
        return ClusterBuffer()

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterVectorLayer(
            self.SIGMINE, tr_("Camada SIGMINE (processos minerários)"), [common.polygon_type()]))
        self.addParameter(QgsProcessingParameterField(
            self.FIELD, tr_("Campo com o número do processo"), defaultValue="PROCESSO",
            parentLayerParameterName=self.SIGMINE))
        self.addParameter(QgsProcessingParameterString(self.PROCESSO, tr_("Número do processo")))
        self.addParameter(QgsProcessingParameterString(self.PROJECT, tr_("Nome do projeto")))
        self.addParameter(QgsProcessingParameterNumber(
            self.BUFFER_KM, "Buffer (km)", type=common.number_type("double"),
            defaultValue=10, minValue=0.01))
        self.addParameter(QgsProcessingParameterFile(
            self.BASE, tr_("Pasta onde salvar as rodadas"), behavior=common.folder_behavior()))
        self.addOutput(QgsProcessingOutputFolder(self.OUT_DIR, tr_("Pasta da rodada")))
        self.addOutput(QgsProcessingOutputFile(self.OUT_CSV, tr_("CSV para BI")))

    # ------------------------------------------------------------------
    def _run(self, alg, params, context, feedback):
        params = dict(params)
        params.setdefault("OUTPUT", "memory:")
        return processing.run(alg, params, context=context, feedback=feedback,
                              is_child_algorithm=True)["OUTPUT"]

    def _layer(self, ref, context):
        from qgis.core import QgsProcessingUtils
        return ref if not isinstance(ref, str) else QgsProcessingUtils.mapLayerFromString(ref, context)

    def processAlgorithm(self, parameters, context, feedback):
        sig = self.parameterAsVectorLayer(parameters, self.SIGMINE, context)
        if sig is None:
            raise QgsProcessingException(tr_("Escolha a camada SIGMINE."))
        field = self.parameterAsString(parameters, self.FIELD, context) or "PROCESSO"
        if sig.fields().indexOf(field) < 0:
            raise QgsProcessingException(tr_("Campo '{0}' não existe na camada {1}.").format(field, sig.name()))
        proc_raw = self.parameterAsString(parameters, self.PROCESSO, context)
        proc = digits(proc_raw)
        if len(proc) < 6:
            raise QgsProcessingException(tr_("Número de processo inválido: '{0}'.").format(proc_raw))
        project = common.safe_name(self.parameterAsString(parameters, self.PROJECT, context))
        buffer_km = self.parameterAsDouble(parameters, self.BUFFER_KM, context)
        base = self.parameterAsFile(parameters, self.BASE, context)
        if not base or not os.path.isdir(base):
            raise QgsProcessingException(tr_("Escolha uma pasta base existente."))

        now = datetime.now()
        stamp_dir, stamp_file = now.strftime("%Y-%m-%d_%H%M"), now.strftime("%Y%m%d_%H%M")
        run_ts = now.strftime("%Y-%m-%d %H:%M")
        run_dir = os.path.join(base, "Buffer Projects", project, stamp_dir)
        exports = os.path.join(run_dir, "exports")
        os.makedirs(exports, exist_ok=True)

        # 1) processo principal — busca exata por dígitos
        feedback.pushInfo(tr_("Procurando processo {0} ({1}) em {2}...").format(proc_raw, proc, sig.name()))
        expr = f"regexp_replace(to_string(\"{field}\"), '[^0-9]', '') = '{proc}'"
        main = self._layer(self._run("native:extractbyexpression",
                                     {"INPUT": sig, "EXPRESSION": expr}, context, feedback), context)
        if main.featureCount() == 0:
            raise QgsProcessingException(
                tr_("Processo {0} não encontrado no campo '{1}' de {2}.").format(proc_raw, field, sig.name()))
        if main.featureCount() > 1:
            feedback.reportError(f"Atenção: {main.featureCount()} polígonos com esse número; "
                                 "todos entram como processo principal.")
        feedback.setProgress(15)

        # 2) zona UTM a partir do centro do processo (em SIRGAS 2000 geográfico)
        to_geo = QgsCoordinateTransform(main.crs(), QgsCoordinateReferenceSystem("EPSG:4674"),
                                        context.transformContext())
        c = to_geo.transform(main.extent().center())
        epsg, zone = sirgas_utm_epsg_from_lonlat(c.x(), c.y())
        utm = QgsCoordinateReferenceSystem(f"EPSG:{epsg}")
        feedback.pushInfo(f"Zona UTM: {zone} (EPSG:{epsg})")

        main = self._layer(self._run("native:fixgeometries", {"INPUT": main}, context, feedback), context)
        main_utm = self._layer(self._run("native:reprojectlayer",
                                         {"INPUT": main, "TARGET_CRS": utm}, context, feedback), context)
        buf_utm = self._layer(self._run("native:buffer", {
            "INPUT": main_utm, "DISTANCE": buffer_km * 1000.0, "SEGMENTS": 30,
            "END_CAP_STYLE": 0, "JOIN_STYLE": 0, "MITER_LIMIT": 2, "DISSOLVE": True},
            context, feedback), context)
        feedback.setProgress(35)

        # 3) recorte: buffer no CRS do SIGMINE -> extrair por localização (usa índice espacial)
        buf_sig = self._layer(self._run("native:reprojectlayer",
                                        {"INPUT": buf_utm, "TARGET_CRS": sig.crs()}, context, feedback), context)
        near = self._layer(self._run("native:extractbylocation", {
            "INPUT": sig, "PREDICATE": [0], "INTERSECT": buf_sig}, context, feedback), context)
        feedback.pushInfo(tr_("{0} processos tocam o buffer de {1:g} km.").format(near.featureCount(), buffer_km))
        feedback.setProgress(60)

        # 4) só agora: corrigir e reprojetar o recorte (pequeno)
        near = self._layer(self._run("native:fixgeometries", {"INPUT": near}, context, feedback), context)
        near = self._layer(self._run("native:reprojectlayer",
                                     {"INPUT": near, "TARGET_CRS": utm}, context, feedback), context)

        # 5) campos BI
        main_geom = QgsGeometry.unaryUnion([f.geometry() for f in main_utm.getFeatures()])
        fields = QgsFields(near.fields())
        for f in (common.make_field("is_main_claim", "int"), common.make_field("dist_km", "double"),
                  common.make_field("area_ha", "double"), common.make_field("project_name", "str"),
                  common.make_field("buffer_km", "double"), common.make_field("run_timestamp", "str")):
            fields.append(f)
        out = QgsMemoryProviderUtils.createMemoryLayer("competitors", fields, near.wkbType(), utm)
        feats = []
        for f in near.getFeatures():
            g = f.geometry()
            is_main = 1 if digits(f[field]) == proc else 0
            nf = QgsFeature(fields)
            nf.setGeometry(g)
            nf.setAttributes(list(f.attributes()) + [
                is_main,
                0.0 if is_main else round(g.distance(main_geom) / 1000.0, 3),
                round(g.area() / 10000.0, 2), project, buffer_km, run_ts])
            feats.append(nf)
        out.dataProvider().addFeatures(feats)
        feedback.setProgress(80)

        # 6) gravar
        km = f"{buffer_km:g}".replace(".", "p")
        names = {
            "main": f"Main_Claim_{project}_{stamp_dir}",
            "buffer": f"Buffer_{km}km_Main_Claim_{project}_{stamp_dir}",
            "comp": f"Competitors_{km}km_Main_Claim_{project}_{stamp_dir}",
        }
        layers = {"main": main_utm, "buffer": buf_utm, "comp": out}
        for key, name in names.items():
            path = os.path.join(run_dir, name + ".gpkg")
            common.write_gpkg(layers[key], path, name, context)
            common.load_on_completion(context, f"{path}|layername={name}", name)
        csv_path = os.path.join(exports, f"Cluster_{project}_Competitors_{stamp_file}.csv")
        common.write_csv(out, csv_path, context)

        n_comp = sum(1 for f in feats if f["is_main_claim"] == 0)
        feedback.pushInfo(tr_("Vizinhos (sem o principal): {0}").format(n_comp))
        feedback.pushInfo(tr_("Rodada salva em: {0}").format(run_dir))
        feedback.pushInfo(f"CSV BI: {csv_path}")
        feedback.setProgress(100)
        return {self.OUT_DIR: run_dir, self.OUT_CSV: csv_path}
