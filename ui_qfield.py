# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Campo via QField: monta o pacote (campo.gpkg + projeto .qgs com formulários) e traz os dados de volta."""
from .core.i18n import tr_
import os
import shutil

from qgis.core import (QgsDefaultValue, QgsEditorWidgetSetup, QgsEditFormConfig, QgsFillSymbol, QgsMarkerSymbol,
                       QgsProject, QgsRasterLayer, QgsVectorLayer)
from qgis.PyQt.QtWidgets import (QCheckBox, QFileDialog, QGroupBox, QHBoxLayout, QLabel, QMessageBox, QPushButton,
                                 QVBoxLayout, QWidget)

from . import ui_theme as T
from .core import fieldwork as F
from .core import qfield as Q
from .core import schema

OSM = "type=xyz&url=https://tile.openstreetmap.org/{z}/{x}/{y}.png&zmax=19&zmin=0"
COLLAR_FIELDS = [("hole_id", tr_("Furo *"), "text"), ("hole_type", tr_("Tipo"), "pick:hole_type"),
                 ("azimuth", "Azimute (°)", "real"), ("dip", tr_("Mergulho (°, negativo para baixo)"), "real"),
                 ("length", "Comprimento previsto/feito (m)", "real"), ("start_date", tr_("Início"), "date"),
                 ("end_date", tr_("Término"), "date"), ("comments", tr_("Observações"), "memo")]
HIDDEN = {Q.UID, "fid", "lat", "lon", "project_name", "deposit_name", "permit_id"}


def _widgets(table):
    if table == "collar":
        return {n: (lab, w) for n, lab, w in COLLAR_FIELDS}
    return {n: (lab, w) for n, _t, lab, w in F.FIELDS[table]}


def _setup_form(lyr, table, picks, epsg_zone, datum):
    defs = _widgets(table)
    for i, fld in enumerate(lyr.fields()):
        n = fld.name()
        if n in HIDDEN:
            lyr.setEditorWidgetSetup(i, QgsEditorWidgetSetup("Hidden", {}))
            continue
        lab, w = defs.get(n, (None, None))
        if lab:
            lyr.setFieldAlias(i, lab.replace(" *", "").replace("*", ""))
        if n in ("x", "y"):
            lyr.setFieldAlias(i, "X (UTM)" if n == "x" else "Y (UTM)")
            lyr.setDefaultValueDefinition(i, QgsDefaultValue("round(x(start_point($geometry)), 2)" if n == "x" else
                                                             "round(y(start_point($geometry)), 2)", True))
            lyr.setEditorWidgetSetup(i, QgsEditorWidgetSetup("TextEdit", {}))
            continue
        if n == "z":
            lyr.setFieldAlias(i, "Cota (m)")
        if n == "datum":
            lyr.setDefaultValueDefinition(i, QgsDefaultValue(f"'{datum}'"))
            lyr.setEditorWidgetSetup(i, QgsEditorWidgetSetup("Hidden", {}))
            continue
        if n == "utm_zone":
            lyr.setDefaultValueDefinition(i, QgsDefaultValue(f"'{epsg_zone}'"))
            lyr.setEditorWidgetSetup(i, QgsEditorWidgetSetup("Hidden", {}))
            continue
        if n == "sample_type":
            vm = [{pt: k} for k, _en, pt in F.SAMPLE_TYPES]
            lyr.setFieldAlias(i, tr_("Tipo de amostra"))
            lyr.setEditorWidgetSetup(i, QgsEditorWidgetSetup("ValueMap", {"map": vm}))
            continue
        if n == "anm_process":
            lyr.setEditorWidgetSetup(i, QgsEditorWidgetSetup("Hidden", {}))
            continue
        if n == "photo":
            lyr.setFieldAlias(i, "Foto")
            lyr.setEditorWidgetSetup(i, QgsEditorWidgetSetup("ExternalResource", {
                "RelativeStorage": 1, "DocumentViewer": 1, "DocumentViewerHeight": 0, "DocumentViewerWidth": 0,
                "FileWidget": True, "FileWidgetButton": True, "DefaultRoot": Q.PHOTO_DIR, "StorageMode": 0}))
            continue
        if not w:
            continue
        if w == "date":
            lyr.setEditorWidgetSetup(i, QgsEditorWidgetSetup("DateTime", {
                "field_format": "yyyy-MM-dd", "display_format": "dd/MM/yyyy", "calendar_popup": True,
                "allow_null": True}))
            lyr.setDefaultValueDefinition(i, QgsDefaultValue("format_date(now(), 'yyyy-MM-dd')"))
        elif w == "memo":
            lyr.setEditorWidgetSetup(i, QgsEditorWidgetSetup("TextEdit", {"IsMultiline": True}))
        elif w.startswith("pick:"):
            name = w[5:]
            if name == "people":
                lyr.setEditorWidgetSetup(i, QgsEditorWidgetSetup("TextEdit", {}))
                cfg = lyr.editFormConfig()
                cfg.setReuseLastValue(i, True)
                lyr.setEditFormConfig(cfg)
                continue
            if name == "hole_type":
                vals = [(lab_, code) for code, lab_, _c in schema.HOLE_TYPES]
            elif name == "trenches":
                lyr.setEditorWidgetSetup(i, QgsEditorWidgetSetup("TextEdit", {}))
                continue
            else:
                vals = [(v, v) for v in picks.get(name) or F.PICKLISTS.get(name, [])]
            if vals:
                lyr.setEditorWidgetSetup(i, QgsEditorWidgetSetup("ValueMap", {"map": [{a: b} for a, b in vals]}))
        elif w in ("real", "int"):
            lyr.setEditorWidgetSetup(i, QgsEditorWidgetSetup("TextEdit", {}))
    cfg = lyr.editFormConfig()
    cfg.setLayout(QgsEditFormConfig.EditorLayout.GeneratedLayout if hasattr(QgsEditFormConfig, "EditorLayout")
                  else QgsEditFormConfig.GeneratedLayout)
    lyr.setEditFormConfig(cfg)


def build_project(info, project_name, epsg):
    """Grava <pasta>/<nome>.qgs apontando para campo.gpkg (caminhos relativos). Devolve o caminho."""
    from .ui_field import FieldBase, LAYER_TITLES
    pdir, gp = info["dir"], info["gpkg"]
    prj = QgsProject()
    from qgis.core import QgsCoordinateReferenceSystem
    crs = QgsCoordinateReferenceSystem(f"EPSG:{epsg}")
    prj.setCrs(crs)
    prj.setTitle(tr_("{0} – campo (DHARMA)").format(project_name))
    try:
        from qgis.core import Qgis
        prj.setFilePathStorage(Qgis.FilePathType.Relative)
    except (ImportError, AttributeError):
        prj.writeEntry("Paths", "/Absolute", False)
    picks = Q.picklists(gp)
    zone = crs.utmZone() if hasattr(crs, "utmZone") else ""
    from osgeo import osr
    s = osr.SpatialReference()
    s.ImportFromEPSG(int(epsg))
    z = s.GetUTMZone()
    zone = f"{abs(z)}{'N' if z > 0 else 'S'}" if z else (zone or "")
    datum = Q.datum_label(s)
    root = prj.layerTreeRoot()
    ged = root.addGroup(tr_("Campo (editável)"))
    gref = root.addGroup(tr_("Referência"))
    titles = dict(LAYER_TITLES, collar=tr_("Furos (collar)"))
    for t, _k, _lab in Q.EDITABLE:
        if t not in info["layers"]:
            continue
        lyr = QgsVectorLayer(f"{gp}|layername={t}", titles.get(t, t), "ogr")
        if not lyr.isValid():
            continue
        if t == "collar":
            lyr.renderer().setSymbol(QgsMarkerSymbol.createSimple(
                {"name": "circle", "color": "29,78,137", "outline_color": "255,255,255", "size": "3"}))
        else:
            FieldBase.style(t, lyr)
        _setup_form(lyr, t, picks, zone, datum)
        prj.addMapLayer(lyr, False)
        ged.addLayer(lyr)
    for t in info["reference"]:
        lyr = QgsVectorLayer(f"{gp}|layername={t}", dict(Q.REFERENCE).get(t, t), "ogr")
        if not lyr.isValid():
            continue
        lyr.setReadOnly(True)
        col = {"project_area": "220,30,30", "project_claims": "60,60,60"}.get(t, "240,170,0")
        lyr.renderer().setSymbol(QgsFillSymbol.createSimple(
            {"color": "0,0,0,0", "outline_color": col, "outline_width": "0.6"}))
        prj.addMapLayer(lyr, False)
        gref.addLayer(lyr).setItemVisibilityChecked(t != "intel_alvos")
    osm = QgsRasterLayer(OSM, tr_("OpenStreetMap (precisa de internet)"), "wms")
    if osm.isValid():
        prj.addMapLayer(osm, False)
        root.addLayer(osm)
    path = os.path.join(pdir, f"{project_name}_campo.qgs")
    if not prj.write(path):
        raise OSError(tr_("não foi possível gravar {0}").format(path))
    prj.clear()
    att = os.path.join(pdir, f"{project_name}_campo_attachments.zip")
    if os.path.exists(att):              # o QGIS grava um zip de anexos vazio junto do .qgs
        try:
            os.remove(att)
        except OSError:                  # Windows: arquivo em uso – é só um zip vazio, pode ficar
            pass
    return path


def zip_package(pdir):
    base = pdir.rstrip(os.sep)
    out = shutil.make_archive(base, "zip", os.path.dirname(base), os.path.basename(base))
    return out


LEIA = """Pacote de campo do DHARMA para o QField
=========================================
1. Copie esta pasta inteira (ou o .zip, descompactado) para o celular/tablet:
   - Android: Armazenamento interno/Android/data/ch.opengis.qfield/files/Imported Projects/
     (ou use "Abrir projeto local" no QField e escolha a pasta);
   - iPhone/iPad: app Arquivos › No meu iPhone › QField.
2. No QField abra o arquivo {qgs}.
3. Edite só as camadas do grupo "Campo (editável)". Fotos ficam na pasta DCIM desta pasta.
4. Na volta, copie a pasta de volta para o computador e use DHARMA › Mapping › QField › Importar do QField.
   Registros novos entram no banco; alterados atualizam o banco (se o banco não mudou nesse meio tempo);
   apagados no campo NÃO são apagados do banco.
O mapa de fundo OpenStreetMap só aparece com internet. Para uso offline leve um MBTiles/GeoTIFF e adicione no QGIS
antes de exportar, ou baixe a área no próprio QField.
"""


class QFieldBox(QWidget):
    def __init__(self, dock):
        super().__init__()
        self.dock = dock
        lay = QVBoxLayout(self)
        lay.addWidget(T.hint(
            tr_("Leve o projeto para o celular/tablet com o <b>QField</b> (gratuito, Android e iOS): pontos de "
            "mapeamento, amostras, trincheiras e furos com os mesmos formulários e listas do DHARMA, fotos e GPS. "
            "Na volta os registros novos e alterados entram no banco do projeto – nada é apagado do banco.")))
        g = QGroupBox(tr_("Ida: exportar pacote de campo"))
        gl = QVBoxLayout(g)
        self.cks = {}
        row = QHBoxLayout()
        for t, _k, lab in Q.EDITABLE:
            ck = QCheckBox(lab)
            ck.setChecked(True)
            self.cks[t] = ck
            row.addWidget(ck)
        gl.addLayout(row)
        self.ckZip = QCheckBox(tr_("Gerar também o .zip (para mandar por e-mail, WhatsApp ou nuvem)"))
        self.ckZip.setChecked(True)
        gl.addWidget(self.ckZip)
        b = T.style_button(QPushButton(tr_("Exportar para o QField…")), "mActionFileSave.svg", "primary", min_h=30)
        b.clicked.connect(self.export)
        gl.addWidget(b)
        lay.addWidget(g)
        g2 = QGroupBox(tr_("Volta: importar do QField"))
        g2l = QVBoxLayout(g2)
        b2 = T.style_button(QPushButton(tr_("Importar do QField…")), "mActionFileOpen.svg", min_h=30)
        b2.clicked.connect(self.import_)
        g2l.addWidget(b2)
        lay.addWidget(g2)
        self.lbl = QLabel("")
        self.lbl.setWordWrap(True)
        lay.addWidget(self.lbl)
        lay.addStretch(1)

    @property
    def gpkg(self):
        return getattr(self.dock, "gpkg_path", None)

    def on_db(self):
        self.lbl.setText("")

    def _need(self):
        if not self.gpkg or not os.path.exists(self.gpkg):
            QMessageBox.warning(self, "DHARMA", tr_("Abra ou crie um projeto primeiro (aba 2 · Projeto)."))
            return False
        return True

    def export(self, out_dir=None, overwrite=None):
        if not self._need():
            return None
        if out_dir is None:
            out_dir = QFileDialog.getExistingDirectory(self, tr_("Pasta onde criar o pacote de campo"),
                                                       os.path.dirname(self.gpkg))
            if not out_dir:
                return None
        tables = [t for t, ck in self.cks.items() if ck.isChecked()]
        pdir = Q.package_dir(self.gpkg, out_dir)
        if overwrite is None and os.path.exists(os.path.join(pdir, Q.FIELD_GPKG)):
            overwrite = QMessageBox.question(
                self, "QField", tr_("Já existe um pacote em\n{0}\n\nSe ele voltou do campo, importe antes. Exportar por cima (o que foi feito nele se perde)?").format(pdir)) == QMessageBox.StandardButton.Yes
            if not overwrite:
                return None
        try:
            info = Q.export_package(self.gpkg, out_dir, tables, overwrite=bool(overwrite))
            name = os.path.splitext(os.path.basename(self.gpkg))[0]
            qgs = build_project(info, name, schema.project_epsg(self.gpkg))
            with open(os.path.join(info["dir"], "LEIA-ME.txt"), "w", encoding="utf-8") as fh:
                fh.write(LEIA.format(qgs=os.path.basename(qgs)))
            zp = zip_package(info["dir"]) if self.ckZip.isChecked() else None
        except Exception as e:  # noqa: BLE001 – mostra e segue
            QMessageBox.warning(self, "QField", tr_("Não foi possível exportar: {0}").format(e))
            return None
        n = ", ".join(f"{v} {k}" for k, v in info["layers"].items())
        self.lbl.setText(tr_("<b>Pacote pronto:</b> {0}<br>Projeto: {1} · {2}").format(info['dir'], os.path.basename(qgs), n)
                         + (f"<br>Zip: {zp}" if zp else ""))
        QMessageBox.information(self, "QField", tr_("Pacote criado em\n{0}\n\nAbra {1} no QField (veja LEIA-ME.txt).").format(info['dir'], os.path.basename(qgs)))
        return {"info": info, "qgs": qgs, "zip": zp}

    def import_(self, pdir=None, confirm=True):
        if not self._need():
            return None
        if pdir is None:
            pdir = QFileDialog.getExistingDirectory(self, tr_("Pasta do pacote que voltou do campo"),
                                                    os.path.dirname(self.gpkg))
            if not pdir:
                return None
        try:
            prev = Q.import_package(self.gpkg, pdir, dry_run=True)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "QField", tr_("Não foi possível ler o pacote: {0}").format(e))
            return None
        txt = Q.summary_text(prev)
        if not any(r["novos"] or r["alterados"] for r in prev.values()):
            QMessageBox.information(self, "QField", tr_("Nada novo para importar.\n\n") + txt)
            return prev
        if confirm and QMessageBox.question(self, tr_("QField – importar"), txt + tr_("\n\nGravar no banco do projeto?")) \
                != QMessageBox.StandardButton.Yes:
            return None
        try:
            rep = Q.import_package(self.gpkg, pdir)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "QField", tr_("Importação cancelada (nada gravado): {0}").format(e))
            return None
        for lyr in QgsProject.instance().mapLayers().values():
            if lyr.source().split("|")[0] == self.gpkg and hasattr(lyr, "dataProvider"):
                lyr.dataProvider().reloadData()
                lyr.triggerRepaint()
        for w in getattr(self.dock, "field_tabs", ()):
            if hasattr(w, "on_db"):
                w.on_db()
        self.lbl.setText("<b>Importado:</b><br>" + Q.summary_text(rep).replace("\n", "<br>"))
        return rep
