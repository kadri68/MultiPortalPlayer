# -*- coding: utf-8 -*-
"""Testy kompatybilności OpenATV / VU+ Zero 4K / Python 3.12 (bez sprzętu)."""
import os
import sys
import unittest
import xml.etree.ElementTree as ET

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PROJECT_ROOT))
sys.path.insert(0, PROJECT_ROOT)

import MultiPortalPlayer.plugin as plugin  # noqa: E402
from MultiPortalPlayer.ui.base_screen import _clean_skin_xml, _item_text  # noqa: E402

SKIN_DIR = os.path.join(PROJECT_ROOT, "skin_fhd")


class TestOpenATVRegistration(unittest.TestCase):
    def test_where_uses_openatv_menu_constants(self):
        d = plugin.Plugins()[0]
        where = d.where if isinstance(d.where, list) else [d.where]
        self.assertIn(plugin._PLUGIN_TYPE_EXTENSION, where)
        self.assertIn(plugin._PLUGIN_TYPE_PLUGIN, where)
        self.assertIn(1, where)   # WHERE_EXTENSIONSMENU fallback / real value
        self.assertIn(3, where)   # WHERE_PLUGINMENU fallback / real value

    def test_icon_is_plugin_png(self):
        d = plugin.Plugins()[0]
        icon = getattr(d, "iconString", getattr(d, "icon", None)) or getattr(d, "icon", None)
        # حقيقي: iconString='plugin.png'; بديل خارج Enigma2: icon='plugin.png'
        self.assertEqual(getattr(d, "iconString", "plugin.png"), "plugin.png")
        root_icon = os.path.join(PROJECT_ROOT, "plugin.png")
        self.assertTrue(os.path.isfile(root_icon))
        self.assertGreater(os.path.getsize(root_icon), 0)

    def test_version_bumped(self):
        self.assertEqual(plugin.__version__, "2.8.0")


class TestSkinOpenATV(unittest.TestCase):
    def test_fhd_xml_parse_and_size(self):
        for name in ("portal_fhd.xml", "media_fhd.xml", "subtitles_fhd.xml", "about_fhd.xml"):
            with self.subTest(name=name):
                root = ET.parse(os.path.join(SKIN_DIR, name)).getroot()
                self.assertEqual(root.tag, "screen")
                self.assertEqual(root.attrib.get("size"), "1920,1080")
                cleaned = _clean_skin_xml(open(os.path.join(SKIN_DIR, name), encoding="utf-8").read())
                ET.fromstring(cleaned)  # Unicode + XML declaration issue fixed

    def test_xml_declaration_removed_but_content_kept(self):
        xml = '<?xml version="1.0" encoding="UTF-8"?>\n<!-- c -->\n<screen name="X"><widget name="list" /></screen>'
        cleaned = _clean_skin_xml(xml)
        root = ET.fromstring(cleaned)
        self.assertEqual(root.attrib.get("name"), "X")
        self.assertTrue(cleaned.startswith("<!--") or cleaned.startswith("<screen"))

    def test_item_text_for_menu_list(self):
        # مظهر 1.3.0: اسم نظيف بلا رابط
        self.assertEqual(_item_text({"name": "قناة", "type": "Live", "url": "http://x"}), "قناة")
        self.assertEqual(_item_text({"name": "مصدر", "type": "Xtream", "url": "http://x"}), "مصدر   [Xtream]")
        self.assertEqual(_item_text("plain"), "plain")


if __name__ == "__main__":
    unittest.main()
