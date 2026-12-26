# FarisPDF

[English](README.md) | [简体中文](README.zh.md) | **العربية** | [Deutsch](README.de.md) | [Français](README.fr.md) | [Español](README.es.md)

<img src="src/farispdf/assets/icon.png" width="120" alt="أيقونة FarisPDF">

FarisPDF هو تطبيق macOS لقراءة ملفات PDF وتحريرها، مبني باستخدام Python وPySide6 وPyMuPDF. يعمل أصلاً على أجهزة Mac المزودة بشرائح Apple Silicon، ويوفر واجهة كاملة بست لغات.

![النافذة الرئيسية لتطبيق FarisPDF](docs/screenshot.png)

## الميزات

- **القراءة والتنقل:** فتح ملفات PDF، ووضع الصفحة المفردة والتمرير المتواصل، وصور مصغرة للصفحات، والتكبير والملاءمة مع العرض، وملء الشاشة، والبحث مع الانتقال إلى النتيجة السابقة أو التالية، وتدوير الصفحات، والملفات الحديثة، وفتح ملفات PDF المحمية بكلمة مرور.
- **التحرير والتعليق:** إضافة النص وتعديله وحذفه؛ وإدراج الصور والتوقيعات اليدوية؛ ورسم المستطيلات والأشكال البيضاوية والخطوط والأسهم؛ وتمييز النص؛ وحجب النص المحدد أو المنطقة المحددة؛ ونسخ النص؛ وطباعة الصفحات وتصديرها.
- **حذف العناصر المضافة:** انقر على الصورة أو التوقيع أو الشكل المضاف بأداة التحديد ثم اضغط Delete أو Backspace، أو استخدم قائمة النقر بزر الماوس الأيمن. لا يتم تعديل الرسومات الأصلية في ملف PDF.
- **إدارة الصفحات:** إدراج صفحة فارغة، وتكرار الصفحة الحالية أو حذفها أو تحريكها لأعلى أو لأسفل، واستخراج الصفحات وتصديرها.
- **المخطط والعلامات المرجعية:** يتم عرض المخطط المضمّن في ملف PDF مباشرةً؛ وإذا لم يوجد مخطط، يتم إنشاؤه تلقائيًا من عناوين الصفحات. يمكنك أيضًا إضافة علامات مرجعية شخصية تُحفظ محليًا لكل ملف.
- **واجهة بست لغات:** 简体中文 وEnglish والعربية (من اليمين إلى اليسار) وDeutsch وFrançais وEspañol. عند التشغيل الأول يختار FarisPDF لغة واجهة macOS تلقائيًا إذا كانت مدعومة، وإلا يستخدم الإنجليزية؛ ويتم حفظ أي لغة تختارها يدويًا.

## التنزيل والتثبيت

نزّل أحدث إصدار: [FarisPDF 0.1.0 لأجهزة Apple Silicon (arm64)](https://github.com/Kboushi/farispdf/releases/latest).

نسخة التثبيت بالعربية: [FarisPDF-0.1.0-arm64-ar.dmg](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-ar.dmg). تتبع واجهة التطبيق لغة نظام macOS تلقائيًا؛ اختيار ملف DMG يغيّر فقط نص تعليمات نافذة التثبيت (لغات أخرى: [English](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64.dmg)، [简体中文](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-zh.dmg)، [Deutsch](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-de.dmg)، [Français](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-fr.dmg)، [Español](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-es.dmg)).

1. افتح الملف `FarisPDF-0.1.0-arm64-ar.dmg`.
2. اسحب **FarisPDF** إلى مجلد **Applications** ثم أخرج صورة القرص.
3. افتح FarisPDF من Launchpad أو من مجلد التطبيقات.

إذا ظهرت رسالة مثل **«Apple could not verify ‘FarisPDF’ is free of malware…»**، فانقر على **Done** (ولا تنقر على **Move to Trash**). يحدث ذلك لأن التطبيق موقّع بشكل مؤقت (ad-hoc) وغير موثّق من Apple، وليس بسبب اكتشاف برامج ضارة. بعد وضع FarisPDF في مجلد Applications، نفّذ الأمر التالي في Terminal لإزالة سمة الحجر الصحي، ثم أعد فتح التطبيق:

```bash
xattr -dr com.apple.quarantine /Applications/FarisPDF.app
```

يتطلب جهاز Mac مزودًا بشريحة Apple Silicon (M1/M2/M3/M4، arm64).

## البناء من المصدر

```bash
uv sync
uv run farispdf
./packaging/build_dmg.sh
```

يستخدم `uv` تلقائيًا إصدار Python 3.15 المحدد في `.python-version`. يُنشئ سكربت البناء ستة ملفات DMG: `dist/FarisPDF-<version>-arm64.dmg` (تعليمات إنجليزية) والنسخ المترجمة `-zh` و`-ar` و`-de` و`-fr` و`-es`.

## بنية المشروع

```text
src/farispdf/__init__.py   كود التطبيق الرئيسي
src/farispdf/i18n.py       ترجمات اللغات الست
src/farispdf/assets/       أيقونات التطبيق
packaging/                 سكربتات بناء DMG وتعليمات التثبيت
```

## الخصوصية

يعمل FarisPDF محليًا بالكامل. تُحفظ العلامات المرجعية الشخصية في `~/Library/Application Support/FarisPDF/bookmarks.json`، ولا تُرفع ملفات PDF إلى أي مكان.

## الترخيص

حقوق النشر © 2026 Kboushi.

مرخّص بموجب [ترخيص Apache، الإصدار 2.0](LICENSE).
