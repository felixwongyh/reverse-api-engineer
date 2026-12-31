@echo off
chcp 65001 >nul
setlocal
title Auction Network Telegram Bot

REM =====================================================================
REM  第一次用：只改下面两行，存盘，然后双击这个文件就行。
REM =====================================================================
set "TELEGRAM_BOT_TOKEN=PASTE_YOUR_BOT_TOKEN_HERE"
set "TELEGRAM_ALLOWED_CHATS="

REM  TELEGRAM_BOT_TOKEN     找 @BotFather 发 /newbot，拿到的那串 123456:ABC-DEF...
REM  TELEGRAM_ALLOWED_CHATS 你自己的 chat id，多个用逗号隔开：123456789,987654321
REM                         不知道 id？先留空启动，给 bot 随便发一句，它会回
REM                         「未授权的会话 <你的 id>」，把那个数字填进来再重启。

if "%TELEGRAM_BOT_TOKEN%"=="PASTE_YOUR_BOT_TOKEN_HERE" goto need_token
if "%TELEGRAM_BOT_TOKEN%"=="" goto need_token

cd /d "%~dp0"
if not exist "src\auctionnetwork_cli" goto no_folder

set "PYTHONPATH=%CD%\src"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY goto no_python

echo.
echo   Auction Network Telegram bot
echo   ---------------------------------------------
echo   token      %TELEGRAM_BOT_TOKEN:~0,10%...
if "%TELEGRAM_ALLOWED_CHATS%"=="" (
  echo   allowlist  ^(empty^)  anyone may talk to it - it will print their chat id
) else (
  echo   allowlist  %TELEGRAM_ALLOWED_CHATS%
)
echo   folder     %CD%
echo   ---------------------------------------------
echo   会员登录（另开一个窗口，可选）:
echo     %PY% tools\member_login.py --site ncm
echo   ---------------------------------------------
echo.
echo   现在去 Telegram 给 bot 发 /start 。按 Ctrl+C 或关窗口结束。
echo.

%PY% -m auctionnetwork_cli.tg.bot

echo.
echo   Bot stopped.
pause
exit /b 0

:need_token
echo.
echo   [!] 先填 TELEGRAM_BOT_TOKEN
echo.
echo   1. Telegram 里找 @BotFather，发 /newbot，按提示起个名字
echo   2. 它会给你一串像 8123456789:AAF...xyz 的 token
echo   3. 用记事本打开这个 start-bot.bat，把那串填到
echo        set "TELEGRAM_BOT_TOKEN=..."
echo      这一行，存盘，再双击本文件
echo.
echo   (想限制只有你能用，把 TELEGRAM_ALLOWED_CHATS 填成你的 chat id)
echo.
pause
exit /b 1

:no_folder
echo.
echo   [!] 找不到 src\auctionnetwork_cli
echo       这个 bat 必须放在 auctionnetwork-cli 文件夹里（和 src 同一层）。
echo       当前目录：%CD%
echo.
pause
exit /b 1

:no_python
echo.
echo   [!] 没找到 Python
echo       去 https://www.python.org/downloads/ 装 Python 3.10 以上，
echo       安装时勾上 "Add python.exe to PATH"，装完再双击本文件。
echo.
pause
exit /b 1
