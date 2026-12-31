FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

# EXTRAS=datagen ajoute le générateur de factures fictives ; à laisser vide en production.
ARG EXTRAS=""
COPY pyproject.toml constraints.txt ./
COPY src ./src
RUN pip install -c constraints.txt ".${EXTRAS:+[$EXTRAS]}"

COPY alembic.ini ./
COPY migrations ./migrations

RUN useradd --create-home --uid 10001 app && mkdir -p /app/var && chown app:app /app/var
USER app

EXPOSE 8000
CMD ["uvicorn", "factureflow.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
