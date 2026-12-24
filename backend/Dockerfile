FROM python:3.12-slim AS api
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/srv PIP_NO_CACHE_DIR=1
COPY pyproject.toml ./
RUN mkdir -p app && touch app/__init__.py && pip install . && rm -rf app build *.egg-info
COPY . .
RUN useradd --create-home --uid 10001 lovvy
USER lovvy
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM api AS worker
USER root
RUN pip install ".[worker]" && rm -rf build *.egg-info
USER lovvy
CMD ["python", "-m", "agent.worker"]
