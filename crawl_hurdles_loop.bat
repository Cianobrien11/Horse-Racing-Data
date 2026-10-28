@echo off
REM crawl_hurdles_loop.bat - self-restarting wrapper for the 365-day hurdle crawl.
REM The crawler is resumable (skips completed day-shards), so relaunching it after
REM any stall/crash/close simply continues from the next missing day. This loop
REM keeps relaunching until the crawl reaches its end date, defeating the
REM "terminal script dies when PC sleeps / window closes" stall pattern.
REM
REM Usage: double-click this file, or run  crawl_hurdles_loop.bat  in PowerShell/cmd.
REM Stop it with Ctrl+C (twice) or by closing the window.

cd /d "%~dp0"
set START=2025-10-24
set END=2026-10-19

:loop
echo [wrapper] launching crawl at %date% %time%
python crawl_hurdles_runner.py --start %START% --end %END%
echo [wrapper] crawler exited at %date% %time% (exit code %errorlevel%) - restarting in 15s...
REM brief pause so a transient error/network blip can clear before relaunch
timeout /t 15 /nobreak >nul
goto loop
