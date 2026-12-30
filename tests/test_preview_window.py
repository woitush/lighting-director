from unittest.mock import Mock

import pytest

from lightshow.preview_window import PreviewWindow, VisualControls, fit_bounds


DISPLAY = {"primary": True, "name": "main", "work": (0, 0, 1920, 1040)}
TV = {"primary": False, "name": "tv", "work": (-1280, 120, 0, 840)}


def test_restores_window_within_the_saved_monitor_and_clamps_the_size():
    assert fit_bounds((25, 30, 700, 500), [DISPLAY, TV], "tv") == (-1255, 150, 700, 500)
    assert fit_bounds((500, -30, 2000, 500), [DISPLAY, TV], "tv") == (-1280, 120, 1280, 500)


def test_a_disconnected_monitor_uses_the_primary_work_area():
    assert fit_bounds((725, 30, 700, 500), [DISPLAY], "tv") == (30, 30, 700, 500)


def test_detached_tv_recovers_on_the_primary_monitor_even_while_minimized(tmp_path):
    preview = PreviewWindow(tmp_path / "okno.json")
    preview.windows = Mock()
    preview.windows.alive.return_value = True
    preview.windows.normal.return_value = False
    preview.windows.displays.return_value = [DISPLAY]
    preview.mode, preview.hwnd, preview.token = "tv", 100, "ours"
    preview.pinned = True
    preview.saved["tv"] = {"display": "tv", "bounds": [725, 30, 700, 500], "pinned": True}

    preview.windows.recover.return_value = False
    preview._save_bounds()
    assert preview.saved["tv"]["display"] == "tv"
    assert not preview.path.exists()

    preview.windows.recover.return_value = True
    preview._save_bounds()
    preview.windows.alive.assert_called_with(100, "ours")
    preview.windows.recover.assert_called_with(100, (30, 30, 700, 500), DISPLAY)
    assert preview.saved["tv"] == {"display": "main", "bounds": [30, 30, 700, 500], "pinned": True}
    assert preview.path.is_file()


def test_controls_return_a_snapshot_and_auto_only_resets_tv_selection():
    controls = VisualControls()
    before = controls.status()
    assert controls.action("hold")["hold"]
    assert controls.action("next")["step"] == 1
    assert controls.action("black")["black"]
    assert controls.action("auto") == before | {"revision": 4}
    with pytest.raises(ValueError):
        controls.action("blackout-on-lamps")
    assert controls.status()["revision"] == 4


def test_window_commands_reject_unowned_handles(tmp_path):
    preview = PreviewWindow(tmp_path / "okno.json")
    with pytest.raises(ValueError):
        preview.pin("old", True)
    with pytest.raises(ValueError):
        preview.open(8000, "http://example.test")
    assert preview.open(8000, "off", token="old") == {
        "id": "old", "alive": False, "opening": False, "opened": False, "pinned": False, "hidden": True,
    }
