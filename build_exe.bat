@echo off
rem ------------------------------------------------------------------
rem  One-click build of the Windows app:
rem      dist\DrNileshShah-StockAnalyzer.exe
rem  1) runs the offline test suite (no windows, no internet) - the
rem     build stops if anything fails
rem  2) packs the app + Python + all libraries into ONE .exe
rem  Needs once:  python -m pip install -r requirements-dev.txt
rem ------------------------------------------------------------------
cd /d "%~dp0"

echo Running tests...
python -m pytest -q -m "not gui and not live"
if errorlevel 1 (
    echo.
    echo Tests FAILED - the .exe was not built.
    pause
    exit /b 1
)

echo.
echo Building the .exe (takes a few minutes)...
python -m PyInstaller --noconfirm --clean --log-level WARN ^
    --workpath "%TEMP%\stock_analyzer_build" --distpath "%~dp0dist" stock_analyzer.spec
if errorlevel 1 (
    echo.
    echo Build FAILED - see the messages above.
    pause
    exit /b 1
)

echo.
echo Done:  %~dp0dist\DrNileshShah-StockAnalyzer.exe
pause
