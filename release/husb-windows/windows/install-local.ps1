param(
  [string]$InstallDir = (Split-Path -Parent $PSScriptRoot),
  [string]$TaskName = "HusbAccounting"
)
$ErrorActionPreference = "Stop"
$Backend = Join-Path $InstallDir "market-backend"
$StartScript = Join-Path $InstallDir "windows\start-local.ps1"
if (!(Test-Path $StartScript)) { throw "لم يتم العثور على ملفات حزمة حُسب الكاملة." }
$PythonCommand = Get-Command py -ErrorAction SilentlyContinue
if (-not $PythonCommand) { $PythonCommand = Get-Command python -ErrorAction SilentlyContinue }
if (-not $PythonCommand) { throw "ثبّت Python 3.11 أو أحدث ثم أعد تشغيل المثبت." }
$Venv = Join-Path $Backend ".venv"
if (!(Test-Path (Join-Path $Venv "Scripts\python.exe"))) {
  & $PythonCommand.Source -3 -m venv $Venv
  & (Join-Path $Venv "Scripts\python.exe") -m pip install --upgrade pip
  & (Join-Path $Venv "Scripts\python.exe") -m pip install -r (Join-Path $Backend "requirements.txt")
}
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$StartScript`" -InstallDir `"$InstallDir`"" -WorkingDirectory $InstallDir
$trigger = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Description "تشغيل نظام حُسب المحاسبي المحلي والمزامنة" -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Write-Host "تم تثبيت حُسب وتشغيله. افتح http://127.0.0.1:5173/login"
Write-Host "لتعيين الأسرار محلياً استخدم متغيرات Windows أو ملف إعدادات خارج مجلد الحزمة؛ لا تضعها في GitHub."
