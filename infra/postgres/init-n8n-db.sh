#!/bin/sh
# Creates n8n's own database on the same Postgres server (app data lives in "compintel").
set -e
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname compintel <<-SQL
  CREATE DATABASE n8n OWNER "$POSTGRES_USER";
SQL
