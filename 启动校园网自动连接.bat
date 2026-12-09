@echo off
chcp 65001 >nul
cd /d %~dp0
title 校园网自动连接
where pythonw >nul 2>nul
if %errorlevel%==0 (
  start "" pythonw campus_auto_connect.py
) else (
  where python >nul 2>nul
  if %errorlevel%==0 (
    python campus_auto_connect.py
  ) else (
    echo 没找到 Python，请先去 python.org 安装 Python 3，安装时勾选 Add python.exe to PATH
    pause
  )
)
