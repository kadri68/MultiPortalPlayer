# -*- coding: utf-8 -*-
"""اختبارات plugin.py (تسجيل Enigma2 آمن بلا enigma)."""
import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PROJECT_ROOT))
sys.path.insert(0, PROJECT_ROOT)

import MultiPortalPlayer.plugin as plugin  # noqa: E402


class TestPluginRegistration(unittest.TestCase):
    def test_plugins_returns_list_descriptor(self):
        result = plugin.Plugins()
        self.assertIsInstance(result, list)
        self.assertGreaterEqual(len(result), 1)
        d = result[0]
        self.assertEqual(getattr(d, "name", None), "MultiPortalKadripro")
        # fnc قابل للاستدعاء
        self.assertTrue(callable(getattr(d, "fnc", None)))
        # where يتضمن extension/plugin
        where = getattr(d, "where", None)
        self.assertIsNotNone(where)
        where_list = where if isinstance(where, list) else [where]
        self.assertTrue(any(str(w) in ("extension", "plugin") or w in (
            plugin._PLUGIN_TYPE_EXTENSION, plugin._PLUGIN_TYPE_PLUGIN) for w in where_list))

    def test_descriptor_types_exposed(self):
        self.assertTrue(hasattr(plugin.PluginDescriptor, "PLUGIN_TYPE_EXTENSION"))
        self.assertTrue(hasattr(plugin.PluginDescriptor, "PLUGIN_TYPE_PLUGIN"))

    def test_version(self):
        self.assertTrue(plugin.__version__)

    def test_main_without_enigma_does_not_crash(self):
        # بلا session
        self.assertIsNotNone(plugin.main(None) or True)
        # main لا يرمي
        try:
            plugin.main(None)
            plugin.open_main(None)
        except Exception as exc:  # noqa: BLE001
            self.fail("main should not raise without enigma: %s" % exc)

    def test_package_name(self):
        self.assertEqual(plugin.PACKAGE_NAME, "MultiPortalPlayer")


if __name__ == "__main__":
    unittest.main()
