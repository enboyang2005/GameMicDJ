@echo off
chcp 65001 >nul
rem 双击运行。第一次会自动安装需要的组件。
cd /d %~dp0
where pythonw >nul 2>nul && (start "" pythonw run.pyw & exit /b 0)
where py >nul 2>nul && (start "" pyw run.pyw & exit /b 0)
echo 没找到 Python。请安装 Python 3.10 以上（安装时勾选 Add to PATH），或下载打包好的 GameMicDJ.exe。
pause
