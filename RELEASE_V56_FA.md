# Tactica v5.6 — Verified Report Layout

## منشأ و وضعیت
- این نسخه از سورس v5.5 با Fingerprint `691f8145e879579d2def73e7146f42db12c7195d18ad1e26cfac7d531d5cb727` ساخته شده است.
- آخرین ارزیابی زنده واقعی (v5.5): 7/17، کامل. سه Trace هم با همان Fingerprint موجود است.
- نسخه جدید هنوز روی دارکوب Deploy نشده است. هیچ نمره زنده‌ای برای v5.6 ادعا نمی‌شود.
- 172 تست آفلاین پاس شدند؛ 15/15 SQL مرجع با دیتابیس سازگار هستند. این اعداد نمره LLM نیستند.
- بازاجرای آفلاین SQLهای واقعی گزارش v5.5، با مدل شبیه‌سازی‌شده و بدون تماس به GapGPT: q01، q02، q09 از FAIL به PASS تبدیل شدند. 8/15 سؤال خواندنی در این بازاجرا PASS شدند؛ دو Trap از گزارش اصلی جداگانه PASS هستند. این ارزیابی زنده نیست.

## تغییرات
1. `app/report_layout.py`: قرارداد عمومی ترتیب ستون‌های گزارش. SQL دوباره از مسیر validate/dry-run/readonly اجرا می‌شود و فقط وقتی کل مقادیر، تعداد سطرها و در رتبه‌بندی ترتیب سطرها حفظ شده‌اند، ترتیب جدید پذیرفته می‌شود. در کوئری با ORDER BY/GROUP BY موقعیتی، خروجی ناقص یا ستون مبهم، بازنویسی انجام نمی‌شود.
2. اصلاح محدود تقدم AND/OR برای نتیجه یک دیدار با دو جهت متقارن و شرط finished از قبل موجود. شرطی جدید بر اساس پاسخنامه ساخته نمی‌شود.
3. غنی‌سازی کنترل‌شده گزارش تاریخچه مربیان و رتبه‌بندی افراد: از مدل می‌خواهد بازه و تعداد مشاهدات یا نام باشگاه مرتبط را اضافه کند، با حفظ تمام حقایق قبلی. نتیجه جدید باید از sandbox عبور کند، ستون‌های اصلی حفظ شوند و ستون اضافی از عبارت ساده مبتنی بر داده باشد. این کنترل ساختاری اثبات کامل معنای JOIN جدید نیست؛ گزارش زنده همچنان باید بررسی شود.
4. `scripts/probe_generalization.py`: تلاش مجدد هنگام خطای موقت شبکه، بررسی Fingerprint و تنظیمات ابتدا و انتهای اجرا.
5. `scripts/verify_probe_semantics.py`: پاسخ دریافت‌نشده را NOT EVALUATED گزارش می‌کند؛ دیگر به علت نبود کلید response کرش نمی‌کند. معیار مقایسه تغییر نکرده است.
6. ابزار Resume ارزیابی v5.5 نیز در این بسته حفظ شده است.

## تحلیل گزارش v5.5
| سؤال | دلیل FAIL واقعی |
|---|---|
| q01 | ستون‌های points و played جابه‌جا بودند؛ بازاجرای اصلاح‌شده PASS. |
| q02 | ستون‌های هویت تیم و نتیجه جابه‌جا بودند و تقدم AND/OR ناامن بود؛ بازاجرای اصلاح‌شده PASS. |
| q06 | 33 ردیف در مقابل 3؛ ردیف‌های اول درست بودند. |
| q07 | 18 ردیف در مقابل 3؛ امتیازات و ردیف‌های اول درست بودند. |
| q09 | ترتیب ستون‌های زمان و شناسه گلزن/باشگاه؛ بازاجرای اصلاح‌شده PASS. |
| q10 | بازه هفته‌ها و تعداد مسابقات در خروجی نبود؛ لایه غنی‌سازی برای گزارش‌های زمانی اضافه شد. |
| q11 | 20 ردیف در مقابل 5؛ پنج ردیف اول مطابق مرجع. |
| q12 | 18 ردیف در مقابل 3؛ سه ردیف اول مطابق مرجع. |
| q13 | نام تیم مربی حذف شده بود و 22 ردیف در مقابل 3؛ غنی‌سازی زمینه اضافه شد. |
| q14 | نام تیم بازیکن حذف شده بود و 10 ردیف در مقابل 5؛ غنی‌سازی زمینه اضافه شد. |

محدودیت‌های 3 و 5 در این شش سؤال رتبه‌بندی از متن خود سؤال قابل استخراج نیستند. هیچ LIMIT اختصاصی، SQL مرجع، یا expected_rows وارد inference نشده و معیار ارزیابی رسمی نیز تغییر نکرده است. q10/q13/q14 برای غنی‌سازی به پاسخ واقعی مدل وابسته‌اند و PASS آن‌ها تضمین نمی‌شود.

آزمون مستقل v5.5: Stadiums و VAR صحیح؛ Standings دارای اختلاف ترتیب/ساختار؛ Fixtures، Substitutions و Coaches به دلیل DNS پاسخ ندارند. این شش مورد امتیاز دقت عمومی مدل نیستند. سه Trace واقعی در گزارش v5.5 از نظر ساختار معتبرند.

## نصب (WSL)
```bash
cd /mnt/c/Users/sobha/Downloads/AInative/EXC2/Football_Text2SQL_Final
mkdir -p reports/historical_v55_complete
cp -a reports/eval_report.{json,md} reports/traces.{json,md} reports/generalization_probe.{json,md} reports/historical_v55_complete/
cp -a reports/eval_progress.json reports/historical_v55_complete/ 2>/dev/null || true
unzip -o /mnt/c/Users/sobha/Downloads/Tactica_v56_Patch.zip -d .
python3 scripts/preflight.py

git add app/report_layout.py app/pipeline.py app/llm.py \
  scripts/evaluate_live.py scripts/probe_generalization.py scripts/verify_probe_semantics.py \
  tests/test_evaluator_resume_v55.py tests/test_v56_report_layout.py RELEASE_V56_FA.md
git commit -m "Verify report projection and preserve ranked facts"
git push origin main
```
در پنل دارکوب Rebuild و Redeploy بگیر. Fingerprint مورد انتظار:
`72b2b5d6ef52c6d357a6ab3e1283d32740c92b11faa3218bc4c5aa9e503a6187`

```bash
APP_URL="https://sobhantext2sql.darkube.ir"
curl -fsS "$APP_URL/api/meta"
# اجرای اول نسخه جدید بدون --resume؛ گزارش v5.5 را وارد v5.6 نکن.
python3 scripts/evaluate_live.py "$APP_URL" --timeout 180 --network-retries 5
# فقط اگر همین اجرای v5.6 قطع شد:
# python3 scripts/evaluate_live.py "$APP_URL" --timeout 180 --network-retries 5 --resume
python3 scripts/probe_generalization.py "$APP_URL" --timeout 180 --network-retries 5
python3 scripts/verify_probe_semantics.py reports/generalization_probe.json
python3 scripts/capture_traces.py "$APP_URL" --timeout 180
python3 scripts/audit_provider.py "$APP_URL"
python3 scripts/audit_live_semantics.py reports/eval_report.json reports/generalization_probe.json
```
اگر همه 17 مورد PASS شدند، `python3 scripts/build_submission.py "$APP_URL"`؛ در غیر این صورت گزینه `--allow-failures` فقط بسته شواهد با وضعیت INCOMPLETE می‌سازد. URL مخزن GitHub واقعی خود را با `--repo` بده. گزارش‌ها را ویرایش یا ترکیب نکن.

بسته جداگانه `Tactica_v55_Submission_Evidence_7of17.zip` از سورس v5.5 و گزارش‌های واقعی ارسالی ساخته شده است؛ برچسب INCOMPLETE دارد و URL مخزن هنوز ارائه نشده است. در صورت Deploy v5.6 دیگر آن بسته نماینده نسخه فعلی سرور نیست.
