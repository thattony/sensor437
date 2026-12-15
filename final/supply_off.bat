@echo off
REM Emergency: bench supply (E3631A) output OFF
cd /d "%~dp0python"
set PY=U:\ece437\.venv\Scripts\python.exe
if not exist "%PY%" set PY=C:\ProgramData\Anaconda3\python.exe
"%PY%" final_part2.py supply-off
