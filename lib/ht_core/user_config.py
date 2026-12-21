# -*- coding: utf-8 -*-
"""Per-user local config storage in %APPDATA%\\HT_Tool so shared Z: configs never collide."""

import codecs
import json
import os
import re


def _sanitize_name(tool_name):
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(tool_name or "default").strip())
    return cleaned.strip("._") or "default"


def get_config_dir():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    cfg_dir = os.path.join(base, "HT_Tool")
    if not os.path.isdir(cfg_dir):
        try:
            os.makedirs(cfg_dir)
        except Exception:
            pass
    return cfg_dir


def get_user_config_path(tool_name):
    return os.path.join(get_config_dir(), "{}.json".format(_sanitize_name(tool_name)))


def _read_json_file(path):
    if not path or not os.path.isfile(path):
        return {}
    try:
        with codecs.open(path, "r", "utf-8-sig") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def load_config(tool_name, defaults=None, default_json_path=None):
    """Merge defaults <- optional repo default JSON <- per-user %APPDATA%\\HT_Tool JSON."""
    merged = {}
    if isinstance(defaults, dict):
        merged.update(defaults)
    if default_json_path:
        merged.update(_read_json_file(default_json_path))
    merged.update(_read_json_file(get_user_config_path(tool_name)))
    return merged


def save_config(tool_name, data):
    """Persist config atomically to %APPDATA%\\HT_Tool\\<tool_name>.json (UTF-8 No BOM)."""
    path = get_user_config_path(tool_name)
    cfg_dir = os.path.dirname(path)
    if not os.path.isdir(cfg_dir):
        os.makedirs(cfg_dir)
    tmp_path = path + ".tmp"
    text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True)
    if not isinstance(text, type(u"")):
        try:
            text = text.decode("utf-8")
        except Exception:
            pass
    with codecs.open(tmp_path, "w", "utf-8") as f:
        f.write(text)
    if os.path.exists(path):
        try:
            os.replace(tmp_path, path)
            return path
        except Exception:
            # IronPython 2.7 lacks os.replace
            os.remove(path)
    os.rename(tmp_path, path)
    return path
