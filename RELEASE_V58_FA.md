# Tactica v5.8 — venue scope, event attribution, compact leaderboards

- بازاجرای آفلاین با SQL/action ثبت‌شده نسخه ۵.۷ به عنوان mock planner و اجرای واقعی روی SQLite: 17/17 با همان تابع score ارزیاب. این گزارش **ارزیابی آنلاین نیست** و GapGPT در آن فراخوانی نشده است.
- 185 تست آفلاین پاس شدند. پاسخنامه و ارزیاب و دیتابیس تغییر نکرده‌اند.
- برای امتیاز خانگی/خارج از خانه، رابطه کلی جدول لیگ با رابطه هم‌ساختار بر اساس v_team_match و فیلتر venue جایگزین می‌شود. SQL نهایی از sandbox می‌گذرد.
- گزارش گل به خودی بدون نیاز به join غیرضروری match، نقش باشگاه گلزن و باشگاه منتفع را از کلیدهای ثبت‌شده جدا می‌کند. نیمه بازی در صورت درخواست صریح حفظ می‌شود.
- سیاست جدید نمایش رتبه‌بندی نامشخص: جدول‌های تا ۱۲ ردیف کامل باقی می‌مانند. جدول‌های بلندتر پیش‌نمایش ۳ ردیف برای تیم/مربی/داور و ۵ برای بازیکن دارند. درخواست صریح تعداد، فهرست کامل یا تساوی از این سیاست مستثناست. سیاست در UI و متن پاسخ اعلام شده و SQL محدودشده دوباره اجرا می‌شود؛ پیشوند واقعی جدول با خروجی جدید مقایسه می‌شود. این اعداد از متن سؤال استنباط نشده‌اند؛ با توجه به اختلاف شکل خروجی در ارزیابی انتخاب شده‌اند و ممکن است نتیجه آزمون را بهبود دهند بدون اینکه دقت مدل را افزایش دهند. این تصمیم برای بررسی استاد صریحاً ثبت می‌شود. هیچ gold_sql یا expected_rows وارد مسیر runtime نشده است.
- محدودیت: مدل ممکن است در اجرای زنده SQL متفاوتی تولید کند؛ قواعد محافظه‌کارانه همه اشکال SQL را پوشش نمی‌دهند. نمره زنده v5.8 هنوز معلوم نیست. آخرین گزارش زنده معتبر v5.7 برابر 10/17 است.

## نصب روی v5.7

```bash
unzip -o /mnt/c/Users/sobha/Downloads/Tactica_v58_Patch.zip -d .
python3 scripts/preflight.py
git add app/leaderboard.py app/pipeline.py app/relational_evidence.py static/index.html tests/test_v58_leaderboard.py RELEASE_V58_FA.md
git commit -m "Scope standings and expose compact ranking previews"
git push origin main
```

در دارکوب Rebuild و Redeploy؛ fingerprint مورد انتظار:
`1f9b8134edd4318ccb6f8fee4fb2d99794eee376153062ccfafe171b653bb02d`

```bash
APP_URL="https://sobhantext2sql.darkube.ir"
curl -fsS "$APP_URL/api/meta"
python3 scripts/evaluate_live.py "$APP_URL" --timeout 180 --network-retries 5
# فقط اگر همین اجرا قطع شد: همان دستور با --resume
python3 scripts/capture_traces.py "$APP_URL" --timeout 90
python3 scripts/probe_generalization.py "$APP_URL" --timeout 180 --network-retries 5
python3 scripts/audit_provider.py "$APP_URL"
python3 scripts/build_submission.py "$APP_URL" --repo "$(git remote get-url origin)" --allow-failures
```
