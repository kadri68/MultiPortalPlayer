#!/bin/sh
# =============================================================================
# build_ipk.sh — بناء حزمة Enigma2 `.ipk` لـ MultiPortalPlayer
#
# يجمع ملفات الإضافة + `CONTROL/control` في حزمة `.ipk` منسّقة:
#   <name>_<version>_<arch>.ipk  →  /usr/lib/enigma2/python/Plugins/Extensions/<PACKAGE_NAME>
#
# قابل للتخصيص عبر متغيرات البيئة:
#   PACKAGE_NAME (MultiPortalPlayer)  VERSION (1.0.2)  ARCH (armv7ahf-neon)
#   MAINTAINER  DESCRIPTION  DEPENDS
#   SRC_DIR   (src — أو جذر المشروع إن لم يكن موجوداً)
#   CONTROL_DIR (CONTROL)
#   PACKAGE_DIR (usr/lib/enigma2/python/Plugins/Extensions/<PACKAGE_NAME>)
#   BUILD_DIR (build/ipk)  OUTPUT_DIR (dist)  AR (ar)  TAR (tar)
#
# لا يحذف ملفات المصدر. متوافق POSIX sh.
# =============================================================================
set -eu

# --- إعدادات -------------------------------------------------------------
PACKAGE_NAME="${PACKAGE_NAME:-MultiPortalPlayer}"
VERSION="${VERSION:-1.0.2}"
ARCH="${ARCH:-armv7ahf-neon}"   # VU+ Zero 4K / OpenATV; ARCH=all لحزمة Python محمولة
MAINTAINER="${MAINTAINER:-الأستاذ محمد قادري <kadri68@gmail.com>}"
DESCRIPTION="${DESCRIPTION:-MultiPortalPlayer — Enigma2 multi-source IPTV plugin (Stalker/Xtream/M3U, favorites, resume, SubDL subtitles, advanced search, FHD UI)}"
DEPENDS="${DEPENDS:-python3}"

AR="${AR:-ar}"
TAR="${TAR:-tar}"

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

# سقوط: إن لم يوجد SRC_DIR غير فارغ، استخدم جذر المشروع (مصدر الحزمة الفعلي)
if [ ! -d "$SRC_DIR" ] || [ -z "$(ls -A "$SRC_DIR" 2>/dev/null)" ]; then
    SRC_DIR="$ROOT"
fi

echo "[build_ipk] package=$PACKAGE_NAME version=$VERSION arch=$ARCH"
echo "[build_ipk] src=$SRC_DIR"
echo "[build_ipk] control=$CONTROL_DIR"
echo "[build_ipk] package_dir=$PACKAGE_DIR"

# --- تحضير المرحلة (staging) --------------------------------------------
STAGE="$BUILD_DIR/stage"
DATA_DIR="$STAGE/DATA"
CONTROL_STAGE="$STAGE/CONTROL"
TMP_WORK="$BUILD_DIR/tmp"

rm -rf "$STAGE" "$TMP_WORK"
mkdir -p "$DATA_DIR/$PACKAGE_DIR" "$CONTROL_STAGE" "$TMP_WORK" "$OUTPUT_DIR"

# --- نسخ ملفات الإضافة (حصر الحزمة، استبعاد الزوائد) --------------------
# ننسخ ملفات Python + الواجهات XML + الأيقونة، ونستبعد الاختبارات/التوثيق/البناء/الكاش.
copy_pkg() {
    src="$1"; dst="$2"
    if command -v rsync >/dev/null 2>&1; then
        rsync -a \
            --exclude='__pycache__' --exclude='*.pyc' --exclude='*.pyo' \
            --exclude='.git' --exclude='.gitignore' \
            "$src" "$dst"
    else
        # fallback: cp + تنظيف الكاش
        cp -R "$src" "$dst" 2>/dev/null || cp -r "$src" "$dst"
    fi
}

DEST="$DATA_DIR/$PACKAGE_DIR"

# الملفات الجذرية للحزمة
for f in __init__.py plugin.py; do
    if [ -f "$SRC_DIR/$f" ]; then cp "$SRC_DIR/$f" "$DEST/$f"; fi
done
# وحدات Python الجذرية للمرحلة 1-4
for f in models.py config_loader.py m3u_parser.py storage.py search.py developer.py m3u_auto.py; do
    if [ -f "$SRC_DIR/$f" ]; then cp "$SRC_DIR/$f" "$DEST/$f"; fi
done
# أيقونة الإضافة (`PluginDescriptor(icon="plugin.png")`) + أيقونة قديمة اختيارية
for f in plugin.png icon.png; do
    if [ -f "$SRC_DIR/$f" ]; then cp "$SRC_DIR/$f" "$DEST/$f"; fi
    if [ -f "$SRC_DIR/ui/$f" ]; then cp "$SRC_DIR/ui/$f" "$DEST/$f"; fi
done
# حزم فرعية
for sub in providers player ui skin_fhd; do
    if [ -d "$SRC_DIR/$sub" ]; then copy_pkg "$SRC_DIR/$sub" "$DEST/"; fi
done

# تنظيف أي كاش/زوائد تسرّبت
find "$DEST" -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true
find "$DEST" -name '*.pyc' -type f -delete 2>/dev/null || true
find "$DEST" -name '*.pyo' -type f -delete 2>/dev/null || true
find "$DEST" -name '.DS_Store' -type f -delete 2>/dev/null || true

# --- ملف CONTROL/control -------------------------------------------------
if [ -f "$CONTROL_DIR/control" ]; then
    cp "$CONTROL_DIR/control" "$CONTROL_STAGE/control"
else
    echo "[build_ipk] no $CONTROL_DIR/control — generating minimal control"
    {
        echo "Package: $PACKAGE_NAME"
        echo "Version: $VERSION"
        echo "Architecture: $ARCH"
        echo "Maintainer: $MAINTAINER"
        echo "Section: extra"
        echo "Priority: optional"
        echo "Depends: $DEPENDS"
        echo "Description: $DESCRIPTION"
    } > "$CONTROL_STAGE/control"
fi

# تحديث النسخة/الحزمة/المعمارية في الـ control المنسوخ دون تغيير الأصل
sed -i \
    -e "s/^Package:.*/Package: $PACKAGE_NAME/" \
    -e "s/^Version:.*/Version: $VERSION/" \
    -e "s/^Architecture:.*/Architecture: $ARCH/" \
    "$CONTROL_STAGE/control" 2>/dev/null || true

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
