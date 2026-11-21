@echo off
rem GX80 first-time installer - Windows launcher. Double-click it.
rem The one thing to install yourself: Python 3 from https://www.python.org/downloads/ (3.8 or newer).
rem On first use this creates a private Python environment next to this file (.venv) and downloads libusb
rem into it (Python package "libusb-package", pinned with hashes in requirements-launcher.txt; internet once).
rem The camera's service interface also needs the WinUSB driver: see INSTALL-FIRST-TIME.md (Zadig).
setlocal
cd /d "%~dp0"
set "HERE=%~dp0"
set "LIBUSB_PKG=libusb-package==1.0.26.4"
set "REQ=%HERE%requirements-launcher.txt"
set "PY="
set "RAN="

where py >nul 2>nul
if not errorlevel 1 (
    py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >nul 2>nul
    if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
    where python >nul 2>nul
    if not errorlevel 1 (
        python -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >nul 2>nul
        if not errorlevel 1 set "PY=python"
    )
)
if not defined PY (
    echo Python 3.8 or newer is needed. Install it from https://www.python.org/downloads/
    echo During setup tick "Add python.exe to PATH". Then double-click this file again.
    set "CODE=2"
    goto :end
)

if not exist "%HERE%.venv\Scripts\python.exe" (
    echo First start: creating a private Python environment in %HERE%.venv ...
    %PY% -m venv "%HERE%.venv"
    if errorlevel 1 (
        echo Could not create the environment.
        set "CODE=2"
        goto :end
    )
)
set "VPY=%HERE%.venv\Scripts\python.exe"
"%VPY%" -c "import libusb_package" >nul 2>nul
if errorlevel 1 (
    echo Downloading libusb ^(Python package %LIBUSB_PKG%^) ...
    "%VPY%" -m pip install --disable-pip-version-check -q --require-hashes --only-binary=:all: -r "%REQ%"
    if errorlevel 1 (
        echo Download failed. Check the internet connection and try again.
        set "CODE=2"
        goto :end
    )
)

set "RAN=1"
if "%~1"=="" (
    "%VPY%" -m gx80inst wizard
) else (
    "%VPY%" -m gx80inst %*
)
set "CODE=%ERRORLEVEL%"

:end
echo.
if "%CODE%"=="0" (
    echo Finished ^(exit code 0^).
) else (
    echo Finished with exit code %CODE%.
    if defined RAN echo The log file is in %HERE%logs\
)
if not defined GX80_NO_PAUSE pause
exit /b %CODE%
