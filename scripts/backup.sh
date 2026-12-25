#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
umask 077
mkdir -p backups
out="backups/radar-$(date -u +%Y%m%dT%H%M%SZ).dump"
docker compose exec -T db pg_dump -U radar -Fc radar > "$out.part"
docker compose exec -T db pg_restore --list < "$out.part" >/dev/null
mv "$out.part" "$out"
echo "$out"
