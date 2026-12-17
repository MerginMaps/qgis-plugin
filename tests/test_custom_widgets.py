# -*- coding: utf-8 -*-

# GPLv3 license
# Copyright Lutra Consulting Limited

import os

import pytest
from qgis.core import QgsExpressionContext, QgsExpressionContextScope
from qgis.PyQt.QtGui import QColor, QImage

from Mergin.custom_widgets.signature.signature_paths import signature_path
from Mergin.custom_widgets.signature.signature_widget import load_picked_image


def _context(**variables):
    scope = QgsExpressionContextScope()
    for name, value in variables.items():
        scope.setVariable(name, value)
    context = QgsExpressionContext()
    context.appendScope(scope)
    return context


def test_signature_path_defaults(tmp_path):
    relative, error = signature_path({}, _context(mm_username="jane"), str(tmp_path))
    assert error is None
    assert relative.startswith("signatures/signature_jane_") and relative.endswith(".png")

    # no double underscore without a user name
    relative, error = signature_path({}, _context(), str(tmp_path))
    assert relative.startswith("signatures/signature_2")


def test_signature_path_custom_expressions(tmp_path):
    # "/" makes subfolders in the folder, but is replaced in the file name; the modes are for the UI only
    config = {"folder": "'signatures/' || @site", "filename": "@site || '/a'", "folder_mode": "root"}
    assert signature_path(config, _context(site="north"), str(tmp_path)) == ("signatures/north/north_a.png", None)
    assert signature_path({"folder": "''", "filename": "'a'"}, _context(), str(tmp_path)) == ("a.png", None)


@pytest.mark.parametrize(
    "config",
    [
        {"folder": "'..'"},
        {"folder": "'a/../../b'"},
        {"folder": "'/abs'"},
        {"folder": "NULL"},
        {"folder": "'a' ||"},
        {"filename": "'a|b'"},
        {"filename": "'con'"},
        {"filename": "''"},
    ],
)
def test_signature_path_refuses_invalid_paths(tmp_path, config):
    relative, error = signature_path(config, _context(), str(tmp_path))
    assert relative is None and error


def test_signature_path_refuses_links_out_of_project(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    os.symlink(outside, home / "link")
    relative, error = signature_path({"folder": "'link'"}, _context(), str(home))
    assert relative is None and error


def test_load_picked_image_drops_original_metadata(tmp_path):
    path = str(tmp_path / "picked.png")
    source = QImage(40, 20, QImage.Format.Format_RGB32)
    source.fill(QColor("blue"))
    source.setText("Creation Time", "2001-01-01T00:00:00+00:00")
    assert source.save(path, "PNG")

    image, error = load_picked_image(path)
    assert error is None
    assert image.textKeys() == []
