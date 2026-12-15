@echo off
REM Motor check without the camera: two ~25 deg pushes (+ then -), with the supply current measured during each
cd /d "%~dp0python"
set PY=U:\ece437\.venv\Scripts\python.exe
if not exist "%PY%" set PY=C:\ProgramData\Anaconda3\python.exe
"%PY%" final_part2.py motortest %*
