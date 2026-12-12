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
    file="backups/$stamp-$$.db"
    docker compose exec -T themes python -c 'import sqlite3,sys,tempfile,shutil
with tempfile.NamedTemporaryFile() as tmp:
    dest=sqlite3.connect(tmp.name)
    sqlite3.connect("/data/themes.sqlite3").backup(dest)
    assert dest.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
    dest.close()
    shutil.copyfileobj(tmp,sys.stdout.buffer)' > "$file.part"
    test -s "$file.part"
    mv "$file.part" "$file"
    echo "$file"
    ;;
  *) echo "usage: sh deploy.sh [up|status|logs|backup|stop]" >&2; exit 2 ;;
esac
