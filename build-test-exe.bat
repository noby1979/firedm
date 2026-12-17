@echo off
rem Rebuild the testable FireDM.exe (see FireDM\scripts\exe_build\build_test_exe.py)
cd /d "%~dp0"
if not exist "FireDM\.venv\Scripts\python.exe" (
    echo FireDM\.venv not found. Create it first:
    echo   py -3.13 -m venv FireDM\.venv
    echo   FireDM\.venv\Scripts\python.exe -m pip install -r FireDM\requirements.txt cx_Freeze
    pause
    exit /b 1
)
"FireDM\.venv\Scripts\python.exe" "FireDM\scripts\exe_build\build_test_exe.py" %*
if errorlevel 1 (
    echo.
    echo BUILD FAILED - see errors above.
    pause
    exit /b %errorlevel%
)
echo.
echo Built: dist\FireDM\FireDM-GUI.exe
start "" "dist\FireDM\FireDM-GUI.exe"
