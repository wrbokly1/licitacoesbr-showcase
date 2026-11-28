# Image that runs the domain test suite (pure functions, no database or API keys needed).
FROM python:3.12-slim

WORKDIR /app
COPY scripts/ scripts/

RUN useradd --create-home app
USER app

CMD ["python", "scripts/tests/run_all.py"]
