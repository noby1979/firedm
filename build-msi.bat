@echo off
rem Build the FireDM MSI installer (dist\FireDM-<version>-win64.msi).
rem Also refreshes the portable dist\FireDM folder build.
cd /d "%~dp0"
if not exist "FireDM\.venv\Scripts\python.exe" (
    echo FireDM\.venv not found. Create it first:
    echo   py -3.13 -m venv FireDM\.venv
    echo   FireDM\.venv\Scripts\python.exe -m pip install -r FireDM\requirements.txt cx_Freeze python-msilib
    pause
    exit /b 1
)
"FireDM\.venv\Scripts\python.exe" "FireDM\scripts\exe_build\build_test_exe.py" msi
if errorlevel 1 (
    echo.
    echo MSI BUILD FAILED - see errors above.
    pause
    exit /b %errorlevel%
)
echo.
echo Opening dist folder - run the .msi there to install FireDM.
start "" "dist"
