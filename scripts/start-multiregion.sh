#!/usr/bin/env bash
set -eu

PROJECT_DIR="$(cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$PROJECT_DIR"

docker compose up -d --build

printf '\nPiattaforma disponibile: http://localhost:8000\n'
