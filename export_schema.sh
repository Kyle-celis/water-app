#!/bin/bash
# Export the schema (table definitions, no data) from the live database.
# Run this on the Linux machine, in the project folder, with the app running.
set -e
cd "$(dirname "$0")"
OUT="backend/schema.sql"
docker compose exec -T backend sqlite3 /app/data/water.db .schema > "$OUT"
if [ ! -s "$OUT" ]; then
    echo "Schema export failed or the database is empty."
    rm -f "$OUT"
    exit 1
fi
echo "Schema written to $OUT"
