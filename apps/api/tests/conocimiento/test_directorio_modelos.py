"""Where the local embedding model is kept: never the OS temp folder, which gets cleaned."""

import os
import tempfile
from pathlib import Path

import pytest

from horalista.conocimiento.embeddings import directorio_modelos


def test_explicit_cache_path_wins(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("FASTEMBED_CACHE_PATH", str(tmp_path))  # Docker image and CI set it

    assert directorio_modelos() == tmp_path


def test_default_is_a_per_user_folder_not_the_temp_dir(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FASTEMBED_CACHE_PATH", raising=False)

    ruta = directorio_modelos()

    assert ruta.parts[-2:] == ("horalista", "models")
    assert not ruta.is_relative_to(tempfile.gettempdir())


@pytest.mark.skipif(os.name != "nt", reason="Windows layout")
def test_windows_uses_local_app_data(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("FASTEMBED_CACHE_PATH", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    assert directorio_modelos() == tmp_path / "horalista" / "models"


@pytest.mark.skipif(os.name == "nt", reason="Linux/macOS layout")
def test_unix_follows_xdg_cache_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("FASTEMBED_CACHE_PATH", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))

    assert directorio_modelos() == tmp_path / "horalista" / "models"
