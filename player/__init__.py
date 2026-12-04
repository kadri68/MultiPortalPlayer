# -*- coding: utf-8 -*-
"""
طبقة المشغل (player) — المرحلة 3.

- `stream_url` : بناء/تمرير روابط التشغيل لمشغلات Enigma2 (exteplayer3/ServiceApp/gstplayer/النظام).
- `resume`     : استئناف المشاهدة فوق `storage`.
- `subtitles`  : الترجمة (SubDL + مدمجة + تحويل ASS/SSA→SRT + خصائص الترجمة).
"""
from __future__ import annotations

try:
    from .stream_url import (  # noqa: F401
        PlayerMode, StreamPlayback, resolve_player_mode, build_service_reference,
        service_reference_with_headers, enigma_service_reference, append_headers_to_url,
        make_playback, from_media_item, resolve_player_url, play,
    )
    from .resume import (  # noqa: F401
        ResumeManager, ResumeChoice, key_for_movie, key_for_episode, key_for_m3u, key_for_media_item,
    )
    from .subtitles import (  # noqa: F401
        SubtitleFormat, SubtitleTrack, EmbeddedSubtitle, SubtitleSettings, SubtitleColor, SubtitlePosition,
        SubtitleSource, SubDLClient, SubDLResult, DownloadedSubtitle, SubtitleFile,
        ass_to_srt, convert_to_srt, detect_format, shift_srt, apply_delay,
    )
except ImportError:  # pragma: no cover
    pass

__all__ = [
    "PlayerMode", "StreamPlayback", "resolve_player_mode", "build_service_reference",
    "service_reference_with_headers", "enigma_service_reference", "append_headers_to_url",
    "make_playback", "from_media_item", "resolve_player_url", "play",
    "ResumeManager", "ResumeChoice", "key_for_movie", "key_for_episode", "key_for_m3u", "key_for_media_item",
    "SubtitleFormat", "SubtitleTrack", "EmbeddedSubtitle", "SubtitleSettings", "SubtitleColor",
    "SubtitlePosition", "SubtitleSource", "SubDLClient", "SubDLResult", "DownloadedSubtitle", "SubtitleFile",
    "ass_to_srt", "convert_to_srt", "detect_format", "shift_srt", "apply_delay",
]
