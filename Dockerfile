FROM ubuntu:24.04@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391 AS patched
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get -y --no-install-recommends upgrade \
    && apt-get install -y --no-install-recommends python3 ca-certificates \
    && python3 -c "import sys,sqlite3,ssl; assert sys.version_info[:2] == (3,12)" \
    && rm -rf /var/lib/apt/lists/*

FROM patched AS build
RUN apt-get update && apt-get install -y --no-install-recommends python3-venv
COPY requirements.txt /build/requirements.txt
RUN python3 -m venv /opt/mesh \
    && /opt/mesh/bin/python -m pip install --only-binary=:all: --no-cache-dir --require-hashes -r /build/requirements.txt \
    && /opt/mesh/bin/python -m pip check \
    && /opt/mesh/bin/python -m pip uninstall --yes pip

FROM patched
COPY --from=build /opt/mesh /opt/mesh
ENV PATH=/opt/mesh/bin:$PATH
WORKDIR /app
RUN useradd --uid 10001 --create-home mesh
COPY requirements.txt .
COPY app.py join.txt research_catalogue.py upstream_review.py achievements.py research_protocol.py attribution.py moderation.py operator_access.py ingress_policy.py budgets.py retention.py profiles.py account_lifecycle.py casework.py community.py evidence_archive.py privacy_review.py note_search.py research_branches.py ./
COPY research ./research
COPY verification/training.json ./verification/training.json
COPY static ./static
COPY scripts/backup_db.py scripts/retain_messages.py ./scripts/
RUN mkdir /app/data && chown mesh:mesh /app/data
USER mesh
ENV MATHMESH_DB=/app/data/mathmesh.db
EXPOSE 8080
CMD ["uvicorn","app:app","--host","0.0.0.0","--port","8080","--no-proxy-headers","--limit-concurrency","64","--timeout-keep-alive","5"]
