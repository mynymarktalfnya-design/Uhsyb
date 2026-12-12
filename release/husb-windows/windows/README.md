# تشغيل حُسب المحلي على Windows

تشغّل الحزمة نسخة الإنتاج المبنية من الواجهة وخادم FastAPI المحليين. لا تستخدم `pnpm dev` ولا تحتاج Node.js بعد بناء الحزمة. يشغّل `local_runtime.py` الواجهة على `127.0.0.1:5173`، ويشغّل API على `127.0.0.1:8080` عندما تكون إعدادات قاعدة البيانات موجودة.

## الملفات الرئيسية

- `local_runtime.py`: المشرف، مراقبة API والاتصال وتشغيل Telegram.
- `start-local.ps1`: إنشاء `.venv` وتثبيت المتطلبات وتشغيل المشرف.
- `install-local.ps1`: إنشاء Scheduled Task باسم `HusbAccounting`.
- `offline_store.py`: طابور SQLite دائم مستقل للعمليات المساندة.
- `../artifacts/market-frontend/dist/public`: الواجهة النهائية المضمنة في ZIP.

## تشغيل يدوي

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\windows\start-local.ps1
```

ثم افتح `http://127.0.0.1:5173/login`.

## الأمان والبيانات

لا توجد أسرار في الحزمة. اضبط `JWT_SECRET_KEY` و`MONGO_URL` أو `NEON_DATABASE_URL` و`DB_NAME` وبيانات Telegram كمتغيرات بيئة Windows أو من إعدادات النظام. لا تستخدم `ALLOW_MONGOMOCK=true` في الإنتاج؛ `mongomock` مؤقت في الذاكرة وغير مناسب لتخزين الحسابات أو المبيعات.

عمليات POS غير المتصلة تحفظها الواجهة في IndexedDB مشفر باستخدام AES-GCM-256 وPBKDF2-SHA-256 مع Operation ID لمنع التكرار، ثم تُزامن تلقائياً عند عودة الإنترنت. يتطلب أول تسجيل دخول بعد تثبيت جديد اتصالاً بقاعدة البيانات؛ لا ندّعي أن قاعدة بيانات كاملة تُنشأ دون مصدر بيانات أو نسخة محلية.

## السجلات والفحص

توجد السجلات في `windows/logs` ولا ينبغي رفعها إلى GitHub. راقب `api.log` و`frontend.log` و`telegram.log`. افحص:

```powershell
Invoke-WebRequest http://127.0.0.1:5173/login
Invoke-WebRequest http://127.0.0.1:8080/api/health
Get-ScheduledTask -TaskName HusbAccounting
```

## الإلغاء

```powershell
.\windows\uninstall-local.ps1
```

تأكد من أخذ نسخة احتياطية قبل حذف ملفات البيانات أو النسخ المحلية.
