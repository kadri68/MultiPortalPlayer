# MultiPortalPlayer

إضافة **Enigma2** متعددة المصادر مكتوبة بـ **Python**، مستوحاة من قدرات **MultiStalker Pro** ومطوّرة لتكون أكثر مرونة وقابلية للتوسع، **قابلة للنشر والتطوير المستمر على GitHub**. واجهات **FHD**، خيوط منفصلة للشبكة، معمارية نظيفة.

- **الإصدار:** `2.7.3`
- **اللغة:** Python 3.8+ (مُختبر محلياً على 3.14؛ **OpenATV / VU+ Zero 4K + Python 3.12** هدف تشغيلي؛ مُختبر على VU+ Zero 4K / OpenATV)
- **الاختبارات:** `python3 -m unittest discover -s tests` → **398 اختباراً** (تُنفَّذ فعلياً؛ تمرّ بلا تحذيرات)
- **الحزمة:** `.ipk` عبر `build_ipk.sh` (`Architecture: all` لـ VU+ Zero 4K؛ `ARCH=all` محمول)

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
sh build_ipk.sh                       # ينتج dist/MultiPortalPlayer_1.2.2_all.ipk
# انسخها للجهاز وثبّت:
opkg install MultiPortalPlayer_1.2.2_all.ipk
```
تُثبَّت في `/usr/lib/enigma2/python/Plugins/Extensions/MultiPortalPlayer`، ثم أعد تشغيل Enigma2 وافتح الإضافة من قائمة الإضافات. خصّص البناء:
```sh
PACKAGE_NAME=MultiPortalPlayer VERSION=1.2.2 ARCH=all OUTPUT_DIR=dist sh build_ipk.sh
SRC_DIR=src CONTROL_DIR=CONTROL sh build_ipk.sh
```

**ب) يدوياً:** انسخ محتويات الحزمة إلى `/usr/lib/enigma2/python/Plugins/Extensions/MultiPortalPlayer/` على الجهاز وأعد التشغيل.

**البيانات:** `CONTROL/control` (`Package`, `Version`, `Architecture: all`, `Maintainer`, `Depends: python3`, `Description`). **VU+ Zero 4K / OpenATV / Python 3.12**؛ `ARCH=armv7`, `ARCH=arm`, `ARCH=all` قابلة للضبط.

---

## الاختبار

```sh
python3 -m unittest discover -s tests -v
```
**398 اختباراً** (تُنفَّذ فعلياً؛ صفر فشل؛ بلا تحذيرات `ResourceWarning`/`SyntaxWarning`). اختبارات المزوّدات/SubDL تستخدم **خادم HTTP وهمي محلي**. الواجهات تُختبر **بدون `enigma`** إضافة إلى محاكاة Enigma2 بوحدات وهمية في عملية منفصلة. لا تُعدّل الملفات الموجودة.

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

## مفتاح SubDL (من ملف TXT — لا مفتاح مدمج)

منذ 1.1.0 **لا يوجد أي مفتاح SubDL مدمج في الكود** (المفتاح القديم المنشور مكشوف في تاريخ Git ويجب إلغاؤه من حساب SubDL وعدم استعماله). ضع مفتاحك الخاص في ملف نصي بمجلد بيانات الإضافة على الجهاز:

```
/etc/enigma2/MultiPortalPlayer/subdl_key.txt
```

الصيغ المقبولة (تعليقات `#` مسموحة):

```
# مفتاحي الخاص
YOUR_SUBDL_API_KEY
```
أو `SUBDL_API_KEY=YOUR_KEY` أو `api_key: YOUR_KEY`. تُقبل أيضاً أسماء `subdl.txt` و`api_key.txt` في نفس المجلد، ومتغيرا البيئة `SUBDL_API_KEY` و`SUBDL_API_KEY_FILE`. أولوية الحل: وسيط صريح في الكود > `SUBDL_API_KEY` > إعدادات الترجمة > ملف TXT. شاشة الترجمة تعرض حالة المفتاح مقنّعاً، وزر **GREEN** فيها يعيد قراءته من الملف. بدون مفتاح يظهر خطأ عربي واضح ولا يحدث أي طلب شبكي.

## استيراد الحسابات من ملف TXT

ضع ملفاً باسم `accounts.txt` (أو `sources.txt` / `portals.txt` / `xtream.txt` / `stalker.txt`) في مجلد البيانات `/etc/enigma2/MultiPortalPlayer/` أو أي ملف مصادر داخل مجلد `sources/` الفرعي، ثم اضغط **YELLOW** في شاشة البوابات لإعادة الاستيراد. إن لم توجد ملفات مصادر يُنشأ قالب `accounts.example.txt` (لا يُستورد) لتعديله وإعادة تسميته. سطر واحد لكل حساب، والتعليقات تبدأ بـ`#`:

```
# Xtream — صيغ متعددة
http://host.example:8080/get.php?username=USER&password=PASS&type=m3u_plus
host.example:8080|USER|PASS
حسابي | http://host.example:8080 | USER | PASS
name=Xtream, type=xtream, server=http://host.example, username=USER, password="كلمة سر بمسافات # وفواصل"
# Stalker / Ministra
http://portal.example/c|00:1A:79:XX:XX:XX
00:1A:79:XX:XX:XX|http://portal.example/c
بوابتي | http://portal.example/c | 00:1A:79:XX:XX:XX | TOKEN | 1
# M3U
http://x.example/list.m3u8
```

رابط `get.php`/`player_api.php` الحاوي username/password يُكتشف حساب Xtream لا قائمة M3U. الحقول الفارغة في صيغة `|` تحفظ مواضعها، والقيم المقتبسة في `key=value` تحفظ المسافات و`#` والفواصل. أمثلة كاملة في `examples/sources.txt`.

## أزرار الواجهة (1.2.2)

- **شاشة البوابات**: OK فتح المصدر (M3U/Xtream/Stalker — تحميل في خيط منفصل مع حالة تحميل)، RED مفضلة البوابة، GREEN بحث بالاسم، YELLOW إعادة استيراد ملفات TXT، BLUE الترجمة، MENU معلومات المطور، INFO تفاصيل آمنة (المضيف فقط).
- **شاشة الوسائط**: GREEN تبديل التبويب (مباشر/أفلام/مسلسلات، تحميل كسول)، YELLOW تبديل التصنيف، OK تشغيل أو فتح حلقات مسلسل، Cancel رجوع من الحلقات، RED مفضلة العنصر، BLUE الترجمة، INFO تفاصيل منقّحة.
- **شاشة الترجمة**: RED تفعيل/تعطيل، GREEN إعادة قراءة مفتاح SubDL من ملف TXT.
- **المشغّل**: OK يفتح مشغّلاً خاصاً (`ui/player_screen.py`) يرث `MoviePlayer` القياسي؛ **UP/DOWN أو CH+/CH- أثناء التشغيل يتنقّل بين قنوات/عناصر القائمة الظاهرة** (مع التفاف عند الطرفين ومزامنة تحديد القائمة وحفظ الاستئناف)، OK/INFO شريط معلومات فقط (لا قائمة قنوات الجهاز)، left/right seek، و**EXIT داخل المشغّل** يرجع لقائمة القنوات ويستعيد الخدمة السابقة. EXIT متتالٍ: مشغّل ← قائمة ← بوابات ← خروج نهائي من الإضافة. الوضع التلقائي AUTO يستخدم مشغل النظام `4097` للقنوات المباشرة/HLS، ولا يستخدم exteplayer3/`5002` إلا عند وجود ترويسات مطلوبة وتوفر ServiceApp فعلياً.
- **الخروج**: EXIT يغلق الشاشة الحالية مرة واحدة نظيفاً (إيقاف المؤقّتات وإبطال callbacks التحميل المعلقة وتعطيل ActionMap)؛ الخروج النهائي من شاشة البوابات يوقف أي خدمة بدأتها الإضافة بلا MoviePlayer ويستعيد الخدمة السابقة.

## إصلاحات 1.2.2 (اعتراض خام للاتجاهات وتركيز القائمة — من تجربة جهاز حقيقي)

- على الجهاز أُصلح دخول مجلد movie عند up/down أثناء التشغيل (المشغّل الخاص يعمل)، لكن up/down بقيت لا تعمل كما يجب، وكتابة قائمة القنوات باهتة كأن المؤشر لم يدخل الإطار.
- اعتراض مباشر لأكواد المفاتيح الخام عبر `enigma.eActionMap.bindAction` بأولوية سالبة عالية في شاشات القائمة (up/down خطوة، left/right صفحة) وفي المشغّل (up/CH+ تالي، down/CH- سابق؛ left/right seek لا تُعترض)، مع إعادة `1` handled حتى لا تصل الضغطة لخرائط الجهاز، ومنع ازدواج وصولها عبر ActionMap، وفك الربط عند `execEnd`/الإغلاق وإعادته عند `execBegin` حتى لا تُحجب أزرار النظام بعد الخروج.
- تركيز القائمة: تفعيل تحديد MenuList صراحة (`setSelectionEnable(True)`) عند الإنشاء و`execBegin` وبعد كل `set_items`، وألوان صريحة متباينة لودجت القائمة في سكينات media/portal/subtitles حتى لا يرث النص لوناً باهتاً من سكين المستخدم.
- تشخيص: ضغطات الاتجاه وحدها تُسجَّل مع الفهرس قبل/بعد، والزاب مع الفهرس قبل/بعد، دون أسرار أو روابط، لحسم أي عطل متبقٍّ من سجل الجهاز.
- المحاكاة: `eActionMap` وهمي يسجّل الربط/الفكّ ويحاكي المفتاح الخام؛ ضغطة خام تحرك مرة واحدة حتى مع وصولها عبر ActionMap، ولا ربط يتسرب بعد الخروج النهائي.

## إصلاحات 1.2.1 (تنقّل القائمة وMovie Selection — من تجربة جهاز حقيقي)

- على الجهاز نجح استيراد حسابات Xtream وStalker من ملفات TXT، لكن التنقّل داخل قائمة القنوات قبل الاختيار لم يعمل (المؤشر على الأولى فقط)، وup/down أثناء التشغيل فتحا نافذة Movie Selection على القرص الخارجي.
- القائمة: فهرس تحديد خاص (`_selected_index`) تديره up/down وleft/right (صفحة) ولا يعتمد على تحديد MenuList الداخلي، مع مزامنة التحديد البصري بعد كل `setList`، وحفظ المؤشر عبر `refresh`، وإعادته لصفر عمداً فقط عند تغيير التبويب/التصنيف/الحلقات/البحث، ومزامنته مع قناة المشغّل عند الرجوع.
- المشغّل: كل وسائطه تُمرَّر موضعياً (بعض صور OpenATV لا تقبل kwargs في `openWithCallback` فكان الفتح يسقط لـMoviePlayer القياسي)، وتجاوز طرق فتح أفلام الجهاز (`showMovies` وأخواتها) وسياقاتها لتعرض شريط المعلومات، وتسجيل أي مشغّل فُتح فعلياً في السجل.
- المحاكاة تحاكي عطل الجهاز: MenuList لا يتحرك ويعيد 0 دائماً، و`openWithCallback` يرفض kwargs، وMoviePlayer الافتراضي يفتح Movie Selection عند up/down.

## جديد 1.2.0 (تنقّل القنوات والخروج النهائي — من تجربة جهاز حقيقي)

- مشغّل خاص يرث `MoviePlayer` ويتجاوز طرق InfoBar وخرائطه الافتراضية بأولوية أعلى، فلا تفتح up/down نوافذ الجهاز بعد الآن؛ التنقّل داخل قائمة الإضافة نفسها (مباشر/أفلام/حلقات) مع حلّ رابط التالي في الخلفية (Stalker `create_link`) والأحدث يفوز عند الضغط المتكرر.
- الخروج النهائي: التنظيف انتقل إلى `doClose` (لا تعطيل أزرار قبل قبول الإغلاق المؤجل من AnimationSetup)، و`execBegin` يعيد تفعيل الأزرار والمؤقّت بعد رجوع أي شاشة ابن.
- محاكاة Enigma2 تشمل خرائط MoviePlayer الافتراضية التي تفتح قائمة الجهاز، والإغلاق المؤجل، وسلسلة EXIT كاملة وإعادة فتح الإضافة.

## إصلاحات 1.1.2 (انهيار الخروج وتسليم خيط الواجهة — من سجلات جهاز حقيقي)

- **انهيار الخروج**: `Screen` في Enigma2 ترث `dict` و`deleteGUIScreen` يستدعي `self.items()`؛ خاصية قائمة باسم `items` كانت تظلّلها فانهار الخروج بـ`TypeError`. أُعيدت تسمية الخصائص المتعارضة (`_list_rows`، `source_list`، `media_source`) ولا تظليل لأي خاصية `Screen`/`dict`.
- **مؤقّت eTimer**: الـAPI الحقيقية على OpenATV هي `timer.callback.append(...)` ولا يوجد `timeout.connect`. التسليم لخيط الواجهة يستخدمها الآن، وإن فشل ربط مؤقّت تُوضَع الـcallbacks في قائمة يفرّغها مؤقّت polling على خيط الواجهة — لا لمس للواجهة أو المشغّل من خيط عامل أبداً.
- المحاكاة في `tests/test_enigma2_simulation.py` أصبحت مطابقة للجهاز: `Screen` ترث `dict` فعلاً مع `deleteGUIScreen`، و`eTimer` بلا `timeout.connect`، واختبارات انحدار للإغلاق ولتسليم خيط الواجهة.

## إصلاحات 1.1.1 (تشغيل/خروج على جهاز حقيقي)

- مرجع الخدمة بصيغة بوكيهات Enigma2 القياسية: يُهرَّب `:` فقط إلى `%3a` وتبقى `//` والمسار والمنفذ والاستعلام، والاسم يبقى مقروءاً — بدل الترميز الكامل للرابط الذي منع تشغيل القنوات.
- التشغيل عبر `Screens.InfoBar.MoviePlayer` بدل `playService` من داخل شاشة القائمة، مع حفظ/استعادة الخدمة السابقة وseek لموضع الاستئناف، وسقوط آمن إلى `playService` مع إخفاء القائمة وEXIT يوقف ويستعيد.
- إغلاق نظيف لكل الشاشات، سجل بلا fsync لكل ضغطة وبحد حجم 512KB مع تدوير، وCache لفرز/صفوف القوائم الكبيرة حتى لا تتشنج الواجهة.
- محاكاة Enigma2 بوحدات وهمية في `tests/test_enigma2_simulation.py` تغطي فتح/إغلاق كل الشاشات وكل الأزرار وMoviePlayer والخروج أثناء التحميل وcallbacks بعد الإغلاق والقوائم الفارغة والأخطاء المنقّحة وOK المتكرر وغياب nav/MoviePlayer وقائمة 20 ألف قناة.

## الأمان (1.2.2)

- لا أسرار مدمجة؛ كلمات المرور والتوكنات والمفاتيح تُنقَّح من رسائل الأخطاء والسجلات والعرض على الشاشة (`redact.py`)، والقوائم تعرض `scheme://host:port` فقط.
- الجلب يقبل http/https فقط وبسقوف حجم (64MB للقوائم والاستجابات، 10MB لملفات الإعدادات، حدود لترجمة ZIP).
- مصادقة صارمة في Xtream وStalker (لا نجاح كاذب)، وترقيم Stalker يجلب كل الصفحات بسقف أمان، وغياب MAC صالح خطأ واضح.
- ملفات التخزين والإعدادات تُكتب بصلاحيات `0600`، وبناء IPK يفشل عند غياب ملف مطلوب ولا يشحن ملفات شاردة.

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
python3 -m unittest discover -s tests      # تأكد 376 OK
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
git commit -m "MultiPortalPlayer 1.2.0 — stages 1-4"
git remote add origin https://github.com/<user>/MultiPortalPlayer.git
git branch -M main
git push -u origin main

# 2) شغّل الاختبارات وابنِ الحزمة
python3 -m unittest discover -s tests
VERSION=1.2.2 sh build_ipk.sh                       # dist/MultiPortalPlayer_1.2.2_all.ipk

# 3) أنشئ tag وأصدر
git tag -a v1.2.2 -m "MultiPortalPlayer 1.2.2"
git push origin v1.2.2
# GitHub CLI (اختياري):
gh release create v1.2.2 dist/MultiPortalPlayer_1.2.2_all.ipk \
   --title "MultiPortalPlayer 1.2.2" \
   --notes "Stalker/Ministra + Xtream + M3U + JSON/TXT; favorites; resume; SubDL subtitles; advanced search; FHD UI; IPK."
```
أو من واجهة GitHub: **Releases → Draft a new release → Tag v1.2.2 → Attach `.ipk`**. راجع `CONTROL/control` وتأكد أن `Version` يطابق `v1.2.2`. عدّل `VERSION` عند البناء و`CONTROL/control`.

---

## التوثيق
تقارير المراحل العربية بصيغة **DOCX (RTL)** داخل `المساعدة/`. أداة الإنشاء `tools/make_docx_report.py`.
