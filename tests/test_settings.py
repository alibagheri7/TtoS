"""Settings recovery, compatibility, and failure reporting."""

import json
from functools import partial
from pathlib import Path

import pytest

from ttos.ingestion.pdf_parser import DEFAULT_MARGINS
from ttos.settings import AppSettings, CPUSettings, SettingsStore


@pytest.mark.parametrize("contents", ["{", "null", "[]", "false"])
def test_corrupt_settings_are_reported_without_rewriting(tmp_path, caplog, contents):
    store = SettingsStore(tmp_path / "prefs.json")
    store.path.write_text(contents)
    assert store.load() == AppSettings()
    assert store.warning
    assert str(store.path) in caplog.text
    assert store.path.read_text() == contents


def test_invalid_fields_do_not_discard_other_preferences(tmp_path):
    store = SettingsStore(tmp_path / "prefs.json")
    store.path.write_text(
        json.dumps(
            {
                "cpu": {"priority": "Low", "max_threads": "bad"},
                "export": {
                    "per_page": "false",
                    "auto_hf": True,
                    "output_dir_manual": 42,
                    "use_manual_output_dir": True,
                },
                "compute": {"device": "gpu"},
                "crop_global": [0.1, 0.2],
                "crop": {
                    "paper": {
                        "global": [0.8, 0.9, 0, 0],
                        "per_page": {"bad": [], "0": [0.03, 0.04], "2": [0.04, 0.05, 0.06, 0.07]},
                    }
                },
                "selections": {
                    "book": {"parts": [None, {"raw_text": 2, "pages": [True, 0, 2, 2, 4]}]}
                },
                "epub_chunking": {
                    "hash": {
                        "file_hash": "hash",
                        "chapter_overrides": 12,
                        "target_words_per_chunk": 10**20,
                        "words_per_minute": 160,
                    }
                },
            }
        )
    )
    settings = store.load()
    assert settings.cpu == CPUSettings(priority="Low")
    assert not settings.export.per_page
    assert settings.export.auto_hf
    assert not settings.export.use_manual_output_dir
    assert settings.device == "GPU"
    assert settings.crop_global == settings.crops["paper"].margins == (0.1, 0.2, 0, 0)
    assert settings.crops["paper"].per_page == {0: (0.03, 0.04, 0, 0), 2: (0.04, 0.05, 0.06, 0.07)}
    assert settings.selections["book"][1] == {"raw_text": "2,4", "pages": [2, 4]}
    assert settings.epub_chunking["hash"].chapter_overrides == {}
    assert settings.epub_chunking["hash"].target_words_per_chunk is None
    assert settings.epub_chunking["hash"].words_per_minute == 160
    settings.export.set_folder(str(tmp_path))
    store.save(settings)
    assert store.load() == settings


def test_bad_containers_and_margins_use_defaults():
    result = AppSettings.from_dict(
        {
            "crop_global": [float("nan"), 0],
            "cpu": [],
            "export": False,
            "crop": "broken",
            "compute": 12,
            "epub_chunking": [True],
        }
    )
    assert result.crop_global == DEFAULT_MARGINS
    assert result == AppSettings()


def test_write_failure_preserves_previous_file(tmp_path, monkeypatch):
    store = SettingsStore(tmp_path / "prefs.json")
    store.save(AppSettings())
    before = store.path.read_bytes()

    def deny(*args):
        raise PermissionError("read only")

    monkeypatch.setattr(Path, "replace", deny)
    with pytest.raises(PermissionError):
        store.save(AppSettings(device="GPU"))
    assert store.path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [store.path]


def test_save_error_reaches_window_and_log(qt_app, tmp_path, monkeypatch):
    from ttos.ui import app

    store = SettingsStore(tmp_path / "settings.json")
    window = app.MainWindow(store)

    def deny(settings):
        raise OSError("out of space")

    monkeypatch.setattr(store, "save", deny)
    monkeypatch.setattr(app, "log_error_to_file", partial(app.log_error_to_file, app_root=tmp_path))
    try:
        window.per_page_check.setChecked(True)
        assert "out of space" in window.statusBar().currentMessage()
        log = next(tmp_path.glob("TtoS_error_*.log")).read_text(encoding="utf-8")
        assert str(store.path) in log
        assert "OSError: out of space" in log
    finally:
        window.close()
        window.deleteLater()
