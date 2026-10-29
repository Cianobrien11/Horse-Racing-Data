@echo off
REM Self-restarting sectionals crawl - leave running; resumes after any stall/crash.
cd /d C:\Users\cianob\Horse-Racing-Data
:loop
echo [%date% %time%] starting sectionals pass...
python crawl_sectionals.py
echo [%date% %time%] pass ended - restarting in 15s (close this window when it says 0 to fetch)
timeout /t 15 /nobreak >nul
goto loop
