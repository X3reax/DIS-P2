
#!/bin/bash
set -e

psql \
    --username "$POSTGRES_USER" \
    --dbname "$POSTGRES_DB" \
    -v ON_ERROR_STOP=1 \
    -v replication_password="$POSTGRES_REPLICATION_PASSWORD" \
    <<'EOSQL'

SELECT format(
    'CREATE ROLE replicator WITH REPLICATION LOGIN PASSWORD %L',
    :'replication_password'
)
WHERE NOT EXISTS (
    SELECT 1 FROM pg_roles WHERE rolname = 'replicator'
)
\gexec

SELECT format(
    'ALTER ROLE replicator WITH REPLICATION LOGIN PASSWORD %L',
    :'replication_password'
)
WHERE EXISTS (
    SELECT 1 FROM pg_roles WHERE rolname = 'replicator'
)
\gexec

EOSQL
