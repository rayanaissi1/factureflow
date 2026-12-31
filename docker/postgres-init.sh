#!/bin/sh
# Crée le compte en lecture seule des outils MCP. Ses droits sont accordés par la migration 0001.
set -eu
psql -v ON_ERROR_STOP=1 -v password="$AGENT_DB_PASSWORD" \
  --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
CREATE ROLE factureflow_agent LOGIN PASSWORD :'password';
ALTER ROLE factureflow_agent SET default_transaction_read_only = on;
SQL
