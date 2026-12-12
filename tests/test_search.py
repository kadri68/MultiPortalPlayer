# -*- coding: utf-8 -*-
"""اختبارات search.py (بحث متقدم + فلاتر محفوظة + خيوط)."""
import os
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PROJECT_ROOT))
sys.path.insert(0, PROJECT_ROOT)

from MultiPortalPlayer.models import Source, SourceType  # noqa: E402
from MultiPortalPlayer.providers.media import MediaItem, MediaKind  # noqa: E402
from MultiPortalPlayer import search as search_mod  # noqa: E402
from MultiPortalPlayer.search import (  # noqa: E402
    ANY_KIND, SearchEngine, SearchQuery, SavedFilter, SavedFilterStore, filter_items,
    match_item, normalize_kind,
)


def mk(name, kind=MediaKind.LIVE, **kw):
    base = dict(id=kw.pop("id", name), name=name, kind=kind, source_id=kw.pop("source_id", "s1"),
                source_name=kw.pop("source_name", "Src"))
    base.update(kw)
    return MediaItem(**base)


class FakeProvider:
    provider_type = "stalker"

    def __init__(self, sid="s1", sname="Src", live=None, vod=None, series=None, fail=False):
        self.source_id = sid; self.source_name = sname
        self._live = live or []; self._vod = vod or []; self._series = series or []; self._fail = fail

    def live_streams(self, category_id=None):
        if self._fail: raise RuntimeError("boom")
        return self._live

    def vod_streams(self, category_id=None):
        if self._fail: raise RuntimeError("boom")
        return self._vod

    def series(self, category_id=None):
        if self._fail: raise RuntimeError("boom")
        return self._series


SAMPLE = [
    mk("World News", MediaKind.LIVE, id="1", category_name="News", group="News", tvg_id="world.news"),
    mk("Sports Arena", MediaKind.LIVE, id="2", category_name="Sports", group="Sports"),
    mk("Drama Film", MediaKind.MOVIE, id="3", category_name="Movies", year="2020", rating=8.5, stream_id="3"),
    mk("Action Film", MediaKind.MOVIE, id="4", category_name="Movies", year="2019", rating=6.0, stream_id="4"),
    mk("The Show", MediaKind.SERIES, id="5", category_name="Drama", year="2021", rating=9.0, stream_id="5"),
]


class TestNormalizeKind(unittest.TestCase):
    def test_aliases(self):
        self.assertEqual(normalize_kind("live"), "live")
        self.assertEqual(normalize_kind("tv"), "live")
        self.assertEqual(normalize_kind("vod"), "movie")
        self.assertEqual(normalize_kind("movies"), "movie")
        self.assertEqual(normalize_kind("film"), "movie")
        self.assertEqual(normalize_kind("series"), "series")
        self.assertEqual(normalize_kind("episodes"), "episode")
        self.assertEqual(normalize_kind("all"), ANY_KIND)
        self.assertEqual(normalize_kind(None), ANY_KIND)
        self.assertEqual(normalize_kind(MediaKind.MOVIE), "movie")


class TestFiltering(unittest.TestCase):
    def test_name(self):
        self.assertEqual(len(filter_items(SAMPLE, SearchQuery(name="film"))), 2)
        self.assertEqual(len(filter_items(SAMPLE, SearchQuery(name="world news"))), 1)
        self.assertEqual(len(filter_items(SAMPLE, SearchQuery(name="nope"))), 0)

    def test_kind(self):
        self.assertEqual(len(filter_items(SAMPLE, SearchQuery(kind="live"))), 2)
        self.assertEqual(len(filter_items(SAMPLE, SearchQuery(kind="movie"))), 2)
        self.assertEqual(len(filter_items(SAMPLE, SearchQuery(kind="series"))), 1)
        self.assertEqual(len(filter_items(SAMPLE, SearchQuery(kind="all"))), len(SAMPLE))

    def test_category_and_group(self):
        self.assertEqual(len(filter_items(SAMPLE, SearchQuery(category="Movies"))), 2)
        self.assertEqual(len(filter_items(SAMPLE, SearchQuery(category_id="Movies"))), 2)
        self.assertEqual(len(filter_items(SAMPLE, SearchQuery(category_name="News"))), 1)
        self.assertEqual(len(filter_items(SAMPLE, SearchQuery(group="Sports"))), 1)

    def test_year(self):
        self.assertEqual(len(filter_items(SAMPLE, SearchQuery(year=2020))), 1)
        self.assertEqual(len(filter_items(SAMPLE, SearchQuery(year="2019"))), 1)
        self.assertEqual(len(filter_items(SAMPLE, SearchQuery(year=1999))), 0)

    def test_rating(self):
        self.assertEqual(len(filter_items(SAMPLE, SearchQuery(min_rating=7.0))), 2)  # 8.5 + 9.0
        self.assertEqual(len(filter_items(SAMPLE, SearchQuery(max_rating=7.0))), 1)  # 6.0 (None مُستبعد)
        self.assertEqual(len(filter_items(SAMPLE, SearchQuery(min_rating=10))), 0)

    def test_combined(self):
        q = SearchQuery(kind="movie", min_rating=7.0, year=2020)
        self.assertEqual(len(filter_items(SAMPLE, q)), 1)

    def test_match_source(self):
        self.assertTrue(match_item(SAMPLE[0], SearchQuery(source_id="s1")))
        self.assertFalse(match_item(SAMPLE[0], SearchQuery(source_id="other")))


class TestSearchEngine(unittest.TestCase):
    def _engine(self, **kw):
        prov = FakeProvider(live=[SAMPLE[0], SAMPLE[1]], vod=[SAMPLE[2], SAMPLE[3]], series=[SAMPLE[4]])
        return SearchEngine([prov], **kw)

    def test_search_within_source_all_kinds(self):
        res = self._engine().search(SearchQuery(kind="all"))
        self.assertEqual(res.total, 5)
        self.assertEqual(len(res.items), 5)

    def test_search_kind_filter(self):
        self.assertEqual(self._engine().search(SearchQuery(kind="movie")).total, 2)
        self.assertEqual(self._engine().search(SearchQuery(kind="live")).total, 2)
        self.assertEqual(self._engine().search(SearchQuery(kind="series")).total, 1)

    def test_search_name(self):
        res = self._engine().search(SearchQuery(name="film"))
        self.assertEqual(res.total, 2)

    def test_overrides(self):
        res = self._engine().search(kind="movie", name="Drama")
        self.assertEqual(res.total, 1)

    def test_query_alias(self):
        self.assertEqual(SearchQuery.from_dict({"query": "x"}).name, "x")

    def test_across_multiple_sources_threaded(self):
        p1 = FakeProvider(sid="a", live=[mk("Alpha", source_id="a")])
        p2 = FakeProvider(sid="b", live=[mk("Beta", source_id="b")], vod=[mk("BetaMovie", MediaKind.MOVIE, source_id="b", stream_id="x")])
        eng = SearchEngine([p1, p2], max_workers=4)
        res = eng.search(SearchQuery(kind="live"))
        self.assertEqual(res.total, 2)
        self.assertEqual(sorted(i.name for i in res.items), ["Alpha", "Beta"])
        self.assertEqual(len(res.sources_searched), 2)

    def test_source_filter(self):
        p1 = FakeProvider(sid="a", live=[mk("Alpha", source_id="a")])
        p2 = FakeProvider(sid="b", live=[mk("Beta", source_id="b")])
        eng = SearchEngine([p1, p2])
        res = eng.search(SearchQuery(kind="live", source_id="a"))
        self.assertEqual(res.total, 1)
        self.assertEqual(res.items[0].name, "Alpha")
        res2 = eng.search(SearchQuery(kind="live", source_ids=["b"]))
        self.assertEqual(res2.items[0].name, "Beta")

    def test_errors_isolated(self):
        good = FakeProvider(sid="a", live=[mk("Alpha", source_id="a")])
        bad = FakeProvider(sid="b", fail=True)
        eng = SearchEngine([good, bad])
        res = eng.search(SearchQuery(kind="live"))
        self.assertEqual(res.total, 1)            # المصدر الجيد نجح
        self.assertEqual(len(res.errors), 1)      # المصدر الفاشل مُسجّل

    def test_search_async(self):
        fut = self._engine().search_async(SearchQuery(kind="movie"))
        res = fut.result(timeout=5)
        self.assertEqual(res.total, 2)

    def test_from_sources_m3u(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "list.m3u")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("#EXTM3U\n#EXTINF:-1 group-title=\"News\" tvg-logo=\"x\",Ch One\nhttp://x/1\n"
                         "#EXTINF:-1 group-title=\"Sports\",Ch Two\nhttp://x/2\n")
            src = Source(name="M", type=SourceType.M3U, url=p, id="m3u1")
            eng = SearchEngine.from_sources([src])
            res = eng.search(SearchQuery(name="Ch"))
            self.assertEqual(res.total, 2)
            self.assertTrue(all(i.source_id == "m3u1" for i in res.items))
            # فلتر مجموعة
            self.assertEqual(eng.search(SearchQuery(group="News")).total, 1)


class TestSavedFilters(unittest.TestCase):
    def test_crud(self):
        with tempfile.TemporaryDirectory() as d:
            store = SavedFilterStore(os.path.join(d, "filters.json"))
            q = SearchQuery(kind="movie", min_rating=7.0, year=2020)
            sf = store.save("Drama 2020", q, description="x")
            self.assertEqual(sf.name, "Drama 2020")
            self.assertEqual(sf.to_query().kind, "movie")
            self.assertEqual(sf.to_query().min_rating, 7.0)
            # list + get
            self.assertEqual(len(store.list()), 1)
            self.assertIsNotNone(store.get("Drama 2020"))
            self.assertIsNotNone(store.get(sf.id))
            # update
            store.update(sf.id, description="updated", query={"kind": "series"})
            self.assertEqual(store.get(sf.id).description, "updated")
            self.assertEqual(store.get(sf.id).to_query().kind, "series")
            # delete
            self.assertTrue(store.delete(sf.id))
            self.assertEqual(store.list(), [])

    def test_persistence_reload(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "f.json")
            s1 = SavedFilterStore(path); s1.save("X", {"kind": "live"})
            s2 = SavedFilterStore(path)
            self.assertEqual(len(s2.list()), 1)
            self.assertEqual(s2.list()[0].name, "X")

    def test_saved_filter_to_query(self):
        sf = SavedFilter(name="x", query={"name": "a", "kind": "movie"}, source_ids=["s1"])
        q = sf.to_query()
        self.assertEqual(q.name, "a"); self.assertEqual(q.kind, "movie"); self.assertEqual(q.source_ids, ["s1"])

    def test_corrupt_file_no_crash(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "f.json")
            with open(p, "w") as fh:
                fh.write("{ bad json ")
            store = SavedFilterStore(p)
            self.assertEqual(store.list(), [])


class TestSearchSafety(unittest.TestCase):
    def test_source_errors_redacted(self):
        class LeakyProvider(FakeProvider):
            def live_streams(self, category_id=None):
                raise RuntimeError(
                    "failed http://host.example/get.php?username=u1&password=SECRET1 "
                    "token=SECRET2")
        eng = SearchEngine([LeakyProvider(sid="b")])
        res = eng.search(SearchQuery(kind="live"))
        self.assertEqual(len(res.errors), 1)
        self.assertNotIn("SECRET1", res.errors[0].error)
        self.assertNotIn("SECRET2", res.errors[0].error)
        self.assertNotIn("u1", res.errors[0].error)

    def test_fetch_text_rejects_non_http_scheme(self):
        for url in ("ftp://x.example/list.m3u", "file:///etc/passwd"):
            with self.assertRaises(ValueError):
                search_mod._fetch_text(url)

    def test_saved_filters_file_is_0600(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "filters.json")
            SavedFilterStore(path).save("X", {"kind": "live"})
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
