FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.txt && useradd --uid 10001 --create-home mesh
COPY app.py join.txt ./
COPY static ./static
COPY scripts/backup_db.py ./scripts/backup_db.py
RUN mkdir /app/data && chown mesh:mesh /app/data
USER mesh
ENV MATHMESH_DB=/app/data/mathmesh.db
EXPOSE 8080
CMD ["uvicorn","app:app","--host","0.0.0.0","--port","8080","--no-proxy-headers","--limit-concurrency","64","--timeout-keep-alive","5"]
