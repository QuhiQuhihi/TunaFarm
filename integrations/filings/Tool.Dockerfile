FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
RUN pip install --no-cache-dir 'psycopg[binary]==3.2.13'
WORKDIR /app
ENTRYPOINT ["python", "-I", "-B", "-X", "utf8", "/app/engine.py"]
