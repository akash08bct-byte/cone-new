import json
from tempfile import TemporaryDirectory
from pathlib import Path

from paths import SETTINGS_JSON


DEFAULT_TOP_THRESHOLD = 80
DEFAULT_TIP_THRESHOLD = 1
CAMERA_NAMES = ("webcam", "lucid", "hikrobot", "basler", "econ")


def _read_settings():
    try:
        settings = json.loads(SETTINGS_JSON.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    if not isinstance(settings, dict):
        raise ValueError("Settings must contain a JSON object.")
    return settings


def _parse_threshold(value):
    text = str(value).strip()
    if text.isdecimal():
        threshold = int(text)
        if 1 <= threshold <= 100:
            return threshold
    raise ValueError("Enter a whole number from 1 to 100 for the threshold.")


def read_top_threshold():
    settings = _read_settings()
    value = settings.get("top_threshold", settings.get("threashold", DEFAULT_TOP_THRESHOLD))
    return _parse_threshold(value)


def read_tip_threshold():
    return _parse_threshold(_read_settings().get("tip_threshold", DEFAULT_TIP_THRESHOLD))


def write_top_threshold(value):
    return _write_threshold("top_threshold", value)


def write_tip_threshold(value):
    return _write_threshold("tip_threshold", value)


def _write_threshold(key, value):
    return _write_setting(key, _parse_threshold(value))


def read_setup_setting(key):
    settings = _read_settings()
    if key == "camera_name":
        return str(settings.get(key, "lucid")).strip().lower()
    if key == "jobid":
        return str(settings.get(key) or "")
    raise ValueError("Unknown setup setting.")


def write_setup_setting(key, value):
    value = value.strip()
    if key == "camera_name":
        value = value.lower()
        if value not in CAMERA_NAMES:
            raise ValueError("Select a supported camera.")
    elif key == "jobid":
        if not value:
            raise ValueError("Enter a job ID.")
    else:
        raise ValueError("Unknown setup setting.")
    return _write_setting(key, value)


def read_tip_selection():
    names = _read_settings().get("tip_images_selected", [])
    return names if isinstance(names, list) else []


def write_tip_selection(names):
    _write_setting("tip_images_selected", names)


def _write_setting(key, value):
    settings = _read_settings()
    settings[key] = value
    if key == "top_threshold":
        settings.pop("threashold", None)

    with TemporaryDirectory(dir=SETTINGS_JSON.parent) as directory:
        temporary_path = Path(directory) / SETTINGS_JSON.name
        temporary_path.write_text(json.dumps(settings, indent=4) + "\n", encoding="utf-8")
        temporary_path.replace(SETTINGS_JSON)
    return value
