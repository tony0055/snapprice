FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SNAPPRICE_ENV=production SNAPPRICE_LOAD_DOTENV=0 SNAPPRICE_DATABASE=/data/snapprice.sqlite SNAPPRICE_EMBEDDING=off SNAPPRICE_SOURCES=none PORT=8000
WORKDIR /app
COPY requirements.txt requirements-deploy.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-deploy.txt && useradd --create-home --uid 10001 snapprice && mkdir /data && chown snapprice:snapprice /data
COPY --chown=snapprice:snapprice . .
USER snapprice
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/ready',timeout=3)"
CMD ["gunicorn", "app:app", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "4", "--timeout", "90", "--access-logfile", "-", "--error-logfile", "-", "--no-control-socket", "--access-logformat", "%(s)s %(L)s"]
