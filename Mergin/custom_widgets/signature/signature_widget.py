# GPLv3 license
# Copyright Lutra Consulting Limited

"""
"Signature" editor widget for fields where Mergin Maps mobile app lets users draw a signature. The value is the path
of the signature image relative to the project folder ("/" separated). Where new signatures are stored is configured
with two expressions, see signature_paths.py. In QGIS desktop the widget shows "Not signed" with buttons to
draw a signature or pick an existing image, or, once signed, the signature with the time of signing, its file and
a Clear button. Buttons are only shown when the field is editable.

Note: QGIS without the plugin does not know this widget type and falls back to a plain text edit.
"""

import html
import os
from datetime import datetime

from qgis.PyQt.QtCore import Qt, QLocale
from qgis.PyQt.QtGui import QImage, QImageReader, QPainter
from qgis.PyQt.QtWidgets import (
    QComboBox,
    QGridLayout,
    QFrame,
    QVBoxLayout,
    QHBoxLayout,
    QFileDialog,
    QMessageBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QDialog,
    QWidget,
    QSizePolicy,
)
from qgis.core import (
    Qgis,
    QgsExpression,
    QgsExpressionContext,
    QgsExpressionContextUtils,
    QgsFeatureRequest,
    QgsMessageLog,
    QgsProject,
)
from qgis.gui import QgsEditorWidgetFactory, QgsEditorConfigWidget, QgsEditorWidgetWrapper, QgsExpressionLineEdit

from ...help import MerginHelp
from ...utils import get_unique_filename, icon_path, is_dark_theme, is_text_field, tinted_pixmap
from ..common import (
    MUTED_STYLE,
    NAME_SUFFIX,
    MerginWidgetNotice,
)
from .signature_pad import MAX_EXPORT_HEIGHT, MAX_EXPORT_WIDTH, SignatureDialog
from .signature_paths import (
    DEFAULT_FILENAME_EXPRESSION,
    DEFAULT_FOLDER_EXPRESSION,
    FILENAME_KEY,
    FOLDER_KEY,
    FILENAME_MODE_KEY,
    FOLDER_CUSTOM,
    FOLDER_MODE_KEY,
    FOLDER_ROOT,
    FOLDER_SIGNATURES,
    NAME_CUSTOM,
    NAME_DEFAULT,
    ROOT_FOLDER_EXPRESSION,
    config_expressions,
    filename_mode,
    folder_mode,
    signature_path,
)
from .signature_preview import SignaturePreview

TITLE = "Signature"  # title of the message boxes
# PNG "quality" 0 means the strongest compression
PNG_QUALITY = 0
# values of the "Signature method" PNG text chunk: how the signature image was made
METHOD_DRAWN = "Drawn"
METHOD_FILE = "Picked from file"
# picked images with more pixels than this are refused, so a huge (or malicious) image can not exhaust the memory
MAX_PICKED_PIXELS = 50_000_000
# shown below the custom file name expression; names are not checked, as whether an expression gives unique names
# can not be told from the expression itself
UNIQUE_NAMES_NOTE = (
    "Make sure the file name is unique for each signature, also across devices. Otherwise signatures from "
    "different devices may get mixed up when syncing. Use variables like <code>@mm_username</code> or fields in "
    "combination with <code>now()</code> (the current time). "
    '<a href="{url}">See examples</a>.'
)
# explanation shown above the drop-downs of the widget configuration (rich text)
CONFIG_DESCRIPTION = (
    "<p>The Signature widget lets users draw a handwritten signature, in the Mergin Maps mobile app or in QGIS with "
    "the Mergin Maps plugin. Each signature is saved as a PNG image that also records who signed, when, and with "
    "which app.</p>"
    "<p>By default, signatures are stored in the 'signatures' subfolder of the project. You can change the folder "
    "and the file name below.</p>"
)


class SignatureWidgetWrapper(QgsEditorWidgetWrapper):
    """Editor widget in the attribute form: draw a signature or pick an image, shown with the time of signing."""

    def __init__(self, layer, field_idx, editor, parent):
        super().__init__(layer, field_idx, editor, parent)
        self._frame = None
        self._value = None
        self._editable = True

    def createWidget(self, parent):
        return QFrame(parent)

    def initWidget(self, editor):
        self._frame = editor
        layout = QVBoxLayout(editor)
        # no margin on the right so the buttons line up with the buttons of the other widgets, a small one on the
        # left so the text lines up with the text of the other widgets
        layout.setContentsMargins(4, 4, 0, 4)

        # not signed
        self._empty = QWidget(editor)
        row = QHBoxLayout(self._empty)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel("Not signed", self._empty))
        row.addStretch()
        sign = QPushButton("Sign…", self._empty)
        sign.setToolTip("Draw a signature")
        sign.clicked.connect(self._draw_signature)
        row.addWidget(sign)
        from_file = QPushButton("From file…", self._empty)
        from_file.setToolTip("Use an existing image as the signature. A copy is saved to the project folder.")
        from_file.clicked.connect(self._pick_file)
        row.addWidget(from_file)
        self._action_buttons = [sign, from_file]
        layout.addWidget(self._empty)

        # signed
        self._filled = QWidget(editor)
        column = QVBoxLayout(self._filled)
        column.setContentsMargins(0, 0, 0, 0)
        self._preview = SignaturePreview(self._filled)
        column.addWidget(self._preview)
        bottom = QHBoxLayout()
        details = QVBoxLayout()
        details.setSpacing(0)
        self._status_label = self._muted_label()
        self._file_label = self._muted_label()
        details.addWidget(self._status_label)
        details.addWidget(self._file_label)
        bottom.addLayout(details)
        self._clear_button = QPushButton("Clear", self._filled)
        self._clear_button.setToolTip(
            "Remove the signature from this field. The image file stays in the project folder."
        )
        self._clear_button.clicked.connect(self._clear)
        self._clear_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._clear_button.setFixedWidth(self._clear_button.fontMetrics().horizontalAdvance("Clear") + 24)
        bottom.addWidget(self._clear_button, 0, Qt.AlignmentFlag.AlignBottom)
        column.addLayout(bottom)
        layout.addWidget(self._filled)

        self._refresh_state()

    def _muted_label(self):
        label = QLabel(self._filled)
        # the value comes from the (synced) data: never interpret it as rich text
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setStyleSheet(MUTED_STYLE)
        # long paths must not make the form wider
        label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        return label

    def updateConstraintWidgetStatus(self):
        """
        Intentionally does nothing. QGIS marks a failed constraint (not null, unique, expression...) by setting a
        background color on the whole editor widget, which cascades to all the children and leaves the widget
        entirely orange or red. The form still shows its own indicator next to the widget.
        """

    @staticmethod
    def _full_path(value):
        if not value:
            return None
        if os.path.isabs(value):
            return value
        return os.path.join(QgsProject.instance().homePath(), value)

    def _refresh_state(self):
        filled = bool(self._value)
        self._empty.setVisible(not filled)
        self._filled.setVisible(filled)
        for button in self._action_buttons + [self._clear_button]:
            button.setVisible(self._editable)

        if not filled:
            self._preview.set_path(None)
            return
        full_path = self._full_path(self._value)
        if not self._preview.set_path(full_path):
            self._status_label.setText("Image file not found")
        elif self._preview.created().isValid():
            created = QLocale().toString(self._preview.created(), QLocale.FormatType.ShortFormat)
            self._status_label.setText(f"Signed {created}")
        else:
            # e.g. images from elsewhere without the "Creation Time" text chunk
            self._status_label.setText("Signed")
        self._file_label.setText(f"File: {self._value}")
        # tooltips guess the text format like labels do, escaping keeps the path plain text
        self._file_label.setToolTip(html.escape(full_path))

    def _set_value(self, value):
        self._value = value or None
        self._refresh_state()
        self.emitValueChanged()

    def _clear(self):
        # only the field is emptied, the image file is left alone
        self._set_value(None)

    def _project_saved(self):
        """Signatures are stored in the project folder, which only exists once the project is saved."""
        if QgsProject.instance().homePath():
            return True
        QMessageBox.warning(
            self._frame.window(), TITLE, "Save the QGIS project first. Signatures are stored in the project folder."
        )
        return False

    def _expression_context(self):
        """Context for the path expressions: global, project and layer variables and the feature being edited."""
        context = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(self.layer()))
        context.setFeature(self.formFeature())
        return context

    def _new_path(self):
        """Evaluates where the new signature goes (relative path), shows the problem and returns None if it can not."""
        relative, error = signature_path(self.config(), self._expression_context(), QgsProject.instance().homePath())
        if error:
            QgsMessageLog.logMessage(f"Signature path: {error}", "Mergin", Qgis.MessageLevel.Warning)
            QMessageBox.warning(
                self._frame.window(),
                TITLE,
                f"The signature can not be stored: {error}\n\nCheck the widget configuration of the field.",
            )
        return relative

    def _draw_signature(self):
        # the path is checked before drawing too, so a wrong configuration does not throw the drawing away
        if not self._project_saved() or not self._new_path():
            return
        dialog = SignatureDialog(self._frame.window())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._store_image(dialog.image(), METHOD_DRAWN)

    def _pick_file(self):
        if not self._project_saved() or not self._new_path():
            return
        path, _ = QFileDialog.getOpenFileName(
            self._frame.window(),
            "Select signature image",
            QgsProject.instance().homePath(),
            "Images (*.png *.jpg *.jpeg *.svg)",
        )
        if not path:
            return
        image, error = load_picked_image(path)
        if image is None:
            QgsMessageLog.logMessage(f"Cannot use the image {path}: {error}", "Mergin", Qgis.MessageLevel.Warning)
            QMessageBox.warning(self._frame.window(), TITLE, error)
            return
        self._store_image(image, METHOD_FILE)

    def _store_image(self, image, method):
        """
        Saves the image to the project folder as a new signature file and sets it as the value. The signature time is
        the current time, no matter whether the image was drawn or picked, the original file is left untouched.
        """
        home = QgsProject.instance().homePath()
        now = datetime.now().astimezone()
        relative = self._new_path()  # evaluated again: the expressions may use the current time or attributes
        if not relative:
            return
        target = os.path.join(home, *relative.split("/"))
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
        except OSError as e:
            QgsMessageLog.logMessage(
                f"Failed to create the signature folder: {e}", "Mergin", Qgis.MessageLevel.Critical
            )
            QMessageBox.warning(self._frame.window(), TITLE, f"The signature folder could not be created: {e}")
            return
        filename = get_unique_filename(target)  # never overwrite an existing file
        for key, value in signature_metadata(now, method, self._user_variable("mm_user_email")).items():
            image.setText(key, value)
        if not image.save(filename, "PNG", PNG_QUALITY):
            QgsMessageLog.logMessage(f"Failed to save signature to {filename}", "Mergin", Qgis.MessageLevel.Critical)
            QMessageBox.warning(
                self._frame.window(),
                TITLE,
                f"The signature could not be saved to {filename}. Check that the project folder is writable.",
            )
            return
        self._set_value(os.path.relpath(filename, home).replace(os.sep, "/"))

    @staticmethod
    def _user_variable(name):
        """Value of a global variable set by the plugin for the logged in Mergin Maps user, empty if not available."""
        value = QgsExpressionContextUtils.globalScope().variable(name)
        return str(value).strip() if value else ""

    def valid(self):
        return self._frame is not None

    def value(self):
        return self._value

    def setValue(self, value):
        if self._frame is not None:
            self._value = value if isinstance(value, str) and value else None
            self._refresh_state()

    def setEnabled(self, enabled):
        self._editable = enabled
        if self._frame is not None:
            self._refresh_state()

    def showIndeterminateState(self):
        if self._frame is not None:
            self._value = None
            self._refresh_state()


def signature_metadata(created, method, author=""):
    """
    Text chunks stored in the PNG: when the signature was created, how (drawn or picked from a file) and by whom
    (if the user is known). "Creation Time", "Software" and "Author" are keywords predefined by the PNG spec.
    """
    metadata = {
        "Creation Time": created.isoformat(timespec="seconds"),
        "Software": "Mergin Maps QGIS plugin",
        "Signature method": method,
    }
    if author:
        metadata["Author"] = author
    return metadata


def load_picked_image(path):
    """
    Reads an image picked as a signature, returns (image, None) or (None, error message for the user). Too large
    images are refused before being decoded, large ones are scaled down to the size of drawn signatures. The pixels
    are copied to a new image, so none of the original's metadata (e.g. its own creation time) is carried over.
    """
    reader = QImageReader(path)
    reader.setAutoTransform(True)  # apply the EXIF orientation of photos
    size = reader.size()
    if size.isValid():
        if size.width() * size.height() > MAX_PICKED_PIXELS:
            return None, "The selected image is too large."
        if size.width() > MAX_EXPORT_WIDTH or size.height() > MAX_EXPORT_HEIGHT:
            reader.setScaledSize(size.scaled(MAX_EXPORT_WIDTH, MAX_EXPORT_HEIGHT, Qt.AspectRatioMode.KeepAspectRatio))
    source = reader.read()
    if source.isNull():
        return None, "The selected file could not be read as an image."
    image = QImage(source.size(), QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.drawImage(0, 0, source)
    painter.end()
    return image, None


class SignatureConfigWidget(QgsEditorConfigWidget):
    """
    Widget configuration in the layer properties -> Attributes Form: where new signatures are stored and how they are
    named. The common choices are offered in drop-downs, only "custom" ones show an expression. The config always
    stores both expressions, plus the choices, which only this widget reads (see signature_paths.py).
    """

    def __init__(self, layer, field_idx, parent):
        super().__init__(layer, field_idx, parent)
        layout = QVBoxLayout(self)
        # the layout's default margins would indent the content from the widget type combo box above it
        layout.setContentsMargins(0, 0, 0, 0)

        description = QLabel(CONFIG_DESCRIPTION, self)
        description.setTextFormat(Qt.TextFormat.RichText)
        description.setWordWrap(True)
        layout.addWidget(description)
        layout.addSpacing(4)

        # a grid, not a QFormLayout: that one reserves too much height for the word-wrapped note
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setColumnStretch(1, 1)

        self._folder_choice = QComboBox(self)
        self._folder_choice.addItem("'signatures' subfolder", FOLDER_SIGNATURES)
        self._folder_choice.addItem("Project folder", FOLDER_ROOT)
        self._folder_choice.addItem("Custom subfolder", FOLDER_CUSTOM)
        grid.addWidget(QLabel("Store signatures in", self), 0, 0)
        grid.addWidget(self._folder_choice, 0, 1)
        self._folder = self._expression_edit(layer, "Subfolder of the project folder, use / for nested subfolders")
        grid.addWidget(self._folder, 1, 1)

        self._name_choice = QComboBox(self)
        self._name_choice.addItem("Default name (signature_<username>_<date>_<time>)", NAME_DEFAULT)
        self._name_choice.addItem("Custom name", NAME_CUSTOM)
        grid.addWidget(QLabel("File name", self), 2, 0)
        grid.addWidget(self._name_choice, 2, 1)
        self._filename = self._expression_edit(
            layer, "File name without the extension, / and \\ are replaced by _"
        )
        grid.addWidget(self._filename, 3, 1)
        self._unique_note = self._note(UNIQUE_NAMES_NOTE.format(url=MerginHelp().howto_unique_photo_names()))
        grid.addWidget(self._unique_note, 4, 1)

        # the resulting path, as a row of its own so it is noticed: the answer to "where do signatures go?"
        grid.setRowMinimumHeight(5, 4)
        preview_label = QLabel("Example path", self)
        preview_label.setToolTip("Where a signature of the first feature of the layer would be saved now")
        grid.addWidget(preview_label, 6, 0)
        self._preview = QLabel(self)
        self._preview.setTextFormat(Qt.TextFormat.PlainText)
        self._preview.setWordWrap(True)
        self._preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._preview.setToolTip(preview_label.toolTip())
        grid.addWidget(self._preview, 6, 1)

        docs_url = MerginHelp().howto_signature_widget()
        docs = QLabel(f'<a href="{docs_url}">Learn more about the Signature widget</a>', self)
        docs.setTextFormat(Qt.TextFormat.RichText)
        docs.setOpenExternalLinks(True)
        grid.setRowMinimumHeight(7, 4)
        grid.addWidget(docs, 8, 0, 1, 2)  # both columns: starts at the left edge, like the labels
        layout.addLayout(grid)

        layout.addStretch()
        layout.addWidget(MerginWidgetNotice(parent=self))

        self._folder_choice.currentIndexChanged.connect(self._on_choice_changed)
        self._name_choice.currentIndexChanged.connect(self._on_choice_changed)
        self.setConfig({})

    def _note(self, html):
        """
        Rich text with an info icon on its left, in the color of the text and the size of normal text. A secondary note,
        but one that matters, so in a grey with more contrast than the other muted texts.
        """
        color = "#a8a8a8" if is_dark_theme() else "#666666"
        note = QWidget(self)
        row = QHBoxLayout(note)
        row.setContentsMargins(0, 0, 0, 0)
        text = QLabel(html, note)
        text.setTextFormat(Qt.TextFormat.RichText)
        text.setOpenExternalLinks(True)
        text.setWordWrap(True)
        text.setStyleSheet(f"color: {color}; font-size: 12px;")
        icon = QLabel(note)
        # sized to normal text, not to the small note text, so it is easy to notice
        size = self.fontMetrics().height()
        icon.setPixmap(tinted_pixmap(icon_path("info-triangle-filled.svg"), size, color, self.devicePixelRatioF()))
        row.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(text, 1)
        return note

    def _expression_edit(self, layer, tooltip):
        edit = QgsExpressionLineEdit(self)
        edit.setLayer(layer)
        edit.setToolTip(tooltip)
        edit.expressionChanged.connect(self._on_changed)
        return edit

    @staticmethod
    def _set_expression(edit, expression):
        """
        Sets the expression and shows its start: after setting the text, a line edit has the cursor at the end and
        shows the end of a long expression, until something else makes it scroll back to the start.
        """
        edit.setExpression(expression)
        SignatureConfigWidget._show_start(edit)

    @staticmethod
    def _show_start(edit):
        line_edit = edit.findChild(QLineEdit)
        if line_edit is not None:
            line_edit.setCursorPosition(0)

    def _on_choice_changed(self):
        # a custom expression starts from what the previous choice did, so nothing changes until it is edited.
        # The custom text is kept while switching back and forth.
        if self._folder_choice.currentData() == FOLDER_CUSTOM and not self._folder.expression().strip():
            self._set_expression(self._folder, DEFAULT_FOLDER_EXPRESSION)
        if self._name_choice.currentData() == NAME_CUSTOM and not self._filename.expression().strip():
            self._set_expression(self._filename, DEFAULT_FILENAME_EXPRESSION)
        self._update_visibility()
        self._on_changed()

    def _update_visibility(self):
        folder_custom = self._folder_choice.currentData() == FOLDER_CUSTOM
        name_custom = self._name_choice.currentData() == NAME_CUSTOM
        for edit, visible in ((self._folder, folder_custom), (self._filename, name_custom)):
            appearing = visible and not edit.isVisibleTo(self)
            edit.setVisible(visible)
            if appearing:  # show the start of the expression, not where the cursor was left
                self._show_start(edit)
        self._unique_note.setVisible(name_custom)

    def _on_changed(self):
        self._update_preview()
        self.changed.emit()

    def _preview_feature(self):
        """The first feature of the layer, None when the layer has none."""
        layer = self.layer()
        return next(layer.getFeatures(QgsFeatureRequest().setLimit(1)), None) if layer else None

    def _uses_fields(self):
        config = self.config()
        return any(QgsExpression(config[key]).referencedColumns() for key in (FOLDER_KEY, FILENAME_KEY))

    def _update_preview(self):
        feature = self._preview_feature()
        if feature is None and self._uses_fields():
            # field values are not known without a feature, an error about them would only be confusing
            self._show_preview("Add a feature to the layer to see where its signature would be saved.", MUTED_STYLE)
            return
        context = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(self.layer()))
        if feature is not None:
            context.setFeature(feature)
        # an unsaved project has no folder yet, a stand-in still lets the preview check the rest of the path
        home = QgsProject.instance().homePath() or os.path.join(os.path.abspath(os.sep), "project")
        relative, error = signature_path(self.config(), context, home)
        if error:
            self._show_preview(error, "color: #c0392b;")
        else:
            self._show_preview(relative, "", example=True)

    def _show_preview(self, text, style, example=False):
        self._preview.setText(text)
        self._preview.setStyleSheet(style)
        font = self.font()
        font.setItalic(example)  # an example, not a fixed value: it changes with the feature, user and time
        self._preview.setFont(font)

    def config(self):
        folder_choice = self._folder_choice.currentData()
        name_choice = self._name_choice.currentData()
        # the expressions are always stored, resolved from the choice: they are all the mobile app reads
        folder = {
            FOLDER_SIGNATURES: DEFAULT_FOLDER_EXPRESSION,
            FOLDER_ROOT: ROOT_FOLDER_EXPRESSION,
        }.get(folder_choice, self._folder.expression().strip() or DEFAULT_FOLDER_EXPRESSION)
        if name_choice == NAME_CUSTOM:
            filename = self._filename.expression().strip() or DEFAULT_FILENAME_EXPRESSION
        else:
            filename = DEFAULT_FILENAME_EXPRESSION
        return {
            FOLDER_KEY: folder,
            FILENAME_KEY: filename,
            FOLDER_MODE_KEY: folder_choice,
            FILENAME_MODE_KEY: name_choice,
        }

    def setConfig(self, config):
        folder, filename = config_expressions(config)
        folder_choice = folder_mode(config)
        name_choice = filename_mode(config)

        for widget in (self._folder_choice, self._name_choice, self._folder, self._filename):
            widget.blockSignals(True)
        self._folder_choice.setCurrentIndex(self._folder_choice.findData(folder_choice))
        self._name_choice.setCurrentIndex(self._name_choice.findData(name_choice))
        self._set_expression(self._folder, folder if folder_choice == FOLDER_CUSTOM else DEFAULT_FOLDER_EXPRESSION)
        self._set_expression(self._filename, filename)
        for widget in (self._folder_choice, self._name_choice, self._folder, self._filename):
            widget.blockSignals(False)
        self._update_visibility()
        self._update_preview()


class SignatureWidgetFactory(QgsEditorWidgetFactory):
    def __init__(self):
        super().__init__("Signature" + NAME_SUFFIX)

    def create(self, layer, field_idx, editor, parent):
        return SignatureWidgetWrapper(layer, field_idx, editor, parent)

    def configWidget(self, layer, field_idx, parent):
        return SignatureConfigWidget(layer, field_idx, parent)

    def supportsField(self, layer, field_idx):
        try:
            return is_text_field(layer.fields().field(field_idx))
        except Exception as e:
            QgsMessageLog.logMessage(
                f"Signature widget supportsField failed: {e!r}", "Mergin", Qgis.MessageLevel.Warning
            )
            return False

    def fieldScore(self, layer, field_idx):
        # 0 means "field not supported" (the widget is greyed out in the UI), 5 is what the default widgets use.
        # Use 1 so that the widget can be selected but is never chosen automatically over the stock ones.
        return 1 if self.supportsField(layer, field_idx) else 0
