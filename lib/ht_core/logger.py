# -*- coding: utf-8 -*-
"""Lightweight per-user diagnostic logger writing to %TEMP%\\ht_tool_logs."""

import codecs
import datetime
import os
import re
import tempfile
import traceback


def _sanitize_name(tool_name):
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(tool_name or "ht_tool").strip())
    return cleaned.strip("._") or "ht_tool"


def get_log_path(tool_name):
    log_dir = os.path.join(tempfile.gettempdir(), "ht_tool_logs")
    if not os.path.isdir(log_dir):
        try:
            os.makedirs(log_dir)
        except Exception:
            pass
    return os.path.join(log_dir, "{}.log".format(_sanitize_name(tool_name)))


def log_message(tool_name, level, message):
    try:
        path = get_log_path(tool_name)
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = u"[{}] [{}] {}\n".format(ts, level, message)
        with codecs.open(path, "a", "utf-8") as f:
            f.write(line)
        return path
    except Exception:
        return None


def log_exception(tool_name, context="", exc=None):
    """Append exception traceback safely; never raises."""
    try:
        tb = traceback.format_exc()
        if exc is not None:
            msg = u"{}: {}\n{}".format(context or u"Error", exc, tb)
        else:
            msg = u"{}\n{}".format(context or u"Error", tb)
        return log_message(tool_name, "ERROR", msg.strip())
    except Exception:
        return None
