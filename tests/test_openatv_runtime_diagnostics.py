# -*- coding: utf-8 -*-
"""Tests for CrashLogger + OpenATV skin/ActionMap compatibility (headless)."""
import os
import sys
import tempfile
import traceback
import types
import unittest
import xml.etree.ElementTree as ET

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PROJECT_ROOT))
sys.path.insert(0, PROJECT_ROOT)

import MultiPortalPlayer.plugin as plugin  # noqa: E402
from MultiPortalPlayer.ui import crash_logger  # noqa: E402
from MultiPortalPlayer.ui.base_screen import _install_action_map, _clean_skin_xml, _ensure_components  # noqa: E402

SKIN_DIR = os.path.join(PROJECT_ROOT, "skin_fhd")

SCREENS = {
    "portal_fhd.xml": "PortalScreen",
    "media_fhd.xml": "MediaScreen",
    "subtitles_fhd.xml": "SubtitlesScreen",
    "about_fhd.xml": "AboutScreen",
}


class TestCrashLogger(unittest.TestCase):
    def test_log_exception_writes_full_traceback_immediately(self):
        old = crash_logger.ERROR_LOG_PATH
        tmp = tempfile.mkdtemp()
        log_path = os.path.join(tmp, "MultiPortalPlayer_error.log")
        crash_logger.ERROR_LOG_PATH = log_path
        try:
            try:
                raise RuntimeError("MultiPortalPlayer diagnostic test")
            except RuntimeError as exc:
                returned = crash_logger.log_exception("unit test", exc)
            self.assertIn("RuntimeError: MultiPortalPlayer diagnostic test", returned)
            self.assertIn("Traceback", returned)
            with open(log_path, encoding="utf-8") as fh:
                saved = fh.read()
            self.assertIn("Traceback", saved)
            self.assertIn("RuntimeError", saved)
            self.assertIn("unit test", saved)
            self.assertIn("MultiPortalPlayer diagnostic test", saved)
        finally:
            crash_logger.ERROR_LOG_PATH = old

    def test_main_logs_session_open_exception(self):
        old = crash_logger.ERROR_LOG_PATH
        tmp = tempfile.mkdtemp()
        log_path = os.path.join(tmp, "MultiPortalPlayer_error.log")
        crash_logger.ERROR_LOG_PATH = log_path
        try:
            class FailingSession:
                def open(self, screen, *args, **kwargs):
                    raise ValueError("cannot render screen")

            result = plugin.main(FailingSession())
            self.assertIsNone(result)
            with open(log_path, encoding="utf-8") as fh:
                saved = fh.read()
            self.assertIn("main called", saved)
            self.assertIn("main session.open PortalScreen", saved)
            self.assertIn("ValueError", saved)
            self.assertIn("cannot render screen", saved)
            self.assertIn("Traceback", saved)
        finally:
            crash_logger.ERROR_LOG_PATH = old

    def test_main_logs_import_or_constructor_exception_without_silent_pass(self):
        old = crash_logger.ERROR_LOG_PATH
        tmp = tempfile.mkdtemp()
        log_path = os.path.join(tmp, "MultiPortalPlayer_error.log")
        crash_logger.ERROR_LOG_PATH = log_path
        try:
            class FailingConstructorSession:
                def open(self, screen, *args, **kwargs):
                    raise RuntimeError("constructor/render failed")

            plugin.main(FailingConstructorSession())
            with open(log_path, encoding="utf-8") as fh:
                saved = fh.read()
            self.assertIn("traceback", saved.lower())
            self.assertIn("constructor/render failed", saved)
            self.assertNotIn("except Exception:  # noqa: BLE001\n                return None\n", saved)
        finally:
            crash_logger.ERROR_LOG_PATH = old


class TestSkinOpenATVStrict(unittest.TestCase):
    def test_skin_components_match_named_widgets(self):
        """Every named non-source widget receives a Python component for `readSkin`."""
        class FakeLabel:
            def __init__(self, text=""):
                self.text = text

        class FakeMenuList:
            def __init__(self, menuList):
                self.list = menuList

        class FakePixmap:
            pass

        old_modules = {name: sys.modules.get(name) for name in ("Components", "Components.Label", "Components.MenuList", "Components.Pixmap")}
        components = types.ModuleType("Components")
        labelmod = types.ModuleType("Components.Label"); labelmod.Label = FakeLabel
        menumod = types.ModuleType("Components.MenuList"); menumod.MenuList = FakeMenuList
        pixmapmod = types.ModuleType("Components.Pixmap"); pixmapmod.Pixmap = FakePixmap
        sys.modules["Components"] = components
        sys.modules["Components.Label"] = labelmod
        sys.modules["Components.MenuList"] = menumod
        sys.modules["Components.Pixmap"] = pixmapmod
        try:
            for skin_file, screen_name in SCREENS.items():
                with self.subTest(skin=skin_file):
                    xml_path = os.path.join(SKIN_DIR, skin_file)
                    root = ET.parse(xml_path).getroot()
                    self.assertEqual(root.attrib.get("name"), screen_name)
                    named = {w.attrib["name"] for w in root.findall("widget")
                             if w.attrib.get("name") and not w.attrib.get("source")}
                    self.assertTrue(named)
                    self.assertEqual(len(named), len([w for w in root.findall("widget")
                                     if w.attrib.get("name") and not w.attrib.get("source")]), "duplicate widgets")
                    screen = {}
                    with open(xml_path, encoding="utf-8") as fh:
                        _ensure_components(screen, _clean_skin_xml(fh.read()))
                    self.assertTrue(named.issubset(set(screen.keys())), "missing=%s" % sorted(named - set(screen.keys())))
                    if "list" in named:
                        self.assertIsInstance(screen["list"], FakeMenuList)
                    if "cover" in named:
                        self.assertIsInstance(screen["cover"], FakePixmap)
        finally:
            for name, module in old_modules.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module

    def test_skin_has_no_unverified_direction_attr_and_uses_standard_fonts(self):
        for skin_file in SCREENS:
            root = ET.parse(os.path.join(SKIN_DIR, skin_file)).getroot()
            for element in root.iter():
                with self.subTest(skin=skin_file, element=element.tag):
                    self.assertNotIn("direction", element.attrib)
                    font = element.attrib.get("font", "")
                    if font:
                        face = font.split(";", 1)[0].strip()
                        self.assertIn(face, ("Regular", "Bold"), font)
            self.assertNotIn("<?xml", _clean_skin_xml(open(os.path.join(SKIN_DIR, skin_file), encoding="utf-8").read()).lstrip()[:5])

    def test_portal_has_no_empty_pixmap_attr(self):
        text = open(os.path.join(SKIN_DIR, "portal_fhd.xml"), encoding="utf-8").read()
        self.assertNotIn('selectionPixmap=""', text)

    def test_actionmap_standard_openatv_keys_and_contexts(self):
        captured = {}

        class FakeActionMap:
            def __init__(self, contexts, actions, prio=0):
                captured["contexts"] = contexts
                captured["actions"] = actions
                captured["prio"] = prio

        old_components = sys.modules.get("Components")
        old_actionmap = sys.modules.get("Components.ActionMap")
        components = types.ModuleType("Components")
        actionmap = types.ModuleType("Components.ActionMap")
        actionmap.ActionMap = FakeActionMap
        sys.modules["Components"] = components
        sys.modules["Components.ActionMap"] = actionmap
        try:
            screen = {}
            _install_action_map(screen)
        finally:
            if old_components is None:
                sys.modules.pop("Components", None)
            else:
                sys.modules["Components"] = old_components
            if old_actionmap is None:
                sys.modules.pop("Components.ActionMap", None)
            else:
                sys.modules["Components.ActionMap"] = old_actionmap

        self.assertIn("actions", screen)
        for context in ("OkCancelActions", "DirectionActions", "ColorActions", "MenuActions", "InfoActions"):
            self.assertIn(context, captured["contexts"])
        for key in ("ok", "cancel", "red", "green", "yellow", "blue", "up", "down", "left", "right", "menu", "info"):
            self.assertIn(key, captured["actions"])
            self.assertTrue(callable(captured["actions"][key]))


class TestNoSilentlySwallowedExceptions(unittest.TestCase):
    def test_plugin_and_ui_have_no_except_exception_pass(self):
        import ast

        roots = [os.path.join(PROJECT_ROOT, "plugin.py"), os.path.join(PROJECT_ROOT, "ui")]
        offenders = []
        for root in roots:
            files = [root] if os.path.isfile(root) else [os.path.join(root, f) for f in os.listdir(root) if f.endswith(".py")]
            for path in files:
                tree = ast.parse(open(path, encoding="utf-8").read(), filename=path)
                for node in ast.walk(tree):
                    if isinstance(node, ast.ExceptHandler):
                        if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                            offenders.append("%s:%s" % (os.path.relpath(path, PROJECT_ROOT), node.lineno))
        self.assertEqual(offenders, [])


class TestVersion(unittest.TestCase):
    def test_version_1_0_3(self):
        self.assertEqual(plugin.__version__, "1.0.7")


if __name__ == "__main__":
    unittest.main()
