@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv312\Scripts\python.exe"
if exist "%PY%" goto packages
echo Setting up NYC 311 for the first time...
py -3.12 -m venv .venv312
if errorlevel 1 (
    python -c "import sys; assert sys.version_info >= (3,11)" || goto missing
    python -m venv .venv312 || goto failed
)
:packages
if exist ".venv312\installed-v31" goto launch
echo Installing Python packages. Please keep this window open...
"%PY%" -m pip install -r requirements.txt || goto failed
echo Ready > ".venv312\installed-v31"
:launch
echo NYC 311 Local v3.1
"%PY%" -c "import inspect; from nyc311.ai import nyc311_qwen as q; print(q.__file__); inspect.signature(q.extract).bind('check')" || goto failed
echo Checking Ollama and local Qwen...
"%PY%" -m scripts.prepare_ollama
if errorlevel 1 (
    echo Qwen is not ready. You can still use Overview and turn off local AI in Ask AI.
    echo For local AI, install Ollama and double-click Start.bat again.
    pause
)
echo Opening http://localhost:8616 in your browser. Press Ctrl+C to stop.
"%PY%" -m streamlit run app.py --server.address localhost --server.port 8616 --server.headless false --browser.gatherUsageStats false
if errorlevel 1 goto failed
exit /b 0
:missing
echo Install Python 3.12 from python.org and enable Add Python to PATH.
:failed
echo Setup or launch failed. Check the messages above.
pause
exit /b 1
