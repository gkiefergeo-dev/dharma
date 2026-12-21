# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""Funções comuns aos algoritmos do DHARMA (download, versões, nomes)."""
from ..core.i18n import tr_
import glob
import os
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from qgis.core import Qgis, QgsField, QgsProcessingException
import logging
_LOG = logging.getLogger("dharma")

USER_AGENT = "DHARMA-QGIS-plugin (+QGIS {})".format(Qgis.QGIS_VERSION)


# ----------------------------------------------------------------------
# Compatibilidade QGIS 3 (Qt5) / QGIS 4 (Qt6)
# ----------------------------------------------------------------------
def make_field(name, kind):
    """kind: 'str' | 'double' | 'int'. Usa QMetaType no QGIS >= 3.38 (pronto p/ QGIS 4)."""
    if Qgis.QGIS_VERSION_INT >= 33800:
        from qgis.PyQt.QtCore import QMetaType
        t = {"str": QMetaType.Type.QString, "double": QMetaType.Type.Double,
             "int": QMetaType.Type.Int}[kind]
    else:
        from qgis.PyQt.QtCore import QVariant
        t = {"str": QVariant.String, "double": QVariant.Double, "int": QVariant.Int}[kind]
    return QgsField(name, t)


def folder_behavior():
    if hasattr(Qgis, "ProcessingFileParameterBehavior"):          # QGIS >= 3.36 / 4
        return Qgis.ProcessingFileParameterBehavior.Folder
    from qgis.core import QgsProcessingParameterFile
    return QgsProcessingParameterFile.Folder


def number_type(kind):
    """kind: 'int' | 'double'."""
    if hasattr(Qgis, "ProcessingNumberParameterType"):
        return (Qgis.ProcessingNumberParameterType.Integer if kind == "int"
                else Qgis.ProcessingNumberParameterType.Double)
    from qgis.core import QgsProcessingParameterNumber
    return QgsProcessingParameterNumber.Integer if kind == "int" else QgsProcessingParameterNumber.Double


def set_advanced(param):
    if hasattr(Qgis, "ProcessingParameterFlag"):
        param.setFlags(param.flags() | Qgis.ProcessingParameterFlag.Advanced)
    else:
        from qgis.core import QgsProcessingParameterDefinition
        param.setFlags(param.flags() | QgsProcessingParameterDefinition.FlagAdvanced)
    return param


def polygon_type():
    if hasattr(Qgis, "ProcessingSourceType"):
        return Qgis.ProcessingSourceType.VectorPolygon
    from qgis.core import QgsProcessing
    return QgsProcessing.TypeVectorPolygon


# ----------------------------------------------------------------------
# Nomes de arquivo válidos no Windows e no macOS
# ----------------------------------------------------------------------
def safe_name(text):
    t = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(text).strip())
    t = re.sub(r"\s+", "_", t).strip("._")
    return t or "projeto"


# ----------------------------------------------------------------------
# Download com tempo-limite, progresso, cancelamento e arquivo temporário
# ----------------------------------------------------------------------
def _fetch_qgis(url, part, feedback, timeout, headers=None):
    """Baixa `url` para `part` pela rede do QGIS (QgsNetworkAccessManager).

    Usa os certificados do sistema operacional, o proxy e as exceções de SSL
    configurados no QGIS — o urllib do Python embutido no QGIS do macOS não
    enxerga os certificados do sistema (erro CERTIFICATE_VERIFY_FAILED).
    Grava em blocos (não carrega o arquivo inteiro na memória).
    """
    from qgis.core import QgsNetworkAccessManager
    from qgis.PyQt.QtCore import QEventLoop, QTimer, QUrl
    from qgis.PyQt.QtNetwork import QNetworkReply, QNetworkRequest

    req = QNetworkRequest(QUrl(url))
    req.setRawHeader(b"User-Agent", USER_AGENT.encode())
    for k, v in (headers or {}).items():
        req.setRawHeader(k.encode(), v.encode())
    req.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                     QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy)
    reply = QgsNetworkAccessManager.instance().get(req)
    loop = QEventLoop()
    state = {"done": 0, "total": 0, "last": time.time(), "error": None}

    out = open(part, "wb")
    try:
        def on_ready():
            data = reply.readAll()
            if data:
                out.write(bytes(data))
                state["done"] += len(data)
                state["last"] = time.time()

        def on_progress(received, total):
            state["last"] = time.time()
            if total and total > 0:
                state["total"] = total
                feedback.setProgress(min(99.0, 100.0 * received / total))

        def on_tick():
            if feedback.isCanceled():
                state["error"] = "cancel"
                reply.abort()
            elif time.time() - state["last"] > timeout:
                state["error"] = tr_("sem resposta há {0} s").format(timeout)
                reply.abort()

        reply.readyRead.connect(on_ready)
        reply.downloadProgress.connect(on_progress)
        reply.finished.connect(loop.quit)
        timer = QTimer()
        timer.timeout.connect(on_tick)
        timer.start(500)
        if not reply.isFinished():
            loop.exec()
        timer.stop()
        on_ready()
    finally:
        out.close()

    if state["error"] == "cancel":
        reply.deleteLater()
        raise QgsProcessingException(tr_("Cancelado pelo usuário."))
    err = reply.error()
    status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
    msg = reply.errorString()
    reply.deleteLater()
    if state["error"]:
        raise IOError(state["error"])
    if err != QNetworkReply.NetworkError.NoError:
        raise IOError(f"{msg} (HTTP {status})" if status else msg)
    if state["total"] and state["done"] < state["total"]:
        raise IOError(tr_("download incompleto ({0} de {1} bytes)").format(state['done'], state['total']))
    return state["done"]


def _fetch_urllib(url, part, feedback, timeout, headers=None):
    """Alternativa (fora do QGIS / se a rede do QGIS falhar)."""
    if urllib.parse.urlparse(url).scheme not in ("http", "https"):
        raise ValueError(tr_("esquema de URL não permitido: {0}").format(url))
    req = urllib.request.Request(url, headers=dict({"User-Agent": USER_AGENT}, **(headers or {})))
    # só http/https (checado acima)
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(part, "wb") as out:  # nosec B310
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while True:
            if feedback.isCanceled():
                raise QgsProcessingException(tr_("Cancelado pelo usuário."))
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if total:
                feedback.setProgress(min(99.0, 100.0 * done / total))
    if total and done < total:
        raise IOError(tr_("download incompleto ({0} de {1} bytes)").format(done, total))
    return done


def download(url, dest, feedback, timeout=120, retries=2, headers=None, expect_zip=True,
             expected_size=None):
    part = dest + ".part"
    last_err = None
    for attempt in range(retries + 1):
        if feedback.isCanceled():
            raise QgsProcessingException(tr_("Cancelado pelo usuário."))
        try:
            try:
                done = _fetch_qgis(url, part, feedback, timeout, headers)
            except ImportError:
                done = _fetch_urllib(url, part, feedback, timeout, headers)
            if expected_size and done != expected_size:
                raise IOError(tr_("tamanho inesperado ({0} de {1} bytes)").format(done, expected_size))
            if expect_zip and not zipfile.is_zipfile(part):
                raise IOError(tr_("o arquivo baixado não é um ZIP válido (o site pode ter mudado)"))
            os.replace(part, dest)
            feedback.pushInfo(tr_("Download concluído ({0:.1f} MB).").format(done / 1e6))
            return dest
        except QgsProcessingException:
            remove(part)
            raise
        except (urllib.error.URLError, IOError, OSError) as e:
            last_err = e
            remove(part)
            if attempt < retries:
                feedback.reportError(tr_("Falha no download ({0}); nova tentativa em 5 s...").format(e))
                time.sleep(5)
    raise QgsProcessingException(
        tr_("Não foi possível baixar {0}\nMotivo: {1}\nVerifique a internet ou se o endereço mudou (parâmetro 'URL'). Se o problema for certificado, confira em QGIS → Configurações → Opções → Autenticação/SSL.").format(url, last_err))


def publish(tmp, dest, feedback=None):
    """tmp → dest. No Windows o GeoPackage aberto no QGIS fica travado: se não der para substituir, grava
    ao lado com a hora (o DHARMA sempre usa a versão mais recente da pasta) e avisa. Devolve o caminho final."""
    remove(dest)
    try:
        os.replace(tmp, dest)
        return dest
    except OSError as e:
        root, ext = os.path.splitext(dest)
        alt = f"{root}_{time.strftime('%H%M%S')}{ext}"
        os.replace(tmp, alt)
        if feedback is not None:
            feedback.pushWarning(f"A versão de hoje está aberta no QGIS (arquivo em uso: {e.__class__.__name__}); "
                                 f"gravado como {os.path.basename(alt)}. Feche/remova a camada antiga para limpar.")
        return alt


def remove(path):
    try:
        if os.path.isdir(path):
            shutil.rmtree(path)
        elif os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def extract(zip_path, dest_dir, feedback):
    remove(dest_dir)                      # só a pasta da data de hoje
    os.makedirs(dest_dir, exist_ok=True)
    try:
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(dest_dir)
    except zipfile.BadZipFile as e:
        remove(zip_path)
        raise QgsProcessingException(tr_("ZIP corrompido ({0}); apagado — rode de novo para baixar.").format(e))
    feedback.pushInfo(tr_("Extraído em {0}").format(dest_dir))


def keep_latest(pattern, keep, feedback):
    """Mantém só as `keep` versões mais recentes (arquivos ou pastas). keep=0: mantém tudo."""
    if not keep or keep <= 0:
        return
    items = sorted(glob.glob(pattern))          # nomes com data AAAAMMDD -> ordem cronológica
    for old in items[:-keep]:
        remove(old)
        feedback.pushInfo(tr_("Versão antiga removida: {0}").format(os.path.basename(old)))


def find_all(root, exts):
    out = []
    for base, _dirs, files in os.walk(root):
        for f in sorted(files):
            if f.lower().endswith(tuple(exts)) and not f.startswith("._"):
                out.append(os.path.join(base, f))
    return out


def gpkg_layers(path):
    from osgeo import ogr
    ds = ogr.Open(path)
    if ds is None:
        return []
    return [ds.GetLayer(i).GetName() for i in range(ds.GetLayerCount())
            if ds.GetLayer(i).GetName() != "layer_styles"]


def find_file(root, ext, must_contain=None, dir_contains=None):
    for base, _dirs, files in os.walk(root):
        if dir_contains and dir_contains.lower() not in base.lower():
            continue
        for f in sorted(files):
            if f.lower().endswith(ext) and (not must_contain or must_contain.lower() in f.lower()):
                return os.path.join(base, f)
    return None


def _writer_ok(code):
    """NoError tanto no QGIS 3 (enum antigo) quanto no QGIS 4 (enum com escopo)."""
    from qgis.core import QgsVectorFileWriter
    if code == 0 or getattr(code, "name", "") == "NoError":
        return True
    return code == getattr(QgsVectorFileWriter, "NoError", object())


def write_gpkg(layer, path, layer_name, context, append=False, bbox_wgs84=None):
    """Grava a camada num GeoPackage. bbox_wgs84=(xmin, ymin, xmax, ymax) em graus restringe as feições
    (num serviço ArcGIS/WFS, o filtro vai na consulta e evita baixar o mundo inteiro)."""
    from qgis.core import QgsVectorFileWriter
    opts = QgsVectorFileWriter.SaveVectorOptions()
    if bbox_wgs84:
        from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsRectangle
        rect = QgsRectangle(*bbox_wgs84)
        wgs = QgsCoordinateReferenceSystem("EPSG:4326")
        if layer.crs().isValid() and layer.crs() != wgs:
            rect = QgsCoordinateTransform(wgs, layer.crs(), context.transformContext()).transformBoundingBox(rect)
        opts.filterExtent = rect
    opts.driverName = "GPKG"
    if append and os.path.exists(path):
        act = getattr(QgsVectorFileWriter, "ActionOnExistingFile", QgsVectorFileWriter)
        opts.actionOnExistingFile = act.CreateOrOverwriteLayer
    opts.layerName = layer_name
    opts.fileEncoding = "UTF-8"
    res = QgsVectorFileWriter.writeAsVectorFormatV3(layer, path, context.transformContext(), opts)
    if not _writer_ok(res[0]):
        raise QgsProcessingException(tr_("Erro ao gravar {0}: {1}").format(path, res[1]))
    return path


def write_csv(layer, path, context):
    from qgis.core import QgsVectorFileWriter
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = "CSV"
    opts.fileEncoding = "UTF-8"
    res = QgsVectorFileWriter.writeAsVectorFormatV3(layer, path, context.transformContext(), opts)
    if not _writer_ok(res[0]):
        raise QgsProcessingException(tr_("Erro ao gravar {0}: {1}").format(path, res[1]))
    return path


_POST = []      # mantém os pós-processadores vivos até o QGIS usá-los


def _make_post(visible, group):
    from qgis.core import QgsProcessingLayerPostProcessorInterface

    class _Post(QgsProcessingLayerPostProcessorInterface):
        def postProcessLayer(self, layer, ctx, fb):
            from qgis.PyQt.QtCore import QTimer

            def apply():
                from qgis.core import QgsProject
                from .. import styles
                root = QgsProject.instance().layerTreeRoot()
                node = root.findLayer(layer.id())
                if node is None:
                    return
                node.setItemVisibilityChecked(visible)
                node.setExpanded(False)
                grp = root.findGroup(group) if group else None
                if grp is not None:
                    styles.reorder_group(grp)
            apply()
            QTimer.singleShot(0, apply)       # caso o nó ainda não exista neste instante

    p = _Post()
    _POST.append(p)
    return p


def load_on_completion(context, uri, name, group=None, visible=True):
    """Forma segura de carregar camadas ao fim de um algoritmo (roda em outra thread)."""
    from qgis.core import QgsProcessingContext
    details = QgsProcessingContext.LayerDetails(name, context.project(), name)
    if group and hasattr(details, "groupName"):      # QGIS >= 3.32
        details.groupName = group
    try:
        details.setPostProcessor(_make_post(visible, group))
    except Exception as exc:
        _LOG.debug("processing/common.py:369: %r", exc)
    context.addLayerToLoadOnCompletion(uri, details)


def append_log(log_file, text):
    os.makedirs(os.path.dirname(log_file), exist_ok=True)
    with open(log_file, "a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M") + " " + text + "\n")
