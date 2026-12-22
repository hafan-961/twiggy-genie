#!/usr/bin/env bash
# Local Postgres for development and tests, stored in .pgdata/ on port 5433.
# Usage: ./scripts/dev_db.sh start|stop
# Listens on 127.0.0.1 only and needs no password, so never use it for real data.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DATA="$ROOT/.pgdata"
PORT="${DEV_DB_PORT:-5433}"
PG_BIN="${PG_BIN:-$(dirname "$(command -v pg_ctl)")}"

case "${1:-start}" in
  start)
    [ -f "$DATA/PG_VERSION" ] || "$PG_BIN/initdb" -U twiggy -A trust -E UTF8 -D "$DATA" >/dev/null
    "$PG_BIN/pg_ctl" -D "$DATA" status >/dev/null || "$PG_BIN/pg_ctl" -D "$DATA" -l "$DATA/server.log" -w \
      -o "-p $PORT -c listen_addresses=127.0.0.1 -c unix_socket_directories=''" start
    for db in twiggy twiggy_test; do
      "$PG_BIN/createdb" -h 127.0.0.1 -p "$PORT" -U twiggy "$db" 2>/dev/null || true
    done
    echo "Postgres ready on 127.0.0.1:$PORT (databases: twiggy, twiggy_test)"
    ;;
  stop)
    "$PG_BIN/pg_ctl" -D "$DATA" -w stop
    ;;
  *)
    echo "usage: $0 start|stop" >&2
    exit 2
    ;;
esac
