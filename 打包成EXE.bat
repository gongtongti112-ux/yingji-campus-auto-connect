@echo off
chcp 65001 >nul
cd /d %~dp0
echo 正在安装打包工具并打包，第一次会慢一点...
python -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple pyinstaller
python -m PyInstaller --noconfirm --windowed --name CampusAutoConnect --onefile campus_auto_connect.py
echo.
echo 打包完成，EXE 在 dist\CampusAutoConnect.exe，把它和 config.json 放同一文件夹使用
pause
