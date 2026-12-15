#!/bin/sh
# =============================================================================
# build_ipk.sh — بناء حزمة Enigma2 `.ipk` لـ MultiPortalPlayer
#
# يجمع ملفات الإضافة + `CONTROL/control` في حزمة `.ipk` منسّقة:
#   <name>_<version>_<arch>.ipk  →  /usr/lib/enigma2/python/Plugins/Extensions/<PACKAGE_NAME>
#
# قابل للتخصيص عبر متغيرات البيئة:
#   PACKAGE_NAME (MultiPortalPlayer)  VERSION (2.8.0)  ARCH (all)
#   MAINTAINER  DESCRIPTION  DEPENDS
#     إن عُيّنت صراحة في البيئة تُطبَّق فعلاً على control المنسوخ
#     (Maintainer/Description/Depends)؛ وإن لم تُعيَّن تبقى قيم
#     CONTROL/control كما هي دون مساس.
#   SRC_DIR   (src — أو جذر المشروع إن لم يكن موجوداً؛ إن عُيّن صراحة
#              وكان مفقوداً يفشل البناء بدل السقوط الصامت)
#   CONTROL_DIR (CONTROL)
#   PACKAGE_DIR (usr/lib/enigma2/python/Plugins/Extensions/<PACKAGE_NAME>)
#   BUILD_DIR (build/ipk)  OUTPUT_DIR (dist)  AR (ar)  TAR (tar)
#
# ضمانات:
#   - غياب أي ملف/مجلد مطلوب (بما فيه redact.py وCONTROL/control)
#     يُفشل البناء برسالة واضحة، لا حزمة ناقصة بصمت.
#   - من المجلدات الفرعية لا يُشحن إلا *.py و*.xml و*.png
#     (لا أسرار/سجلات/نصوص تتسرب للحزمة).
#   - إن توفر python3 يُتحقق من تجميع كل Python في الـ stage
#     (compileall) ثم تُحذف ملفات pyc قبل التغليف.
#
# لا يحذف ملفات المصدر. متوافق POSIX sh.
# =============================================================================
set -eu

fail() {
    echo "[build_ipk] ERROR: $*" >&2
    exit 1
}

# هل عُيّنت صراحة في البيئة؟ (قبل تطبيق الافتراضيات)
MAINTAINER_SET="${MAINTAINER+set}"
DESCRIPTION_SET="${DESCRIPTION+set}"
DEPENDS_SET="${DEPENDS+set}"
SRC_DIR_SET="${SRC_DIR+set}"

# --- إعدادات -------------------------------------------------------------
PACKAGE_NAME="${PACKAGE_NAME:-MultiPortalPlayer}"
VERSION="${VERSION:-2.8.0}"
ARCH="${ARCH:-all}"   # VU+ Zero 4K / OpenATV محمول؛ ARCH=armv7ahf-neon اختياري
MAINTAINER="${MAINTAINER:-الأستاذ محمد قادري <kadri68@gmail.com>}"
DESCRIPTION="${DESCRIPTION:-MultiPortalPlayer — Enigma2 multi-source IPTV plugin (Stalker/Xtream/M3U, favorites, resume, SubDL subtitles, advanced search, FHD UI)}"
DEPENDS="${DEPENDS:-python3}"

AR="${AR:-ar}"
TAR="${TAR:-tar}"

[ -n "$PACKAGE_NAME" ] || fail "PACKAGE_NAME فارغ"
[ -n "$VERSION" ] || fail "VERSION فارغ"
[ -n "$ARCH" ] || fail "ARCH فارغ"
command -v "$AR" >/dev/null 2>&1 || fail "أداة ar غير موجودة: $AR"
command -v "$TAR" >/dev/null 2>&1 || fail "أداة tar غير موجودة: $TAR"

# مجلد السكربت = جذر المشروع
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ROOT="${ROOT:-$SCRIPT_DIR}"

SRC_DIR="${SRC_DIR:-$ROOT/src}"
CONTROL_DIR="${CONTROL_DIR:-$ROOT/CONTROL}"
PACKAGE_DIR="${PACKAGE_DIR:-usr/lib/enigma2/python/Plugins/Extensions/$PACKAGE_NAME}"
BUILD_DIR="${BUILD_DIR:-$ROOT/build/ipk}"
OUTPUT_DIR="${OUTPUT_DIR:-$ROOT/dist}"

# اسم الحزمة الناتجة
IPK_NAME="${IPK_NAME:-${PACKAGE_NAME}_${VERSION}_${ARCH}.ipk}"

# سقوط: إن لم يُعيَّن SRC_DIR صراحة ولم يوجد src غير فارغ، استخدم جذر المشروع
if [ -n "$SRC_DIR_SET" ]; then
    [ -d "$SRC_DIR" ] || fail "SRC_DIR المعيّن صراحة غير موجود: $SRC_DIR"
elif [ ! -d "$SRC_DIR" ] || [ -z "$(ls -A "$SRC_DIR" 2>/dev/null)" ]; then
    SRC_DIR="$ROOT"
fi

echo "[build_ipk] package=$PACKAGE_NAME version=$VERSION arch=$ARCH"
echo "[build_ipk] src=$SRC_DIR"
echo "[build_ipk] control=$CONTROL_DIR"
echo "[build_ipk] package_dir=$PACKAGE_DIR"

# --- التحقق من المطلوب قبل أي نسخ ---------------------------------------
REQUIRED_ROOT_FILES="__init__.py plugin.py redact.py app_settings.py i18n.py account_tools.py list_cache.py local_edits.py models.py config_loader.py m3u_parser.py storage.py search.py developer.py m3u_auto.py plugin.png"
for f in $REQUIRED_ROOT_FILES; do
    [ -f "$SRC_DIR/$f" ] || fail "ملف مطلوب مفقود: $SRC_DIR/$f"
done
for sub in providers player ui skin_fhd; do
    [ -d "$SRC_DIR/$sub" ] || fail "مجلد مطلوب مفقود: $SRC_DIR/$sub"
done
for f in providers/__init__.py player/__init__.py ui/__init__.py skin_fhd/skin.xml; do
    [ -f "$SRC_DIR/$f" ] || fail "ملف مطلوب مفقود: $SRC_DIR/$f"
done
[ -f "$CONTROL_DIR/control" ] || fail "ملف مطلوب مفقود: $CONTROL_DIR/control"

# --- تحضير المرحلة (staging) --------------------------------------------
STAGE="$BUILD_DIR/stage"
DATA_DIR="$STAGE/DATA"
CONTROL_STAGE="$STAGE/CONTROL"
TMP_WORK="$BUILD_DIR/tmp"

rm -rf "$STAGE" "$TMP_WORK"
mkdir -p "$DATA_DIR/$PACKAGE_DIR" "$CONTROL_STAGE" "$TMP_WORK" "$OUTPUT_DIR"

DEST="$DATA_DIR/$PACKAGE_DIR"

# --- نسخ ملفات الإضافة ----------------------------------------------------
# ملفات جذرية مطلوبة (متحقق منها أعلاه)
for f in $REQUIRED_ROOT_FILES; do
    cp "$SRC_DIR/$f" "$DEST/$f"
done
# أيقونة قديمة اختيارية
if [ -f "$SRC_DIR/icon.png" ]; then cp "$SRC_DIR/icon.png" "$DEST/icon.png"; fi
if [ -f "$SRC_DIR/ui/icon.png" ]; then cp "$SRC_DIR/ui/icon.png" "$DEST/icon.png"; fi

# حزم فرعية: نسخ انتقائي — .py/.xml/.png فقط، بمسارات نسبية محفوظة
copy_pkg() {
    src="$1"; dst="$2"
    mkdir -p "$dst"
    find "$src" -type f \( -name '*.py' -o -name '*.xml' -o -name '*.png' \) \
        -exec sh -c '
            src=$1; dst=$2; shift 2
            for f do
                rel=${f#"$src"/}
                mkdir -p "$dst/$(dirname "$rel")"
                cp "$f" "$dst/$rel" || exit 1
            done
        ' sh "$src" "$dst" {} +
}
for sub in providers player ui skin_fhd; do
    copy_pkg "$SRC_DIR/$sub" "$DEST/$sub"
    [ -n "$(ls -A "$DEST/$sub" 2>/dev/null)" ] \
        || fail "لم يُنسخ أي ملف من المجلد المطلوب: $SRC_DIR/$sub"
done
[ -f "$DEST/redact.py" ] || fail "redact.py لم يصل إلى مرحلة البناء"

# --- التحقق من تجميع Python (دون ترك pyc في الحزمة) ----------------------
if command -v python3 >/dev/null 2>&1; then
    echo "[build_ipk] checking Python syntax (compileall)..."
    python3 -m compileall -q "$DEST" \
        || fail "فحص تجميع Python فشل؛ أصلح أخطاء الصياغة قبل البناء"
else
    echo "[build_ipk] WARNING: python3 غير متوفر؛ تخطي فحص التجميع" >&2
fi

# تنظيف أي كاش تسرّب/نتج عن compileall
find "$DEST" -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true
find "$DEST" -name '*.pyc' -type f -delete 2>/dev/null || true
find "$DEST" -name '*.pyo' -type f -delete 2>/dev/null || true
find "$DEST" -name '.DS_Store' -type f -delete 2>/dev/null || true

# تأكيد أخير: لا ملفات غير مسموحة داخل المجلدات الفرعية المشحونة
for sub in providers player ui skin_fhd; do
    stray=$(find "$DEST/$sub" -type f \
        ! -name '*.py' ! -name '*.xml' ! -name '*.png' -print | head -n 1)
    [ -z "$stray" ] || fail "ملف غير مسموح في الحزمة: $stray"
done

# --- ملف CONTROL/control -------------------------------------------------
cp "$CONTROL_DIR/control" "$CONTROL_STAGE/control"
if [ -f "$CONTROL_DIR/postinst" ]; then cp "$CONTROL_DIR/postinst" "$CONTROL_STAGE/postinst"; chmod 755 "$CONTROL_STAGE/postinst"; fi

# تعيين حقل في control المنسوخ (يضيفه إن غاب، ويحذف أسطر استمراره القديمة)
set_control_field() {
    field="$1"
    value=$(printf '%s' "$2" | tr -d '\r\n')
    FIELD="$field" VALUE="$value" awk '
        BEGIN { field = ENVIRON["FIELD"]; value = ENVIRON["VALUE"]
                found = 0; skip = 0 }
        $0 ~ "^" field ":" { print field ": " value; found = 1; skip = 1; next }
        skip && /^[ \t]/ { next }
        { skip = 0; print }
        END { if (!found) print field ": " value }
    ' "$CONTROL_STAGE/control" > "$CONTROL_STAGE/control.tmp" \
        || fail "تعذّر تحديث حقل $field في control"
    mv "$CONTROL_STAGE/control.tmp" "$CONTROL_STAGE/control"
}

set_control_field "Package" "$PACKAGE_NAME"
set_control_field "Version" "$VERSION"
set_control_field "Architecture" "$ARCH"
# تُطبَّق فقط إن عُيّنت صراحة في البيئة؛ وإلا تبقى قيم الملف الأصلي
if [ -n "$MAINTAINER_SET" ] && [ -n "$MAINTAINER" ]; then
    set_control_field "Maintainer" "$MAINTAINER"
fi
if [ -n "$DESCRIPTION_SET" ] && [ -n "$DESCRIPTION" ]; then
    set_control_field "Description" "$DESCRIPTION"
fi
if [ -n "$DEPENDS_SET" ] && [ -n "$DEPENDS" ]; then
    set_control_field "Depends" "$DEPENDS"
fi

# --- بناء .ipk (ar + control.tar.gz + data.tar.gz) ----------------------
echo "2.0" > "$TMP_WORK/debian-binary"

# control.tar.gz
( cd "$CONTROL_STAGE" && "$TAR" --owner=0 --group=0 -czf "$TMP_WORK/control.tar.gz" . ) 2>/dev/null \
    || ( cd "$CONTROL_STAGE" && "$TAR" -czf "$TMP_WORK/control.tar.gz" . )

# data.tar.gz
( cd "$DATA_DIR" && "$TAR" --owner=0 --group=0 -czf "$TMP_WORK/data.tar.gz" . ) 2>/dev/null \
    || ( cd "$DATA_DIR" && "$TAR" -czf "$TMP_WORK/data.tar.gz" . )

# OUTPUT_DIR مطلق (مهم داخل `cd "$TMP_WORK"`؛ يعمل مع OUTPUT_DIR نسبي مثل `dist`)
mkdir -p "$OUTPUT_DIR"
OUTPUT_DIR_ABS=$(CDPATH= cd -- "$OUTPUT_DIR" && pwd)
OUT_IPK="$OUTPUT_DIR_ABS/$IPK_NAME"
rm -f "$OUT_IPK"

( cd "$TMP_WORK" && "$AR" r "$OUT_IPK" debian-binary control.tar.gz data.tar.gz )

echo "[build_ipk] created: $OUT_IPK"
ls -l "$OUT_IPK"
