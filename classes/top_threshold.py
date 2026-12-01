import json
import math
from tempfile import TemporaryDirectory
from pathlib import Path

from paths import SETTINGS_JSON


DEFAULT_TOP_THRESHOLD = 80
DEFAULT_TIP_THRESHOLD = 1
CAMERA_NAMES = ("webcam", "lucid", "hikrobot", "basler", "econ")
EXPOSURE_LIMITS = {"min_exposure": 0, "max_exposure": 150000}
LIGHT_EXPOSURE_KEYS = ("white_exposure", "uv_exposure")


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
    if key == "exposure":
        return _parse_exposure(settings[key]) if key in settings else ""
    if key in LIGHT_EXPOSURE_KEYS:
        return _parse_exposure(settings.get(key, settings.get("exposure", 50000)))
    if key in EXPOSURE_LIMITS:
        return settings.get(key, EXPOSURE_LIMITS[key])
    raise ValueError("Unknown setup setting.")


def _parse_exposure(value):
    try:
        exposure = float(str(value).strip())
        if math.isfinite(exposure) and 0 <= exposure <= EXPOSURE_LIMITS["max_exposure"]:
            return exposure
    except ValueError:
        pass
    raise ValueError("Enter an exposure time from 0 to 150000 microseconds.")


def read_exposure_limits():
    settings = _read_settings()
    return {
        "min": _parse_exposure(settings.get("min_exposure", EXPOSURE_LIMITS["min_exposure"])),
        "max": _parse_exposure(settings.get("max_exposure", EXPOSURE_LIMITS["max_exposure"])),
    }


def write_setup_setting(key, value):
    value = value.strip()
    if key == "camera_name":
        value = value.lower()
        if value not in CAMERA_NAMES:
            raise ValueError("Select a supported camera.")
    elif key == "jobid":
        if not value:
            raise ValueError("Enter a job ID.")
    elif key == "exposure" or key in LIGHT_EXPOSURE_KEYS:
        value = _parse_exposure(value)
        limits = read_exposure_limits()
        if not limits["min"] <= value <= limits["max"]:
            raise ValueError(
                f'Enter an exposure time from {limits["min"]:g} to {limits["max"]:g} microseconds.'
            )
    elif key in EXPOSURE_LIMITS:
        value = _parse_exposure(value)
        limits = read_exposure_limits()
        limits["min" if key == "min_exposure" else "max"] = value
        if limits["min"] > limits["max"]:
            raise ValueError("Minimum exposure must be less than or equal to maximum exposure.")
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
