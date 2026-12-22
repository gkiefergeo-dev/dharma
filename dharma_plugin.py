# -*- coding: utf-8 -*-
# DHARMA – Drill Holes, Area Ranking, Mapping & Analysis
# Copyright (C) 2026 Gustavo Kiefer
# SPDX-License-Identifier: GPL-2.0-or-later
"""DHARMA – plugin QGIS (Windows e macOS).

- Painel em 3 abas: Bases de fundo · Projeto · Sondagem
- Algoritmos na Caixa de Ferramentas de Processamento (provedor DHARMA)
"""
from .core.i18n import tr_
import os

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction

from .processing.provider import ALGORITHMS, DharmaProvider, open_dialog

PLUGIN_DIR = os.path.dirname(__file__)
ICON = os.path.join(PLUGIN_DIR, "img", "dharma_icon.svg")
MENU = "&DHARMA"


class DharmaPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.dock = None
        self.provider = None
        self.actions = []

    # QGIS chama initProcessing() antes de initGui() quando metadata tem
    # hasProcessingProvider=yes — os algoritmos ficam disponíveis também em
    # modelos e no qgis_process.
    def initProcessing(self):
        if self.provider is not None:
            return
        reg = QgsApplication.processingRegistry()
        from .core import diagnostics
        clash = diagnostics.provider_conflict(reg)
        self.conflict = clash
        if clash:
            # versão antiga (DARMA/DHARMA de outra pasta) com o mesmo id: o DHARMA atual assume o provedor,
            # senão "dharma:bases_download" abriria o algoritmo antigo, com outros parâmetros
            reg.removeProvider(clash[0])
        self.provider = DharmaProvider()
        if not reg.addProvider(self.provider):
            self.conflict = self.conflict or (None, "?")

    def initGui(self):
        self.initProcessing()
        icon = QIcon(ICON)

        act = QAction(icon, tr_("DHARMA – painel (bases, projeto, sondagem)"), self.iface.mainWindow())
        act.triggered.connect(self.toggle_dock)
        self.iface.addToolBarIcon(act)
        self.iface.addPluginToMenu(MENU, act)
        self.actions.append(act)

        about = QAction(icon, "About DHARMA – by Gustavo Kiefer, Geologist", self.iface.mainWindow())
        about.triggered.connect(self.show_about)
        self.iface.addPluginToMenu(MENU, about)
        self.actions.append(about)

        diag = QAction(icon, tr_("Diagnóstico do ambiente (Windows/macOS)"), self.iface.mainWindow())
        diag.triggered.connect(lambda: show_diagnostics(self.iface.mainWindow(), self.provider))
        self.iface.addPluginToMenu(MENU, diag)
        self.actions.append(diag)

        lang = QAction(icon, "Idioma / Language…", self.iface.mainWindow())
        lang.triggered.connect(self.choose_language)
        self.iface.addPluginToMenu(MENU, lang)
        self.actions.append(lang)
        from .core.i18n import install_dialog_filter
        install_dialog_filter()

        for alg_cls in ALGORITHMS:
            alg = alg_cls()
            a = QAction(icon, alg.group() + " – " + alg.displayName(), self.iface.mainWindow())
            a.triggered.connect(lambda _=False, aid=f"dharma:{alg.name()}": self.open_algorithm(aid))
            self.iface.addPluginToMenu(MENU, a)
            self.actions.append(a)
        self._announce()
        if getattr(self, "conflict", None):
            self._warn_conflict()

    def _warn_conflict(self):
        try:
            from qgis.core import Qgis
            level = getattr(getattr(Qgis, "MessageLevel", Qgis), "Warning")
            self.iface.messageBar().pushMessage(
                "DHARMA", tr_("Havia uma versão antiga registrando o mesmo provedor de Processamento ({0}). Desative-a em Complementos; detalhes em DHARMA → Diagnóstico.").format(self.conflict[1]), level, 15)
        except Exception:  # noqa: BLE001 # nosec B110
            pass

    def _announce(self):
        """Aviso na barra de mensagens do QGIS quando o plugin é ativado (crédito do autor, em inglês)."""
        try:
            from qgis.core import Qgis
            from .ui_about import CREDIT, SANSKRIT_SHORT, metadata_value
            level = getattr(getattr(Qgis, "MessageLevel", Qgis), "Info")
            self.iface.messageBar().pushMessage(
                "DHARMA", f"v{metadata_value('version')} · {SANSKRIT_SHORT} · {CREDIT}.", level, 8)
        except Exception:  # noqa: BLE001 # nosec B110 - o aviso nunca pode impedir a carga do plugin
            pass

    def show_about(self):
        from .dockwidget import VERSION
        from .ui_about import show_about
        show_about(VERSION, self.iface.mainWindow())

    def choose_language(self):
        from qgis.PyQt.QtWidgets import QInputDialog, QMessageBox
        from .core import i18n
        labels = [lab for _k, lab in i18n.CHOICES]
        cur = [k for k, _l in i18n.CHOICES].index(i18n.setting()) if i18n.setting() in ("auto", "pt", "en") else 0
        lab, ok = QInputDialog.getItem(self.iface.mainWindow(), "DHARMA", "Idioma da interface / Interface language:",
                                       labels, cur, False)
        if not ok:
            return
        i18n.set_setting(i18n.CHOICES[labels.index(lab)][0])
        QMessageBox.information(self.iface.mainWindow(), "DHARMA",
                                "Reinicie o QGIS para trocar o idioma do DHARMA.\n"
                                "Restart QGIS to change the DHARMA language.")

    def open_algorithm(self, alg_id):
        open_dialog(alg_id, {}, self.provider)

    def unload(self):
        from .core.i18n import remove_dialog_filter
        remove_dialog_filter()
        for a in self.actions:
            self.iface.removePluginMenu(MENU, a)
            self.iface.removeToolBarIcon(a)
        self.actions = []
        if self.dock is not None:
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
            self.dock = None
        if self.provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None

    def toggle_dock(self):
        if self.dock is None:
            try:
                from .dockwidget import DharmaDockWidget
                self.dock = DharmaDockWidget(self.iface)
            except Exception:  # noqa: BLE001 – mostra o erro com o diagnóstico em vez de falhar calado
                import traceback
                show_diagnostics(self.iface.mainWindow(), self.provider, traceback.format_exc())
                self.dock = None
                return
            self.iface.addDockWidget(self._target_area(), self.dock)
            from .core.i18n import hook_new_dialogs
            hook_new_dialogs()
            self.dock.dockLocationChanged.connect(self._remember_area)
            self.dock.show()
        else:
            self.dock.setVisible(not self.dock.isVisible())
        if self.dock.isVisible():
            self._place_dock()
            from .dockwidget import VERSION
            from .ui_about import maybe_show_welcome
            maybe_show_welcome(VERSION, self.iface.mainWindow())

    # ------------------------------------------------------------------
    # Posição do painel: sempre do lado oposto ao painel Camadas, nunca empilhado com ele
    # ------------------------------------------------------------------
    def _layers_panel(self):
        from qgis.PyQt.QtWidgets import QDockWidget
        return self.iface.mainWindow().findChild(QDockWidget, "Layers")

    @staticmethod
    def _opposite(area):
        return (Qt.DockWidgetArea.LeftDockWidgetArea if area == Qt.DockWidgetArea.RightDockWidgetArea
                else Qt.DockWidgetArea.RightDockWidgetArea)

    def _layers_area(self):
        layers = self._layers_panel()
        if layers is None or layers.isFloating():
            return None
        return self.iface.mainWindow().dockWidgetArea(layers)

    def _target_area(self):
        from qgis.core import QgsSettings
        la = self._layers_area()
        saved = QgsSettings().value("DHARMA/dock_area", 0, type=int)
        for area in (Qt.DockWidgetArea.LeftDockWidgetArea, Qt.DockWidgetArea.RightDockWidgetArea):
            if saved == int(area.value if hasattr(area, "value") else area) and area != la:
                return area
        if la in (Qt.DockWidgetArea.LeftDockWidgetArea, Qt.DockWidgetArea.RightDockWidgetArea):
            return self._opposite(la)
        return Qt.DockWidgetArea.RightDockWidgetArea

    def _remember_area(self, area):
        from qgis.core import QgsSettings
        if area != self._layers_area():
            QgsSettings().setValue("DHARMA/dock_area", int(area.value if hasattr(area, "value") else area))

    def _place_dock(self):
        """Painel Camadas sempre visível: o DHARMA fica no lado oposto, com largura confortável."""
        win = self.iface.mainWindow()
        layers = self._layers_panel()
        if self.dock.isFloating():
            return
        here = win.dockWidgetArea(self.dock)
        clash = layers is not None and (layers in win.tabifiedDockWidgets(self.dock)
                                        or (not layers.isFloating() and win.dockWidgetArea(layers) == here))
        if clash:
            win.removeDockWidget(self.dock)
            win.addDockWidget(self._opposite(win.dockWidgetArea(layers)), self.dock)
            self.dock.show()
        try:
            win.resizeDocks([self.dock], [460], Qt.Orientation.Horizontal)
        except (AttributeError, TypeError):
            pass
        if layers is not None:
            if not layers.isVisible():
                layers.show()
            layers.raise_()
        self.dock.raise_()


def show_diagnostics(parent=None, provider=None, error_text=""):
    from qgis.core import QgsSettings
    from qgis.PyQt.QtWidgets import QApplication, QDialog, QDialogButtonBox, QPlainTextEdit, QVBoxLayout
    from .core import diagnostics
    st = QgsSettings()
    d = diagnostics.collect(QgsApplication.processingRegistry(), provider,
                            st.value("DHARMA/bases_folder", "") or "", st.value("DHARMA/projects_folder", "") or "")
    text = diagnostics.report_text(d)
    if error_text:
        text = tr_("O painel do DHARMA não abriu. Erro:\n\n") + error_text + "\n\n" + text
    dlg = QDialog(parent)
    dlg.setWindowTitle(tr_("DHARMA – diagnóstico"))
    dlg.resize(720, 480)
    lay = QVBoxLayout(dlg)
    box = QPlainTextEdit(text)
    box.setReadOnly(True)
    lay.addWidget(box)
    bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    copy = bb.addButton("Copiar", QDialogButtonBox.ButtonRole.ActionRole)
    copy.clicked.connect(lambda: QApplication.clipboard().setText(box.toPlainText()))
    test = bb.addButton("Rodar autoteste", QDialogButtonBox.ButtonRole.ActionRole)
    test.setToolTip(tr_("Testa as funções principais com dados sintéticos numa pasta temporária "
                    "(não mexe nos seus dados, não usa internet)"))

    def run_selftest():
        from .core.selftest import SelfTest
        from .dockwidget import VERSION
        test.setEnabled(False)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            st_ = SelfTest()

            def prog(i, n, label):
                box.setPlainText(tr_("Autoteste: etapa {0} de {1} – {2}…\n\n").format(i + 1, n, label) + text)
                QApplication.processEvents()
            st_.run(prog)
            rep = st_.report(VERSION)
        finally:
            QApplication.restoreOverrideCursor()
            test.setEnabled(True)
        box.setPlainText(rep + "\n\n" + "-" * 60 + "\n" + text)
        dlg.selftest = st_
    test.clicked.connect(run_selftest)
    dlg.run_selftest = run_selftest
    bb.rejected.connect(dlg.reject)
    lay.addWidget(bb)
    dlg.diagnostics = d
    dlg.text = text
    dlg.show()
    return dlg
