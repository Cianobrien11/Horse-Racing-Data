@echo off
REM Self-restarting 2025-26 jumps crawl (hurdles + chases, sectionals) - leave running overnight.
REM Resumes after any stall/crash; days already finished are skipped.
cd /d C:\Users\cianob\Horse-Racing-Data
:loop
echo [%date% %time%] starting 2025-26 jumps pass...
python crawl_sectionals_season.py 2025-10-24 2026-11-23
echo [%date% %time%] pass ended - restarting in 15s (close this window when it says 0 to do)
timeout /t 15 /nobreak >nul
goto loop
