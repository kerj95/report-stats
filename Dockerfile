FROM debian:12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --shell /bin/bash appuser

WORKDIR /app
COPY report-stats ./report-stats
COPY report_stats/ ./report_stats/
COPY tests/ ./tests/

RUN chmod +x ./report-stats \
    && chown -R appuser:appuser /app

USER appuser

ENTRYPOINT ["./report-stats"]
