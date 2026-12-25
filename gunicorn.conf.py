# gunicorn reads this file automatically from the app folder (Render runs "gunicorn app:app").
# Big cards (e.g. Boxing Day, 45 handicaps) can take over 30 s to build the first time on Render's free CPU;
# the default 30 s timeout killed the worker and showed a bare "Internal Server Error".
timeout = 180
graceful_timeout = 30
workers = 1
threads = 2
