# GPLv3 license
# Copyright Lutra Consulting Limited

"""
Where a new signature is stored. The widget config holds two QGIS expressions, both evaluated for the feature being
edited when a signature is saved:

- "folder": the folder relative to the project folder, "/" (or "\\") separates subfolders, empty for the project
  folder itself
- "filename": the file name without the extension; "/" and "\\" are replaced by "_", it can not create folders

A missing or blank key means its default. The expressions are always stored, whatever was chosen in the
configuration widget, so they are all that is needed to store a signature.

The config also stores what was chosen in the drop-downs of the configuration widget ("folder_mode" and
"filename_mode"), only so the widget shows the same choice when opened again. Nothing else reads them: the mobile
app ignores them, and so does storing a signature here. A mode that does not match its expression (e.g. edited by
hand) is ignored and the choice is recognized from the expression instead.

The mobile app reads the same config, so the rules here are shared with it: keep them in sync.
"""

import os

from qgis.core import NULL, QgsExpression

FOLDER_KEY = "folder"
FILENAME_KEY = "filename"
FOLDER_MODE_KEY = "folder_mode"
FILENAME_MODE_KEY = "filename_mode"
FOLDER_SIGNATURES, FOLDER_ROOT, FOLDER_CUSTOM = "signatures", "root", "custom"
NAME_DEFAULT, NAME_CUSTOM = "default", "custom"
DEFAULT_FOLDER_EXPRESSION = "'signatures'"
ROOT_FOLDER_EXPRESSION = "''"
# signature_<username>_<datetime>, without the username part when it is not known
DEFAULT_FILENAME_EXPRESSION = (
    "'signature_' || if(coalesce(@mm_username, '') = '', '', @mm_username || '_') "
    "|| format_date(now(), 'yyyyMMdd_hhmmss')"
)
EXTENSION = ".png"

# not allowed in file and folder names on at least one of the platforms the projects are used on
INVALID_CHARACTERS = set('<>:"|?*') | {chr(c) for c in range(32)}
RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL"} | {f"{p}{i}" for p in ("COM", "LPT") for i in range(1, 10)}
MAX_NAME_BYTES = 255


def config_expressions(config):
    """The folder and file name expressions of a widget config, the defaults for missing or empty ones."""
    config = config or {}
    folder = (config.get(FOLDER_KEY) or "").strip() or DEFAULT_FOLDER_EXPRESSION
    filename = (config.get(FILENAME_KEY) or "").strip() or DEFAULT_FILENAME_EXPRESSION
    return folder, filename


def is_default_folder(expression):
    return expression.strip() == DEFAULT_FOLDER_EXPRESSION


def is_root_folder(expression):
    return expression.strip() == ROOT_FOLDER_EXPRESSION


def is_default_filename(expression):
    return " ".join(expression.split()) == " ".join(DEFAULT_FILENAME_EXPRESSION.split())


def folder_mode(config):
    """The configuration widget's folder choice: the stored one if it matches the expression, else recognized."""
    folder, _ = config_expressions(config)
    mode = (config or {}).get(FOLDER_MODE_KEY)
    if mode == FOLDER_CUSTOM:
        return FOLDER_CUSTOM  # a custom expression may well be the same as a predefined one
    if is_default_folder(folder):
        return FOLDER_SIGNATURES
    if is_root_folder(folder):
        return FOLDER_ROOT
    return FOLDER_CUSTOM


def filename_mode(config):
    """The configuration widget's file name choice: the stored one if it matches the expression, else recognized."""
    _, filename = config_expressions(config)
    if (config or {}).get(FILENAME_MODE_KEY) == NAME_CUSTOM:
        return NAME_CUSTOM
    return NAME_DEFAULT if is_default_filename(filename) else NAME_CUSTOM


def _evaluate(expression_text, context, what, example):
    """Evaluates an expression to a stripped string, returns (text, None) or (None, error). NULL is an error."""
    # QGIS decides what is valid, its message is shown as is. Text without quotes is a common mistake, so a general
    # tip follows, without guessing whether it is the cause.
    tip = f"Fixed text must be in single quotes, e.g. {example}."
    expression = QgsExpression(expression_text)
    if expression.hasParserError():
        return None, f"The {what} expression is not valid: {expression.parserErrorString().strip()}. {tip}"
    expression.prepare(context)
    value = expression.evaluate(context)
    if expression.hasEvalError():
        return None, f"The {what} expression failed: {expression.evalErrorString().strip()}. {tip}"
    if value is None or value == NULL:
        return None, f"The {what} expression returned NULL. {tip}"
    return str(value).strip(), None


def name_error(name, what):
    """Why a single file or folder name can not be used, None if it can."""
    if not name:
        return f"The {what} is empty."
    invalid = sorted({c for c in name if c in INVALID_CHARACTERS})
    if invalid:
        shown = " ".join(repr(c) if c.isprintable() else f"\\x{ord(c):02x}" for c in invalid)
        return f"The {what} '{name}' contains characters that are not allowed: {shown}"
    if name in (".", ".."):
        return f"The {what} '{name}' is not allowed."
    if name.endswith((".", " ")):
        return f"The {what} '{name}' must not end with a dot or a space."
    if name.split(".")[0].upper() in RESERVED_NAMES:
        return f"The {what} '{name}' is a name reserved by Windows."
    if len(name.encode("utf-8")) > MAX_NAME_BYTES:
        return f"The {what} '{name[:40]}…' is too long."
    return None


def folder_parts(folder):
    """
    Splits an evaluated folder into its names, returns (parts, None) or (None, error). No parts (an empty folder)
    means the project folder itself.
    """
    if folder.startswith(("/", "\\")):
        return None, f"The folder '{folder}' must be relative to the project folder."
    parts = [part.strip() for part in folder.replace("\\", "/").split("/")]
    parts = [part for part in parts if part not in ("", ".")]
    for part in parts:
        error = name_error(part, "folder name")
        if error:
            return None, error
    return parts, None


def file_name(filename):
    """Turns an evaluated file name into the name of the PNG file, returns (name, None) or (None, error)."""
    name = filename.replace("/", "_").replace("\\", "_").strip()
    if not name.lower().endswith(EXTENSION):
        name += EXTENSION
    error = name_error(name[: -len(EXTENSION)].strip(), "file name") or name_error(name, "file name")
    return (None, error) if error else (name, None)


def is_within(path, folder):
    """Whether path is inside folder, symbolic links resolved."""
    path, folder = os.path.realpath(path), os.path.realpath(folder)
    try:
        return os.path.commonpath([path, folder]) == folder and path != folder
    except ValueError:  # e.g. different drives on Windows
        return False


def signature_path(config, context, home_path):
    """
    Evaluates the widget config for a new signature. Returns (path relative to the project folder with "/" as the
    separator, None) or (None, error message for the user). The path is not made unique here.
    """
    if not home_path:
        return None, "The project is not saved."
    folder_expression, filename_expression = config_expressions(config)

    folder, error = _evaluate(folder_expression, context, "folder", DEFAULT_FOLDER_EXPRESSION)
    if error:
        return None, error
    parts, error = folder_parts(folder)
    if error:
        return None, error

    filename, error = _evaluate(filename_expression, context, "file name", "'signature'")
    if error:
        return None, error
    name, error = file_name(filename)
    if error:
        return None, error

    relative = "/".join(parts + [name])
    if not is_within(os.path.join(home_path, *parts, name), home_path):
        return None, f"The path '{relative}' is not inside the project folder."
    return relative, None
