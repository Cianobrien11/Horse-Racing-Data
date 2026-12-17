@echo off
REM Self-restarting flat handicap history crawl (UK & IRE, all-weather + turf) - leave running overnight.
cd /d C:\Users\cianob\Horse-Racing-Data
:loop
echo [%date% %time%] starting flat history pass...
python crawl_flat_history.py
echo [%date% %time%] pass ended - restarting in 15s (close this window when it says 0 to do)
timeout /t 15 /nobreak >nul
goto loop
