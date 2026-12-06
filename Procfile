web: gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 90 --access-logfile - --error-logfile - --no-control-socket --access-logformat '%(s)s %(L)s'
