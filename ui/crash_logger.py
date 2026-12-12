# -*- coding: utf-8 -*-
"""Crash / Debug Logger لـ MultiPortalPlayer على Enigma2 (OpenATV/VU+)."""
from __future__ import annotations

import os
import sys
import traceback
from datetime import datetime
from typing import Any, Optional

try:  # تنقيح الأسرار قبل أي كتابة/عرض (redact في جذر الحزمة)
    from ..redact import redact_text
except Exception:  # noqa: BLE001 - تشغيل كوحدات مستقلة خارج الحزمة
    try:
        from redact import redact_text  # type: ignore
    except Exception:  # noqa: BLE001 - لا نُسقط السجلّ إن غابت الوحدة
        def redact_text(text: Any) -> str:  # type: ignore
            return "" if text is None else str(text)

ERROR_LOG_PATH = os.environ.get("MULTIPORTALPLAYER_ERROR_LOG", "/tmp/MultiPortalPlayer_error.log")

# مسار ثانوي إن تعذر الكتابة في /tmp (لا يخفي الخطأ الأصلي)
FALLBACK_ERROR_LOG_PATH = "/tmp/MultiPortalPlayer_error.log"

# حدّ حجم السجل حتى لا يمتلئ /tmp ولا تتباطأ الكتابة على جهاز الاستقبال.
MAX_LOG_BYTES = 512 * 1024


def _format_exception(exc: Optional[BaseException] = None) -> str:
    if exc is not None:
        try:
            return "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        except Exception:  # noqa: BLE001
            # حتى فشل format_exception يُسجّل؛ لا except صامت
            return "traceback.format_exception failed for %r" % (exc,)
    text = traceback.format_exc()
    if text.strip() in ("", "NoneType: None"):
        return "".join(traceback.format_stack())
    return text


def _rotate_if_needed(target: str) -> None:
    """تدوير السجل عند تجاوز الحد: الحالي يصبح `.1` ويبدأ ملف جديد."""
    try:
        if os.path.getsize(target) > MAX_LOG_BYTES:
            os.replace(target, target + ".1")
    except OSError:
        return  # لا يوجد ملف بعد أو تعذر التدوير؛ الكتابة التالية ستُظهر الخطأ


def append_log(context: str, message: str, *, fsync: bool = False) -> None:
    """كتابة حدث تشخيصي منقّح إلى `/tmp/MultiPortalPlayer_error.log`.

    بلا fsync في المسار العادي: fsync لكل ضغطة زر على فلاش جهاز الاستقبال
    كان مرشحاً قوياً لتشنج الواجهة. يُطلب fsync صراحة للأخطاء فقط.
    """
    stamp = datetime.now().isoformat(timespec="milliseconds")
    # لا كلمة مرور/توكن/مفتاح في السجل أبداً: نقّح السياق والرسالة معاً
    block = "\n===== %s [%s] =====\n%s\n" % (stamp, redact_text(context), redact_text(message))
    targets = [ERROR_LOG_PATH]
    if FALLBACK_ERROR_LOG_PATH not in targets:
        targets.append(FALLBACK_ERROR_LOG_PATH)
    wrote = False
    for target in targets:
        try:
            directory = os.path.dirname(target) or "."
            if directory:
                os.makedirs(directory, exist_ok=True)
            _rotate_if_needed(target)
            with open(target, "a", encoding="utf-8", errors="replace") as fh:
                fh.write(block)
                fh.flush()
                if fsync:
                    try:
                        os.fsync(fh.fileno())
                    except OSError as fsync_exc:
                        print("[MultiPortalPlayer] fsync failed %s: %s" % (target, fsync_exc), file=sys.stderr)
            wrote = True
            break
        except Exception as log_exc:  # noqa: BLE001
            # لا نبتلع فشل logger؛ نحاول الهدف التالي ونطبع stderr
            try:
                sys.stderr.write("[MultiPortalPlayer] log write failed %s: %s\n" % (target, log_exc))
                sys.stderr.flush()
            except Exception as print_exc:  # noqa: BLE001
                # لا يوجد وجهة إخراج بديلة لكن لا نتجاهل بـ except...pass
                return print_exc
    if not wrote:
        try:
            sys.stderr.write(block)
        except Exception as print_exc:  # noqa: BLE001
            return print_exc


def log_exception(context: str, exc: Optional[BaseException] = None, *, show_message: bool = False,
                  session: Any = None) -> str:
    """تسجيل traceback كامل + إظهار `MessageBox` إن طُلب. يعيد النص المنقّح."""
    trace = redact_text(_format_exception(exc))
    append_log(context, trace, fsync=True)  # الأخطاء فقط تستحق fsync
    try:
        print(redact_text("[MultiPortalPlayer] %s\n%s" % (context, trace)), file=sys.stderr)
    except Exception as print_exc:  # noqa: BLE001
        # فشل `stderr` لا يمنع الملف؛ لا `pass` صامت
        append_log("stderr print failed after %s" % context, repr(print_exc))
    if show_message:
        show_error_message(session, context, trace)
    return trace


def show_error_message(session: Any, context: str, trace: str = "") -> None:
    """إظهار إشعار خطأ واضح عبر `Screens.MessageBox` إن توفّر، مع تسجيل فشل الإشعار."""
    if session is None or not hasattr(session, "open"):
        return
    try:
        from Screens.MessageBox import MessageBox
    except Exception as exc:  # noqa: BLE001
        append_log("MessageBox import failed after %s" % context, _format_exception(exc))
        return

    # رسالة قصيرة كي لا تغمر شاشة Enigma2؛ النص الكامل في log
    last = ""
    if trace:
        lines = [ln.strip() for ln in trace.splitlines() if ln.strip()]
        last = lines[-1][:240] if lines else ""
    message = redact_text(
        "MultiPortalPlayer error\n\n%s\n\n%s\n\nFull log:\n%s"
        % (context, last or "Unknown error", ERROR_LOG_PATH)
    )
    msg_type = getattr(MessageBox, "TYPE_ERROR", 0)
    try:
        session.open(MessageBox, message[:1800], msg_type)
    except Exception as exc:  # noqa: BLE001
        append_log("MessageBox open failed after %s" % context, _format_exception(exc))


def screen_guard(context: str, session: Any = None):
    """Decorator لحراسة دوال الشاشة؛ يسجل traceback ولا يبتلعه."""
    def deco(fn):
        def wrapper(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001
                log_exception(context, exc, show_message=True, session=session)
                return None
        wrapper.__name__ = getattr(fn, "__name__", "wrapped")
        return wrapper
    return deco


__all__ = ["ERROR_LOG_PATH", "MAX_LOG_BYTES", "append_log", "log_exception", "show_error_message", "screen_guard"]
