@echo off
chcp 65001 >nul
rem 一键打包成 dist\GameMicDJ\GameMicDJ.exe（需要先安装 Python 3.10+）
cd /d %~dp0
set PY=python
python -c "import sys" >nul 2>nul || set PY=py -3
%PY% -m pip install -r requirements-dev.txt || goto :err
%PY% -m pytest -q tests || goto :err
%PY% packaging\make_version_file.py || goto :err
%PY% -m PyInstaller --noconfirm --windowed --name GameMicDJ --collect-all soundfile --collect-all sounddevice --collect-all customtkinter --hidden-import pycaw.utils --hidden-import proctap._native --hidden-import proctap.backends.windows --exclude-module proctap.contrib --exclude-module matplotlib --version-file build\version_info.txt run.pyw || goto :err
echo.
echo 完成：dist\GameMicDJ\GameMicDJ.exe
pause
exit /b 0
:err
echo 打包失败
pause
exit /b 1
