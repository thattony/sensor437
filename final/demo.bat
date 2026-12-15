@echo off
REM Final Project Part 2 - the whole demo, step by step (python\final_part2.py demo). Extra options pass through,
REM e.g.  demo.bat --steps track_slow,track_fast
cd /d "%~dp0python"
set PY=U:\ece437\.venv\Scripts\python.exe
if not exist "%PY%" set PY=C:\ProgramData\Anaconda3\python.exe
"%PY%" final_part2.py demo %*
"%PY%" final_part2.py supply-off
pause
