#!/bin/sh
set -eu

: "${PGDATA:=/var/lib/postgresql/data}"
: "${PRIMARY_HOST:?PRIMARY_HOST is required}"
: "${REPLICATION_USER:?REPLICATION_USER is required}"
: "${REPLICATION_PASSWORD:?REPLICATION_PASSWORD is required}"
: "${REPLICATION_SLOT:?REPLICATION_SLOT is required}"
: "${REPLICATION_CONFIG_DIR:=/var/lib/postgresql/replication}"

case "$REPLICATION_PASSWORD" in
    *:*|*\\*|*'
'*)
        echo "REPLICATION_PASSWORD must not contain colons, backslashes, or newlines for .pgpass." >&2
        exit 1
        ;;
esac

mkdir -p "$PGDATA"
mkdir -p "$REPLICATION_CONFIG_DIR"
passfile="$REPLICATION_CONFIG_DIR/.pgpass"
printf '%s:5432:replication:%s:%s\n' \
    "$PRIMARY_HOST" "$REPLICATION_USER" "$REPLICATION_PASSWORD" > "$passfile"
chmod 0600 "$passfile"

if [ ! -s "$PGDATA/PG_VERSION" ]; then
    if [ -n "$(find "$PGDATA" -mindepth 1 -maxdepth 1 -print -quit)" ]; then
        echo "Replica data directory is non-empty but has no PG_VERSION; refusing to overwrite it." >&2
        exit 1
    fi
    PGPASSFILE="$passfile" pg_basebackup \
        --host="$PRIMARY_HOST" \
        --port=5432 \
        --username="$REPLICATION_USER" \
        --pgdata="$PGDATA" \
        --format=plain \
        --wal-method=stream \
        --progress \
        --write-recovery-conf \
        --slot="$REPLICATION_SLOT"
fi

if [ ! -f "$PGDATA/standby.signal" ]; then
    echo "Replica data directory is initialized but lacks standby.signal; refusing to start it as a primary." >&2
    exit 1
fi

touch "$PGDATA/postgresql.auto.conf"
sed -i '/^primary_conninfo = /d' "$PGDATA/postgresql.auto.conf"
printf "primary_conninfo = 'host=%s port=5432 user=%s passfile=%s application_name=%s'\n" \
    "$PRIMARY_HOST" "$REPLICATION_USER" "$passfile" "$REPLICATION_SLOT" \
    >> "$PGDATA/postgresql.auto.conf"

export PGPASSFILE="$passfile"

if [ "$(id -u)" -eq 0 ]; then
    chown -R postgres:postgres "$PGDATA" "$REPLICATION_CONFIG_DIR"
    chmod 0700 "$PGDATA"
    chmod 0700 "$REPLICATION_CONFIG_DIR"
    exec su-exec postgres postgres -c hot_standby=on
fi

exec postgres -c hot_standby=on
