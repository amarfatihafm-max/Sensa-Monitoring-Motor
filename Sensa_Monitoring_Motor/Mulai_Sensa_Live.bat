@echo off
cd /d "%~dp0"
setlocal
set "PYTHON=py -3"
where py >nul 2>nul
if errorlevel 1 set "PYTHON=python"
set "SENSA_PORT=COM4"
set /p "SENSA_PORT=Port ESP32 (Enter untuk COM4): "
echo Pastikan Serial Monitor Arduino dan web lain yang memakai port ditutup.
%PYTHON% -c "import serial" >nul 2>&1
if errorlevel 1 (
  echo Menginstal pyserial...
  %PYTHON% -m pip install pyserial
  if errorlevel 1 goto gagal
)
echo Buka http://127.0.0.1:8765/ di browser. Jangan tutup jendela ini.
%PYTHON% server.py --serial "%SENSA_PORT%"
goto selesai
:gagal
echo Instalasi gagal. Pastikan Python 3 dan internet tersedia.
:selesai
pause
