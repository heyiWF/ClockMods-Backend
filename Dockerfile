FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 THEME_DB=/data/themes.sqlite3 BIND=0.0.0.0
WORKDIR /app
RUN pip install --no-cache-dir waitress==3.0.2 && mkdir -p /data && chown 10001:10001 /data
COPY --chown=10001:10001 contract.py service.py schema.sql server.py ./
COPY --chown=10001:10001 examples/ examples/
USER 10001:10001
EXPOSE 8765
HEALTHCHECK --interval=15s --timeout=4s --start-period=10s --retries=4 CMD ["python","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/v1/catalog',timeout=3).close()"]
CMD ["python", "server.py"]
