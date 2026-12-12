FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HUB_DISABLE_TELEMETRY=1 \
    DOCUMENT_STORAGE_DIR=/var/lib/knowledge-ai/documents \
    FASTEMBED_CACHE_DIR=/var/cache/fastembed

WORKDIR /app

RUN apt-get update \
    && apt-get install --no-install-recommends -y libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 knowledge \
    && useradd --system --uid 10001 --gid knowledge --create-home knowledge \
    && mkdir -p /var/lib/knowledge-ai/documents /var/cache/fastembed \
    && chown -R knowledge:knowledge /var/lib/knowledge-ai /var/cache/fastembed

COPY pyproject.toml ./
COPY src ./src
COPY migrations ./migrations
COPY alembic.ini ./

RUN python -m pip install --no-cache-dir .

USER 10001:10001

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["uvicorn", "knowledge_ai.main:app", "--host", "0.0.0.0", "--port", "8000"]
