FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
# Reapply available distribution fixes when building from the pinned upstream base.
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get -y --no-install-recommends upgrade \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
# Installation is a build step. Keep the running service free of the installer and its seed wheel.
RUN python -m pip install --only-binary=:all: --no-cache-dir --require-hashes -r requirements.txt \
    && python -m pip check \
    && python -m pip uninstall --yes pip \
    && python -c "import ensurepip, pathlib; [wheel.unlink() for wheel in (pathlib.Path(ensurepip.__file__).parent / '_bundled').glob('pip-*.whl')]" \
    && useradd --uid 10001 --create-home mesh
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
