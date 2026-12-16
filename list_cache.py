# -*- coding: utf-8 -*-
"""حفظ قوائم القنوات داخلياً: تُحمَّل مرة وتُقرأ من الجهاز بعدها.

لا إعادة تحميل من الشبكة إلا بطلب المستخدم (زر 0 في شاشة القنوات).

الصيغة 2: صفوف أعمدة (أسماء الحقول مرة واحدة) بدل قاموس لكل عنصر،
لأن قائمة أفلام من 143 ألف عنصر كانت 95MB وتستغرق قراءتها وحدها
نحو 14 ثانية على الجهاز. القراءة تدعم الصيغة القديمة أيضاً.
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
           "rating", "duration", "added", "series_id", "season", "episode",
           "kind", "headers")


def _cache_file(data_dir: str, source_key: str, tab: str) -> str:
    digest = hashlib.sha1(("%s|%s" % (source_key, tab)).encode()).hexdigest()[:20]
    return os.path.join(data_dir, "list_cache", digest + ".json")


def cache_exists(data_dir: str, source_key: str, tab: str) -> bool:
    try:
        return os.path.getsize(_cache_file(data_dir, source_key, tab)) > 2
    except OSError:
        return False


def cache_is_current(data_dir: str, source_key: str, tab: str) -> bool:
    try:
        with open(_cache_file(data_dir, source_key, tab), "rb") as fh:
            return b'"v":2' in fh.read(64)
    except OSError:
        return False


def save_list(data_dir: str, source_key: str, tab: str,
              items: List[Any], categories: List[Any]) -> int:
    """حفظ القائمة؛ يُرجع حجم الملف بالبايت. يُستدعى من خيط خلفية."""
    path = _cache_file(data_dir, source_key, tab)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rows = []
    for i in items:
        row = []
        for f in _FIELDS:
            if f == "kind":
                row.append(getattr(getattr(i, "kind", None), "value", "live"))
            elif f == "headers":
                row.append(getattr(i, "headers", {}) or None)
            else:
                row.append(getattr(i, f, None))
        while row and row[-1] is None:
            row.pop()
        rows.append(row)
    payload = {
        "v": 2,
        "saved_at": int(time.time()),
        "fields": list(_FIELDS),
        "rows": rows,
        "categories": [[getattr(c, "id", None), getattr(c, "name", "")]
                       for c in categories],
    }
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    return os.path.getsize(path)


def load_list(data_dir: str, source_key: str, tab: str
              ) -> Optional[Tuple[List[Dict[str, Any]], List[Dict[str, Any]], int]]:
    path = _cache_file(data_dir, source_key, tab)
    try:
        with open(path, encoding="utf-8") as fh:
            payload = json.load(fh)
        if payload.get("v") == 2:
            fields = list(payload.get("fields") or _FIELDS)
            items = []
            for row in payload.get("rows") or []:
                item = {f: v for f, v in zip(fields, row) if v is not None}
                item.setdefault("kind", "live")
                item.setdefault("headers", {})
                items.append(item)
            cats = [{"id": c[0], "name": c[1]}
                    for c in (payload.get("categories") or [])
                    if isinstance(c, (list, tuple)) and len(c) >= 2]
            return items, cats, int(payload.get("saved_at") or 0)
        return (list(payload.get("items") or []),
                list(payload.get("categories") or []),
                int(payload.get("saved_at") or 0))
    except Exception:
        return None
