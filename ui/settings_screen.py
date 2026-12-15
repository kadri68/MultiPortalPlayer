# -*- coding: utf-8 -*-
"""شاشة إعدادات: سمة لونية، لغة، عدد صفوف الصفحة."""
from __future__ import annotations

from typing import Any, Dict, List

try:
    from ..app_settings import THEMES, load_settings, save_settings, tr
    from .base_screen import SafeScreen, _set_component_text
    from ..storage import get_writable_data_dir
except ImportError:  # pragma: no cover
    from app_settings import THEMES, load_settings, save_settings, tr  # type: ignore
    from ui.base_screen import SafeScreen, _set_component_text  # type: ignore
    from storage import get_writable_data_dir  # type: ignore

SKIN_NAME = "settings_fhd.xml"
_THEME_KEYS = list(THEMES.keys())


HELP_TEXT = (
    "ملفات الحسابات في /etc/enigma2/MultiPortalPlayer/ : "
    "accounts.txt لحسابات Xtream وStalker بأي صيغة، والأصفر يعيد الاستيراد والفحص. "
    "مفتاح الترجمة في subdl_key.txt في نفس المجلد. "
    "المفاتيح: 1 مفضلة، 2 آخر مشاهدة، 3 ترتيب، 8 بحث، 9 قائمة تعديل، 0 تحديث القائمة. "
    "يمين/يسار يبدلان المجموعة، والأخضر يبدل مباشر/أفلام/مسلسلات، والأزرق الترجمة."
)

class SettingsScreen(SafeScreen):
    skin_name = SKIN_NAME

    def __init__(self, session: Any = None, data_dir: Any = None, **kwargs: Any) -> None:
        super().__init__(session, title="Settings", **kwargs)
        self.data_dir = data_dir or get_writable_data_dir()
        self.settings = load_settings(self.data_dir)
        self.set_title(tr(self.data_dir, "settings"))
        self.refresh()

    def _rows(self) -> List[Dict[str, Any]]:
        lang = self.settings["language"]
        theme = THEMES[self.settings["theme"]]
        return [
            {"name": "%s:  ◀ %s ▶" % (tr(self.data_dir, "theme"),
                                       theme["name_ar"] if lang == "ar" else theme["name_en"]),
             "type": "Setting", "key": "theme"},
            {"name": "%s:  ◀ %s ▶" % (tr(self.data_dir, "language"),
                                       {"ar": "العربية", "en": "English", "fr": "Français"}.get(lang, "English")),
             "type": "Setting", "key": "language"},
            {"name": "صفوف الحسابات:  ◀ %d ▶" % self.settings.get(
                "rows_accounts", 8), "type": "Setting", "key": "rows_accounts"},
            {"name": "صفوف القنوات:  ◀ %d ▶" % self.settings.get(
                "rows_channels", 8), "type": "Setting", "key": "rows_channels"},
            {"name": "صفوف المجموعات:  ◀ %d ▶" % self.settings.get(
                "rows_groups", 8), "type": "Setting", "key": "rows_groups"},
            {"name": "صفوف الإعدادات:  ◀ %d ▶" % self.settings.get(
                "rows_settings", 12), "type": "Setting",
             "key": "rows_settings"},
            {"name": "القفل برقم سري:  ◀ %s ▶" % ("مفعّل" if self.settings.get("pin") else "معطّل"),
             "type": "Setting", "key": "pin"},
            {"name": "نسخ احتياطي للإعدادات والمفضلة (OK)", "type": "Setting",
             "key": "backup"},
            {"name": "استعادة النسخة الاحتياطية (OK)", "type": "Setting",
             "key": "restore"},
            {"name": "حجم الخط:  ◀ %d ▶" % self.settings.get("font_size", 40),
             "type": "Setting", "key": "font_size"},
            {"name": "إظهار في القائمة الرئيسية:  ◀ %s ▶" % (
                "مفعّل" if self.settings.get("show_in_main_menu", True) else "معطّل"),
             "type": "Setting", "key": "main_menu"},
            {"name": "المعاينة الحية:  ◀ %s ▶" % (
                "مفعّلة" if self.settings.get("preview", False) else "معطّلة"),
             "type": "Setting", "key": "preview"},
            {"name": "محتوى الكبار:  ◀ %s ▶" % (
                "يظهر" if self.settings.get("adult", False) else "مخفي"),
             "type": "Setting", "key": "adult"},
            {"name": "المشغل:  ◀ %s ▶" % {
                "auto": "تلقائي", "system": "ServiceMP3 (4097)",
                "gstplayer": "gstplayer (5001)",
                "exteplayer3": "exteplayer3 (5002)"}.get(
                    self.settings.get("player", "auto"), "تلقائي"),
             "type": "Setting", "key": "player"},
            {"name": "نوع جهاز MAG:  ◀ %s ▶" % {
                "auto": "تلقائي", "MAG250": "MAG250",
                "MAG254": "MAG254", "MAG256": "MAG256"}.get(
                    self.settings.get("mag_profile", "auto"), "تلقائي"),
             "type": "Setting", "key": "mag_profile"},
            {"name": "استعادة الافتراضي: خط 40، بلا معاينة، كبار مخفي (OK)",
             "type": "Setting", "key": "defaults"},
            {"name": "المساعدة وشرح الوظائف (OK)", "type": "Setting",
             "key": "help"},
            {"name": "حول التطبيق — الأستاذ محمد قادري", "type": "Setting",
             "key": "about"},
        ]

    def refresh(self) -> Dict[str, Any]:
        if self.is_closed:
            return self.model
        self.model = {"settings": dict(self.settings)}
        self.set_items(self._rows())
        _set_component_text(self, "title", tr(self.data_dir, "settings"))
        return self.model

    def _change(self, step: int) -> Dict[str, Any]:
        key = self._rows()[max(0, min(self.selected_index, len(self._rows()) - 1))]["key"]
        if key == "theme":
            index = (_THEME_KEYS.index(self.settings["theme"]) + step) % len(_THEME_KEYS)
            self.settings["theme"] = _THEME_KEYS[index]
        elif key == "language":
            self.settings["language"] = {"ar": "en", "en": "fr", "fr": "ar"}.get(self.settings["language"], "en")
        elif key == "pin":
            self.settings["pin"] = "" if self.settings.get("pin") else "0000"
        elif key == "font_size":
            self.settings["font_size"] = max(28, min(52,
                int(self.settings.get("font_size", 40)) + step * 2))
        elif key in ("preview", "adult"):
            self.settings[key] = not self.settings.get(key, False)
        elif key == "player":
            modes = ["auto", "system", "gstplayer", "exteplayer3"]
            idx = modes.index(self.settings.get("player", "auto"))                 if self.settings.get("player", "auto") in modes else 0
            self.settings["player"] = modes[(idx + step) % len(modes)]
        elif key == "mag_profile":
            modes = ["auto", "MAG250", "MAG254", "MAG256"]
            idx = modes.index(self.settings.get("mag_profile", "auto")) \
                if self.settings.get("mag_profile", "auto") in modes else 0
            self.settings["mag_profile"] = modes[(idx + step) % len(modes)]
        elif key == "main_menu":
            self.settings["show_in_main_menu"] = not self.settings.get(
                "show_in_main_menu", True)
            _set_component_text(self, "status",
                "يسري بعد إعادة تشغيل واجهة الجهاز")
        elif key == "defaults":
            self.settings["font_size"] = 40
            self.settings["preview"] = False
            self.settings["adult"] = False
            self.settings["rows_accounts"] = 8
            self.settings["rows_channels"] = 8
            self.settings["rows_groups"] = 8
            self.settings["rows_settings"] = 12
            _set_component_text(self, "status",
                "طُبّق الافتراضي: خط 40، المعاينة معطّلة، محتوى الكبار مخفي")
        elif key == "help":
            return self._open_help()
        elif key == "about_page":
            return self._open_help(about=True)
        elif key == "about":
            try:
                from ..plugin import __version__ as _version
            except ImportError:
                _version = "?"
            return self._open_help(about=True, version=_version)
        elif key in ("backup", "restore"):
            return self._backup(restore=(key == "restore"))
        elif key in ("rows_accounts", "rows_channels", "rows_groups",
                     "rows_settings"):
            _default = 12 if key == "rows_settings" else 8
            _hi = 20 if key == "rows_settings" else 16
            self.settings[key] = max(4, min(_hi,
                int(self.settings.get(key, _default)) + step))
            _set_component_text(self, "status",
                "يسري عدد الصفوف عند فتح الصفحة من جديد")
        else:
            self.settings["page_size"] = max(4, min(16, self.settings["page_size"] + step))
        self.settings = save_settings(self.data_dir, self.settings)
        self.refresh()
        return self.model


    def _open_help(self, about=False, version="?"):
        try:
            from .help_screen import HelpScreen, HELP_LINES
            from .portals_screen import _open_session, _session_can_open
        except ImportError:
            from ui.help_screen import HelpScreen, HELP_LINES  # type: ignore
            from ui.portals_screen import _open_session, _session_can_open  # type: ignore
        if about:
            lines = ["MultiPortalKadripro",
                     "النسخة: %s" % version,
                     "المطور: الأستاذ محمد قادري",
                     "أستاذ فيزياء — غرداية، الجزائر",
                     "البريد: kadri68@gmail.com",
                     "مشغل Stalker وXtream وM3U",
                     "مفضلة واستئناف وترجمة وبحث"]
            title = "حول التطبيق"
        else:
            lines, title = HELP_LINES, "المساعدة وشرح الوظائف"
        if _session_can_open(getattr(self, "session", None)):
            _open_session(self.session, HelpScreen, lines=lines, title=title)
        else:
            _set_component_text(self, "status", " | ".join(lines))
        return self.model

    def _backup(self, restore: bool = False) -> Dict[str, Any]:
        import json
        import os
        files = ["app_settings.json", "favorites.json", "resume.json",
                 "account_status.json", "local_edits.json", "recent.json"]
        path = os.path.join(self.data_dir, "backup.json")
        if restore:
            try:
                with open(path, encoding="utf-8") as fh:
                    data = json.load(fh)
                for name, content in data.items():
                    if name in files:
                        with open(os.path.join(self.data_dir, name), "w",
                                  encoding="utf-8") as fh:
                            fh.write(content)
                _set_component_text(self, "status", "استُعيدت النسخة الاحتياطية")
            except Exception:
                _set_component_text(self, "status", "لا نسخة احتياطية")
        else:
            data = {}
            for name in files:
                try:
                    with open(os.path.join(self.data_dir, name),
                              encoding="utf-8") as fh:
                        data[name] = fh.read()
                except Exception:
                    continue
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False)
            os.chmod(path, 0o600)
            _set_component_text(self, "status",
                                "حُفظت نسخة احتياطية (%d ملفات)" % len(data))
        return self.model

    def key_ok(self) -> Any:
        key = self._rows()[max(0, min(self.selected_index, len(self._rows()) - 1))]["key"]
        if key in ("backup", "restore"):
            return self._backup(restore=(key == "restore"))
        return self._change(1)

    def handle_right(self) -> Dict[str, Any]:
        return self._change(1)

    def handle_left(self) -> Dict[str, Any]:
        return self._change(-1)


__all__ = ["SettingsScreen"]
