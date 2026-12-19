#!/bin/sh
set -e
if [ "$1" = "web" ]; then
    flask db upgrade
    # One process: the search cache and the Open Food Facts rate limit live in memory.
    exec gunicorn --bind 0.0.0.0:8000 --workers 1 --threads 4 --timeout 60 --access-logfile - wsgi:app
fi
exec "$@"
