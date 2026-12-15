# GPLv3 license
# Copyright Lutra Consulting Limited

"""
Mergin Maps custom widgets and their registration in QGIS. Each widget lives in its own subpackage,
the pieces they share are in common.py. To add a widget, add its subpackage and an entry in register_custom_widgets().
"""

from qgis.core import Qgis, QgsMessageLog
from qgis.gui import QgsGui

from .common import SIGNATURE

_factories = {}  # extra reference to the registered Python factories, so they are surely never garbage collected


def register_editor_widget(widget_id, factory):
    """
    Registers a field widget type in QGIS. Safe to call repeatedly, also after the plugin was reloaded: QGIS can not
    unregister widget types, so a type registered once stays (with the code it was registered with) until QGIS restarts.
    """
    registry = QgsGui.editorWidgetRegistry()
    if widget_id in registry.factories():
        return
    _factories[widget_id] = factory
    registry.registerWidget(widget_id, factory)


def register_custom_widgets():
    """Registers all widgets. A problem with one of them must not stop the plugin from loading."""
    from .signature import SignatureWidgetFactory

    for widget_id, register in ((SIGNATURE, lambda: register_editor_widget(SIGNATURE, SignatureWidgetFactory())),):
        try:
            register()
        except Exception as e:
            QgsMessageLog.logMessage(
                f"Could not register the {widget_id} widget: {e!r}", "Mergin", Qgis.MessageLevel.Warning
            )


__all__ = ["register_custom_widgets"]
