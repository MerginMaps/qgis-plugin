# GPLv3 license
# Copyright Lutra Consulting Limited

"""
Mergin Maps custom widgets and their registration in QGIS. Each widget lives in its own subpackage,
the pieces they share are in common.py. To add a widget, add its subpackage and an entry in register_custom_widgets().

Widgets still in development are behind a feature flag: registered only when their QGIS setting is true (Settings >
Options > Advanced). As widget types can not be unregistered, a change needs a QGIS restart.
"""

from qgis.core import Qgis, QgsMessageLog, QgsSettings
from qgis.gui import QgsGui

from .common import SIGNATURE

# feature flag of the Signature widget (a QGIS setting, off by default)
SIGNATURE_FLAG_SETTING = "Mergin/experimental/signatureWidget"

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


def feature_enabled(setting):
    """
    Whether a feature flag (a QGIS setting, off by default) is on. A missing flag is written as false, as the
    advanced settings editor only lists existing settings: this way it can be found and switched on there.
    """
    settings = QgsSettings()
    if not settings.contains(setting):
        settings.setValue(setting, False)
    return settings.value(setting, False, type=bool)


def _register_signature():
    from .signature import SignatureWidgetFactory

    register_editor_widget(SIGNATURE, SignatureWidgetFactory())


def register_custom_widgets():
    """Registers all enabled widgets. A problem with one of them must not stop the plugin from loading."""
    widgets = ((SIGNATURE, SIGNATURE_FLAG_SETTING, _register_signature),)
    for widget_id, flag_setting, register in widgets:
        if not feature_enabled(flag_setting):
            continue
        try:
            register()
        except Exception as e:
            QgsMessageLog.logMessage(
                f"Could not register the {widget_id} widget: {e!r}", "Mergin", Qgis.MessageLevel.Warning
            )


__all__ = ["register_custom_widgets"]
