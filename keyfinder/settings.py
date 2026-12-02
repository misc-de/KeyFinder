"""App settings in ~/.config/keyfinder/settings.json (next to tags.json)."""

import json

from .files import write_private
from .store import config_path

DEFAULTS = {"language": "system"}


def path():
    return config_path().parent / "settings.json"


def load():
    data = dict(DEFAULTS)
    try:
        data.update(json.loads(path().read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        pass
    return data


def save(data):
    write_private(path(), json.dumps(data, indent=2))


def set_value(key, value):
    data = load()
    data[key] = value
    save(data)
