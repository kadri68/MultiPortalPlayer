# -*- coding: utf-8 -*-
"""
محاكاة تجريبية (headless) لـ MultiPortalPlayer **بدون Enigma2**.

تشغّل الشاشات فعلياً على النموذج الموحّد + المصادر + البحث + المفضلة + الاستئناف + الترجمة،
تتحقق من نجاح التطبيق (sanity checks)، وتُخرج نماذج JSON + لقطات شاشة FHD.

لا تتطلب `enigma`. لا تضمن البث الحي؛ لا تعتمد على شبكة (مصدر M3U العربي يسقط آمناً).
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from typing import Any, Dict, List, Optional

# سماح التشغيل المباشر
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, _HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, os.path.dirname(_ROOT))
    sys.path.insert(0, _ROOT)

try:
    from ..models import Source, SourceType
    from ..m3u_parser import parse_m3u
    from ..storage import Storage
    from ..search import SearchEngine, SearchQuery, filter_items
    from ..m3u_auto import arabic_m3u_source, M3UAutoUpdater, ARABIC_M3U_URL
    from ..player.resume import ResumeManager, key_for_media_item
    from ..player.subtitles import SubtitleSettings, SUBDL_DEFAULT_API_KEY
    from ..providers.media import MediaItem, MediaKind
    from ..ui.portals_screen import PortalScreen
    from ..ui.media_screen import MediaScreen
    from ..ui.subtitles_screen import SubtitlesScreen
    from ..ui.about_screen import AboutScreen
    from ..developer import developer_info
except ImportError:  # pragma: no cover
    from models import Source, SourceType  # type: ignore
    from m3u_parser import parse_m3u  # type: ignore
    from storage import Storage  # type: ignore
    from search import SearchEngine, SearchQuery, filter_items  # type: ignore
    from m3u_auto import arabic_m3u_source, M3UAutoUpdater, ARABIC_M3U_URL  # type: ignore
    from player.resume import ResumeManager, key_for_media_item  # type: ignore
    from player.subtitles import SubtitleSettings, SUBDL_DEFAULT_API_KEY  # type: ignore
    from providers.media import MediaItem, MediaKind  # type: ignore
    from ui.portals_screen import PortalScreen  # type: ignore
    from ui.media_screen import MediaScreen  # type: ignore
    from ui.subtitles_screen import SubtitlesScreen  # type: ignore
    from ui.about_screen import AboutScreen  # type: ignore
    from developer import developer_info  # type: ignore

# M3U عربي مدمج للمحاكاة (محتوى محلي حتى لا تعتمد على الشبكة)
DEMO_ARABIC_M3U = """#EXTM3U url-tvg="http://epg.example/ar.xml"
#EXTINF:-1 tvg-id="aljazeera" tvg-logo="http://img/aljazeera.png" group-title="News",الجزيرة
http://stream.example/aljazeera.m3u8
#EXTINF:-1 tvg-id="alarabiya" tvg-logo="http://img/alarabiya.png" group-title="News",العربية
http://stream.example/alarabiya.m3u8
#EXTINF:-1 tvg-id="aljazeeraDoc" group-title="Documentary",الجزيرة وثائقية
http://stream.example/doc.m3u8
#EXTINF:-1 tvg-id="arabicSport" group-title="Sports",قناة رياضة
http://stream.example/sport.m3u8
#EXTINF:-1 tvg-id="generalAr" group-title="General",قناة عامة
http://stream.example/general.m3u8
"""


def _demo_sources(tmp: str) -> List[Source]:
    """مصادر مدمجة للمحاكاة (بدون شبكة)."""
    # M3U محلي
    m3u_path = os.path.join(tmp, "arabic.m3u")
    with open(m3u_path, "w", encoding="utf-8") as fh:
        fh.write(DEMO_ARABIC_M3U)
    return [
        Source(name="بوابة Stalker نموذجية", type=SourceType.STALKER,
               url="http://portal.example/c", mac="00:1A:79:AA:BB:CC", token="DEMO", profile="1", id="stalker-demo"),
        Source(name="Xtream نموذجي", type=SourceType.XTREAM,
               url="http://xtream.example", username="demo", password="demo", id="xtream-demo", enabled=False),
        arabic_m3u_source(url=m3u_path, name="قنوات عربية (مدمجة)", source_id="arabic-m3u"),
        Source(name="قنوات عربية iptv-org (شبكة)", type=SourceType.M3U, url=ARABIC_M3U_URL, id="arabic-iptv-org"),
    ]


def run_simulation(output_dir: Optional[str] = None, make_screenshots: bool = True,
                   screenshots_dir: Optional[str] = None, tmp_dir: Optional[str] = None) -> Dict[str, Any]:
    """تشغيل محاكاة كاملة. يُعاد تقرير + كتابة JSON + لقطات شاشة."""
    tmp = tmp_dir or tempfile.mkdtemp(prefix="mpp_sim_")
    os.makedirs(tmp, exist_ok=True)
    output_dir = output_dir or os.path.join(_ROOT, "simulation", "output")
    os.makedirs(output_dir, exist_ok=True)

    sources = _demo_sources(tmp)
    storage = Storage(os.path.join(tmp, "data"))
    resume = ResumeManager(storage)

    # عناصر تجريبية موحّدة
    items = [
        MediaItem(id="aljazeera", name="الجزيرة", kind=MediaKind.LIVE, provider="m3u", source_id="arabic-m3u",
                  stream_url="http://stream.example/aljazeera.m3u8", group="News", logo="http://img/aljazeera.png", number=1),
        MediaItem(id="alarabiya", name="العربية", kind=MediaKind.LIVE, provider="m3u", source_id="arabic-m3u",
                  stream_url="http://stream.example/alarabiya.m3u8", group="News", number=2),
        MediaItem(id="doc", name="الجزيرة وثائقية", kind=MediaKind.LIVE, provider="m3u", source_id="arabic-m3u",
                  stream_url="http://stream.example/doc.m3u8", group="Documentary", number=3),
        MediaItem(id="film", name="فيلم عربي", kind=MediaKind.MOVIE, provider="xtream", source_id="xtream-demo",
                  stream_url="http://xtream.example/movie/demo/demo/1.mp4", year="2020", rating=8.0, stream_id="1"),
        MediaItem(id="show", name="مسلسل عربي", kind=MediaKind.SERIES, provider="stalker", source_id="stalker-demo",
                  stream_id="77", year="2021"),
    ]

    # استئناف + مفضلة تجريبية
    film_key = key_for_media_item(items[3])
    resume.save(film_key, 600.0, duration_seconds=3600.0, name="فيلم عربي", kind="movie", force=True)
    storage.add_favorite_item(kind="channel", name="الجزيرة", source_id="arabic-m3u", url="http://stream.example/aljazeera.m3u8")

    # البحث المتقدم (داخل مصدر/عبر مصادر) — تصفية مباشرة للمحاكاة headless
    search_all = filter_items(items, SearchQuery(kind="all"))
    search_news = filter_items(items, SearchQuery(group="News"))
    search_movies = filter_items(items, SearchQuery(kind="movie"))

    # الشاشات (headless)
    portal = PortalScreen(session=None, sources=sources, storage=storage)
    media = MediaScreen(session=None, items=items, resume_manager=resume, player_mode="exteplayer3")
    subs = SubtitlesScreen(session=None, settings=SubtitleSettings(language="ar"))
    about = AboutScreen(session=None)

    # تمرير التشغيل + الترجمة
    playback = media.playback_for(items[3], restart=False)
    resume_choice = media.resume_options(items[3])
    sub_delay = subs.adjust_delay_ms(250)

    checks = _sanity_checks(sources, portal, media, subs, about, items, search_all, search_news,
                            search_movies, playback, resume_choice, storage, resume)

    report: Dict[str, Any] = {
        "app": "MultiPortalPlayer",
        "simulation": "headless-demo",
        "ok": all(c["ok"] for c in checks),
        "checks": checks,
        "developer": developer_info(),
        "subdl_default_key_set": bool(SUBDL_DEFAULT_API_KEY),
        "sources": [s.to_dict() for s in sources],
        "screens": {
            "portal": portal.model,
            "media": media.model,
            "subtitles": subs.model,
            "about": about.model,
        },
        "search": {
            "all": len(search_all), "news": len(search_news), "movies": len(search_movies),
        },
        "resume_choice": resume_choice,
        "playback": playback.to_dict(),
        "subtitle_delay_ms": sub_delay,
        "favorites": [f.to_dict() for f in storage.list_favorites()],
        "resume": [r.to_dict() for r in resume.list_resume()],
        "arabic_m3u": {
            "builtin_url": ARABIC_M3U_URL,
            "local_demo_count": parse_m3u(DEMO_ARABIC_M3U).count,
            "note": "مصدر M3U عربي مدمج + تحديث تلقائي + cache آمن؛ الشبكة اختيارية مع سقوط آمن",
        },
    }

    # كتابة JSON
    with open(os.path.join(output_dir, "simulation_report.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)

    # لقطات شاشة
    if make_screenshots:
        shots_dir = screenshots_dir or os.path.join(_ROOT, "screenshots")
        try:
            try:
                from .render_screenshots import render_screenshots  # type: ignore
            except ImportError:
                from render_screenshots import render_screenshots  # type: ignore
            report["screenshots"] = render_screenshots(shots_dir, report=report)
            with open(os.path.join(output_dir, "simulation_report.json"), "w", encoding="utf-8") as fh:
                json.dump(report, fh, ensure_ascii=False, indent=2)
        except Exception as exc:  # noqa: BLE001
            report["screenshots_error"] = str(exc)

    return report


def _sanity_checks(sources, portal, media, subs, about, items, search_all, search_news,
                   search_movies, playback, resume_choice, storage, resume) -> List[Dict[str, Any]]:
    checks = []

    def chk(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    chk("screens constructed without enigma", True)
    chk("sources loaded (unified Source)", len(sources) >= 1, "%d sources" % len(sources))
    chk("portal screen model", portal.model.get("source_count", 0) >= 1)
    chk("media items", len(media.model.get("items", [])) >= 1)
    chk("search all", len(search_all) == len(items), "%d" % len(search_all))
    chk("search filter group", len(search_news) == 2, "%d" % len(search_news))
    chk("search filter kind", len(search_movies) == 1, "%d" % len(search_movies))
    chk("resume saved", resume.has_resume(key_for_media_item(items[3])))
    chk("resume choice", resume_choice.get("has_resume") is True, str(resume_choice.get("mode")))
    chk("playback built", bool(playback.url) and playback.service_reference.startswith("5002:"))
    chk("resume vs restart", playback.extra.get("start_position_seconds") == 600.0, str(playback.extra))
    chk("subtitles settings", subs.settings.language == "ar")
    chk("subtitle delay", subs.settings.delay_ms == 250, str(subs.settings.delay_ms))
    chk("about developer", about.model.get("phone") == "0662692987", about.model.get("email", ""))
    chk("favorite saved", len(storage.list_favorites()) >= 1)
    chk("arabic m3u builtin", ARABIC_M3U_URL.endswith(".m3u"))
    return checks


def main(argv=None) -> int:
    out = os.environ.get("MPP_SIM_OUTPUT")
    report = run_simulation(output_dir=out)
    print(json.dumps({
        "ok": report["ok"],
        "checks": len(report["checks"]),
        "failed": [c["name"] for c in report["checks"] if not c["ok"]],
        "screenshots": report.get("screenshots"),
        "output": os.path.join(out or os.path.join(_ROOT, "simulation", "output"), "simulation_report.json"),
    }, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
