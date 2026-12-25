@echo off
chcp 936 >nul
cd /d %~dp0

if not exist .venv\Scripts\python.exe (
    echo [错误] 未找到 .venv，请先创建虚拟环境并安装 PySide6。
    pause
    exit /b 1
)

echo [1/3] 检查 PyInstaller...
.venv\Scripts\python.exe -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 当前 .venv 未安装 PyInstaller，脚本不会自动安装或升级环境。
    echo 请先自行执行下面命令安装后再运行本脚本：
    echo   .venv\Scripts\python.exe -m pip install pyinstaller
    pause
    exit /b 1
)

echo [2/3] 清理旧构建...
tasklist /FI "IMAGENAME eq ChargerSim.exe" /NH 2>nul | findstr /I "ChargerSim.exe" >nul
if not errorlevel 1 (
    echo 检测到旧版 ChargerSim.exe 正在运行，先自动关闭再打包...
    taskkill /IM ChargerSim.exe >nul 2>&1
    ping -n 3 127.0.0.1 >nul
    taskkill /IM ChargerSim.exe /F >nul 2>&1
    ping -n 2 127.0.0.1 >nul
)
if exist build rmdir /s /q build
if exist build (
    echo [错误] 无法清理 build 目录，请确认没有其他程序占用。
    pause
    exit /b 1
)
if exist dist\ChargerSim rmdir /s /q dist\ChargerSim
if exist dist\ChargerSim (
    echo [错误] 无法清理 dist\ChargerSim 目录，请确认没有资源管理器窗口或杀毒软件正在占用该目录。
    pause
    exit /b 1
)

echo [3/3] 打包 one-folder 版本...
.venv\Scripts\python.exe -c "from app.ui_style import ensure_app_icon; ensure_app_icon()"
if errorlevel 1 (
    echo [错误] 生成应用图标失败。
    pause
    exit /b 1
)
if not exist "%TEMP%\chargersim_spec" mkdir "%TEMP%\chargersim_spec"
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --distpath dist --workpath build --specpath "%TEMP%\chargersim_spec" --windowed --noupx --icon "%TEMP%\chargersim_icon.ico" --name ChargerSim app\main.py
if errorlevel 1 (
    echo [错误] 打包失败。
    pause
    exit /b 1
)

::copy /Y README.md dist\ChargerSim\README.md >nul

echo.
echo 打包完成：
echo   目录：dist\ChargerSim
echo   程序：dist\ChargerSim\ChargerSim.exe
echo.
pause
