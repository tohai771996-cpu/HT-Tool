# -*- coding: utf-8 -*-
"""Automated hygiene & compatibility verifier for HT Tool.extension.

Usage:
    py tools/verify_extension.py
Checks:
  1. All .xaml files: UTF-8 No BOM, well-formed XML, <Window> ends cleanly at </Window>.
  2. All .py files under lib/: strict Python 3 AST parse + no f-strings/annotations.
  3. All .py files under HT Tool.Tab/: no Python-3-only syntax breaking IronPython 2.7
     (f-strings, async/await, nonlocal, yield from, PEP 484 annotations).
  4. Functional unit checks for lib/ht_core (revit_compat, wpf_utils, user_config, logger).
"""

import ast
import os
import re
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET


EXT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TAB_DIR = os.path.join(EXT_ROOT, "HT Tool.Tab")
LIB_DIR = os.path.join(EXT_ROOT, "lib")


def _iter_files(root, suffix):
    if not os.path.isdir(root):
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d for d in dirnames
            if d not in (".git", "__pycache__", "_icon_backup_normal", "_archive")
        ]
        for fname in sorted(filenames):
            if fname.lower().endswith(suffix):
                yield os.path.join(dirpath, fname)


def _rel(path):
    return os.path.relpath(path, EXT_ROOT)


def check_xaml_files():
    errors = []
    warnings = []
    count = 0
    for path in _iter_files(EXT_ROOT, ".xaml"):
        count += 1
        with open(path, "rb") as f:
            raw = f.read()
        if raw.startswith(b"\xef\xbb\xbf"):
            errors.append(f"XAML BOM: {_rel(path)}")
            raw = raw[3:]
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as e:
            errors.append(f"XAML UTF-8 decode failed: {_rel(path)} ({e})")
            continue

        if "<Window" in text and not text.endswith("</Window>"):
            errors.append(f"XAML trailing data after </Window>: {_rel(path)}")

        if "<Window.Resources>" in text and "<ResourceDictionary" not in text:
            if "pyRevitWindow" in text:
                errors.append(f"XAML pyRevitWindow key without <ResourceDictionary>: {_rel(path)}")
            else:
                warnings.append(f"XAML <Window.Resources> without <ResourceDictionary> (no key collision): {_rel(path)}")

        try:
            ET.fromstring(text.encode("utf-8"))
        except ET.ParseError as e:
            errors.append(f"XAML XML parse error: {_rel(path)} ({e})")

    return count, errors, warnings


def _check_ipy27_node(tree, rel_path):
    issues = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            issues.append(f"IPy2.7 f-string: {rel_path}:{node.lineno}")
        elif isinstance(node, (ast.AsyncFunctionDef, ast.AsyncFor, ast.AsyncWith, ast.Await)):
            issues.append(f"IPy2.7 async/await: {rel_path}:{node.lineno}")
        elif isinstance(node, ast.Nonlocal):
            issues.append(f"IPy2.7 nonlocal: {rel_path}:{node.lineno}")
        elif isinstance(node, ast.YieldFrom):
            issues.append(f"IPy2.7 yield from: {rel_path}:{node.lineno}")
        elif isinstance(node, ast.FunctionDef) and node.returns is not None:
            issues.append(f"IPy2.7 return annotation: {rel_path}:{node.lineno}")
    return issues


def check_python_files():
    errors = []
    py_count = 0
    py2_syntax_count = 0

    for path in _iter_files(LIB_DIR, ".py"):
        py_count += 1
        rel = _rel(path)
        with open(path, "r", encoding="utf-8-sig") as f:
            src = f.read()
        try:
            tree = ast.parse(src, filename=rel)
            errors.extend(_check_ipy27_node(tree, rel))
        except SyntaxError as e:
            errors.append(f"lib/ Python syntax error: {rel}:{e.lineno}: {e.msg}")

    for path in _iter_files(TAB_DIR, ".py"):
        py_count += 1
        rel = _rel(path)
        with open(path, "rb") as f:
            raw = f.read()
        if raw.startswith(b"\xef\xbb\xbf"):
            errors.append(f"PY BOM: {rel}")
            raw = raw[3:]
        src = raw.decode("utf-8", errors="replace")
        try:
            tree = ast.parse(src, filename=rel)
            errors.extend(_check_ipy27_node(tree, rel))
        except SyntaxError:
            # Valid IronPython 2.7 files may use `print "x"` or `except E, e:`
            py2_syntax_count += 1
            if re.search(r'(?m)^\s*async\s+def\s+', src):
                errors.append(f"IPy2.7 async def (in Py2 file): {rel}")

    return py_count, py2_syntax_count, errors


def check_ht_core_unit_tests():
    if LIB_DIR not in sys.path:
        sys.path.insert(0, LIB_DIR)
    import ht_core

    # revit_compat
    class FakeId2026:
        Value = 123456

    class FakeIdOld:
        IntegerValue = 654321

    class FakeElem:
        Id = FakeId2026()
        Name = "Wall-A"

    class BrokenProp:
        @property
        def Origin(self):
            raise RuntimeError("more than one segment")

    assert ht_core.revit_compat.get_id_val(FakeId2026()) == 123456
    assert ht_core.revit_compat.get_id_val(FakeIdOld()) == 654321
    assert ht_core.revit_compat.get_id_val(FakeElem()) == 123456
    assert ht_core.revit_compat.get_id_val(42) == 42
    assert ht_core.revit_compat.get_id_val(None) is None
    assert ht_core.revit_compat.get_type_name(FakeElem()) == "Wall-A"
    assert ht_core.revit_compat.safe_getattr(BrokenProp(), "Origin", "fallback") == "fallback"

    # wpf_utils
    tmp_dir = tempfile.mkdtemp(prefix="ht_core_test_")
    old_appdata = os.environ.get("APPDATA")
    try:
        xaml_path = os.path.join(tmp_dir, "sample.xaml")
        with open(xaml_path, "wb") as f:
            f.write(b"\xef\xbb\xbf<Window Title=\"%EXT%\"></Window>\r\n\r\n")
        loaded = ht_core.wpf_utils.load_xaml_string(xaml_path, {"%EXT%": "OK"})
        assert loaded == '<Window Title="OK"></Window>', repr(loaded)

        # user_config
        os.environ["APPDATA"] = tmp_dir
        repo_def = os.path.join(tmp_dir, "default.json")
        with open(repo_def, "w", encoding="utf-8") as f:
            f.write('{"a": 1, "b": 2}')
        ht_core.user_config.save_config("Sample Tool", {"b": 99, "c": u"Tiếng Việt"})
        cfg = ht_core.user_config.load_config("Sample Tool", defaults={"a": 0, "d": 4}, default_json_path=repo_def)
        assert cfg == {"a": 1, "b": 99, "c": u"Tiếng Việt", "d": 4}, cfg

        # logger
        log_path = ht_core.logger.log_exception("Sample Tool", "UnitTest", RuntimeError("boom"))
        assert log_path and os.path.isfile(log_path)
    finally:
        if old_appdata is None:
            os.environ.pop("APPDATA", None)
        else:
            os.environ["APPDATA"] = old_appdata
        shutil.rmtree(tmp_dir, ignore_errors=True)


def main():
    print(f"Checking HT Tool.extension at: {EXT_ROOT}")
    xaml_count, xaml_errors, xaml_warnings = check_xaml_files()
    py_count, py2_syntax_count, py_errors = check_python_files()

    core_errors = []
    try:
        check_ht_core_unit_tests()
        core_status = "PASS"
    except Exception as e:
        core_status = "FAIL"
        core_errors.append(f"ht_core unit tests failed: {e}")

    print(f"XAML checked : {xaml_count} | errors: {len(xaml_errors)} | info warnings: {len(xaml_warnings)}")
    print(f"PY   checked : {py_count} (Py2-only syntax skipped AST: {py2_syntax_count}) | errors: {len(py_errors)}")
    print(f"ht_core tests: {core_status}")

    for w in xaml_warnings:
        print(f"  [INFO] {w}")

    all_errors = xaml_errors + py_errors + core_errors
    if all_errors:
        print("\nERRORS:")
        for err in all_errors:
            print(f"  [FAIL] {err}")
        return 1

    print("\nALL EXTENSION CHECKS PASSED!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
