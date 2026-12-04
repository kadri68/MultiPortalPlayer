# -*- coding: utf-8 -*-
"""اختبارات player.resume (مفاتيح ثابتة + نسبة التقدم + resume/restart + حفظ)."""
import os
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PROJECT_ROOT))
sys.path.insert(0, PROJECT_ROOT)

from MultiPortalPlayer.storage import Storage  # noqa: E402
from MultiPortalPlayer.player.resume import (  # noqa: E402
    ResumeManager, key_for_episode, key_for_m3u, key_for_media_item, key_for_movie,
)
from MultiPortalPlayer.providers.media import MediaItem, MediaKind  # noqa: E402


class TestKeys(unittest.TestCase):
    def test_key_for_movie(self):
        k1 = key_for_movie("src1", external_id="555", name="Film")
        k2 = key_for_movie("src1", external_id="555", name="Other")
        self.assertEqual(k1, k2)  # المعرّف الخارجي يحدد الهوية
        self.assertNotEqual(k1, key_for_movie("src2", external_id="555"))
        self.assertTrue(k1.startswith("movie|"))
        # سقوط للرابط/الاسم
        self.assertTrue(key_for_movie("s", url="http://x").endswith("http://x"))
        self.assertIn("film", key_for_movie("s", name="Film"))

    def test_key_for_episode(self):
        k = key_for_episode("s", "77", 1, 2, name="Pilot")
        self.assertIn("s1e2", k)
        self.assertIn("episode", k)
        self.assertIn("77", k)
        # موسم/حلقة مختلفان → مفتاح مختلف
        self.assertNotEqual(k, key_for_episode("s", "77", 1, 3, name="Pilot"))
        self.assertNotEqual(k, key_for_episode("s", "77", 2, 2, name="Pilot"))

    def test_key_for_m3u(self):
        k = key_for_m3u("s", tvg_id="ch1", name="Ch", group="News")
        self.assertTrue(k.startswith("m3u|"))
        self.assertIn("ch1", k)
        self.assertNotEqual(k, key_for_m3u("s", tvg_id="ch2", name="Ch"))

    def test_key_for_media_item(self):
        movie = MediaItem(id="1", name="F", kind=MediaKind.MOVIE, source_id="s", stream_id="555")
        self.assertTrue(key_for_media_item(movie).startswith("movie|"))
        ep = MediaItem(id="e", name="E", kind=MediaKind.EPISODE, source_id="s", series_id="77", season=1, episode=2)
        self.assertIn("s1e2", key_for_media_item(ep))
        live = MediaItem(id="c", name="C", kind=MediaKind.LIVE, source_id="s", tvg_id="tvg")
        self.assertTrue(key_for_media_item(live).startswith("live|"))


class TestResumeManager(unittest.TestCase):
    def _mgr(self, d, **kw):
        return ResumeManager(Storage(d), **kw)

    def test_save_get_progress_remaining(self):
        with tempfile.TemporaryDirectory() as d:
            m = self._mgr(d)
            key = key_for_movie("s", external_id="555")
            m.save(key, 120.0, duration_seconds=3600.0, name="Film", kind="movie", force=True)
            self.assertTrue(m.has_resume(key))
            self.assertEqual(m.resume_position(key), 120.0)
            self.assertAlmostEqual(m.progress(key), 120.0 / 3600.0, places=5)
            self.assertAlmostEqual(m.remaining_seconds(key), 3480.0, places=1)
            self.assertTrue(m.can_resume(key))
            self.assertFalse(m.is_finished(key))

    def test_choice_resume_vs_restart(self):
        with tempfile.TemporaryDirectory() as d:
            m = self._mgr(d)
            key = "k"
            # لا توجد نقطة → restart
            ch = m.choice(key)
            self.assertFalse(ch.has_resume)
            self.assertEqual(ch.mode, "restart")
            self.assertEqual(ch.resume_position_seconds, 0.0)
            # نقطة محفوظة → resume
            m.save(key, 100.0, duration_seconds=3600.0, force=True)
            ch = m.choice(key)
            self.assertTrue(ch.has_resume)
            self.assertEqual(ch.mode, "resume")
            self.assertEqual(ch.resume_position_seconds, 100.0)
            self.assertEqual(ch.restart_position_seconds, 0.0)
            self.assertTrue(m.can_resume(key))
            self.assertEqual(m.start_position(key, "resume"), 100.0)
            self.assertEqual(m.start_position(key, "restart"), 0.0)

    def test_restart_grace(self):
        with tempfile.TemporaryDirectory() as d:
            m = self._mgr(d, restart_grace_seconds=10.0)
            m.save("k", 3.0, duration_seconds=100.0, force=True)
            self.assertFalse(m.can_resume("k"))   # <= grace
            self.assertEqual(m.choice("k").mode, "restart")

    def test_min_save_position(self):
        with tempfile.TemporaryDirectory() as d:
            m = self._mgr(d, min_save_position_seconds=5.0)
            self.assertIsNone(m.save("k", 2.0, duration_seconds=100.0))
            self.assertFalse(m.has_resume("k"))
            self.assertIsNotNone(m.save("k", 2.0, duration_seconds=100.0, force=True))

    def test_finished_clears_and_mark_finished(self):
        with tempfile.TemporaryDirectory() as d:
            m = self._mgr(d)
            m.save("k", 100.0, duration_seconds=3600.0, force=True)
            self.assertTrue(m.has_resume("k"))
            m.save("k", 3599.0, duration_seconds=3600.0, force=True)  # اكتمل
            self.assertFalse(m.has_resume("k"))
            # mark_finished
            m.save("k2", 50.0, duration_seconds=100.0, force=True)
            self.assertTrue(m.mark_finished("k2"))
            self.assertFalse(m.has_resume("k2"))

    def test_is_finished_threshold(self):
        with tempfile.TemporaryDirectory() as d:
            m = self._mgr(d, finished_threshold=0.9)
            m.save("k", 50.0, duration_seconds=100.0, force=True, finished_threshold=0.99)  # يُحفظ 50%
            self.assertTrue(m.has_resume("k"))
            self.assertFalse(m.is_finished("k"))  # 50% < 0.9

    def test_clear_and_list(self):
        with tempfile.TemporaryDirectory() as d:
            m = self._mgr(d)
            m.save("a", 10.0, duration_seconds=100.0, force=True)
            m.save("b", 10.0, duration_seconds=100.0, force=True)
            self.assertEqual(len(m.list_resume()), 2)
            self.assertTrue(m.clear("a"))
            self.assertEqual(len(m.list_resume()), 1)

    def test_save_for_media_item_episode(self):
        with tempfile.TemporaryDirectory() as d:
            m = self._mgr(d)
            ep = MediaItem(id="e1", name="Pilot", kind=MediaKind.EPISODE, source_id="s",
                           series_id="77", season=1, episode=1)
            m.save_for_media_item(ep, 600.0, duration_seconds=1320.0, force=True)
            key = key_for_media_item(ep)
            self.assertTrue(m.has_resume(key))
            self.assertEqual(m.resume_position(key), 600.0)


if __name__ == "__main__":
    unittest.main()
