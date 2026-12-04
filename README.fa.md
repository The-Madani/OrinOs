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

---

## OrinOs چیست؟

OrinOs یک توزیع مستقل مبتنی بر Arch Linux است. OrinOs **یک fork نیست**: هر چیزی که در مخازن Arch وجود دارد، بدون تغییر و مستقیماً از Arch مصرف می‌شود. OrinOs فقط بخش‌های خودش را توسعه و نگهداری می‌کند — یک ISO زنده (live)، پیکربندی توزیع، یک نصب‌کنندهٔ گرافیکی، مخزن پکیج اختصاصی و برندینگ — در حالی که سیستم‌های نصب‌شده همچنان با `pacman -Syu` از مخازن Arch به‌علاوهٔ مخزن `[orinos]` به‌روزرسانی می‌شوند.

## نقاط قوت

- **ISO زنده** با `archiso` از پوشهٔ `profiles/` — دو نسخهٔ دسکتاپ و ترمینال.
- **نصب‌کنندهٔ گرافیکی** با PySide6 و پشتیبانی کامل فارسی/انگلیسی، با جریان ساده‌شدهٔ انتخاب دیسک و گزینه‌های پیشرفتهٔ اختیاری.
- **مسیر نصب آفلاین** — نصب‌کننده می‌تواند با مخزن محلیِ داخل ISO، بدون هیچ دسترسی شبکه‌ای، بسته‌ها را بررسی و نصب کند.
- **archinstall به‌عنوان کتابخانه** — موتور نصب آزموده‌شده، با ظاهر و منطق اختصاصی OrinOs.
- **مخزن اختصاصی** (`[orinos]`) شامل `orinos-desktop`، `orinos-installer` و `orinos-branding`.
- **هویت یکپارچه** — لوگو، والپیپر، استارتر GRUB، صفحهٔ ورود SDDM، تنظیمات kitty و fish و تم Plasma — فقط یک‌بار و در نخستین ورود اعمال می‌شود و تغییرات بعدی کاربر دست‌نخورده می‌ماند.
- **دابل‌بوت آماده** — os-prober و `GRUB_DISABLE_OS_PROBER=false` هنگام نصب کنار سایر سیستم‌عامل‌ها.

## وضعیت

| بخش | وضعیت |
| --- | --- |
| معماری و نقشهٔ راه | ✅ انجام شد — [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| ISO زنده (پروفایل‌ها و ساخت) | ✅ با `archiso` ساخته می‌شود |
| بک‌اند نصب (archinstall) | ✅ در ماشین مجازی به‌صورت آنلاین تأیید شده |
| رابط گرافیکی (PySide6، فارسی/انگلیسی) | ✅ پیاده‌سازی شده؛ تأیید کامل نصب گرافیکی باقی مانده |
| نصب آفلاین | 🟡 پیاده‌سازی شده؛ تأیید در VM باقی مانده |
| آزمون‌های خودکار | ✅ مجموعهٔ رگرسیون محلی سبز است |
| CI/CD و اولین انتشار عمومی | ⬜ برنامه‌ریزی‌شده |

## ساختار ریپو

```
docs/                 مستندات معماری و پروژه
profiles/             پروفایل‌های مشترک، دسکتاپ و ترمینال archiso
branding/             آثار برند (لوگو، وردمارک، والپیپر، پس‌زمینهٔ GRUB)
installer/            نصب‌کننده: archinstall به‌عنوان کتابخانه + مخزن [orinos]
packages/             سورس پکیج‌های OrinOs (PKGBUILDها) و ابزارهای مخزن آفلاین
```

## ساخت و آزمون

ساخت ISO به Arch Linux با پکیج `archiso` نیاز دارد؛ ساخت مخزن اثبات مفهوم به `base-devel` (`makepkg`/`repo-add`) نیاز دارد. تست بوت و نصب به یک ماشین مجازی (`virt-manager`/`qemu` با `edk2-ovmf`) نیاز دارد.

```bash
./installer/tests/run-tests.sh   # مجموعهٔ رگرسیون محلی؛ بدون روت/اینترنت/دیسک
./build-iso.sh                   # ساخت ISO (فقط Arch)
```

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
