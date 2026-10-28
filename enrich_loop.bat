@echo off
REM Self-restarting Race IQ enrichment - runs all night, resumes after any stall/crash.
cd /d C:\Users\cianob\Horse-Racing-Data
:loop
echo [%date% %time%] starting enrichment pass...
python enrich_prior_raceiq.py --start 2025-10-24 --end 2026-10-19
echo [%date% %time%] enrichment exited - restarting in 15s (Ctrl+C then Y to stop)
timeout /t 15 /nobreak >nul
goto loop
