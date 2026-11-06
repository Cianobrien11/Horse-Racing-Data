@echo off
REM Self-restarting Racing Post results crawl (hurdles + chases, both seasons). Polite: 3-6s between pages.
cd /d C:\Users\cianob\Horse-Racing-Data
:loop
echo [%date% %time%] starting Racing Post pass...
python rp_results_crawl.py
echo [%date% %time%] pass ended - restarting in 30s (close this window when a pass saves 0 new races)
timeout /t 30 /nobreak >nul
goto loop
