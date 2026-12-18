# -*- coding: utf-8 -*-

# GPLv3 license
# Copyright Lutra Consulting Limited

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from qgis.core import QgsProject, QgsRasterLayer, QgsVectorLayer
from qgis.PyQt.QtWidgets import QDialog

from Mergin import utils_auth
from Mergin.utils_auth import AuthSync

# Port 9 (discard) refuses connections, so providers fail fast without network access.
WFS_URI = "authcfg=wfsat01 typename='ns:layer' url='http://127.0.0.1:9/wfs' version='auto'"
WMS_URI = "authcfg=wmsat01&crs=EPSG:4326&format=image/png&layers=layer&styles=&url=http://127.0.0.1:9/wms"
OAPIF_URI = "authcfg=oapifa1 typename='layer' url='http://127.0.0.1:9/ogcapi'"
NO_AUTH_WFS_URI = "typename='ns:layer' url='http://127.0.0.1:9/wfs' version='auto'"

PLUGIN_ROOT = Path(__file__).parents[1]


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


def run_with_own_auth_db(tmp_path: Path, script: str) -> str:
    """Run `script` in a new QGIS process with its own profile and return its last output line.

    Each run starts with an empty auth database, so tests can drive the real auth manager into states
    (no master password, disabled) that would otherwise leak into the rest of the session.
    """
    prelude = """
from qgis.core import QgsApplication, QgsAuthMethodConfig
from qgis.PyQt.QtCore import QSettings

app = QgsApplication([], False)
QgsApplication.initQgis()
auth_manager = QgsApplication.authManager()
assert not auth_manager.masterPasswordHashInDatabase(), "auth database is not fresh"
assert QSettings().value("Mergin/authcfg") is None, "settings are not fresh"

from Mergin import utils_auth


def disable_auth_manager():
    # QGIS disables the auth system after five failed master password attempts.
    assert auth_manager.setMasterPassword("pw", True)
    auth_manager.clearMasterPassword()
    for _ in range(5):
        auth_manager.setMasterPassword("wrong", True)
    assert auth_manager.isDisabled()
"""
    env = {
        **os.environ,
        # pytest-qgis points these at the session's shared settings folder.
        "QGIS_CUSTOM_CONFIG_PATH": str(tmp_path),
        "QGIS_OPTIONS_PATH": str(tmp_path),
        "QT_QPA_PLATFORM": "offscreen",
        "PYTHONPATH": os.pathsep.join([str(PLUGIN_ROOT), os.environ.get("PYTHONPATH", "")]),
    }
    proc = subprocess.run(
        [sys.executable, "-c", prelude + textwrap.dedent(script)],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip().splitlines()[-1]


def test_store_mergin_authcfg_id_saves_and_updates_config(tmp_path: Path):
    out = run_with_own_auth_db(
        tmp_path,
        """
        assert auth_manager.setMasterPassword("pw", True)
        cfg = QgsAuthMethodConfig()
        cfg.setConfig("username", "first")
        utils_auth.store_mergin_authcfg_id(cfg)
        first_id = QSettings().value("Mergin/authcfg")

        cfg = utils_auth.get_mergin_auth_cfg()
        cfg.setConfig("username", "second")
        utils_auth.store_mergin_authcfg_id(cfg)

        stored = utils_auth.get_mergin_auth_cfg()
        print(bool(first_id), stored.id() == first_id == QSettings().value("Mergin/authcfg"), stored.config("username"))
        """,
    )
    assert out == "True True second"


def test_store_mergin_authcfg_id_without_master_password(tmp_path: Path):
    out = run_with_own_auth_db(
        tmp_path,
        """
        try:
            utils_auth.store_mergin_authcfg_id(QgsAuthMethodConfig())
            print("stored")
        except utils_auth.MissingAuthConfigError as e:
            print(QSettings().value("Mergin/authcfg"), "|", e)
        """,
    )
    assert out.startswith("None | Could not save Mergin Maps credentials")


def test_store_mergin_authcfg_id_with_disabled_auth_manager(tmp_path: Path):
    out = run_with_own_auth_db(
        tmp_path,
        """
        disable_auth_manager()
        try:
            utils_auth.store_mergin_authcfg_id(QgsAuthMethodConfig())
            print("stored")
        except utils_auth.MissingAuthConfigError as e:
            print(QSettings().value("Mergin/authcfg"), "|", e)
        """,
    )
    assert out.startswith("None | Authentication system is DISABLED")


def test_get_mergin_username_password_with_disabled_auth_manager(tmp_path: Path):
    # The configuration dialog reads stored credentials when it opens, so this must not raise.
    out = run_with_own_auth_db(
        tmp_path,
        """
        disable_auth_manager()
        print(utils_auth.get_mergin_username_password())
        """,
    )
    assert out == "('', '')"


def test_configuration_dialog_shows_credential_store_error(monkeypatch):
    from Mergin import configuration_dialog

    monkeypatch.setattr(configuration_dialog, "get_mergin_username_password", lambda: ("user", "secret"))
    dlg = configuration_dialog.ConfigurationDialog()
    dlg.sso_timer.stop()

    def fail_to_store(**kwargs):
        raise utils_auth.MissingAuthConfigError("Authentication system is DISABLED:")

    monkeypatch.setattr(dlg, "test_connection", lambda: True)
    monkeypatch.setattr(configuration_dialog, "set_mergin_settings", lambda **kwargs: None)
    monkeypatch.setattr(configuration_dialog, "set_mergin_auth_password", fail_to_store)

    dlg.accept()

    assert dlg.result() == QDialog.DialogCode.Rejected
    assert "Authentication system is DISABLED" in dlg.ui.test_status.text()


def test_server_connection_reports_sso_credential_store_error(monkeypatch):
    def fail_to_store(*args):
        raise utils_auth.MissingAuthConfigError("Authentication system is DISABLED:")

    monkeypatch.setattr(utils_auth, "url_reachable", lambda url: True)
    monkeypatch.setattr(utils_auth, "validate_mergin_url", lambda url: None)
    monkeypatch.setattr(utils_auth, "validate_sso_login", lambda url, email: False)
    monkeypatch.setattr(utils_auth, "sso_oauth_client_id", lambda url, email: "client-id")
    monkeypatch.setattr(utils_auth, "login_sso", fail_to_store)

    ok, msg = utils_auth.test_server_connection("https://app.merginmaps.com", use_sso=True)

    assert not ok
    assert "Authentication system is DISABLED" in msg
