# -*- coding: utf-8 -*-
"""اختبارات player.subtitles (SubDL + مدمجة/خارجية + ASS/SSA→SRT + إعدادات الترجمة)."""
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PROJECT_ROOT))
sys.path.insert(0, PROJECT_ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from MultiPortalPlayer.player.subtitles import (  # noqa: E402
    DownloadedSubtitle, EmbeddedSubtitle, SubDLClient, SubDLError, SubtitleColor,
    SubtitleFormat, SubtitlePosition, SubtitleSettings, SubtitleSource, SubtitleToolUnavailable,
    SubtitleTrack, apply_delay, apply_settings_to_srt, ass_to_srt, clean_ass_text, collect_tracks,
    SUBDL_DEFAULT_API_KEY, load_subdl_api_key,
    convert_to_srt, detect_format, ffprobe_subtitle_streams, format_timestamp, list_subtitle_files,
    ms_to_srt, parse_timestamp, shift_srt,
)
from mock_server import MockHTTPServer  # noqa: E402
from MultiPortalPlayer.player import subtitles as subs_mod  # noqa: E402

ASS_SAMPLE = """[Script Info]
Title: Test
ScriptType: v4.00+
[V4+ Styles]
Format: Name, Fontname, Fontsize
Style: Default,Arial,20
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.00,0:00:03.50,Default,,0,0,0,,Hello\\NWorld
Dialogue: 0,0:00:05.00,0:00:07.00,Default,,0,0,0,,{\\i1}Styled{\\i0} text
Dialogue: 0,0:00:02.00,0:00:04.00,Default,,0,0,0,,Second karaoke {\\k20}word
"""

SSA_SAMPLE = """[Script Info]
Title: SSA
[V4 Styles]
Format: Name, Fontname
Style: Default,Arial
[Events]
Format: Marked=0, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: Marked=0,0:00:01.00,0:00:02.00,Default,,0,0,0,,SSA line
"""

SRT_SAMPLE = """1
00:00:01,000 --> 00:00:03,000
Hello

2
00:00:05,000 --> 00:00:06,500
World
"""

VTT_SAMPLE = """WEBVTT

00:01.000 --> 00:03.000
Hello VTT

00:00:05.000 --> 00:00:06.000 align:start position:0%
World VTT
"""


class TestFormatDetection(unittest.TestCase):
    def test_detect(self):
        self.assertIs(detect_format(ASS_SAMPLE), SubtitleFormat.ASS)
        self.assertIs(detect_format(SSA_SAMPLE), SubtitleFormat.SSA)
        self.assertIs(detect_format(SRT_SAMPLE), SubtitleFormat.SRT)
        self.assertIs(detect_format(VTT_SAMPLE), SubtitleFormat.VTT)
        self.assertIs(detect_format("movie.srt"), SubtitleFormat.SRT)
        self.assertIs(detect_format("movie.ass"), SubtitleFormat.ASS)
        self.assertIs(detect_format("movie.vtt"), SubtitleFormat.VTT)
        self.assertIs(detect_format(""), SubtitleFormat.UNKNOWN)


class TestTimestamps(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_timestamp("00:00:01,000"), 1000)
        self.assertEqual(parse_timestamp("00:00:01.500"), 1500)
        self.assertEqual(parse_timestamp("0:00:01.50"), 1500)   # ASS centiseconds
        self.assertEqual(parse_timestamp("01:00,000"), 60000)   # MM:SS
        self.assertEqual(parse_timestamp("00:00:00,000"), 0)
        self.assertEqual(parse_timestamp("bogus"), 0)

    def test_format(self):
        self.assertEqual(format_timestamp(1000), "00:00:01,000")
        self.assertEqual(ms_to_srt(1500), "00:00:01,500")
        self.assertEqual(format_timestamp(3600000 + 61000, "."), "01:01:01.000")
        self.assertEqual(format_timestamp(-5), "00:00:00,000")  # لا يهبط تحت 0


class TestAssToSrt(unittest.TestCase):
    def test_ass_to_srt(self):
        srt = ass_to_srt(ASS_SAMPLE)
        # ترتيب حسب البداية
        self.assertIn("1\n00:00:01,000 --> 00:00:03,500\nHello\nWorld", srt)
        # تنظيف وسوم التنسيق {\i1} و karaoke
        self.assertNotIn("{\\i1}", srt)
        self.assertNotIn("{\\k20}", srt)
        self.assertIn("Styled text", srt)
        self.assertIn("Second karaoke word", srt)
        # موضع العنصر الثاني بعد الفرز
        lines = srt.strip().split("\n")
        self.assertIn("Second karaoke word", srt)

    def test_ssa(self):
        srt = ass_to_srt(SSA_SAMPLE)
        self.assertIn("00:00:01,000 --> 00:00:02,000", srt)
        self.assertIn("SSA line", srt)

    def test_clean_ass_text(self):
        self.assertEqual(clean_ass_text("a\\Nb"), "a\nb")
        self.assertEqual(clean_ass_text("x{\\i1}y{\\i0}"), "xy")
        self.assertEqual(clean_ass_text("k{\\k20}word"), "kword")

    def test_convert_to_srt(self):
        self.assertEqual(convert_to_srt(ASS_SAMPLE, SubtitleFormat.ASS), ass_to_srt(ASS_SAMPLE))
        self.assertIn("Hello", convert_to_srt(SRT_SAMPLE, "srt"))
        v = convert_to_srt(VTT_SAMPLE, "vtt")
        self.assertIn("Hello VTT", v)
        self.assertIn("00:00:01,000 --> 00:00:03,000", v)  # MM:SS → HH:MM:SS


class TestDelay(unittest.TestCase):
    def test_shift_srt_positive(self):
        out = shift_srt(SRT_SAMPLE, 1.0)
        self.assertIn("00:00:02,000 --> 00:00:04,000", out)
        self.assertIn("00:00:06,000 --> 00:00:07,500", out)

    def test_shift_srt_negative_clamped(self):
        out = shift_srt(SRT_SAMPLE, -10.0)
        self.assertIn("00:00:00,000 --> 00:00:00,000", out)  # لا يهبط تحت 0

    def test_apply_delay(self):
        self.assertEqual(apply_delay(SRT_SAMPLE, 0.5), shift_srt(SRT_SAMPLE, 0.5))


class TestSubtitleSettings(unittest.TestCase):
    def test_defaults(self):
        s = SubtitleSettings()
        self.assertTrue(s.enabled)
        self.assertEqual(s.language, "en")
        self.assertEqual(s.total_delay_ms, 0)
        self.assertEqual(s.font_size, 28)
        self.assertIs(s.color, SubtitleColor.WHITE)
        self.assertIs(s.position, SubtitlePosition.BOTTOM)

    def test_setters(self):
        s = SubtitleSettings()
        s.set_language("AR"); self.assertEqual(s.language, "ar")
        s.set_delay_ms(500); self.assertEqual(s.total_delay_ms, 500)
        s.set_delay_seconds(1.0); self.assertEqual(s.total_delay_ms, 1500)  # +1000
        self.assertEqual(s.total_offset_seconds, 1.5)
        s.set_font_size(40); self.assertEqual(s.font_size, 40)
        s.set_color("yellow"); self.assertIs(s.color, SubtitleColor.YELLOW)
        s.set_color("custom", "#FF0000"); self.assertIs(s.color, SubtitleColor.CUSTOM); self.assertEqual(s.custom_color_hex, "#FF0000")
        s.set_position("top"); self.assertIs(s.position, SubtitlePosition.TOP)
        s.enabled = False; self.assertFalse(s.enabled)

    def test_to_player_args(self):
        s = SubtitleSettings(language="ar", delay_ms=200, font_size=30, color=SubtitleColor.YELLOW)
        args = s.to_player_args()
        self.assertTrue(args["subtitles_enabled"])
        self.assertEqual(args["subtitle_language"], "ar")
        self.assertEqual(args["subtitle_delay_ms"], 200)
        self.assertEqual(args["subtitle_font_size"], 30)
        self.assertEqual(args["subtitle_color"], "yellow")
        self.assertEqual(args["subtitle_position"], "bottom")

    def test_apply_settings_to_srt(self):
        s = SubtitleSettings(delay_ms=1000, sync_offset_seconds=0.5)  # +1.5s
        out = apply_settings_to_srt(SRT_SAMPLE, s)
        self.assertIn("00:00:02,500 --> 00:00:04,500", out)

    def test_save_load(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "sub.json")
            s = SubtitleSettings(language="fr", font_size=36, color=SubtitleColor.BLUE, delay_ms=100)
            s.save(p)
            s2 = SubtitleSettings.load(p)
            self.assertEqual(s2.language, "fr")
            self.assertEqual(s2.font_size, 36)
            self.assertIs(s2.color, SubtitleColor.BLUE)
            self.assertEqual(s2.delay_ms, 100)


class TestTracks(unittest.TestCase):
    def test_embedded_and_external(self):
        emb = EmbeddedSubtitle(stream_index=2, codec="subrip", language="eng", title="English", default=True)
        t = SubtitleTrack(source=SubtitleSource.EMBEDDED, embedded=emb, language="en")
        self.assertTrue(t.is_embedded)
        tracks = collect_tracks(embedded=[emb], external_files=["/x/a.srt"], extra_tracks=[t])
        self.assertEqual(len(tracks), 3)
        self.assertTrue(any(x.source is SubtitleSource.EMBEDDED for x in tracks))
        self.assertTrue(any(x.source is SubtitleSource.EXTERNAL for x in tracks))

    def test_list_subtitle_files(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "a.srt"), "w").close()
            open(os.path.join(d, "b.ass"), "w").close()
            open(os.path.join(d, "c.txt"), "w").close()
            files = list_subtitle_files(d)
            self.assertEqual(len(files), 2)
            self.assertTrue(any(f.format is SubtitleFormat.SRT for f in files))

    def test_ffprobe_unavailable(self):
        with self.assertRaises(SubtitleToolUnavailable):
            ffprobe_subtitle_streams("/nope", ffprobe="definitely-not-ffprobe-xyz")


# ---------------------------------------------------------------------------
# SubDL
# ---------------------------------------------------------------------------

def _zip_bytes(name, data):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, data)
    return buf.getvalue()


def subdl_responder(req, raw):
    path = req["path"]; q = req["query"]
    if path.endswith("/subtitles"):
        body = {"status": True, "results": [], "subtitles": [
            {"name": "Film.2020", "release_name": "Film.2020.1080p", "language": "EN",
             "format": "srt", "download_url": req.get("base", "") + "/dl/sub.srt",
             "url": None, "season": None, "episode": None},
            {"name": "Film", "language": "ar", "url": "/dl/sub2.zip", "format": "srt"},
        ]}
        # احفظ الاستعلام للفحص
        SUBDL_CAPTURE.clear(); SUBDL_CAPTURE.update(q)
        return 200, json.dumps(body).encode(), {}
    if path.endswith("/dl/sub.srt"):
        return 200, SRT_SAMPLE.encode(), {"Content-Type": "text/plain"}
    if path.endswith("/dl/sub2.zip"):
        return 200, _zip_bytes("Film.srt", SRT_SAMPLE), {"Content-Type": "application/zip"}
    if path.endswith("/dl/packed.zip"):
        return 200, _zip_bytes("inner/movie.ass", ASS_SAMPLE), {"Content-Type": "application/zip"}
    return 404, b"no", {}


SUBDL_CAPTURE = {}


def make_subdl(srv, **kw):
    return SubDLClient(api_key="KEY", base_url=srv.base_url + "/api/v1", download_base_url=srv.base_url,
                       timeout=5, retries=0, **kw)


class TestSubDL(unittest.TestCase):
    def test_search(self):
        with MockHTTPServer(subdl_responder) as srv:
            c = make_subdl(srv, language="en")
            res = c.search_subtitles(title="Film", year=2020, language="EN", type="movie")
            self.assertGreaterEqual(len(res), 1)
            self.assertEqual(res[0].language, "en")
            self.assertEqual(res[0].format, SubtitleFormat.SRT)
            # الاستعلام
            self.assertEqual(SUBDL_CAPTURE.get("api_key"), "KEY")
            self.assertEqual(SUBDL_CAPTURE.get("film_name"), "Film")
            self.assertEqual(SUBDL_CAPTURE.get("year"), "2020")
            self.assertEqual(SUBDL_CAPTURE.get("languages"), "en")

    def test_search_tv_season_episode(self):
        with MockHTTPServer(subdl_responder) as srv:
            c = make_subdl(srv)
            c.search_subtitles(film_name="Show", type="tv", season_number=1, episode_number=2, imdb_id="tt1")
            self.assertEqual(SUBDL_CAPTURE.get("type"), "tv")
            self.assertEqual(SUBDL_CAPTURE.get("season_number"), "1")
            self.assertEqual(SUBDL_CAPTURE.get("episode_number"), "2")
            self.assertEqual(SUBDL_CAPTURE.get("imdb_id"), "tt1")

    def test_search_languages_list(self):
        with MockHTTPServer(subdl_responder) as srv:
            make_subdl(srv).search_subtitles(title="x", languages=["en", "ar"])
            self.assertIn("en", SUBDL_CAPTURE.get("languages", ""))
            self.assertIn("ar", SUBDL_CAPTURE.get("languages", ""))

    def test_search_status_false_raises(self):
        def bad(req, raw):
            return 200, json.dumps({"status": False, "error": "nope"}).encode(), {}
        with MockHTTPServer(bad) as srv:
            with self.assertRaises(SubDLError):
                make_subdl(srv).search_subtitles(title="x")

    def test_download_direct_srt(self):
        with MockHTTPServer(subdl_responder) as srv:
            with tempfile.TemporaryDirectory() as d:
                c = make_subdl(srv)
                url = srv.base_url + "/dl/sub.srt"
                out = c.download_subtitle(url, output_dir=d)
                self.assertIsInstance(out[0], DownloadedSubtitle)
                self.assertTrue(os.path.exists(out[0].path))
                self.assertIn("Hello", out[0].data)
                self.assertEqual(out[0].format, SubtitleFormat.SRT)

    def test_download_zip_unpack(self):
        with MockHTTPServer(subdl_responder) as srv:
            with tempfile.TemporaryDirectory() as d:
                out = make_subdl(srv).download_subtitle(srv.base_url + "/dl/packed.zip", output_dir=d)
                self.assertTrue(out)
                self.assertTrue(any(o.format in (SubtitleFormat.ASS, SubtitleFormat.SRT) for o in out))
                self.assertTrue(out[0].raw_files)  # أسماء ملفات ZIP الأصلية

    def test_download_convert_to_srt(self):
        with MockHTTPServer(subdl_responder) as srv:
            with tempfile.TemporaryDirectory() as d:
                out = make_subdl(srv).download_subtitle(srv.base_url + "/dl/packed.zip", output_dir=d,
                                                        convert_to_srt_format=True)
                # ASS → SRT ملف إضافي
                self.assertTrue(any(o.srt_path for o in out) or any(o.format is SubtitleFormat.SRT for o in out))

    def test_download_from_result(self):
        with MockHTTPServer(subdl_responder) as srv:
            with tempfile.TemporaryDirectory() as d:
                c = make_subdl(srv)
                results = c.search_subtitles(title="Film")
                self.assertTrue(results)
                out = c.download_subtitle(results[0], output_dir=d)
                self.assertTrue(out)

    def test_search_async(self):
        with MockHTTPServer(subdl_responder) as srv:
            c = make_subdl(srv)
            fut = c.search_async(title="Film")
            self.assertGreaterEqual(len(fut.result(timeout=5)), 1)



class TestSubDLKeyFile(unittest.TestCase):
    def _isolated(self, data_dir):
        env = mock.patch.dict(os.environ, {"MULTIPORTALPLAYER_DATA_DIR": data_dir}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("SUBDL_API_KEY", None)
        os.environ.pop("SUBDL_API_KEY_FILE", None)

    def test_no_default_key_and_missing_search_error(self):
        self.assertEqual(SUBDL_DEFAULT_API_KEY, "")
        with tempfile.TemporaryDirectory() as d:
            self._isolated(d)
            client = SubDLClient(base_url="http://127.0.0.1:1")
            self.assertEqual(client.api_key, "")
            with self.assertRaises(SubDLError) as ctx:
                client.search_subtitles(title="Film")
            self.assertIn("subdl_key.txt", str(ctx.exception))

    def test_key_file_formats(self):
        cases = [
            ("# تعليق\nBAREKEY123\n", "BAREKEY123"),
            ("SUBDL_API_KEY=EQKEY123\n", "EQKEY123"),
            ("api_key: COLONKEY123\n", "COLONKEY123"),
            ('SUBDL_API_KEY="QUOTED KEY"\n', None),  # مسافة داخل الاقتباس: ليست مفتاحاً صالحاً
            ("# c\nsubdl_api_key='SINGLEKEY' # comment\n", "SINGLEKEY"),
            ('api_key="DOUBLEKEY"\n', "DOUBLEKEY"),
            ("other=value\nAFTERKEY\n", "AFTERKEY"),
        ]
        with tempfile.TemporaryDirectory() as d:
            self._isolated(d)
            for content, expected in cases:
                path = os.path.join(d, "key.txt")
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(content)
                self.assertEqual(load_subdl_api_key(path), expected or "", content)

    def test_key_file_priorities(self):
        with tempfile.TemporaryDirectory() as d:
            self._isolated(d)
            explicit = os.path.join(d, "explicit.txt")
            env_file = os.path.join(d, "env.txt")
            with open(explicit, "w") as fh:
                fh.write("EXPLICITFILE")
            with open(env_file, "w") as fh:
                fh.write("ENVFILE")
            with open(os.path.join(d, "subdl.txt"), "w") as fh:
                fh.write("DATADIR2")
            with open(os.path.join(d, "api_key.txt"), "w") as fh:
                fh.write("DATADIR3")
            # مجلد البيانات: subdl.txt قبل api_key.txt عند غياب subdl_key.txt
            self.assertEqual(load_subdl_api_key(), "DATADIR2")
            with open(os.path.join(d, "subdl_key.txt"), "w") as fh:
                fh.write("DATADIR1")
            self.assertEqual(load_subdl_api_key(), "DATADIR1")
            os.environ["SUBDL_API_KEY_FILE"] = env_file
            self.assertEqual(load_subdl_api_key(), "ENVFILE")
            self.assertEqual(load_subdl_api_key(explicit), "EXPLICITFILE")

    def test_client_key_priority_chain(self):
        with tempfile.TemporaryDirectory() as d:
            self._isolated(d)
            with open(os.path.join(d, "subdl_key.txt"), "w") as fh:
                fh.write("FILEKEY")
            settings = SubtitleSettings(subdl_api_key="SETTINGSKEY")
            self.assertEqual(SubDLClient.from_settings(settings).api_key, "SETTINGSKEY")
            self.assertEqual(SubDLClient().api_key, "FILEKEY")
            os.environ["SUBDL_API_KEY"] = "ENVKEY"
            self.assertEqual(SubDLClient.from_settings(settings).api_key, "ENVKEY")
            self.assertEqual(
                SubDLClient.from_settings(settings, api_key="EXPLICITKEY").api_key,
                "EXPLICITKEY")
            self.assertEqual(SubDLClient(api_key="EXPLICITKEY").api_key, "EXPLICITKEY")


class TestSubtitleSettingsSecret(unittest.TestCase):
    def test_to_dict_masks_key_but_save_keeps_it_0600(self):
        s = SubtitleSettings(language="ar", subdl_api_key="SECRETKEY123")
        masked = s.to_dict()
        self.assertEqual(masked["subdl_api_key"], "***")
        self.assertNotIn("SECRETKEY123", json.dumps(masked))
        self.assertEqual(s.to_dict(include_secret=True)["subdl_api_key"], "SECRETKEY123")
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sub.json")
            s.save(path)
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            self.assertEqual(SubtitleSettings.load(path).subdl_api_key, "SECRETKEY123")


class TestSubDLDownloadLimits(unittest.TestCase):
    def test_non_http_scheme_rejected(self):
        client = SubDLClient(api_key="K", base_url="http://x")
        for url in ("ftp://x.example/sub.srt", "file:///etc/passwd"):
            with self.assertRaises(SubDLError):
                client.download_subtitle(url, output_dir=tempfile.mkdtemp())

    def _zip_server(self, members):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for name, data in members:
                z.writestr(name, data)
        payload = buf.getvalue()
        return MockHTTPServer(lambda req, raw: (200, payload, {"Content-Type": "application/zip"}))

    def test_zip_duplicate_names_renamed_not_overwritten(self):
        members = [("a/movie.srt", SRT_SAMPLE), ("b/movie.srt", SRT_SAMPLE.replace("Hello", "Other"))]
        with self._zip_server(members) as srv, tempfile.TemporaryDirectory() as d:
            out = make_subdl(srv).download_subtitle(srv.base_url + "/dl/packed.zip", output_dir=d)
            names = sorted(os.path.basename(o.path) for o in out)
            self.assertEqual(names, ["movie.srt", "movie_1.srt"])
            contents = sorted(o.data for o in out)
            self.assertTrue(any("Hello" in c for c in contents))
            self.assertTrue(any("Other" in c for c in contents))

    def test_zip_member_limit(self):
        members = [("a.srt", SRT_SAMPLE), ("b.srt", SRT_SAMPLE), ("c.srt", SRT_SAMPLE)]
        with self._zip_server(members) as srv, tempfile.TemporaryDirectory() as d:
            with mock.patch.object(subs_mod, "MAX_SUBTITLE_ZIP_MEMBERS", 2):
                with self.assertRaises(SubDLError):
                    make_subdl(srv).download_subtitle(srv.base_url + "/dl/packed.zip", output_dir=d)
            self.assertEqual(os.listdir(d), [])

    def test_zip_per_file_limit(self):
        members = [("big.srt", "x" * 5000)]
        with self._zip_server(members) as srv, tempfile.TemporaryDirectory() as d:
            with mock.patch.object(subs_mod, "MAX_SUBTITLE_FILE_BYTES", 1024):
                with self.assertRaises(SubDLError):
                    make_subdl(srv).download_subtitle(srv.base_url + "/dl/packed.zip", output_dir=d)
            self.assertEqual(os.listdir(d), [])

    def test_download_total_limit(self):
        with MockHTTPServer(subdl_responder) as srv, tempfile.TemporaryDirectory() as d:
            with mock.patch.object(subs_mod, "MAX_SUBTITLE_DOWNLOAD_BYTES", 16):
                with self.assertRaises(SubDLError):
                    make_subdl(srv).download_subtitle(srv.base_url + "/dl/sub.srt", output_dir=d)


if __name__ == "__main__":
    unittest.main()


class TestCleanFilmTitle(unittest.TestCase):
    def test_english_noise_removed(self):
        from MultiPortalPlayer.player.subtitles import clean_film_title
        self.assertEqual(clean_film_title(
            "[AR] The Matrix (1999) 1080p BluRay x264 Arabic Subbed"),
            ("The Matrix", 1999))
        self.assertEqual(clean_film_title(
            "Inception.2010.2160p.WEB-DL.HEVC"), ("Inception", 2010))
    def test_arabic_kept_cleaned(self):
        from MultiPortalPlayer.player.subtitles import clean_film_title
        title, year = clean_film_title("EGYPT | فيلم عربي (1954) HD")
        self.assertEqual(year, 1954)
        self.assertNotIn("HD", title)
