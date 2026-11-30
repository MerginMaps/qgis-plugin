# -*- coding: utf-8 -*-

# GPLv3 license
# Copyright Lutra Consulting Limited

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from qgis.core import QgsProject, QgsRasterLayer, QgsVectorLayer

from Mergin import utils_auth
from Mergin.utils_auth import AuthSync

# Port 9 (discard) refuses connections, so providers fail fast without network access.
WFS_URI = "authcfg=wfsat01 typename='ns:layer' url='http://127.0.0.1:9/wfs' version='auto'"
WMS_URI = "authcfg=wmsat01&crs=EPSG:4326&format=image/png&layers=layer&styles=&url=http://127.0.0.1:9/wms"
OAPIF_URI = "authcfg=oapifa1 typename='layer' url='http://127.0.0.1:9/ogcapi'"
NO_AUTH_WFS_URI = "typename='ns:layer' url='http://127.0.0.1:9/wfs' version='auto'"


@pytest.fixture
def auth_project(mergin_project_dir: Path):
    """Current QGIS project in a Mergin Maps project folder, cleaned up afterwards."""
    proj = QgsProject.instance()
    proj.setFileName(str(mergin_project_dir / "survey.qgz"))
    yield proj
    proj.clear()


def add_layer(proj: QgsProject, layer) -> None:
    # Layers with an unreachable source are invalid but they keep their source and must still be detected.
    proj.addMapLayer(layer)
    assert layer.id() in proj.mapLayers()


def test_get_layers_auth_ids_wfs(auth_project: QgsProject):
    add_layer(auth_project, QgsVectorLayer(WFS_URI, "wfs", "WFS"))
    assert AuthSync().get_layers_auth_ids() == ["wfsat01"]


def test_get_layers_auth_ids_mixed_providers(auth_project: QgsProject):
    add_layer(auth_project, QgsVectorLayer(WFS_URI, "wfs", "WFS"))
    add_layer(auth_project, QgsRasterLayer(WMS_URI, "wms", "wms"))
    add_layer(auth_project, QgsVectorLayer(OAPIF_URI, "oapif", "OAPIF"))
    add_layer(auth_project, QgsVectorLayer(NO_AUTH_WFS_URI, "wfs no auth", "WFS"))
    add_layer(auth_project, QgsVectorLayer("Point", "memory", "memory"))
    assert sorted(AuthSync().get_layers_auth_ids()) == ["oapifa1", "wfsat01", "wmsat01"]


def patch_auth_manager(monkeypatch, auth_manager):
    monkeypatch.setattr(utils_auth, "QgsApplication", SimpleNamespace(authManager=lambda: auth_manager))


def test_get_mergin_auth_cfg_reports_unavailable_auth_manager(monkeypatch):
    monkeypatch.setattr(utils_auth, "get_authcfg", lambda: "auth-id")
    patch_auth_manager(monkeypatch, None)

    with pytest.raises(
        utils_auth.MissingAuthConfigError,
        match="QGIS authentication manager is not available",
    ):
        utils_auth.get_mergin_auth_cfg()


def test_get_mergin_auth_cfg_reports_disabled_auth_manager(monkeypatch):
    monkeypatch.setattr(utils_auth, "get_authcfg", lambda: "auth-id")
    auth_manager = MagicMock()
    auth_manager.isDisabled.return_value = True
    patch_auth_manager(monkeypatch, auth_manager)

    with pytest.raises(
        utils_auth.MissingAuthConfigError,
        match="QGIS authentication manager is not available",
    ):
        utils_auth.get_mergin_auth_cfg()


def test_get_mergin_auth_cfg_returns_empty_config_before_first_login(monkeypatch):
    monkeypatch.setattr(utils_auth, "get_authcfg", lambda: None)
    auth_manager = MagicMock()
    auth_manager.isDisabled.return_value = False
    patch_auth_manager(monkeypatch, auth_manager)

    cfg = utils_auth.get_mergin_auth_cfg()

    assert not cfg.id()
    auth_manager.loadAuthenticationConfig.assert_not_called()


def test_get_mergin_auth_cfg_reports_missing_stored_config(monkeypatch):
    monkeypatch.setattr(utils_auth, "get_authcfg", lambda: "auth-id")
    auth_manager = MagicMock()
    auth_manager.isDisabled.return_value = False
    auth_manager.loadAuthenticationConfig.return_value = False
    patch_auth_manager(monkeypatch, auth_manager)

    with pytest.raises(
        utils_auth.MissingAuthConfigError,
        match="credentials could not be saved",
    ):
        utils_auth.get_mergin_auth_cfg()


def test_store_mergin_authcfg_id_does_not_persist_failed_store(monkeypatch):
    auth_manager = MagicMock()
    auth_manager.isDisabled.return_value = False
    cfg = MagicMock()
    cfg.id.return_value = ""
    auth_manager.storeAuthenticationConfig.return_value = (False, cfg)
    patch_auth_manager(monkeypatch, auth_manager)

    settings = MagicMock()
    monkeypatch.setattr(utils_auth, "QSettings", lambda: settings)

    with pytest.raises(utils_auth.MissingAuthConfigError):
        utils_auth.store_mergin_authcfg_id(cfg)

    settings.setValue.assert_not_called()


def test_store_mergin_authcfg_id_persists_successful_update(monkeypatch):
    auth_manager = MagicMock()
    auth_manager.isDisabled.return_value = False
    auth_manager.updateAuthenticationConfig.return_value = True
    cfg = MagicMock()
    cfg.id.return_value = "auth-id"
    patch_auth_manager(monkeypatch, auth_manager)

    settings = MagicMock()
    monkeypatch.setattr(utils_auth, "QSettings", lambda: settings)

    utils_auth.store_mergin_authcfg_id(cfg)

    auth_manager.updateAuthenticationConfig.assert_called_once_with(cfg)
    settings.setValue.assert_called_once_with("Mergin/authcfg", "auth-id")
