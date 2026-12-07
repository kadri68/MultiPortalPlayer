# MultiPortalPlayer

إضافة **Enigma2** متعددة المصادر مكتوبة بـ **Python**، مستوحاة من قدرات **MultiStalker Pro** ومطوّرة لتكون أكثر مرونة وقابلية للتوسع، **قابلة للنشر والتطوير المستمر على GitHub**. واجهات **FHD**، خيوط منفصلة للشبكة، معمارية نظيفة.

- **الإصدار:** `1.0.2`
- **اللغة:** Python 3.8+ (مُختبر محلياً على 3.14؛ **OpenATV / VU+ Zero 4K + Python 3.12** هدف تشغيلي؛ لم يُختبر على جهاز حقيقي بعد)
- **الاختبارات:** `python3 -m unittest discover -s tests` → **240 اختباراً** (تُنفَّذ فعلياً؛ تمرّ بلا تحذيرات)
- **الحزمة:** `.ipk` عبر `build_ipk.sh` (`Architecture: armv7ahf-neon` لـ VU+ Zero 4K؛ `ARCH=all` محمول)

---

## الميزات الكاملة

### 1) مصادر البث المتعددة (نموذج بيانات موحّد `Source`)
- **Stalker / Ministra**: `portal` + **MAC** + **Token** + **Profile**، handshake لتجديد الـ token، `get_profile`، `create_link`، **مباشر + VOD + مسلسلات**.
- **Xtream Codes**: `server` + `username` + `password`، `player_api.php`، تصنيفات، **مباشر + VOD + مسلسلات**، بناء روابط `live/movie/series` + `container_extension`.
- **M3U / M3U8**: قوائم قنوات (مجموعات، شعارات، `tvg-*`, `EXTGRP`, `EXTVLCOPT`, `EXTHTTP`, `KODIPROP`, EPG، HLS master/media).
- **إدخال مصادر متعددة عبر JSON و TXT**: `{"sources":[...]}`/`{"portals":[...]}`/قائمة/كائن، أسماء حقول بديلة، اكتشاف نوع تلقائي، تعليقات، BOM، UTF-8، توحيد MAC. (`config_loader.py`, `m3u_parser.py`, `models.py`). أمثلة في `examples/`.
- **مزوّدات** `providers/`: `XtreamProvider`, `StalkerProvider`, `create_provider`, `MediaItem/Category/Series`, **معالجة أخطاء + مهلات (Timeouts) + retries + خيوط**.

### 2) الترجمة الاحترافية (بما في ذلك SubDL) (`player/subtitles.py`)
- **SubDL**: مفتاح API + لغة + عنوان + سنة + موسم/حلقة + imdb/tmdb، بحث + تحميل + **فك ضغط `.zip`** + تحويل.
- **ترجمة مدمجة (Embedded)** + **خارجية** (`SRT/VTT/ASS/SSA`)؛ استخراج ffmpeg اختياري.
- **تحويل `ASS/SSA` → `SRT`** نظيف متوافق.
- **خصائص الترجمة**: تفعيل/تعطيل، لغة، **إزاحة التوقيت (delay)**، **حجم الخط**، **اللون/الموضع**، حفظ/تطبيق.

### 3) استئناف المشاهدة (`player/resume.py` + `storage.py`)
- حفظ موضع التوقف + المدة + **نسبة التقدم** + المتبقي + اكتمال، للأفلام والحلقات وعناصر M3U، مفاتيح ثابتة، **resume من آخر نقطة أو restart من البداية**، عتبات، تخزين JSON ذرّي آمن للخيوط.

### 4) المفضلة + البحث المتقدم (`storage.py` + `search.py`)
- **المفضلة**: قنوات/أفلام/مسلسلات/حلقات/بوابات، add/remove/toggle/list/فلترة.
- **بحث متقدم**: الاسم، النوع (`live/movie/series/episode/radio/all`)، التصنيف، المجموعة، **السنة**، **التقييم**، اللغة؛ **داخل بوابة أو عبر عدة مصادر**؛ **خيوط**؛ عزل أخطاء المصدر؛ **فلاتر محفوظة (Saved Filters)** في JSON؛ `search_async`.

### 5) معمارية Enigma2 + واجهات FHD + GitHub
- **واجهات FHD 1920x1080** (`ui/` + `skin_fhd/*.xml`): شاشة البوابات/المصادر، شاشة القنوات/الأفلام/المسلسلات (+استئناف)، شاشة الترجمة؛ تعمل آمن بلا `enigma`.
- **طلبات الشبكة في خيوط منفصلة** (`run_async`/`ThreadPoolExecutor` + callbacks) حتى لا تتجمد الواجهة.
- **تمرير الروابط + الترويسات + الترجمة** لمشغلات Enigma2 (`player/stream_url.py`): `eServiceReference`, **exteplayer3/ServiceApp `5002`**, **gstplayer `5001`**, **النظام `4097`**, `User-Agent`/`Referer`, `play`.
- **`plugin.py`**: `Plugins()` + `PluginDescriptor` قياسي OpenATV (`WHERE_EXTENSIONSMENU` + `WHERE_PLUGINMENU`, `icon="plugin.png"`) مع توافق `PLUGIN_TYPE_*` للنسخ الأقدم. **`plugin.png`.**
- **`.gitignore` + `README.md` + `CONTROL/control` + `build_ipk.sh`** لبناء **`.ipk`**.
- **وحدات نظيفة** (`models`, `config_loader`, `m3u_parser`, `storage`, `search`, `providers/*`, `player/*`, `ui/*`) قابلة للتوسع دون كسر السابق.

---

## البنية

```
MultiPortalPlayer/
├── __init__.py
├── plugin.py                 # نقطة دخول Enigma2 (Plugins/PluginDescriptor)
├── plugin.png                # أيقونة الإضافة في قائمة Plugins / Extensions
├── models.py                 # Source/SourceType/Favorite/ResumePoint
├── config_loader.py          # JSON/TXT → Source
├── m3u_parser.py             # M3U/M3U8 + HLS
├── storage.py                # مفضلة + استئناف (ذرّي، thread-safe)
├── search.py                 # بحث متقدم + فلاتر محفوظة + خيوط
├── providers/                # Xtream + Stalker + http_client + errors + media
├── player/                   # stream_url + resume + subtitles (SubDL)
├── ui/                       # واجهات FHD آمنة
├── skin_fhd/                 # XML واجهات 1920x1080
├── tests/                    # unittest + MockHTTPServer + fixtures
├── examples/                 # نماذج مصادر JSON/TXT/M3U
├── tools/                    # إنشاء تقارير DOCX عربية RTL
├── CONTROL/control           # بيانات حزمة IPK
├── build_ipk.sh              # بناء .ipk
├── README.md
├── .gitignore
└── المساعدة/                 # توثيق عربي DOCX (RTL) + تقارير المراحل
```

---

## التثبيت على Enigma2

**أ) حزمة `.ipk`:**
```sh
sh build_ipk.sh                       # ينتج dist/MultiPortalPlayer_1.0.2_armv7ahf-neon.ipk
# انسخها للجهاز وثبّت:
opkg install MultiPortalPlayer_1.0.2_armv7ahf-neon.ipk
```
تُثبَّت في `/usr/lib/enigma2/python/Plugins/Extensions/MultiPortalPlayer`، ثم أعد تشغيل Enigma2 وافتح الإضافة من قائمة الإضافات. خصّص البناء:
```sh
PACKAGE_NAME=MultiPortalPlayer VERSION=1.0.2 ARCH=armv7ahf-neon OUTPUT_DIR=dist sh build_ipk.sh
SRC_DIR=src CONTROL_DIR=CONTROL sh build_ipk.sh
```

**ب) يدوياً:** انسخ محتويات الحزمة إلى `/usr/lib/enigma2/python/Plugins/Extensions/MultiPortalPlayer/` على الجهاز وأعد التشغيل.

**البيانات:** `CONTROL/control` (`Package`, `Version`, `Architecture: armv7ahf-neon`, `Maintainer`, `Depends: python3`, `Description`). **VU+ Zero 4K / OpenATV / Python 3.12**؛ `ARCH=all` لحزمة Python محمولة؛ `ARCH=armv7`, `ARCH=arm`, `ARCH=armv7ahf-neon` قابلة للضبط.

---

## الاختبار

```sh
python3 -m unittest discover -s tests -v
```
**240 اختباراً** (تُنفَّذ فعلياً؛ صفر فشل؛ بلا تحذيرات `ResourceWarning`/`SyntaxWarning`). اختبارات المزوّدات/SubDL تستخدم **خادم HTTP وهمي محلي**. الواجهات تُختبر **بدون `enigma`**. لا تُعدّل الملفات الموجودة.

---

## أمثلة مصادر (JSON / TXT)

```json
{ "sources": [
  {"name":"بوابة Stalker","type":"stalker","portal":"http://portal.example/c","mac":"00:1A:79:XX:XX:XX","token":"","profile":"1"},
  {"name":"Xtream","type":"xtream","server":"http://x.example","username":"u","password":"p"},
  {"name":"M3U","type":"m3u","url":"http://x.example/list.m3u8","epg_url":"http://x.example/epg.xml"}
] }
```
```
# TXT — سطر=مصدر، تعليقات #/;//، اكتشاف تلقائي
http://x.example/list.m3u8
بوابتي | http://portal.example/c | 00:1A:79:XX:XX:XX | TOKEN | 1
name=Xtream, type=xtream, server=http://x.example, username=u, password=p
```
أمثلة جاهزة في `examples/`. في Python:
```python
from MultiPortalPlayer import load_sources
sources = load_sources("examples/sources.json")
```

---

---

## بيانات المطور (معلومات المطور)

تظهر في **شاشة "معلومات المطور"** (`ui/about_screen.py`, `AboutScreen`, `skin_fhd/about_fhd.xml`, `plugin.open_about`) وفي `CONTROL/control`. وحدة `developer.py`:

- **الاسم والصفة:** الأستاذ محمد قادري — أستاذ مادة الفيزياء، ثانوية محمد الأخضر فيلالي، ولاية غرداية - الجزائر
- **البريد الإلكتروني:** kadri68@gmail.com
- **الهاتف:** `0662692987` — يُعرض **باتجاه LTR** (`\u2066…\u2069` LRI/PDI + `tel:`) كي لا ينعكس في الواجهة العربية RTL.
- **`Maintainer`** في `CONTROL/control` + `X-Maintainer-Phone` + `X-Maintainer-Role`. في `CONTROL`/GitHub غيّر `MAINTAINER`.

---

## مفتاح SubDL

مفتاح **SubDL** الافتراضي = `TnGKoIbM2DAwrw9IrYF3OYyMBRqBWr1y`. **قابل للتغيير/التجاوز** بثلاث طرق (الأولوية):
1. `SubDLClient(api_key="...")` / `SubDLClient(api_key=None→الافتراضي)`.
2. **`SubtitleSettings.subdl_api_key`** + `subdl_base_url` + `subdl_language` + `SubtitleSettingsStore` (ملف خارجي `subtitles.json`).
3. **متغير البيئة `SUBDL_API_KEY`**.
`SubDLClient.from_settings(settings)`؛ شاشة الترجمة `make_subdl` / `set_subdl_api_key`. **التحديث التلقائي:** `SubDLClient` يجلب عند كل بحث؛ `SubtitleSettingsStore.load()` يعيد قراءة الملف الخارجي.

---

## مصدر M3U عربي مدمج + تحديث تلقائي + تخزين مؤقت (`m3u_auto.py`)

مصدر `Source(type=m3u)` مدمج افتراضي للقنوات العربية (عام/إخباري/وثائقي/...؛ تصفية بالمجموعة):
```python
from MultiPortalPlayer.m3u_auto import arabic_m3u_source, M3UAutoUpdater, ARABIC_M3U_URL, ARABIC_M3U_SOURCE
src = arabic_m3u_source()                      # url=https://iptv-org.github.io/iptv/languages/ara.m3u (قابل للتجاوز)
up = M3UAutoUpdater(src.url, cache_path="cache/ara.m3u", ttl_seconds=3600, timeout=20)
pl = up.load()                                 # cache طازج → استخدم؛ وإلا حدّث؛ سقوط آمن
up.refresh_async(callback=lambda r: None)     # **خيط منفصل** لا يحجب الواجهة
items = up.items(); news = up.filter_group("News")
```
- `ARABIC_M3U_URL` افتراضي iptv-org `languages/ara.m3u` (قائمة عربية متجددة؛ يمكن تمرير `url=`).
- **تحديث تلقائي + TTL + خيط + `refresh_async`.**
- **cache ذرّي** على القرص (+ذاكرة +`.meta.json`) آمن.
- **سقوط آمن**: انقطاع الشبكة/فشل الرابط → الـ cache ثم قائمة فارغة؛ لا انهيار.
- لا يُضمن البث الحي للقنوات؛ القائمة تُحدّث من المصدر.

---

## GitHub Actions (بناء + إصدار تلقائي)

`.github/workflows/build-ipk.yml`:
- على `push`/`pull_request`/`workflow_dispatch`: `python3 -m unittest discover -s tests` + `sh -n build_ipk.sh`.
- **`build-ipk`**: `VERSION=... sh build_ipk.sh` → `dist/*.ipk`, رفع **artifact**.
- على **tag `v*`**: إنشاء **GitHub Release** وإرفاق `dist/*.ipk`.
الإصدار اليدوي موجود أعلاه. (إجراء `softprops/action-gh-release@v2` — تحقق من الإصدار على GitHub.)

---

---

## محاكاة تجريبية + لقطات شاشة (على GitHub + المجلد الحالي)

**محاكاة headless بدون Enigma2** (`simulation/`): تشغيل الشاشات فعلياً على نموذج موحّد + مصادر + بحث + مفضلة + استئناف + ترجمة، تفحص نجاح التطبيق، تكتب `simulation/output/simulation_report.json`, وتولّد **لقطات FHD 1920x1080 عربية RTL**.

```sh
# المحاكاة + اللقطات
python3 -m simulation.simulate            # أو python3 simulation/simulate.py
# للصور PNG (اختياري، التطبيق نفسه بلا تبعيات):
python3 -m pip install -r simulation/requirements-screenshots.txt
```
**المخرجات:** `screenshots/01_portals.{png,svg}`, `02_media`, `03_subtitles`, `04_about` + `screenshots/screenshots.json`. **في المجلد الحالي** `screenshots/` و**على GitHub** داخل المستودع (+ README أدناه). 
> ملاحظة صريحة: اللقطات **مولّدة من نموذج الشاشة headless**، وليست التقاطاً من **Enigma2 حي**؛ البث الحي غير مضمون؛ المصدر العربي يسقط آمناً. النموذج المساعد هنا لا يستطيع عرض الصور. `PNG` يعتمد `Pillow`+`arabic-reshaper`+`python-bidi` (لا `raqm`)؛ **`SVG` عربي RTL بلا تبعيات**.

### لقطات الشاشة
![البوابات والمصادر](screenshots/01_portals.png)
![القنوات/الأفلام/المسلسلات](screenshots/02_media.png)
![الترجمة](screenshots/03_subtitles.png)
![معلومات المطور](screenshots/04_about.png)

---

## المساهمة والتطوير على GitHub

المشروع نظيف ومعياري؛ التطوير المستمر عبر GitHub. لا تحذف/تستبدل ملفات؛ تغييرات صغيرة قابلة للمراجعة؛ اختبر كل تغيير.

```sh
git clone https://github.com/<user>/MultiPortalPlayer.git
cd MultiPortalPlayer
python3 -m unittest discover -s tests      # تأكد 240 OK
# عدّل وحدة واحدة + أضف اختباراً، ثم commit
git checkout -b feature/my-feature
git add -A && git commit -m "feat: ..." && git push -u origin feature/my-feature
```
افتح Pull Request. `.gitignore` يستبعد `__pycache__`, build/dist, `*.ipk`, بيانات محلية.

---

## بناء أول إصدار (Release + `.ipk`) على GitHub

```sh
# 1) ارفع المشروع (إن لم يكن لديك مستودع)
git init
git add -A
git commit -m "MultiPortalPlayer 1.0.2 — stages 1-4"
git remote add origin https://github.com/<user>/MultiPortalPlayer.git
git branch -M main
git push -u origin main

# 2) شغّل الاختبارات وابنِ الحزمة
python3 -m unittest discover -s tests
VERSION=1.0.2 sh build_ipk.sh                       # dist/MultiPortalPlayer_1.0.2_armv7ahf-neon.ipk

# 3) أنشئ tag وأصدر
git tag -a v1.0.2 -m "MultiPortalPlayer 1.0.2"
git push origin v1.0.2
# GitHub CLI (اختياري):
gh release create v1.0.2 dist/MultiPortalPlayer_1.0.2_armv7ahf-neon.ipk \
   --title "MultiPortalPlayer 1.0.2" \
   --notes "Stalker/Ministra + Xtream + M3U + JSON/TXT; favorites; resume; SubDL subtitles; advanced search; FHD UI; IPK."
```
أو من واجهة GitHub: **Releases → Draft a new release → Tag v1.0.2 → Attach `.ipk`**. راجع `CONTROL/control` وتأكد أن `Version` يطابق `v1.0.2`. عدّل `VERSION` عند البناء و`CONTROL/control`.

---

## التوثيق
تقارير المراحل العربية بصيغة **DOCX (RTL)** داخل `المساعدة/`. أداة الإنشاء `tools/make_docx_report.py`.
