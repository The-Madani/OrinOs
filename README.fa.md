<p align="center">
  <img src="branding/wordmark.png" alt="OrinOs" width="440">
</p>

<p align="center">
  فارسی · <a href="README.md">English</a>
</p>

<p align="center">
  <img alt="license" src="https://img.shields.io/badge/license-GPL--3.0-2e7d32">
  <img alt="base" src="https://img.shields.io/badge/based%20on-Arch%20Linux-1793d1">
  <img alt="built with" src="https://img.shields.io/badge/built%20with-archiso-555">
  <img alt="status" src="https://img.shields.io/badge/status-in%20active%20development-e4bb78">
</p>

<p align="center"><strong>یک توزیع مستقل مبتنی بر Arch Linux — ایزوی زنده، نصب‌کنندهٔ گرافیکی،<br>
مخزن بستهٔ اختصاصی و هویتی یکپارچه برای دسکتاپ.</strong></p>

<p align="center">
  <img src="branding/wallpaper.png" alt="والپیپر OrinOs: نشان سیاره‌ای فیروزه‌ای روی زمینهٔ تیره" width="960">
</p>

<p align="center">
  <a href="docs/ARCHITECTURE.md">معماری</a> ·
  <a href="docs/TESTING.fa.md">راهنمای آزمون</a> ·
  <a href="installer/README.md">نصب‌کننده</a>
</p>

---

<div dir="rtl">

## OrinOs چیست؟

OrinOs یک توزیع مستقل مبتنی بر Arch Linux است. OrinOs **یک fork نیست**: هر چیزی که در مخازن Arch وجود دارد، بدون تغییر و مستقیماً از Arch مصرف می‌شود. OrinOs فقط بخش‌های خودش را توسعه و نگهداری می‌کند — یک ISO زنده (live)، پیکربندی توزیع، یک نصب‌کنندهٔ گرافیکی، مخزن پکیج اختصاصی و برندینگ — در حالی که سیستم‌های نصب‌شده همچنان با `pacman -Syu` از مخازن Arch به‌علاوهٔ مخزن `[orinos]` به‌روزرسانی می‌شوند.

## نقاط قوت

- **ISO زنده** با `archiso` از پوشهٔ `profiles/` — دو نسخهٔ دسکتاپ و ترمینال.
- **نصب‌کنندهٔ گرافیکی** با PySide6 و پشتیبانی کامل فارسی/انگلیسی، با جریان ساده‌شدهٔ انتخاب دیسک و گزینه‌های پیشرفتهٔ اختیاری.
- **مسیر نصب آفلاین** — نصب‌کننده پیش از تغییر دیسک، مخزن محلی و آرشیوهای لازم را بررسی می‌کند. مخزن کاملِ ۷۷۳ بسته‌ای آماده است؛ ISO فعلی هنوز باید با این مخزن بازسازی و سپس در VM بدون اینترنت بررسی شود.
- **archinstall به‌عنوان کتابخانه** — موتور نصب آزموده‌شده، با ظاهر و منطق اختصاصی OrinOs.
- **مخزن اختصاصی** (`[orinos]`) شامل `orinos-desktop`، `orinos-installer` و `orinos-branding`.
- **هویت یکپارچه** — لوگو، والپیپر، استارتر GRUB، صفحهٔ ورود SDDM، تنظیمات kitty و fish و تم Plasma — فقط یک‌بار و در نخستین ورود اعمال می‌شود و تغییرات بعدی کاربر دست‌نخورده می‌ماند.
- **نصب کنار سیستم‌عامل دیگر** — نصب UEFI با پارتیشن‌بندی دستی، os-prober و `GRUB_DISABLE_OS_PROBER=false` برای دابل‌بوت GRUB.

## وضعیت

| بخش | وضعیت |
| --- | --- |
| معماری و نقشهٔ راه | ✅ انجام شد — [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| ISO زنده (پروفایل‌ها و ساخت) | ✅ پروفایل‌ها با `archiso` ساخته می‌شوند؛ ISO فعلی در `out/` قدیمی‌تر از مخزن آفلاین است |
| بک‌اند نصب (archinstall) | ✅ نمونهٔ اولیه به‌صورت آنلاین در ماشین مجازی تأیید شده؛ بررسی نسخهٔ فعلی باقی است |
| رابط گرافیکی (PySide6، فارسی/انگلیسی) | ✅ پیاده‌سازی شده؛ تأیید کامل نصب گرافیکی باقی مانده |
| نصب آفلاین | 🟡 مسیر نصب پیاده‌سازی شده و مخزن ۷۷۳ بسته‌ای آماده است؛ بازسازی ISO و آزمون آفلاین در VM باقی مانده |
| آزمون‌های خودکار | ✅ مجموعهٔ رگرسیون محلی سبز است |
| CI/CD و اولین انتشار عمومی | ⬜ برنامه‌ریزی‌شده |

## ساختار ریپو

<div dir="ltr">

```
docs/                 مستندات معماری و پروژه
profiles/             پروفایل‌های مشترک، دسکتاپ و ترمینال archiso
branding/             آثار برند (لوگو، وردمارک، والپیپر، پس‌زمینهٔ GRUB)
installer/            نصب‌کننده: archinstall به‌عنوان کتابخانه + مخزن [orinos]
packages/             سورس پکیج‌های OrinOs (PKGBUILDها) و ابزارهای مخزن آفلاین
```

</div>

## ساخت و آزمون

برای ساخت روی Arch Linux به `archiso` و برای مخزن بستهٔ OrinOs به `base-devel` (`makepkg`/`repo-add`) نیاز دارید. با آماده‌بودن پیش‌نیازها، آزمون‌های محلی بدون روت یا اینترنت اجرا می‌شوند؛ تست بوت به ماشین مجازی (`virt-manager`/`qemu` با `edk2-ovmf`) نیاز دارد.

<div dir="ltr">

```bash
./installer/tests/run-tests.sh
./packages/build-repo.sh
python3 packages/build-offline-repo.py --check-only
python3 packages/build-offline-repo.py
./build-iso.sh desktop       # یا: ./build-iso.sh terminal
```

</div>

فرمان‌های ساخت را با کاربر عادی اجرا کنید؛ `build-iso.sh` برای `mkarchiso` از `sudo` استفاده می‌کند. فایل ISO در `out/` قرار می‌گیرد. سازندهٔ مخزن آفلاین فقط از آرشیوهای موجود در سیستم استفاده می‌کند و کمبودها را به‌جای دانلود گزارش می‌دهد. مخزن‌های تولیدشده و فایل‌های ISO وارد گیت نمی‌شوند؛ پس دریافت سورس به‌تنهایی شامل آرشیو بسته‌ها نیست.

`build-iso.sh` وقتی مخزن آفلاین کامل باشد، آن را داخل ISO می‌گذارد. این برای نصب بدون اینترنت است؛ خودِ ساخت ISO ممکن است برای بسته‌های محیط زنده به مخازن Arch نیاز داشته باشد. ISO فعلی در `out/` پیش از آماده‌شدن مخزن ساخته شده و فعلاً نصب آفلاین را شامل نمی‌شود.

پیش‌نیازهای میزبان، محیط جداگانهٔ پایتون و بررسی‌های باقی‌ماندهٔ ماشین مجازی در [راهنمای آزمون](docs/TESTING.fa.md) آمده است؛ برای بازتولید تأیید نصب، [installer/README.md](installer/README.md) را ببینید.

## نقشهٔ راه

1. ✅ تعریف معماری
2. ✅ ISO حداقلی
3. ✅ تست بوت
4. ✅ پیکربندی توزیع
5. ✅ برندینگ
6. ✅ ارزیابی نصب‌کننده + PoC (کتابخانهٔ archinstall — پاس شد)؛ رابط گرافیکی پیاده‌سازی شد
7. 🟡 تست خودکار — آزمون‌های محلی سبز هستند؛ پوشش ماشین مجازی باقی مانده
8. ⬜ CI/CD
9. ⬜ اولین انتشار عمومی
10. ⬜ نگهداری بلندمدت

## مجوز

OrinOs نرم‌افزار آزاد و متن‌باز است. تمام کد و پیکربندی این ریپو تحت [GPL نسخهٔ ۳](LICENSE) منتشر می‌شود. آثار برند در پوشهٔ `branding/` (لوگو، wordmark، والپیپرها) مشمول GPL **نیستند**؛ شرایط استفاده از آن‌ها در [branding/LICENSE-BRAND.md](branding/LICENSE-BRAND.md) آمده است.

OrinOs وابسته به Arch Linux، تأییدشده توسط آن، یا fork آن نیست. «Arch Linux» نشان تجاری Arch Linux PKG است.

</div>
