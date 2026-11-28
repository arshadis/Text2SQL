# Tactica v5.7 — Relational Evidence Completion

## وضعیت و اعتبار شواهد
- آخرین ارزیابی زنده واقعی نسخه v5.6: **9/17**؛ ۳ Trace واقعی و 5/6 آزمون مستقل مقادیر.
- این نسخه هنوز ارزیابی آنلاین نشده است. هیچ گزارش v5.6 به عنوان v5.7 استفاده نمی‌شود.
- Fingerprint کد v5.7: `e97a6c6d60f4ccf6f2d6539046a141d71d524876d3d3f60cd11d9e647c6fb2f1`.
- 179 تست آفلاین + بررسی 15 کوئری مرجع و 2 تعریف دام؛ تست مرجع با ارزیابی مدل متفاوت است.

## تغییرات
`app/relational_evidence.py` یک لایه محدود برای تکمیل زمینه روابط SQL تولیدشده است. فقط شکل ساده و قابل تحلیل SELECT را می‌پذیرد، بر اساس کلیدهای مستند روابط داده کار می‌کند، شرط‌ها و معیارها و LIMIT موجود را نگه می‌دارد، سپس از همان runner فقط‌خواندنی عبور می‌کند. در گزارش رویداد گل به خودی، نقش باشگاه گلزن و باشگاه منتفع از دو FK مستقل استخراج می‌شود و شناسه مسابقه به جای اتکا به تاریخ یا شماره هفته به عنوان کلید گزارش استفاده می‌شود؛ اگر کاربر تاریخ/هفته را خواسته باشد، حفظ می‌شود. در گزارش تاریخچه مربی، محدوده هفته ثبت‌شده و تعداد مسابقات از ردیف‌های همان مشاهده‌ها محاسبه می‌شود، نه تاریخ واقعی شروع یا پایان قرارداد. رتبه‌بندی بازیکن و مربی با برچسب باشگاه (در صورت چند باشگاه، فهرست متمایز) تکمیل می‌شود بدون تغییر سطح تجمع یا تعداد رتبه‌ها. در پاسخ‌های سقف‌خورده فقط پیشوند مشاهده‌شده مقایسه شده و به عنوان اثبات همه نتایج گزارش نمی‌شود. `app/narrative.py` سقف نمایش را به صراحت به کاربر اعلام می‌کند. هیچ SQL مرجع، داده پاسخنامه یا شناسه سؤال در مسیر تولید پاسخ استفاده نشده است. اسکریپت آفلاین بازاجرا به‌صورت جداگانه در scripts قرار دارد و وارد کانتینر تولید نمی‌شود.

## بازاجرای آفلاین روی گزارش واقعی v5.6
- 15 SQL ذخیره‌شده دوباره اجرا شد. 9/15 کوئری دقیقاً مطابق پاسخنامه بودند (دو امتناع تاریخی جداگانه و بدون بازاجرا باقی ماندند).
- q09 و q10 در بازاجرا از FAIL به PASS رسیدند؛ q13 و q14 ستون باشگاه را دریافت کردند. هر 6 سؤال رتبه‌بندی باقی‌مانده در پیشوند مورد انتظار تطابق دقیق دارند، اما تعداد ردیف متفاوت است، بنابراین همچنان FAIL هستند. این نتیجه نه 11/17 ارزیابی زنده است و نه تضمین نتیجه آینده.
- q06، q07، q12، q13 پاسخنامه 3 ردیف؛ q11 و q14 پاسخنامه 5 ردیف می‌خواهد. این Nها در سؤال مشخص نیست. هیچ محدودیت خاص سؤال اضافه نشده و معیار نمره‌دهی دست نخورده است.
- آزمون مستقل coaches: تمام 22 زوج مربی و باشگاه در گزارش v5.6 با کوئری مستقلِ دارای team.name انگلیسی مطابقت دارند؛ آزمون رسمی مستقلِ فعلی team.name_fa را می‌خواهد و FAIL باقی می‌ماند. این صرفاً اختلاف زبان برچسب در این مشاهده است، نه اثبات دقت عمومی مدل. برای سؤال جدید، کاربر می‌تواند صریحاً نام فارسی باشگاه را بخواهد. آزمون مستقل تغییر نکرده است.

## نصب
```bash
cd /mnt/c/Users/sobha/Downloads/AInative/EXC2/Football_Text2SQL_Final
unzip -o /mnt/c/Users/sobha/Downloads/Tactica_v57_Patch.zip -d .
python3 scripts/preflight.py
git add app/relational_evidence.py app/pipeline.py app/narrative.py tests/test_v57_relational_evidence.py scripts/replay_relational_evidence.py RELEASE_V57_FA.md
git commit -m "Complete verified relational report evidence"
git push origin main
```
در دارکوب Rebuild و Redeploy. قبل از شروع ارزیابی، از گزارش v5.6 پشتیبان بگیرید. سپس:
```bash
APP_URL="https://sobhantext2sql.darkube.ir"
curl -fsS "$APP_URL/api/meta"
python3 scripts/evaluate_live.py "$APP_URL" --timeout 180 --network-retries 5
```
فقط اگر اجرای جدید ناقص ماند، `--resume` را اضافه کنید. بعد از کامل شدن:
```bash
python3 scripts/probe_generalization.py "$APP_URL" --timeout 180 --network-retries 5
python3 scripts/verify_probe_semantics.py reports/generalization_probe.json
python3 scripts/capture_traces.py "$APP_URL" --timeout 180
python3 scripts/audit_provider.py "$APP_URL"
python3 scripts/audit_live_semantics.py reports/eval_report.json reports/generalization_probe.json
python3 scripts/build_submission.py "$APP_URL" --repo "$(git remote get-url origin)" --allow-failures
```
آخرین دستور بسته شواهد را با نتیجه واقعی می‌سازد. اگر گزارش شکست دارد، اسکریپت بسته را با وضعیت INCOMPLETE — REVIEW REQUIRED علامت می‌زند. لینک GitHub را بررسی کنید. اگر فرصت Deploy جدید ندارید، بسته مستقل v5.6 با 9/17 و Traceهای واقعی را نگه دارید؛ سورس v5.7 با شواهد v5.6 قابل ترکیب نیست. صورت تمرین گزارش تمام 17 مورد و دلایل شکست‌ها را خواسته و مهلت درج‌شده 27 نوامبر 2026 است؛ وضعیت تمدید مشخص نیست.
