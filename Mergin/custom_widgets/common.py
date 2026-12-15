# GPLv3 license
# Copyright Lutra Consulting Limited

"""Pieces shared by all Mergin Maps custom widgets."""

from qgis.PyQt.QtWidgets import QLabel, QVBoxLayout, QWidget

# Appended to the name of every Mergin Maps widget type, as QGIS shows only this name in the widget type list.
# (QGIS offers no way to color or add an icon to the entries of that list.)
NAME_SUFFIX = " (Mergin Maps)"

# Widget type ids, they are stored in the QGIS project, so they are also what the mobile app looks for
SIGNATURE = "Signature"

MUTED_COLOR = "#8a8a8a"
MUTED_STYLE = f"color: {MUTED_COLOR}; font-size: 12px;"


class MerginWidgetNotice(QWidget):
    """
    Small muted note for the bottom of the configuration of a Mergin Maps widget: where the widget comes from and
    what users without the plugin see (fallback). The link to the widget's documentation (help.py) is part of the
    widget's own configuration.
    """

    def __init__(self, fallback="a plain text input", parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)

        text = QLabel(
            "This widget comes from the Mergin Maps plugin. When the project is opened in QGIS without the plugin "
            f"installed, the field is shown as {fallback}.",
            self,
        )
        text.setWordWrap(True)
        text.setStyleSheet(MUTED_STYLE)
        layout.addWidget(text)
