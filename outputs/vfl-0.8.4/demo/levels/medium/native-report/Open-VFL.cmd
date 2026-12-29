@echo off
setlocal DisableDelayedExpansion
set "APP=%~dp0VFL-Excel.pyz"
set "BOOK=%~f1"
cd /d "%SystemRoot%\System32"
set "PYTHONUTF8=1"
set "VFLPY=py -3"
where py.exe >nul 2>nul
if errorlevel 1 set "VFLPY=python"
if not defined BOOK goto default
%VFLPY% -I -S -B -X utf8 "%APP%" --workbook "%BOOK%"
goto done
:default
%VFLPY% -I -S -B -X utf8 "%APP%"
:done
if errorlevel 1 (
 echo Requires Python 3.10+ and desktop Microsoft Excel on Windows.
 echo If unavailable, open review.html to view the offline report.
 pause
)
endlocal
