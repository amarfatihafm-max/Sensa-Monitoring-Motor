@echo off
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
  py -3 server.py
) else (
  python server.py
)
if errorlevel 1 (
  echo.
  echo Sensa belum berjalan. Cek pesan di atas dan pastikan Python 3 terpasang.
)
pause
