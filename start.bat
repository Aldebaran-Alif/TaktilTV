@echo off
chcp 65001 >nul
title TaktilTV — YouTube TV ^& Remote
cd /d "%~dp0"
python yt_tv.py
pause
