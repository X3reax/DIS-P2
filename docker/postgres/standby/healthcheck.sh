#!/usr/bin/env bash
set -e

psql -U "${POSTGRES_USER:-lumigrid}" -d postgres -tAc \
    "SELECT status FROM pg_stat_wal_receiver" | grep -qx streaming