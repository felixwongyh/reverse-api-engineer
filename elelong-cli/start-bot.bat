@echo off
chcp 65001 >nul
setlocal EnableExtensions DisableDelayedExpansion
title e-Lelong Telegram Bot
cd /d "%~dp0"

set "CONFIG=%~dp0bot.env"
set "EXAMPLE=%~dp0bot.env.example"

echo ==========================================
echo    e-Lelong Telegram 机器人
echo ==========================================
echo.

if not exist "%CONFIG%" (
    if exist "%EXAMPLE%" (
        copy /y "%EXAMPLE%" "%CONFIG%" >nul
        echo 第一次运行，已生成配置文件：
        echo    %CONFIG%
        echo.
        echo 请在打开的记事本里填写 TELEGRAM_BOT_TOKEN，保存后再双击本文件。
        start "" notepad "%CONFIG%"
    ) else (
        echo [错误] 找不到 bot.env，也找不到 bot.env.example。
        echo 请确认 start-bot.bat 和 bot.env.example 在同一个目录里。
    )
    echo.
    pause
    exit /b 1
)

call :load_env_file

if not defined ELELONG_WATCH_INTERVAL set "ELELONG_WATCH_INTERVAL=15"
if not defined ELELONG_STATE set "ELELONG_STATE=.elelong-watches.json"
if not defined ELELONG_POLL_TIMEOUT set "ELELONG_POLL_TIMEOUT=30"

if /i "%~1"=="--check" (
    call :print_env
    echo.
    pause
    exit /b 0
)

if not defined TELEGRAM_BOT_TOKEN (
    echo [错误] bot.env 里的 TELEGRAM_BOT_TOKEN 还是空的。
    echo.
    echo 获取方式：Telegram 里找 @BotFather 输入 /newbot，复制那一串 token。
    echo 填到下面文件的 TELEGRAM_BOT_TOKEN= 后面，保存后再双击本文件：
    echo    %CONFIG%
    echo.
    start "" notepad "%CONFIG%"
    pause
    exit /b 1
)

set "PYTHONPATH=%~dp0src"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

set "PYEXE="
set "PYARGS="
call :find_python

if not defined PYEXE (
    echo [错误] 找不到可用的 Python。
    echo 请安装 Python 3.9 以上（安装时勾选 Add python.exe to PATH），或在本目录运行：
    echo    py -m venv .venv
    echo    .venv\Scripts\pip install -e .
    echo.
    pause
    exit /b 1
)

echo 配置文件   : %CONFIG%
echo Python     : %PYEXE% %PYARGS%
echo 监控间隔   : %ELELONG_WATCH_INTERVAL% 分钟
echo 监控记录   : %ELELONG_STATE%
echo.
echo 正在启动，按 Ctrl+C 可以停止。
echo 网站每晚 20:00-06:00（马来西亚时间）关闭，这段时间机器人会自动休眠，
echo 早上 06:05 自己恢复，不用管。
echo.

"%PYEXE%" %PYARGS% -m elelong_cli.tg.bot
set "CODE=%ERRORLEVEL%"

echo.
if not "%CODE%"=="0" (
    echo [错误] 机器人退出，返回码 %CODE%。
    echo 常见原因：
    echo   1. token 填错或已被 @BotFather 撤销，重新复制一份
    echo   2. 没装依赖，在本目录运行：
    echo        py -m venv .venv
    echo        .venv\Scripts\pip install -e .
    echo   3. 同一个 token 已经在别处运行，Telegram 只允许一个实例收消息
) else (
    echo 机器人已停止。
)
echo.
pause
exit /b %CODE%


rem ==========================================================
rem  子程序：读配置、打印配置
rem ==========================================================

:load_env_file
for /f "usebackq eol=# tokens=1,* delims==" %%A in ("%CONFIG%") do call :load_env "%%~A" "%%~B"
goto :eof

:load_env
set "KEY=%~1"
set "VAL=%~2"
if "%KEY%"=="" goto :eof
rem 键里带空格（BOM 或写成了 KEY = VALUE）就跳过，不要塞进环境变量
for /f "tokens=2 delims= " %%X in ("%KEY%") do goto :eof
set "%KEY%=%VAL%"
goto :eof

:print_env
echo 配置文件   : %CONFIG%
if not defined TELEGRAM_BOT_TOKEN goto :pe_no_token
set "MASK=%TELEGRAM_BOT_TOKEN:~0,4%"
echo token        : 已设置（开头 %MASK% ...）
goto :pe_rest
:pe_no_token
echo token        : [空] 还没填
:pe_rest
echo 监控间隔   : %ELELONG_WATCH_INTERVAL% 分钟
echo 监控记录   : %ELELONG_STATE%
echo 收消息超时 : %ELELONG_POLL_TIMEOUT% 秒
if not defined ELELONG_COOKIE goto :pe_no_cookie
echo cookie       : 已设置
goto :eof
:pe_no_cookie
echo cookie       : 未设置
goto :eof

:find_python
if exist "%~dp0.venv\Scripts\python.exe" (
    set "PYEXE=%~dp0.venv\Scripts\python.exe"
    set "PYARGS="
    goto :eof
)
if exist "%~dp0venv\Scripts\python.exe" (
    set "PYEXE=%~dp0venv\Scripts\python.exe"
    set "PYARGS="
    goto :eof
)
rem python 可能是 Microsoft Store 的占位程序，先试跑一下再决定用不用
where python >nul 2>nul
if not errorlevel 1 (
    python -c "import sys" >nul 2>nul
    if not errorlevel 1 (
        set "PYEXE=python"
        set "PYARGS="
        goto :eof
    )
)
where py >nul 2>nul
if not errorlevel 1 (
    py -3 -c "import sys" >nul 2>nul
    if not errorlevel 1 (
        set "PYEXE=py"
        set "PYARGS=-3"
    )
)
goto :eof
