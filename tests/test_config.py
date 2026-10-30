import os
import subprocess
import sys
from pathlib import Path

import pytest

from docify.config import load_configuration


@pytest.fixture(autouse=True)
def isolate_settings(monkeypatch):
    for key in ["MONGODB_URI", "DOCIFY_DATABASE", "DOCIFY_COLLECTION", "PYTHON_DOTENV_DISABLED"]:
        # Register restoration even when the original variable did not exist.
        monkeypatch.setenv(key, "")
        monkeypatch.delenv(key)


def test_loads_dotenv_values_and_preserves_special_characters(tmp_path, monkeypatch):
    monkeypatch.delenv("MONGODB_URI", raising=False)
    monkeypatch.delenv("DOCIFY_DATABASE", raising=False)
    monkeypatch.delenv("DOCIFY_COLLECTION", raising=False)
    uri = "mongodb+srv://sample:p%40ss${literal}@cluster.example.test/?retryWrites=true&w=majority"
    path = tmp_path / ".env"
    path.write_text(f'MONGODB_URI="{uri}"\nDOCIFY_DATABASE=docify_test\nDOCIFY_COLLECTION=students\n')
    assert load_configuration(path)
    assert os.environ["MONGODB_URI"] == uri
    assert os.environ["DOCIFY_DATABASE"] == "docify_test"
    assert os.environ["DOCIFY_COLLECTION"] == "students"


def test_exported_uri_takes_precedence(tmp_path, monkeypatch):
    monkeypatch.setenv("MONGODB_URI", "mongodb://exported.example.test")
    path = tmp_path / ".env"
    path.write_text("MONGODB_URI=mongodb://file.example.test\n")
    load_configuration(path)
    assert os.environ["MONGODB_URI"] == "mongodb://exported.example.test"


def test_missing_file_does_not_change_environment(tmp_path, monkeypatch):
    monkeypatch.delenv("MONGODB_URI", raising=False)
    assert not load_configuration(tmp_path / "missing.env")
    assert "MONGODB_URI" not in os.environ


def test_server_import_loads_cwd_env_without_exposing_credentials(tmp_path):
    path = tmp_path / ".env"
    path.write_text('MONGODB_URI="mongodb+srv://sample:secret@cluster.example.test/"\nDOCIFY_DATABASE=docify_test\n')
    env = os.environ.copy()
    for name in ["MONGODB_URI", "DOCIFY_DATABASE", "DOCIFY_COLLECTION", "PYTHON_DOTENV_DISABLED"]:
        env.pop(name, None)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
    result = subprocess.run([sys.executable, "-c", "import json; from docify.api import health; print(json.dumps(health()))"],
                            cwd=tmp_path, env=env, capture_output=True, text=True, check=True)
    import json
    health = json.loads(result.stdout)
    assert health["mongodb_configured"] is True
    assert health["destination"]["database"] == "docify_test"
    assert "secret" not in result.stdout
    assert "mongodb+srv" not in result.stdout


def test_wrong_variable_name_does_not_enable_import(tmp_path, monkeypatch):
    from docify.api import health
    monkeypatch.setenv("mongoURI", "")
    path = tmp_path / ".env"
    path.write_text('mongoURI="mongodb://wrong-key.example.test"\n')
    load_configuration(path)
    assert health()["mongodb_configured"] is False
