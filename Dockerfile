FROM python:3.11-slim AS runtime
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 MLFLOW_DISABLE_AGENT_HINT=1
RUN groupadd -g 10001 nvda && useradd -u 10001 -g nvda -M nvda \
    && mkdir -p /data /state /evidence \
    && chown nvda:nvda /state /evidence
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY src/ src/
COPY scripts/materialize.py scripts/train_live.py scripts/
COPY data/dvc-cache.zip data/
COPY evidence/data-lineage.json evidence/data-lineage.json
COPY evidence/models/changed/ evidence/models/changed/
RUN python scripts/materialize.py --target /data
USER nvda
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "src.api:app", "--host", "0.0.0.0", "--port", "8000"]

FROM runtime AS test
USER root
RUN pip install --no-cache-dir pytest==8.4.2
COPY tests/test_system.py tests/
ENV NVDA_TEST_DATASET=/data/nvda.csv
USER nvda
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"]

FROM runtime AS production
