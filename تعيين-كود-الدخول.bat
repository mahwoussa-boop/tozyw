@echo off
chcp 65001 >nul
REM ============================================================
REM  زر المالك: تعيين كود الدخول للتطبيق
REM  يضيف أو يحدّث سطر APP_ACCESS_CODE في ملف .env
REM  لا يحتوي هذا الملف أي كود — القيمة من إدخال المالك فقط،
REM  ولا تُطبع على الشاشة أو في أي سجل بعد الإدخال.
REM ============================================================
title تعيين كود الدخول
cd /d "%~dp0"

echo.
echo ============================================
echo    تعيين كود الدخول لتطبيق مهووس
echo ============================================
echo.
set "NEWCODE="
set /p NEWCODE=اكتب كود الدخول الجديد ثم اضغط Enter:
if not defined NEWCODE (
    echo.
    echo لم تكتب أي كود — لم يتغيّر شيء.
    echo (اضغط أي زر لإغلاق هذه النافذة)
    pause >nul
    exit /b
)

powershell -NoProfile -ExecutionPolicy Bypass -Command "$c=$env:NEWCODE; $f=Join-Path (Get-Location).Path '.env'; $lines=@(); if(Test-Path -LiteralPath $f){ $lines=[System.IO.File]::ReadAllLines($f,[System.Text.Encoding]::UTF8) }; $done=$false; for($i=0;$i -lt $lines.Count;$i++){ if($lines[$i] -match '^\s*APP_ACCESS_CODE\s*='){ $lines[$i]=('APP_ACCESS_CODE='+$c); $done=$true } }; if(-not $done){ $lines=$lines+('APP_ACCESS_CODE='+$c) }; [System.IO.File]::WriteAllLines($f,[string[]]$lines,(New-Object System.Text.UTF8Encoding($false)))"
if errorlevel 1 (
    cls
    echo حدث خطأ أثناء الحفظ — أعد المحاولة.
    echo (اضغط أي زر لإغلاق هذه النافذة)
    pause >nul
    exit /b
)
set "NEWCODE="
cls
echo.
echo تم حفظ كود الدخول ✅ شغّل التطبيق
echo (اضغط أي زر لإغلاق هذه النافذة)
pause >nul
