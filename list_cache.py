# -*- coding: utf-8 -*-
"""حفظ قوائم القنوات داخلياً: تُحمَّل مرة وتُقرأ من الجهاز بعدها.

لا إعادة تحميل من الشبكة إلا بطلب المستخدم (زر 0 في شاشة القنوات).
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from typing import Any, Dict, List, Optional, Tuple

_FIELDS = ("id", "name", "provider", "source_id", "source_name",
           "stream_url", "stream_id", "cmd", "category_id",
           "category_name", "group", "logo", "tvg_id", "number",
           "container_extension", "description", "genre", "year",
           "rating", "duration", "added", "series_id", "season", "episode")


def _cache_file(data_dir: str, source_key: str, tab: str) -> str:
    digest = hashlib.sha1(("%s|%s" % (source_key, tab)).encode()).hexdigest()[:20]
    return os.path.join(data_dir, "list_cache", digest + ".json")


def save_list(data_dir: str, source_key: str, tab: str,
              items: List[Any], categories: List[Any]) -> None:
    path = _cache_file(data_dir, source_key, tab)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    payload = {
        "saved_at": int(time.time()),
        "items": [{**{f: getattr(i, f, None) for f in _FIELDS},
                   "kind": getattr(getattr(i, "kind", None), "value", "live"),
                   "headers": getattr(i, "headers", {}) or {}}
                  for i in items],
        "categories": [{"id": getattr(c, "id", None),
                        "name": getattr(c, "name", "")} for c in categories],
    }
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def load_list(data_dir: str, source_key: str, tab: str
              ) -> Optional[Tuple[List[Dict[str, Any]], List[Dict[str, Any]], int]]:
    path = _cache_file(data_dir, source_key, tab)
    try:
        with open(path, encoding="utf-8") as fh:
            payload = json.load(fh)
        return (list(payload.get("items") or []),
                list(payload.get("categories") or []),
                int(payload.get("saved_at") or 0))
    except Exception:
        return None
