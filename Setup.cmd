@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" python -m venv .venv
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto failed
".venv\Scripts\python.exe" -m playwright install chromium || goto failed
echo Ready. For language features start Ollama with qwen3.5:2b installed.
pause
exit /b 0
:failed
echo Setup failed. Review the error above.
pause
exit /b 1
