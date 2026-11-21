#!/bin/sh
# Postgres first-start init (docker-entrypoint-initdb.d): runs ONCE, only on a fresh
# data volume, as the image's bootstrap superuser (POSTGRES_USER, an admin identity
# the app never uses). Creates the application role and the databases it owns
# (spec 9.5: the app's database user is not a superuser and owns only its schema).
#
#   LINKFORGE_DB_PASSWORD  password of the app role "linkforge" (required)
#   LINKFORGE_DATABASES    space-separated databases to create, owned by "linkforge"
#
# The entrypoint may source this file instead of executing it (no exec bit on some
# bind mounts), so: no `exit`, no `set -u`, prefixed variable names.
set -e

: "${LINKFORGE_DB_PASSWORD:?LINKFORGE_DB_PASSWORD must be set for the app role}"

# \getenv keeps the password off the psql command line (not visible in ps output).
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv lf_app_password LINKFORGE_DB_PASSWORD
CREATE ROLE linkforge LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS
  PASSWORD :'lf_app_password';
SQL

for lf_db in ${LINKFORGE_DATABASES:-linkforge}; do
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
    --set=lf_db="$lf_db" <<'SQL'
CREATE DATABASE :"lf_db" OWNER linkforge;
-- Only the owner (and the admin) may connect.
REVOKE ALL ON DATABASE :"lf_db" FROM PUBLIC;
SQL
  # PG15+ already withholds CREATE on schema public from PUBLIC and makes the database
  # owner (pg_database_owner) the schema's owner; the REVOKE states it explicitly.
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$lf_db" <<'SQL'
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
SQL
done
