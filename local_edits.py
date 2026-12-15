# -*- coding: utf-8 -*-
"""تعديلات محلية: إعادة تسمية/إخفاء حسابات وقنوات على الجهاز فقط."""
from __future__ import annotations

import json
import os
from typing import Any, Dict, Optional


def _path(data_dir: str) -> str:
    return os.path.join(data_dir, "local_edits.json")


def load_edits(data_dir: Optional[str]) -> Dict[str, Dict[str, Any]]:
    if not data_dir:
        return {}
    try:
        with open(_path(data_dir), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_edits(data_dir: Optional[str],
               updates: Dict[str, Dict[str, Any]]) -> None:
    """حفظ عدة تعديلات دفعة واحدة (حذف/إظهار مجموعة حسابات مثلاً)."""
    if not data_dir or not updates:
        return
    edits = load_edits(data_dir)
    for key, fields in updates.items():
        entry = dict(edits.get(key) or {})
        entry.update(fields)
        edits[key] = entry
    os.makedirs(data_dir, exist_ok=True)
    tmp = _path(data_dir) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(edits, fh, ensure_ascii=False)
    os.chmod(tmp, 0o600)
    os.replace(tmp, _path(data_dir))


def save_edit(data_dir: Optional[str], key: str, **fields: Any) -> None:
    save_edits(data_dir, {key: fields})
