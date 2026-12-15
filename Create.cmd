@echo off
setlocal
pushd "%~dp0" || exit /b 1
py -3 -I -B -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 (
    py -3 -I -B create.py
    goto finish
)
python -I -B -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if errorlevel 1 (
    echo Please install Python 3.10 or later.
    popd
    pause
    exit /b 1
)
python -I -B create.py
:finish
set "result=%errorlevel%"
popd
pause
exit /b %result%
