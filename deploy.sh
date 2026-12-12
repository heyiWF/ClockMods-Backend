#!/bin/sh
set -eu
cd "$(dirname "$0")"
case "${1:-up}" in
  up) docker compose up -d --build --wait ;;
  status) docker compose ps ;;
  logs) docker compose logs --tail=100 themes ;;
  stop) docker compose down ;;
  backup)
    stamp=$(date -u +%Y%m%dT%H%M%SZ)
    umask 077
    mkdir -p backups
    docker compose exec -T themes python -c 'import sqlite3; sqlite3.connect("/data/themes.sqlite3").backup(sqlite3.connect("/tmp/snapshot.db"))'
    docker compose cp themes:/tmp/snapshot.db "backups/$stamp.db"
    ;;
  *) echo "usage: sh deploy.sh [up|status|logs|backup|stop]" >&2; exit 2 ;;
esac
