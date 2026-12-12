# تثبيت حزمة حُسب المحاسبية على Windows

هذه الحزمة تشغّل نسخة الإنتاج المبنية من الواجهة مع FastAPI محلياً على الجهاز. لا تحتوي على `.env` أو رموز Telegram أو Google Drive أو كلمات مرور أو روابط قواعد البيانات. لا تفك الضغط فوق مجلد GitHub، ولا ترفع مجلد `windows/logs` إلى المستودع.

## المتطلبات مرة واحدة

- Windows 10 أو 11، وPython 3.11 أو أحدث.
- اتصال إنترنت **لأول تثبيت فقط** حتى تُثبت حزم Python. بعد اكتمال التثبيت يمكن تشغيل الواجهة والملفات المبنية دون pnpm أو Node.js.
- اتصال بقاعدة البيانات عند أول تسجيل دخول وإعداد الحساب. بعد تسجيل الدخول تبقى عمليات POS المشفرة في المتصفح عند انقطاع الإنترنت، وتُرسل تلقائياً عند عودة الاتصال.

## التثبيت السريع

1. فك ضغط ZIP كاملاً في مجلد ثابت، مثل `C:\Husb`.
2. ثبّت Python من المصدر الرسمي مع تفعيل **Add Python to PATH**.
3. اضغط بزر الفأرة الأيمن على `install-windows.cmd` واختر التشغيل كمسؤول.
4. ينتظر المثبت إنشاء `.venv`، تثبيت المتطلبات، وإنشاء Scheduled Task باسم `HusbAccounting`، ثم يفتح النظام على:

   `http://127.0.0.1:5173/login`

يمكن أيضاً تشغيل `windows\start-local.ps1` يدوياً بعد اختيار `Set-ExecutionPolicy -Scope Process Bypass`.

## إعداد الأسرار محلياً

ضع الأسرار في متغيرات بيئة Windows أو في مدير أسرار محلي، وليس داخل ZIP أو GitHub:

```powershell
[Environment]::SetEnvironmentVariable('JWT_SECRET_KEY', 'مفتاح محلي طويل لا يقل عن 32 حرفاً', 'User')
[Environment]::SetEnvironmentVariable('MONGO_URL', 'رابط قاعدة الاختبار أو الإنتاج', 'User')
[Environment]::SetEnvironmentVariable('DB_NAME', 'market_db', 'User')
[Environment]::SetEnvironmentVariable('TELEGRAM_BOT_TOKEN', 'القيمة محلياً', 'User')
[Environment]::SetEnvironmentVariable('TELEGRAM_CHAT_ID', 'المعرف محلياً', 'User')
```

أعد تسجيل الدخول إلى Windows أو أعد تشغيل Scheduled Task بعد تغيير المتغيرات. لا تطبع القيم في السجل. يقرأ النظام إعدادات Telegram التي يحفظها المدير من إعدادات النظام، ويبدأ العامل المستقل فقط عند توفر الإنترنت ووجود إعدادات صحيحة.

## العمل دون إنترنت والمزامنة

- لا تغلق تبويب النظام أثناء إدخال عملية غير متصلة قبل ظهور إشعار حفظها محلياً.
- طابور POS في IndexedDB مشفر بـ AES-GCM-256 مع PBKDF2-SHA-256، ويملك Operation ID لمنع التكرار.
- عند عودة الاتصال تُرسل العمليات بالترتيب، وتبقى العملية الفاشلة في الطابور للمراجعة ولا تُحذف بصمت.
- يعلن Telegram اكتمال المزامنة فقط بعد نجاح كل العمليات؛ وإذا بقيت عملية فاشلة يظهر تحذير بدلاً من إعلان نجاح مضلل.
- النسخ المحلية وGoogle Drive وTelegram تعتمد على اتصال الإنترنت؛ تُعاد المحاولة من خادم API عند عودة الاتصال.

> ملاحظة مهمة: أول تسجيل دخول بعد تثبيت جديد يحتاج قاعدة البيانات. العمل دون إنترنت المقصود هو استمرار جلسة المستخدم المحفوظة وتخزين عمليات POS مؤقتاً بشكل مشفر، وليس إنشاء حسابات أو استرجاع قاعدة بيانات جديدة دون اتصال.

## التحقق والتشخيص

```powershell
Get-ScheduledTask -TaskName HusbAccounting
Get-Content .\windows\logs\frontend.log -Tail 50
Get-Content .\windows\logs\api.log -Tail 50
Invoke-WebRequest http://127.0.0.1:5173/login
Invoke-WebRequest http://127.0.0.1:8080/api/health
```

حالة `200` من الرابطين تعني أن الواجهة وFastAPI يعملان. إذا ظهر `502` من الواجهة فملف API غير متاح أو لم تُضبط قاعدة البيانات. لا تستخدم `ALLOW_MONGOMOCK=true` في الإنتاج لأنه تخزين مؤقت في الذاكرة ويؤدي إلى فقدان البيانات عند إعادة التشغيل.

## إلغاء التثبيت

```powershell
.\windows\uninstall-local.ps1
Unregister-ScheduledTask -TaskName HusbAccounting -Confirm:$false
```

بعد التأكد من وجود نسخة احتياطية، احذف مجلد الحزمة. لا تحذف `%ProgramData%` أو ملفات النسخ إلا بعد مراجعة النسخ المطلوبة.
