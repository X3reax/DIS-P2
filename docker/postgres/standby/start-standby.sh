#!/usr/bin/env bash
# Generic physical standby for PostgreSQL / TimescaleDB (streaming replication).
#   * global standby    -> STANDBY_NAME=failover_standby   (name does not enable automatic failover)
#   * Analysis replica  -> STANDBY_NAME=analysis_replica   (always asynchronous, read-only)
set -euo pipefail

: "${PRIMARY_HOST:?PRIMARY_HOST is required}"
: "${POSTGRES_REPLICATION_PASSWORD:?POSTGRES_REPLICATION_PASSWORD is required}"
PRIMARY_PORT="${PRIMARY_PORT:-5432}"
REPLICATION_USER="${REPLICATION_USER:-replicator}"
STANDBY_NAME="${STANDBY_NAME:-standby}"
STANDBY_EXTRA_OPTS="${STANDBY_EXTRA_OPTS:-}"
PGDATA="${PGDATA:-/var/lib/postgresql/data}"

echo "[standby:${STANDBY_NAME}] waiting for primary ${PRIMARY_HOST}:${PRIMARY_PORT} ..."
until pg_isready -h "$PRIMARY_HOST" -p "$PRIMARY_PORT" -U "$REPLICATION_USER" >/dev/null 2>&1; do
    sleep 2
done

# Base backup only when the data directory is empty (first start).
if [ ! -s "$PGDATA/PG_VERSION" ]; then
    echo "[standby:${STANDBY_NAME}] creating base backup from ${PRIMARY_HOST} ..."
    rm -rf "${PGDATA:?}"/*
    PGPASSWORD="$POSTGRES_REPLICATION_PASSWORD" pg_basebackup \
        -h "$PRIMARY_HOST" -p "$PRIMARY_PORT" -U "$REPLICATION_USER" \
        -D "$PGDATA" -Fp -Xs -P -R
    chmod 700 "$PGDATA"
fi

# application_name is how the primary recognises the synchronous standby.
printf '*:*:replication:%s:%s\n' "$REPLICATION_USER" "$POSTGRES_REPLICATION_PASSWORD" > "$PGDATA/.pgpass"
chmod 600 "$PGDATA/.pgpass"
sed -i '/^primary_conninfo[[:space:]]*=/d' "$PGDATA/postgresql.auto.conf"
printf "primary_conninfo = 'host=%s port=%s user=%s application_name=%s passfile=%s'\n" \
    "$PRIMARY_HOST" "$PRIMARY_PORT" "$REPLICATION_USER" "$STANDBY_NAME" "$PGDATA/.pgpass" \
    >> "$PGDATA/postgresql.auto.conf"

echo "[standby:${STANDBY_NAME}] starting hot standby ..."
# shellcheck disable=SC2086
exec postgres -c hot_standby=on $STANDBY_EXTRA_OPTS