# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Abas de trabalhos de campo: Mapping, Geochemistry (stream sediments, soil, sediments, rocks)
e Trenches. Todas gravam no GeoPackage do projeto e já vêm com o datum/zona do projeto."""
from .core.i18n import tr_
import csv
import os

from qgis.core import (
    QgsCategorizedSymbolRenderer, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
    QgsGraduatedSymbolRenderer, QgsLineSymbol, QgsMarkerSymbol, QgsProject, QgsRendererCategory,
    QgsRendererRange, QgsVectorLayer, QgsVectorLayerJoinInfo,
)
from qgis.gui import QgsMapToolEmitPoint
from qgis.PyQt.QtCore import QDate, Qt
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QComboBox, QDateEdit, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
    QHeaderView, QInputDialog, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QTabWidget, QToolButton, QVBoxLayout, QWidget,
)

from . import ui_theme as T
from .core import fieldwork as F
from .core import io_tables
from .core.crs import DATUMS_GLOBAL, all_utm_zones, utm_epsg

TITLE = "DHARMA"
EMPTY_DATE = QDate(1900, 1, 1)
TABLE_FILTER = io_tables.FILE_FILTER
LAYER_TITLES = {"map_points": tr_("Mapping – pontos"), "geochem_samples": tr_("Geoquímica – amostras"),
                "trenches": "Trincheiras", "trench_intervals": "Trincheiras – intervalos",
                "lab_results": tr_("Resultados de laboratório")}
TYPE_STYLE = {"stream_sediment": ("square", "31,120,180", tr_("Sedimento de corrente")),
              "soil": ("circle", "166,97,26", "Solo"),
              "sediment": ("diamond", "230,171,2", "Sedimento"),
              "rock": ("triangle", "202,0,32", "Rocha")}


# ----------------------------------------------------------------------
# Peças comuns
# ----------------------------------------------------------------------
class CrsBox(QGroupBox):
    """Datum e zona das coordenadas digitadas – começa no padrão do projeto."""

    def __init__(self):
        super().__init__(tr_("Coordenadas de entrada (datum e zona do GPS / levantamento)"))
        outer = QVBoxLayout(self)
        lay = QHBoxLayout()
        self.cbDatum = QComboBox()
        self.cbDatum.addItems(DATUMS_GLOBAL)
        self.cbZone = QComboBox()
        self.cbZone.addItems(all_utm_zones())
        lay.addWidget(QLabel("Datum"))
        lay.addWidget(self.cbDatum, 1)
        lay.addWidget(QLabel("Zona"))
        lay.addWidget(self.cbZone)
        self.btnDefault = T.style_button(QToolButton(), "mActionSetProjection.svg",
                                         tooltip=tr_("Voltar ao datum/zona do projeto"))
        self.btnDefault.clicked.connect(self.reset)
        lay.addWidget(self.btnDefault)
        outer.addLayout(lay)
        self.default = ("SIRGAS2000", "23S")
        self.lbl = T.hint("")
        outer.addWidget(self.lbl)
        self.cbDatum.currentTextChanged.connect(self._mark)
        self.cbZone.currentTextChanged.connect(self._mark)
        self._mark()

    def set_project(self, epsg):
        d = F.utm_default(epsg) if epsg else None
        if d:
            self.default = d
        self.reset()

    def reset(self):
        self.cbDatum.setCurrentText(self.default[0])
        self.cbZone.setCurrentText(self.default[1])
        self._mark()

    def _mark(self):
        same = (self.cbDatum.currentText(), self.cbZone.currentText()) == tuple(self.default)
        self.lbl.setText(tr_("Padrão do projeto: <b>{0} / {1}</b>").format(self.default[0], self.default[1])
                         + ("" if same else tr_(" · <span style='color:#c0392b'>usando outro datum/zona – "
                                            "os pontos são convertidos para o CRS do projeto ao gravar</span>")))

    def values(self):
        return self.cbDatum.currentText(), self.cbZone.currentText()

    def epsg(self):
        return utm_epsg(*self.values())[0]


class RecordForm(QWidget):
    """Formulário montado a partir de core.fieldwork.FIELDS."""

    STICKY = ("date", "start_date", "geologist", "sampler", "lab", "batch", "trench_id", "fraction")

    def __init__(self, table, fields=None, coords=False, picklist=None, pick_map=None):
        super().__init__()
        self.table = table
        self.picklist = picklist or (lambda name: [])
        self.form = QFormLayout(self)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.w = {}
        spec = {n: (t, label, kind) for n, t, label, kind in F.FIELDS[table]}
        order = fields or [n for n, *_ in F.FIELDS[table]]
        idf = F.ID_FIELD.get(table)
        if idf and idf in order:
            self._add(idf, *spec[idf])
        if coords:
            row = QHBoxLayout()
            for c in ("x", "y", "z"):
                ed = QLineEdit()
                ed.setPlaceholderText({"x": "E (X)", "y": "N (Y)", "z": "cota"}[c])
                self.w[c] = ed
                row.addWidget(ed)
            if pick_map:
                b = T.style_button(QToolButton(), "mActionCapturePoint.svg",
                                   tooltip=tr_("Clicar no mapa para preencher X/Y (no datum/zona escolhidos)"))
                b.clicked.connect(pick_map)
                row.addWidget(b)
            self.form.addRow("Coordenadas *", row)
        for n in order:
            if n == idf or n not in spec or spec[n][2] == "hidden":
                continue
            self._add(n, *spec[n])

    def _add(self, n, t, label, kind):
        if kind == "date":
            w = QDateEdit()
            w.setCalendarPopup(True)
            w.setMinimumDate(EMPTY_DATE)
            w.setSpecialValueText("—")
            w.setDisplayFormat("dd/MM/yyyy")
            w.setDate(QDate.currentDate())
        elif kind == "memo":
            w = QPlainTextEdit()
            w.setMaximumHeight(70)
        elif kind.startswith("pick:"):
            w = QComboBox()
            w.setEditable(True)
            w.setProperty("pick", kind[5:])
        else:
            w = QLineEdit()
        self.w[n] = w
        self.form.addRow(label, w)

    def refresh_picklists(self):
        for n, w in self.w.items():
            if isinstance(w, QComboBox) and w.property("pick"):
                cur = w.currentText()
                w.blockSignals(True)
                w.clear()
                w.addItem("")
                w.addItems(self.picklist(w.property("pick")))
                w.setCurrentText(cur)
                w.blockSignals(False)

    def values(self):
        out = {}
        for n, w in self.w.items():
            if isinstance(w, QDateEdit):
                out[n] = "" if w.date() == EMPTY_DATE else w.date().toString("yyyy-MM-dd")
            elif isinstance(w, QPlainTextEdit):
                out[n] = w.toPlainText().strip()
            elif isinstance(w, QComboBox):
                out[n] = w.currentText().strip()
            else:
                out[n] = w.text().strip()
        return out

    def clear(self, keep_sticky=True):
        for n, w in self.w.items():
            if keep_sticky and n in self.STICKY:
                continue
            if isinstance(w, QDateEdit):
                continue
            if isinstance(w, QComboBox):
                w.setCurrentText("")
            elif isinstance(w, QPlainTextEdit):
                w.clear()
            else:
                w.clear()

    def set_xy(self, x, y):
        if "x" in self.w:
            self.w["x"].setText(f"{x:.2f}")
            self.w["y"].setText(f"{y:.2f}")


def _table(headers):
    tb = QTableWidget(0, len(headers))
    tb.setHorizontalHeaderLabels(headers)
    tb.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    tb.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    tb.setAlternatingRowColors(True)
    tb.verticalHeader().setVisible(False)
    tb.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    tb.horizontalHeader().setStretchLastSection(True)
    tb.setMinimumHeight(170)
    return tb


class FieldBase(QWidget):
    """Base: aviso de banco, CRS, formulário, botões e lista dos registros."""

    def __init__(self, dock):
        super().__init__()
        self.dock = dock
        self.iface = dock.iface
        self._tool = None
        self._prev_tool = None
        self._pick_target = None

    # ---- banco
    @property
    def gpkg(self):
        return getattr(self.dock, "gpkg_path", None)

    def need_db(self):
        if not self.gpkg or not os.path.exists(self.gpkg):
            QMessageBox.warning(self, TITLE, tr_("Abra ou crie um projeto (aba 2 · Projeto) ou conecte um banco "
                                             "na aba 7 · Drilling."))
            return False
        return True

    def banner(self):
        self.lblDb = T.hint("")
        return self.lblDb

    def update_banner(self):
        if self.gpkg:
            self.lblDb.setText(tr_("Banco: <b>{0}</b> · CRS do projeto EPSG:{1}").format(os.path.basename(self.gpkg), self.dock.project_epsg))
        else:
            self.lblDb.setText(tr_("<b>Nenhum projeto conectado</b> – abra ou crie um na aba 2 · Projeto."))

    def picklist(self, name):
        if not self.gpkg:
            return F.PICKLISTS.get(name, [])
        if name == "trenches":
            return [r[0] for r in F.query(self.gpkg, "SELECT trench_id FROM trenches ORDER BY trench_id")]
        vals = [r[0] for r in F.query(self.gpkg, "SELECT value FROM picklists WHERE picklist_name = ? "
                                                 "ORDER BY fid", (name,))]
        if name == "people":
            for sql in ("SELECT DISTINCT geologist FROM map_points", "SELECT DISTINCT sampler FROM geochem_samples",
                        "SELECT DISTINCT geologist FROM trenches"):
                vals += [r[0] for r in F.query(self.gpkg, sql) if r[0] and r[0] not in vals]
        return vals

    # ---- camadas
    def layer(self, table, add=True, visible=True):
        prj = QgsProject.instance()
        norm = os.path.normcase(os.path.abspath(self.gpkg))
        for lyr in prj.mapLayers().values():
            parts = lyr.source().split("|")
            if (os.path.normcase(os.path.abspath(parts[0])) == norm and f"layername={table}" in parts
                    and not any(p.startswith("subset=") for p in parts)):
                return lyr
        if not add:
            return None
        lyr = QgsVectorLayer(f"{self.gpkg}|layername={table}", LAYER_TITLES.get(table, table), "ogr")
        if not lyr.isValid():
            return None
        self.style(table, lyr)
        prj.addMapLayer(lyr, False)
        root = prj.layerTreeRoot()
        gname = f"DHARMA – {os.path.basename(self.gpkg)}"
        group = root.findGroup(gname) or root.insertGroup(0, gname)
        sub = group.findGroup("Campo") or group.insertGroup(0, "Campo")
        node = sub.addLayer(lyr)
        node.setItemVisibilityChecked(visible)
        return lyr

    @staticmethod
    def style(table, lyr):
        if table == "map_points":
            lyr.renderer().setSymbol(QgsMarkerSymbol.createSimple(
                {"name": "star", "color": "40,40,40", "outline_color": "255,255,255", "size": "3.2"}))
        elif table == "geochem_samples":
            cats = []
            for k, (shape, rgb, label) in TYPE_STYLE.items():
                cats.append(QgsRendererCategory(k, QgsMarkerSymbol.createSimple(
                    {"name": shape, "color": rgb, "outline_color": "255,255,255", "size": "2.6"}), label))
            lyr.setRenderer(QgsCategorizedSymbolRenderer("sample_type", cats))
        elif table == "trenches":
            lyr.renderer().setSymbol(QgsLineSymbol.createSimple(
                {"line_color": "230,120,20", "line_width": "1.2", "capstyle": "flat"}))

    def reload(self, table):
        lyr = self.layer(table, add=False)
        if lyr is not None:
            lyr.dataProvider().reloadData()
            lyr.triggerRepaint()

    def editing(self, table):
        lyr = self.layer(table, add=False)
        if lyr is not None and lyr.isEditable():
            QMessageBox.warning(self, TITLE, tr_("A camada '{0}' está em edição no QGIS. Salve ou cancele a edição antes de gravar pelo DHARMA.").format(lyr.name()))
            return True
        return False

    # ---- pegar coordenada no mapa
    def pick_map(self, form, crsbox):
        canvas = self.iface.mapCanvas()
        self._prev_tool = canvas.mapTool()
        self._pick_target = (form, crsbox)
        self._tool = QgsMapToolEmitPoint(canvas)
        self._tool.canvasClicked.connect(self._picked)
        canvas.setMapTool(self._tool)

    def _picked(self, point, _button=None):
        canvas = self.iface.mapCanvas()
        form, crsbox = self._pick_target
        dst = QgsCoordinateReferenceSystem(f"EPSG:{crsbox.epsg()}")
        tr = QgsCoordinateTransform(canvas.mapSettings().destinationCrs(), dst, QgsProject.instance())
        p = tr.transform(point)
        form.set_xy(p.x(), p.y())
        if self._prev_tool is not None:
            canvas.setMapTool(self._prev_tool)
        else:
            canvas.unsetMapTool(self._tool)

    # ---- gravação comum
    def save_rows(self, table, rows, crsbox=None, sample_type=None, quiet=False):
        if not self.need_db() or self.editing(table):
            return None
        d, z = crsbox.values() if crsbox else ("", "")
        valid, problems = F.validate(table, rows, self.gpkg, d, z, sample_type=sample_type)
        if problems and quiet:
            QMessageBox.warning(self, TITLE, "\n".join(p["msg"] for p in problems))
            return None
        if problems:
            report = None
            msg = (tr_("Linhas lidas: {0}\nVálidas: {1}\nCom problema: {2}\n\n").format(len(rows), len(valid), len(problems))
                   + "\n".join(tr_("linha {0}: {1}").format(p['line'], p['msg']) for p in problems[:8]))
            if getattr(self, "_import_path", None):
                report = io_tables.write_report(self._import_path, problems)
                msg += tr_("\n\nRelatório de erros:\n{0}").format(report)
            if not valid:
                QMessageBox.warning(self, TITLE, msg + tr_("\n\nNada foi gravado."))
                return None
            if QMessageBox.question(self, TITLE, msg + tr_("\n\nGravar as {0} linhas válidas?").format(len(valid))) \
                    != QMessageBox.StandardButton.Yes:
                return None
        try:
            warn = F.insert(self.gpkg, table, valid)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, TITLE, tr_("Erro ao gravar – nada foi gravado:\n{0}").format(e))
            return None
        self.layer(table)
        self.reload(table)
        if table in ("map_points", "geochem_samples", "trenches"):
            from .ui_anm import link
            link(self, self.gpkg, [table])
        if warn:
            QMessageBox.information(self, TITLE, "\n".join(warn[:8]))
        return valid

    def import_file(self, table, crsbox=None, sample_type=None, required=()):
        if not self.need_db():
            return None
        path, _ = QFileDialog.getOpenFileName(self, tr_("Importar – {0}").format(LAYER_TITLES.get(table, table)), "",
                                              TABLE_FILTER)
        if not path:
            return None
        try:
            sheet = None
            if io_tables.is_spreadsheet(path):
                sheets = io_tables.sheet_names(path)
                if len(sheets) > 1:
                    sheet, ok = QInputDialog.getItem(self, TITLE, tr_("Qual aba?"), sheets, 0, False)
                    if not ok:
                        return None
            headers, data = io_tables.read_table(path, sheet)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, TITLE, tr_("Não foi possível ler a planilha:\n{0}").format(e))
            return None
        from .ui_colmap import confirm_mapping
        labels = {n: lab.replace(" *", "") for n, _t, lab, *_ in F.FIELDS.get(table, [])}
        req = [F.ID_FIELD[table]] if table in F.ID_FIELD else []
        req += [f for f in required if f not in req]
        either = [("x", "lon"), ("y", "lat")] if table in F.GEOM and F.GEOM[table] == "point" else None
        if either:
            req += ["x", "y"]
        mapping = confirm_mapping(self, table, f"{LAYER_TITLES.get(table, table)} · {os.path.basename(path)}",
                                  headers, data, F.names(table), req, labels=labels, either=either,
                                  note=tr_("Coordenadas: use X/Y em UTM (datum e zona escolhidos na aba) ou "
                                       "latitude/longitude em graus decimais.") if either else "")
        if mapping is None:
            return None
        rows = [{mapping[h]: v for h, v in r.items() if h in mapping} for r in data]
        self._import_path = path
        try:
            ok = self.save_rows(table, rows, crsbox, sample_type)
        finally:
            self._import_path = None
        if ok:
            ign = [h for h in headers if h not in mapping]
            QMessageBox.information(self, TITLE, tr_("{0} registro(s) importado(s) de {1}.").format(len(ok), os.path.basename(path))
                                    + (f"\nColunas ignoradas: {', '.join(ign)}" if ign else ""))
        return ok

    def export(self, table, where="", params=(), name=None):
        if not self.need_db():
            return
        cols = [c for c in F.names(table) if c not in ("lat", "lon")] + ["lat", "lon"] \
            if table in F.GEOM else F.names(table)
        if table == "lab_results":
            cols = ["sample_id", "lab", "certificate"] + F.lab_elements(self.gpkg)
        path, _ = QFileDialog.getSaveFileName(self, tr_("Exportar CSV"), os.path.join(
            os.path.dirname(self.gpkg), f"{name or table}.csv"), "CSV (*.csv)")
        if not path:
            return
        rows = F.query(self.gpkg, f'SELECT {", ".join(chr(34) + c + chr(34) for c in cols)} FROM "{table}" {where}',  # nosec B608 - nomes de tabela/coluna internos; valores via parâmetros
                       params)
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh, delimiter=";")
            w.writerow(cols)
            for r in rows:
                w.writerow(["" if v is None else (str(v).replace(".", ",") if isinstance(v, float) else v)
                            for v in r])
        QMessageBox.information(self, TITLE, tr_("{0} linha(s) exportada(s):\n{1}").format(len(rows), path))


class SimpleTab(FieldBase):
    """Uma tabela de pontos com formulário (Mapping e cada tipo de amostra geoquímica)."""

    def __init__(self, dock, table, title, intro, fields=None, sample_type=None, list_cols=()):
        super().__init__(dock)
        self.table = table
        self.sample_type = sample_type
        self.list_cols = list_cols
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.addWidget(T.hint(intro))
        lay.addWidget(self.banner())
        self.crs = CrsBox()
        lay.addWidget(self.crs)
        g = QGroupBox(title)
        gl = QVBoxLayout(g)
        self.form = RecordForm(table, fields, coords=True, picklist=self.picklist,
                               pick_map=lambda: self.pick_map(self.form, self.crs))
        gl.addWidget(self.form)
        row = QHBoxLayout()
        self.btnSave = T.style_button(QPushButton(tr_("Salvar")), "mActionFileSave.svg", "primary", min_h=32)
        self.btnSave.clicked.connect(self.save)
        bclr = T.style_button(QPushButton(tr_("Limpar")), "mActionReload.svg")
        bclr.clicked.connect(lambda: self.form.clear(keep_sticky=True))
        row.addWidget(self.btnSave, 2)
        row.addWidget(bclr, 1)
        gl.addLayout(row)
        lay.addWidget(g)

        g2 = QGroupBox("Registros")
        l2 = QVBoxLayout(g2)
        tools = QHBoxLayout()
        for text, ic, fn in ((tr_("Importar"), "mActionSharingImport.svg", self.do_import),
                             (tr_("Exportar"), "mActionSharingExport.svg", self.do_export),
                             (tr_("Mostrar no mapa"), "mActionShowAllLayers.svg", lambda: self.layer(self.table)),
                             ("Excluir", "mActionDeleteSelected.svg", self.delete_selected)):
            b = T.style_button(QToolButton(), ic, tooltip=text)
            b.setText(text)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            b.clicked.connect(fn)
            tools.addWidget(b)
        tools.addStretch(1)
        l2.addLayout(tools)
        self.list = _table([F.ID_FIELD[table]] + [c for c, _ in list_cols] + ["X", "Y"])
        self.list.setHorizontalHeaderLabels(["ID"] + [h for _, h in list_cols] + ["X", "Y"])
        self.list.cellDoubleClicked.connect(self.zoom_to)
        l2.addWidget(self.list)
        self.lblCount = T.hint("")
        l2.addWidget(self.lblCount)
        lay.addWidget(g2)
        lay.addStretch(1)

    def on_db(self):
        self.update_banner()
        self.crs.set_project(self.dock.project_epsg)
        self.form.refresh_picklists()
        self.refresh_list()

    def _where(self):
        return ("WHERE sample_type = ?", (self.sample_type,)) if self.sample_type else ("", ())

    def refresh_list(self):
        if not self.gpkg:
            self.list.setRowCount(0)
            return
        idf = F.ID_FIELD[self.table]
        where, params = self._where()
        cols = [idf] + [c for c, _ in self.list_cols] + ["x", "y"]
        rows = F.query(self.gpkg, f'SELECT {", ".join(cols)} FROM "{self.table}" {where} ORDER BY fid DESC LIMIT 300',  # nosec B608 - nomes de tabela/coluna internos; valores via parâmetros
                       params)
        total = F.query(self.gpkg, f'SELECT count(*) FROM "{self.table}" {where}', params)  # nosec B608 - nomes de tabela/coluna internos; valores via parâmetros
        self.list.setRowCount(len(rows))
        for i, r in enumerate(rows):
            for j, v in enumerate(r):
                it = QTableWidgetItem("" if v is None else (f"{v:.1f}" if isinstance(v, float) else str(v)))
                self.list.setItem(i, j, it)
        n = total[0][0] if total else 0
        self.lblCount.setText(tr_("{0} registro(s){1}. Duplo clique aproxima o mapa.").format(n, ' – mostrando os 300 mais recentes' if n > 300 else ''))

    def save(self):
        v = self.form.values()
        v["datum"], v["utm_zone"] = self.crs.values()
        if self.save_rows(self.table, [v], self.crs, self.sample_type, quiet=True):
            self.form.clear(keep_sticky=True)
            self.form.refresh_picklists()
            self.refresh_list()
            self.form.w[F.ID_FIELD[self.table]].setFocus()
            self.lblCount.setText(tr_("<b>{0}</b> gravado. ").format(v.get(F.ID_FIELD[self.table])) + self.lblCount.text())

    def do_import(self):
        if self.import_file(self.table, self.crs, self.sample_type, required=(F.ID_FIELD[self.table], "x", "y")):
            self.refresh_list()

    def do_export(self):
        where, params = self._where()
        self.export(self.table, where, params, name=self.sample_type or self.table)

    def delete_selected(self):
        rows = sorted({i.row() for i in self.list.selectedIndexes()})
        if not rows or not self.need_db() or self.editing(self.table):
            return
        ids = [self.list.item(r, 0).text() for r in rows]
        if QMessageBox.question(self, TITLE, tr_("Excluir definitivamente {0} registro(s) do banco?\n").format(len(ids))
                                             + ", ".join(ids[:10])) != QMessageBox.StandardButton.Yes:
            return
        for k in ids:
            F.delete(self.gpkg, self.table, k)
        self.reload(self.table)
        self.refresh_list()

    def zoom_to(self, row, _col=None):
        key = self.list.item(row, 0).text()
        lyr = self.layer(self.table)
        if lyr is None:
            return
        idf = F.ID_FIELD[self.table]
        lyr.selectByExpression(f"\"{idf}\" = '{key.replace(chr(39), chr(39) * 2)}'")
        canvas = self.iface.mapCanvas()
        tr = QgsCoordinateTransform(lyr.crs(), canvas.mapSettings().destinationCrs(), QgsProject.instance())
        bb = tr.transformBoundingBox(lyr.boundingBoxOfSelected())
        if bb.isEmpty() or bb.width() == 0:
            c = bb.center()
            d = 300 if not canvas.mapSettings().destinationCrs().isGeographic() else 0.003
            bb.set(c.x() - d, c.y() - d, c.x() + d, c.y() + d)
        else:
            bb.scale(1.3)
        canvas.setExtent(bb)
        canvas.refresh()


# ----------------------------------------------------------------------
# 4 · Mapping
# ----------------------------------------------------------------------
class MappingTab(SimpleTab):
    def __init__(self, dock):
        super().__init__(
            dock, "map_points", tr_("Ponto de mapeamento"),
            tr_("Pontos de afloramento com litologia, estruturas (azimute do mergulho / mergulho e lineação), "
            "alteração, mineralização e susceptibilidade magnética. Use o botão de alvo para pegar X/Y no mapa."),
            list_cols=(("date", tr_("Data")), ("lithology", "Litologia"), ("structure_type", "Estrutura"),
                       ("dip_dir", "Az."), ("dip", "Merg.")))


# ----------------------------------------------------------------------
# 5 · Geochemistry
# ----------------------------------------------------------------------
class GeochemTab(QWidget):
    def __init__(self, dock):
        super().__init__()
        self.dock = dock
        self.iface = dock.iface
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.sub = QTabWidget()
        self.sub.setDocumentMode(True)
        self.pages = []
        intros = {
            "stream_sediment": tr_("Sedimento de corrente ativo: ordem da drenagem, fluxo, material, fração peneirada "
                               "e concentrado de bateia."),
            "soil": tr_("Solo em malha (linha / estação): horizonte, profundidade, cor e textura."),
            "sediment": tr_("Sedimentos fora do canal ativo (aluvião, terraço, lacustre, várzea)."),
            "rock": tr_("Amostras de rocha: grab, chip, canal ou bloco rolado, com litologia, alteração e mineralização."),
        }
        cols = {"stream_sediment": (("drainage_order", "Ordem"), ("fraction", tr_("Fração"))),
                "soil": (("line_id", tr_("Linha")), ("station", "Est."), ("horizon", "Horiz.")),
                "sediment": (("environment", "Ambiente"), ("depth_cm", "Prof.")),
                "rock": (("rock_sample_type", tr_("Tipo")), ("lithology", "Litologia"))}
        for key, en, pt in F.SAMPLE_TYPES:
            page = SimpleTab(dock, "geochem_samples", tr_("Amostra – {0}").format(pt.lower()), intros[key],
                             fields=F.COMMON_SAMPLE[:6] + F.TYPE_FIELDS[key] + F.COMMON_SAMPLE[6:],
                             sample_type=key, list_cols=(("date", tr_("Data")),) + cols[key])
            self.pages.append(page)
            from qgis.PyQt.QtWidgets import QScrollArea
            sc = QScrollArea()
            sc.setWidgetResizable(True)
            sc.setWidget(page)
            shape = {"stream_sediment": "mIconLineLayer.svg", "soil": "mIconPointLayer.svg",
                     "sediment": "mIconPolygonLayer.svg", "rock": "mIconRaster.svg"}[key]
            self.sub.addTab(sc, T.icon(shape), en)
        self.lab = LabBox(dock, self)
        self.sub.addTab(self._scroll(self.lab), T.icon("mActionAddTable.svg"), "Lab results")
        from .ui_geochem import AnalysisBox
        self.analysis = AnalysisBox(dock)
        self.sub.addTab(self._scroll(self.analysis), T.icon("mActionCalculateField.svg"), tr_("Data analysis"))
        self.sub.setTabToolTip(self.sub.count() - 1, tr_("Estatística, limiares de anomalia, isoteores, zonas anômalas, "
                                                     "bacias de captação e multielementar"))
        lay.addWidget(self.sub)

    @staticmethod
    def _scroll(w):
        from qgis.PyQt.QtWidgets import QScrollArea
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setWidget(w)
        return sc

    def on_db(self):
        for p in self.pages:
            p.on_db()
        self.lab.on_db()
        self.analysis.on_db()


class LabBox(FieldBase):
    """Importa certificados de laboratório e gera mapas de anomalia por elemento."""

    def __init__(self, dock, parent_tab):
        super().__init__(dock)
        self.parent_tab = parent_tab
        lay = QVBoxLayout(self)
        lay.addWidget(T.hint(tr_("Importe o certificado do laboratório em formato largo: uma coluna com a amostra e "
                             "uma coluna por elemento (Au_ppb, Cu ppm, Fe %…). Valores &lt;LD entram como metade "
                             "do limite de detecção. Depois gere o mapa de anomalias por percentis.")))
        lay.addWidget(self.banner())
        g = QGroupBox("Passo 1 · Resultados")
        gl = QVBoxLayout(g)
        b = T.style_button(QPushButton(tr_("Importar certificado (CSV/Excel)…")), "mActionSharingImport.svg",
                           "primary", min_h=32)
        b.clicked.connect(self.import_lab)
        gl.addWidget(b)
        b2 = T.style_button(QPushButton(tr_("Exportar resultados (CSV)")), "mActionSharingExport.svg")
        b2.clicked.connect(lambda: self.export("lab_results"))
        gl.addWidget(b2)
        self.lblLab = T.hint("")
        gl.addWidget(self.lblLab)
        lay.addWidget(g)

        g = QGroupBox(tr_("Passo 2 · Mapa de anomalias"))
        f = QFormLayout(g)
        self.cbEl = QComboBox()
        self.cbType = QComboBox()
        self.cbType.addItem(tr_("Todos os tipos"), None)
        for key, en, pt in F.SAMPLE_TYPES:
            self.cbType.addItem(f"{en} ({pt.lower()})", key)
        f.addRow("Elemento", self.cbEl)
        f.addRow(tr_("Amostras"), self.cbType)
        b = T.style_button(QPushButton(tr_("Gerar mapa de anomalias")), "mActionStyleManager.svg", "accent", min_h=32)
        b.clicked.connect(self.anomaly_map)
        f.addRow(b)
        self.lblStats = T.hint(tr_("Classes: < P50 · P50–P75 · P75–P90 · P90–P95 (anômalo) · P95–P98 · ≥ P98 (fortemente anômalo)."))
        f.addRow(self.lblStats)
        lay.addWidget(g)
        lay.addStretch(1)

    def on_db(self):
        self.update_banner()
        self.cbEl.clear()
        if self.gpkg:
            els = F.lab_elements(self.gpkg)
            self.cbEl.addItems(els)
            n = F.query(self.gpkg, "SELECT count(*) FROM lab_results")
            self.lblLab.setText(tr_("{0} resultado(s) no banco · {1} elemento(s).").format(n[0][0] if n else 0, len(els)))

    def import_lab(self):
        if not self.need_db() or self.editing("lab_results"):
            return
        path, _ = QFileDialog.getOpenFileName(self, tr_("Certificado do laboratório"), "", TABLE_FILTER)
        if not path:
            return
        try:
            sheet = None
            if io_tables.is_spreadsheet(path):
                sheets = io_tables.sheet_names(path)
                if len(sheets) > 1:
                    sheet, ok = QInputDialog.getItem(self, TITLE, tr_("Qual aba?"), sheets, 0, False)
                    if not ok:
                        return
            headers, data = io_tables.read_table(path, sheet)
            rep = F.import_lab(self.gpkg, headers, data)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, TITLE, tr_("Não foi possível importar:\n{0}").format(e))
            return
        self.on_db()
        lyr = self.layer("lab_results", add=False)
        if lyr is not None:
            lyr.dataProvider().reloadData()
        msg = (f"{rep['rows']} amostra(s) importada(s); elementos: {', '.join(rep['elements'])}.\n"
               f"{rep['below_dl']} valor(es) abaixo do limite de detecção (gravados como LD/2).")
        if rep["unknown"]:
            msg += (tr_("\n\n{0} amostra(s) sem cadastro de campo (não aparecem no mapa): ").format(len(rep['unknown']))
                    + ", ".join(rep["unknown"][:10]))
        if rep["bad"]:
            msg += tr_("\n\n{0} valor(es) não numéricos ignorados.").format(rep['bad'])
        QMessageBox.information(self, TITLE, msg)

    def anomaly_map(self):
        if not self.need_db():
            return
        col = self.cbEl.currentText()
        if not col:
            QMessageBox.warning(self, TITLE, tr_("Importe resultados de laboratório primeiro."))
            return
        stype = self.cbType.currentData()
        st = F.element_stats(self.gpkg, col, stype)
        if not st:
            QMessageBox.warning(self, TITLE, tr_("Nenhuma amostra de campo com resultado para esse elemento."))
            return
        lab = self.layer("lab_results", visible=False)
        uri = f"{self.gpkg}|layername=geochem_samples"
        if stype:
            uri += f"|subset=\"sample_type\" = '{stype}'"
        tname = self.cbType.currentText().split(" (")[0]
        name = f"{col} – {tname if stype else tr_('todas as amostras')}"
        prj = QgsProject.instance()
        for old in prj.mapLayersByName(name):
            prj.removeMapLayer(old.id())
        lyr = QgsVectorLayer(uri, name, "ogr")
        join = QgsVectorLayerJoinInfo()
        join.setJoinLayer(lab)
        join.setJoinFieldName("sample_id")
        join.setTargetFieldName("sample_id")
        join.setJoinFieldNamesSubset([col])
        join.setPrefix("lab_")
        join.setUsingMemoryCache(True)
        lyr.addJoin(join)
        field = f"lab_{col}"
        shape = TYPE_STYLE.get(stype, ("circle",))[0]
        classes = [(st["min"], st["p50"], "189,189,189", 1.6, f"< P50 ({st['p50']:.3g})"),
                   (st["p50"], st["p75"], "43,131,186", 2.0, f"P50–P75 ({st['p50']:.3g}–{st['p75']:.3g})"),
                   (st["p75"], st["p90"], "171,221,164", 2.4, tr_("P75–P90 (até {0:.3g})").format(st['p90'])),
                   (st["p90"], st["p95"], "255,255,100", 2.9, tr_("P90–P95 – anômalo (até {0:.3g})").format(st['p95'])),
                   (st["p95"], st["p98"], "253,174,97", 3.4, tr_("P95–P98 (até {0:.3g})").format(st['p98'])),
                   (st["p98"], st["max"], "215,25,28", 4.2, tr_("≥ P98 – fortemente anômalo (máx {0:.3g})").format(st['max']))]
        ranges = []
        for lo, hi, rgb, size, label in classes:
            sym = QgsMarkerSymbol.createSimple({"name": shape, "color": rgb, "outline_color": "60,60,60",
                                                "outline_width": "0.2", "size": str(size)})
            ranges.append(QgsRendererRange(lo, hi + (1e-9 if hi == st["max"] else 0), sym, label))
        lyr.setRenderer(QgsGraduatedSymbolRenderer(field, ranges))
        prj.addMapLayer(lyr, False)
        root = prj.layerTreeRoot()
        g = root.findGroup("DHARMA – Anomalias geoquímicas") or root.insertGroup(0, "DHARMA – Anomalias geoquímicas")
        g.insertLayer(0, lyr)
        unit = col.split("_")[1] if "_" in col else ""
        self.lblStats.setText(
            tr_("<b>{0}</b> · n = {1} · mediana {2:.3g} · P90 {3:.3g} · P95 {4:.3g} · P98 {5:.3g} · máx {6:.3g} {7}. Limiar de anomalia usual: P90–P95; confira com o background de cada litologia.").format(col, st['n'], st['p50'], st['p90'], st['p95'], st['p98'], st['max'], unit))


# ----------------------------------------------------------------------
# 6 · Trenches
# ----------------------------------------------------------------------
class TrenchTab(FieldBase):
    def __init__(self, dock):
        super().__init__(dock)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.addWidget(T.hint(tr_("Trincheiras pelo ponto de início, azimute e comprimento (a linha é desenhada no "
                             "mapa). Depois, descreva e amostre por intervalos de/até.")))
        lay.addWidget(self.banner())
        self.crs = CrsBox()
        lay.addWidget(self.crs)
        g = QGroupBox(tr_("Passo 1 · Trincheira (coordenadas do início)"))
        gl = QVBoxLayout(g)
        self.form = RecordForm("trenches", coords=True, picklist=self.picklist,
                               pick_map=lambda: self.pick_map(self.form, self.crs))
        gl.addWidget(self.form)
        b = T.style_button(QPushButton(tr_("Salvar trincheira")), "mActionFileSave.svg", "primary", min_h=32)
        b.clicked.connect(self.save_trench)
        gl.addWidget(b)
        lay.addWidget(g)

        g = QGroupBox(tr_("Passo 2 · Intervalos (descrição e amostras de canal)"))
        gl = QVBoxLayout(g)
        self.iform = RecordForm("trench_intervals", picklist=self.picklist)
        gl.addWidget(self.iform)
        b = T.style_button(QPushButton("Adicionar intervalo"), "mActionAdd.svg", "primary", min_h=32)
        b.clicked.connect(self.add_interval)
        gl.addWidget(b)
        lay.addWidget(g)

        g = QGroupBox("Registros")
        gl = QVBoxLayout(g)
        from qgis.PyQt.QtWidgets import QGridLayout
        tools = QGridLayout()
        for k, (text, ic, fn) in enumerate(((tr_("Importar trincheiras"), "mActionSharingImport.svg",
                              lambda: self._imp("trenches", ("trench_id", "x", "y", "azimuth", "length_m"))),
                             (tr_("Importar intervalos"), "mActionSharingImport.svg",
                              lambda: self._imp("trench_intervals", ("trench_id", "from_m", "to_m"))),
                             (tr_("Exportar"), "mActionSharingExport.svg", self._exp),
                             (tr_("Mostrar no mapa"), "mActionShowAllLayers.svg", lambda: self.layer("trenches")))):
            bt = T.style_button(QPushButton(text), ic)
            bt.clicked.connect(fn)
            tools.addWidget(bt, k // 2, k % 2)
        gl.addLayout(tools)
        self.list = _table(["Trincheira", "Az.", "Compr. (m)", "Intervalos", tr_("Descrito até (m)"), tr_("Situação")])
        gl.addWidget(self.list)
        lay.addWidget(g)
        lay.addStretch(1)

    def on_db(self):
        self.update_banner()
        self.crs.set_project(self.dock.project_epsg)
        self.form.refresh_picklists()
        self.iform.refresh_picklists()
        self.refresh_list()

    def refresh_list(self):
        if not self.gpkg:
            self.list.setRowCount(0)
            return
        rows = F.query(self.gpkg, "SELECT t.trench_id, t.azimuth, t.length_m, count(i.fid), max(i.to_m), t.status "
                                  "FROM trenches t LEFT JOIN trench_intervals i ON i.trench_id = t.trench_id "
                                  "GROUP BY t.trench_id ORDER BY t.fid DESC")
        self.list.setRowCount(len(rows))
        for i, r in enumerate(rows):
            for j, v in enumerate(r):
                self.list.setItem(i, j, QTableWidgetItem("" if v is None else (f"{v:g}" if isinstance(v, float) else str(v))))

    def save_trench(self):
        v = self.form.values()
        v["datum"], v["utm_zone"] = self.crs.values()
        if self.save_rows("trenches", [v], self.crs, quiet=True):
            tid = v["trench_id"]
            self.form.clear(keep_sticky=True)
            self.form.refresh_picklists()
            self.iform.refresh_picklists()
            self.iform.w["trench_id"].setCurrentText(tid)
            self.iform.w["from_m"].setText("0")
            self.refresh_list()

    def add_interval(self):
        v = self.iform.values()
        if self.save_rows("trench_intervals", [v], quiet=True):
            nxt = v.get("to_m", "")
            self.iform.clear(keep_sticky=True)
            self.iform.w["from_m"].setText(nxt)
            self.iform.w["to_m"].setFocus()
            self.refresh_list()

    def _imp(self, table, req):
        if self.import_file(table, self.crs if table == "trenches" else None, required=req):
            self.form.refresh_picklists()
            self.iform.refresh_picklists()
            self.refresh_list()

    def _exp(self):
        self.export("trenches")
        self.export("trench_intervals")
