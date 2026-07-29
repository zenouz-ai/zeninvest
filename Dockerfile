# Stage 1: Build frontend
FROM node:22-slim AS frontend-builder

WORKDIR /app

COPY dashboard/frontend/package.json dashboard/frontend/package-lock.json ./
# npm ci can omit Rollup's platform optionalDependencies when the lockfile
# was generated on another arch (npm/cli#4828). Install the native binding
# for this build platform explicitly before vite build.
ARG TARGETARCH
RUN npm ci \
  && case "$TARGETARCH" in \
       amd64) npm install --no-save @rollup/rollup-linux-x64-gnu ;; \
       arm64) npm install --no-save @rollup/rollup-linux-arm64-gnu ;; \
     esac

COPY dashboard/frontend/ ./
RUN npm run lint && npm run build

# Stage 2: Python application
FROM python:3.12-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Install Poetry
RUN pip install --no-cache-dir poetry==2.3.2

# Copy dependency files first for caching
COPY pyproject.toml poetry.lock ./

# Install dependencies (no dev deps in production)
RUN poetry config virtualenvs.create false \
    && poetry install --no-root --no-interaction --no-ansi --without dev --with learning-data

# Copy application code
COPY src/ src/
COPY config/ config/
COPY docs/ docs/
COPY alembic.ini ./
COPY dashboard/ dashboard/
# Frozen KPI baselines for Trade Review / north-star (exclude *.db via .dockerignore)
COPY fixtures/ fixtures/

# Copy built frontend from stage 1
COPY --from=frontend-builder /app/dist dashboard/frontend/dist

# Create directories for volumes
RUN mkdir -p data journals/daily journals/weekly logs

# Run migrations on startup, then start scheduler
CMD ["sh", "-c", "alembic upgrade head && python -m src.scheduler.scheduler"]
