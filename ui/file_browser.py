# -*- coding: utf-8 -*-
"""متصفح ملفات بسيط لاستيراد M3U أو حسابات من أي مكان في الجهاز."""
from __future__ import annotations
import os
from typing import Any, Callable, List
try:
    from .base_screen import SafeScreen, _set_component_text
except ImportError:
    from ui.base_screen import SafeScreen, _set_component_text  # type: ignore

class FileBrowserScreen(SafeScreen):
    skin_name = "help_fhd.xml"
    def __init__(self, session: Any = None, start: str = "/media",
                 on_pick: Callable = None, title: str = "اختيار ملف",
                 **kwargs: Any) -> None:
        super().__init__(session, title=title, **kwargs)
        self.current_dir = start if os.path.isdir(start) else "/"
        self.on_pick = on_pick
        self.set_title(title)
        self.refresh()
        self._enable_actions()
    def _enable_actions(self):
        try:
            actions = self["actions"] if "actions" in self else None
            setter = getattr(actions, "setEnabled", None)
            if callable(setter):
                setter(True)
        except Exception as exc:
            from .crash_logger import log_exception
            log_exception('file browser actions', exc)
    def execBegin(self, *args):
        result = SafeScreen.execBegin(self, *args)
        self._enable_actions()
        return result
    def _entries(self) -> List[dict]:
        rows = [{"name": ".. (المجلد الأعلى)", "path": os.path.dirname(self.current_dir.rstrip("/")) or "/"}]
        try:
            names = sorted(os.listdir(self.current_dir))
        except Exception:
            names = []
        for name in names:
            path = os.path.join(self.current_dir, name)
            if os.path.isdir(path):
                rows.append({"name": "[%s]" % name, "path": path})
            elif name.lower().endswith((".m3u", ".m3u8", ".txt")):
                rows.append({"name": name, "path": path})
        return rows
    def refresh(self):
        if self.is_closed:
            return self.model
        self.set_items([{"name": r["name"],
                         "type": "مجلد" if os.path.isdir(r["path"]) else "ملف",
                         "path": r["path"]}
                        for r in self._entries()])
        _set_component_text(self, "status", self.current_dir)
        return self.model
    def key_cancel(self):
        return SafeScreen.key_cancel(self)
    def key_ok(self):
        rows = self._entries()
        if not rows:
            return None
        row = rows[max(0, min(self.selected_index, len(rows) - 1))]
        if os.path.isdir(row["path"]):
            self.current_dir = row["path"]
            self.reset_selection()
            return self.refresh()
        # أغلق المتصفح أولاً ثم استورد، حتى لا يعمل الاستيراد/الفحص
        # بينما نافذة المتصفح ما زالت في المقدمة.
        path = row["path"]
        result = self.close()
        if callable(self.on_pick):
            self.on_pick(path)
        return result
