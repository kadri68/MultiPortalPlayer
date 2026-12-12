# -*- coding: utf-8 -*-
"""اختبارات storage (المفضلة + الاستئناف + التخزين الذرّي + الأمان للخيوط)."""
import json
import os
import sys
import tempfile
import threading
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PROJECT_ROOT))
sys.path.insert(0, PROJECT_ROOT)

from MultiPortalPlayer.models import Favorite, FavoriteKind, ResumePoint  # noqa: E402
from MultiPortalPlayer.storage import Storage  # noqa: E402


def make_fav(key="k1", name="Channel 1", kind=FavoriteKind.CHANNEL, source_id="s1"):
    return Favorite(
        id="", key=key, kind=kind, name=name, source_id=source_id,
        source_name="Src", external_id="ext1", url="http://x", logo="http://img",
        group="News", extra={"a": 1},
    )


class TestFavorites(unittest.TestCase):
    def test_add_and_list(self):
        with tempfile.TemporaryDirectory() as d:
            st = Storage(d)
            st.add_favorite(make_fav("k1"))
            st.add_favorite(make_fav("k2", name="Movie", kind=FavoriteKind.MOVIE))
            self.assertTrue(st.is_favorite("k1"))
            self.assertFalse(st.is_favorite("nope"))
            self.assertEqual(len(st.list_favorites()), 2)
            self.assertEqual(len(st.list_favorites(kind=FavoriteKind.MOVIE)), 1)
            self.assertEqual(len(st.list_favorites(source_id="s1")), 2)

    def test_update_keeps_added_at(self):
        with tempfile.TemporaryDirectory() as d:
            st = Storage(d)
            st.add_favorite(make_fav("k1", name="A"))
            first = st.get_favorite("k1").added_at
            st.add_favorite(make_fav("k1", name="A2"))
            fav = st.get_favorite("k1")
            self.assertEqual(fav.name, "A2")
            self.assertEqual(fav.added_at, first)

    def test_remove(self):
        with tempfile.TemporaryDirectory() as d:
            st = Storage(d)
            st.add_favorite(make_fav("k1"))
            self.assertTrue(st.remove_favorite("k1"))
            self.assertFalse(st.is_favorite("k1"))
            self.assertFalse(st.remove_favorite("k1"))

    def test_remove_by_id(self):
        with tempfile.TemporaryDirectory() as d:
            st = Storage(d)
            f = st.add_favorite(make_fav("k1"))
            self.assertTrue(st.is_favorite("k1"))
            self.assertTrue(st.remove_favorite_by_id(f.id))
            self.assertFalse(st.is_favorite("k1"))
            self.assertFalse(st.remove_favorite_by_id(f.id))

    def test_toggle(self):
        with tempfile.TemporaryDirectory() as d:
            st = Storage(d)
            fav = make_fav("k1")
            self.assertTrue(st.toggle_favorite(fav))   # أضف
            self.assertTrue(st.is_favorite("k1"))
            self.assertFalse(st.toggle_favorite(fav))  # أزل
            self.assertFalse(st.is_favorite("k1"))

    def test_add_favorite_item_helper(self):
        with tempfile.TemporaryDirectory() as d:
            st = Storage(d)
            f = st.add_favorite_item(kind=FavoriteKind.SERIES, name="Show", source_id="s",
                                     external_id="99", url="http://x", group="Drama")
            self.assertTrue(st.is_favorite(f.key))
            self.assertEqual(f.kind, FavoriteKind.SERIES)

    def test_persistence_reload(self):
        with tempfile.TemporaryDirectory() as d:
            st1 = Storage(d)
            st1.add_favorite(make_fav("k1"))
            st2 = Storage(d)
            self.assertTrue(st2.is_favorite("k1"))
            self.assertEqual(st2.get_favorite("k1").name, "Channel 1")

    def test_clear(self):
        with tempfile.TemporaryDirectory() as d:
            st = Storage(d)
            st.add_favorite(make_fav("k1"))
            st.clear_favorites()
            self.assertEqual(st.list_favorites(), [])

    def test_favorite_key_make(self):
        k = Favorite.make_key("channel", "s1", "ext", "http://x", "Name")
        self.assertIn("channel", k)
        self.assertIn("ext", k)


class TestResume(unittest.TestCase):
    def test_save_and_get(self):
        with tempfile.TemporaryDirectory() as d:
            st = Storage(d)
            p = st.save_resume("movie:1", 120.5, duration_seconds=3600.0, name="Film", kind="movie", force=True)
            self.assertIsNotNone(p)
            got = st.get_resume("movie:1")
            self.assertEqual(got.position_seconds, 120.5)
            self.assertEqual(got.duration_seconds, 3600.0)
            self.assertAlmostEqual(got.progress, 120.5 / 3600.0, places=5)
            self.assertAlmostEqual(got.progress_percent, 3.35, places=1)
            self.assertFalse(got.is_finished())
            self.assertEqual(got.remaining_seconds, 3600.0 - 120.5)

    def test_min_save_position(self):
        with tempfile.TemporaryDirectory() as d:
            st = Storage(d)
            # موضع أقل من العتبة → لا يُحفظ
            self.assertIsNone(st.save_resume("k", 2.0, duration_seconds=100.0))
            self.assertFalse(st.has_resume("k"))
            # مع force → يُحفظ
            self.assertIsNotNone(st.save_resume("k", 2.0, duration_seconds=100.0, force=True))
            self.assertTrue(st.has_resume("k"))

    def test_min_position_clears_existing(self):
        with tempfile.TemporaryDirectory() as d:
            st = Storage(d)
            st.save_resume("k", 100.0, duration_seconds=3600.0, force=True)
            self.assertTrue(st.has_resume("k"))
            # العودة للبداية ثم حفظ موضع صغير → ينظّف
            st.save_resume("k", 1.0, duration_seconds=3600.0)
            self.assertFalse(st.has_resume("k"))

    def test_finished_clears_resume(self):
        with tempfile.TemporaryDirectory() as d:
            st = Storage(d)
            st.save_resume("k", 100.0, duration_seconds=3600.0, force=True)
            # اكتمل → يُحذف
            self.assertIsNone(st.save_resume("k", 3599.0, duration_seconds=3600.0, force=True))
            self.assertFalse(st.has_resume("k"))

    def test_clear_resume(self):
        with tempfile.TemporaryDirectory() as d:
            st = Storage(d)
            st.save_resume("k", 100.0, duration_seconds=3600.0, force=True)
            self.assertTrue(st.clear_resume("k"))
            self.assertFalse(st.has_resume("k"))
            self.assertFalse(st.clear_resume("k"))

    def test_list_resume_sorted(self):
        with tempfile.TemporaryDirectory() as d:
            st = Storage(d)
            st.save_resume("a", 10.0, duration_seconds=100.0, force=True)
            st.save_resume("b", 10.0, duration_seconds=100.0, force=True)
            items = st.list_resume()
            self.assertEqual(len(items), 2)
            self.assertEqual(items[0].key, "b")  # الأحدث أولاً
            self.assertEqual(len(st.list_resume(limit=1)), 1)

    def test_resume_persistence_reload(self):
        with tempfile.TemporaryDirectory() as d:
            st1 = Storage(d)
            st1.save_resume("k", 42.0, duration_seconds=100.0, name="X", force=True)
            st2 = Storage(d)
            got = st2.get_resume("k")
            self.assertEqual(got.position_seconds, 42.0)
            self.assertEqual(got.name, "X")

    def test_progress_none_without_duration(self):
        p = ResumePoint(key="k", position_seconds=10.0, duration_seconds=None)
        self.assertIsNone(p.progress)
        self.assertIsNone(p.remaining_seconds)
        self.assertFalse(p.is_finished())


class TestRobustness(unittest.TestCase):
    def test_corrupt_json_no_crash_and_backup(self):
        with tempfile.TemporaryDirectory() as d:
            fav_path = os.path.join(d, "favorites.json")
            with open(fav_path, "w", encoding="utf-8") as fh:
                fh.write("{ this is not valid json !!!")
            st = Storage(d)  # لا يجب أن يرمي
            self.assertEqual(st.list_favorites(), [])
            self.assertTrue(os.path.exists(fav_path + ".corrupt.bak"))
            # الأصل لم يُحذف
            self.assertTrue(os.path.exists(fav_path))

    def test_atomic_write_valid_json(self):
        with tempfile.TemporaryDirectory() as d:
            st = Storage(d)
            st.add_favorite(make_fav("k1"))
            with open(st.favorites_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)  # صالح JSON
            self.assertIsInstance(data, list)
            self.assertEqual(data[0]["key"], "k1")

    def test_accepts_alternate_on_disk_shapes(self):
        with tempfile.TemporaryDirectory() as d:
            # قاموس بدل قائمة
            with open(os.path.join(d, "favorites.json"), "w", encoding="utf-8") as fh:
                json.dump({"k1": make_fav("k1").to_dict()}, fh)
            st = Storage(d)
            self.assertTrue(st.is_favorite("k1"))

    def test_thread_safe_concurrent_adds(self):
        with tempfile.TemporaryDirectory() as d:
            st = Storage(d)
            N = 50

            def worker(i):
                st.add_favorite(make_fav("key%d" % i, name="n%d" % i))

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(N)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(len(st.list_favorites()), N)
            # ملف الإخراج ما زال JSON صالحاً
            with open(st.favorites_path, "r", encoding="utf-8") as fh:
                json.load(fh)


class TestFilePermissions(unittest.TestCase):
    def test_storage_files_are_0600(self):
        with tempfile.TemporaryDirectory() as d:
            st = Storage(d)
            st.add_favorite(make_fav("k1"))
            st.save_resume("movie:1", 120.0, duration_seconds=3600.0, force=True)
            for path in (st.favorites_path, st.resume_path):
                self.assertEqual(os.stat(path).st_mode & 0o777, 0o600, path)


if __name__ == "__main__":
    unittest.main()
