#!/bin/bash
# Loads the clean CSVs from data/clean/ into Postgres the first time the database starts.
# If a CSV doesn't match its table, the database still starts and the log shows a warning.
for t in campgrounds campsites sources trails; do
  f="/data/clean/$t.csv"
  if [ ! -f "$f" ]; then
    echo "load: $f not found, skipping $t"
    continue
  fi
  # Use the CSV's own header as the column list; quote each name ("table" is a SQL keyword)
  cols=$(head -n 1 "$f" | tr -d '\r' | sed 's/[^,]*/"&"/g')
  if psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
       -c "\copy $t ($cols) FROM '$f' WITH (FORMAT csv, HEADER true)"; then
    echo "load: $t loaded from $f"
  else
    echo "load: WARNING could not load $t. Check its CSV header matches db/init/001_reference_tables.sql"
  fi
done
