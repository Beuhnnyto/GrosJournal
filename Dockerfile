# syntax=docker/dockerfile:1

FROM python:3.12-slim-trixie AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# --- dépendances et paquet installés dans /app/.venv ---
FROM base AS builder
# hdbscan (TD 5) n'a pas de wheel Linux arm64 (Mac Apple Silicon) : il est compilé ici. Le
# compilateur reste dans cette étape, l'image finale n'en hérite pas.
RUN apt-get update && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.13.5 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project
COPY README.md ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

# --- lint + tests (bin/test) ---
FROM builder AS test
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-editable
COPY tests ./tests
COPY sources.csv regles.toml ./
COPY config ./config
# test_chaque_regle_est_documentee lit docs/qualite.md
COPY docs ./docs
ENV PATH=/app/.venv/bin:$PATH
CMD ["sh", "-c", "ruff check . && ruff format --check . && pytest"]

# --- image finale : venv seul, utilisateur non root ---
FROM base AS runtime
RUN useradd --uid 1000 --create-home gazette
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY sources.csv regles.toml ./
COPY config ./config
# modeles (volume) : le modèle de vecteurs, téléchargé au premier run, et modeles/numba, le code
# compilé d'UMAP et HDBSCAN (sinon recompilé à chaque conteneur recréé).
# Ils doivent appartenir à l'utilisateur non root qui fait tourner le worker.
RUN mkdir -p /app/data /app/rapports /app/modeles/numba \
    && chown -R gazette:gazette /app/data /app/rapports /app/modeles
# le commit de l'image, posé en tag de chaque run MLflow
ARG GIT_COMMIT=inconnu
ENV PATH=/app/.venv/bin:$PATH \
    SOURCES_PATH=/app/sources.csv \
    REGLES_PATH=/app/regles.toml \
    DATA_DIR=/app/data \
    RAPPORTS_DIR=/app/rapports \
    CLUSTERING_PATH=/app/config/clustering.yaml \
    EVALUATION_PATH=/app/config/evaluation.yaml \
    FAITS_DIVERS_PATH=/app/config/faits_divers.yaml \
    HF_HOME=/app/modeles \
    NUMBA_CACHE_DIR=/app/modeles/numba \
    MLFLOW_DISABLE_AGENT_HINT=1 \
    GIT_COMMIT=$GIT_COMMIT
USER gazette
CMD ["gazette", "serve"]
