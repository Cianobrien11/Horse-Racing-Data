@echo off
REM Self-restarting 2024-25 hurdle sectionals crawl - leave running overnight.
cd /d C:\Users\cianob\Horse-Racing-Data
:loop
echo [%date% %time%] starting 2024-25 sectionals pass...
python crawl_sectionals_season.py
echo [%date% %time%] pass ended - restarting in 15s (close this window when it says 0 to do)
timeout /t 15 /nobreak >nul
goto loop
