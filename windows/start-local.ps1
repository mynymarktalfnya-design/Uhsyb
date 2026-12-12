param([string]$InstallDir = (Split-Path -Parent $PSScriptRoot))
$ErrorActionPreference = "Stop"
$Backend = Join-Path $InstallDir "market-backend"
$Python = (Get-Command py -ErrorAction SilentlyContinue)
if (-not $Python) { $Python = Get-Command python -ErrorAction SilentlyContinue }
if (-not $Python) { throw "يلزم تثبيت Python 3.11 أو أحدث قبل تشغيل حُسب." }
$VenvPython = Join-Path $Backend ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
  & $Python.Source -3 -m venv (Join-Path $Backend ".venv")
  & $VenvPython -m pip install --upgrade pip
  & $VenvPython -m pip install -r (Join-Path $Backend "requirements.txt")
}
$Runtime = Join-Path $InstallDir "windows\local_runtime.py"
if (-not (Test-Path (Join-Path $InstallDir "artifacts\market-frontend\dist\public\index.html"))) {
  throw "ملفات الواجهة المبنية غير موجودة داخل الحزمة. أعد فك ZIP الكامل."
}
& $VenvPython $Runtime
