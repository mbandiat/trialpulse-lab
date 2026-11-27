"""Publish gold.csv into PostgreSQL (the local stand-in for Aurora).

Loads into a staging table, then swaps it in one transaction, so customers
never see half-loaded data. Also updates last_refreshed (the freshness signal).

Usage:
  python scripts/load_serving.py
  DATABASE_URL=postgresql://postgres:lab@localhost:5432/postgres python scripts/load_serving.py
"""
import csv
import json
import os
import sys
from datetime import datetime, timezone

import psycopg

DB = os.environ.get("DATABASE_URL", "postgresql://postgres:lab@localhost:5432/postgres")
GOLD = os.environ.get("GOLD_CSV", os.path.join("data", "gold", "gold.csv"))


def log(event: str, **fields) -> None:
    print(json.dumps({"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "event": event, **fields}))


def main() -> int:
    if not os.path.exists(GOLD):
        log("no_gold_file", path=GOLD, hint="run scripts/run_pipeline_local.py first")
        return 1

    with open(GOLD, newline="") as f:
        rows = [(r["trial_id"], r["site_id"], int(r["patients_enrolled"]), r["last_enrollment"])
                for r in csv.DictReader(f)]

    with psycopg.connect(DB) as conn:
        with conn.transaction():
            conn.execute("""
                CREATE TABLE IF NOT EXISTS enrollment_by_site (
                    trial_id text, site_id text, patients_enrolled int, last_enrollment date)
            """)
            conn.execute("CREATE TABLE IF NOT EXISTS refresh_log (table_name text PRIMARY KEY, last_refreshed timestamptz)")
            conn.execute("DROP TABLE IF EXISTS enrollment_by_site_staging")
            conn.execute("CREATE TABLE enrollment_by_site_staging (LIKE enrollment_by_site)")
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO enrollment_by_site_staging VALUES (%s, %s, %s, %s)", rows)
            # Swap: old table out, new table in, all inside this one transaction
            conn.execute("DROP TABLE enrollment_by_site")
            conn.execute("ALTER TABLE enrollment_by_site_staging RENAME TO enrollment_by_site")
            conn.execute("CREATE INDEX ON enrollment_by_site (trial_id)")
            conn.execute("""
                INSERT INTO refresh_log VALUES ('enrollment_by_site', now())
                ON CONFLICT (table_name) DO UPDATE SET last_refreshed = EXCLUDED.last_refreshed
            """)
    log("published", table="enrollment_by_site", rows=len(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
