"""Local stand-in for the Databricks job: bronze -> silver -> gold -> quality gate.

Uses DuckDB so you can see every stage on your laptop in seconds.
The SQL mirrors databricks/pipeline.sql, so what you learn here carries over.

Usage:
  python scripts/run_pipeline_local.py                       # process data/landing/date=2026-11-30
  python scripts/run_pipeline_local.py --day 2026-11-30
  python scripts/run_pipeline_local.py --buggy-insert        # DRILL 3: append instead of merge
  python scripts/run_pipeline_local.py --history             # show what each run wrote

Exit code 0 = all quality checks passed, 1 = a check failed (bad data stopped before gold export).
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

import duckdb

DB_PATH = os.path.join("local", "trialpulse.duckdb")


def log(event: str, **fields) -> None:
    """One JSON line per event, like CloudWatch structured logs. Never log patient rows."""
    print(json.dumps({"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "event": event, **fields}))


def setup(con) -> None:
    con.execute("""
        CREATE TABLE IF NOT EXISTS bronze_enrollment (
            patient_id VARCHAR, site_id VARCHAR, trial_id VARCHAR, enrolled_on VARCHAR,
            trial_arm VARCHAR, load_date VARCHAR, source_file VARCHAR, ingested_at TIMESTAMP)
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS silver_enrollment (
            patient_id VARCHAR, site_id VARCHAR, trial_id VARCHAR, enrolled_on DATE,
            trial_arm VARCHAR, load_date DATE, ingested_at TIMESTAMP)
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS run_history (
            run_at TIMESTAMP, day VARCHAR, mode VARCHAR, bronze_rows BIGINT,
            silver_rows BIGINT, gold_rows BIGINT, status VARCHAR)
    """)


def bronze(con, folder: str) -> int:
    """Load raw files as they are. Every run appends; silver handles duplicates."""
    pattern = os.path.join(folder, "*.csv")
    before = con.execute("SELECT COUNT(*) FROM bronze_enrollment").fetchone()[0]
    con.execute(f"""
        INSERT INTO bronze_enrollment
        SELECT patient_id, site_id, trial_id, enrolled_on, trial_arm, load_date,
               filename AS source_file, now() AS ingested_at
        FROM read_csv('{pattern}', header = true, all_varchar = true, filename = true,
                      union_by_name = true)
    """)
    added = con.execute("SELECT COUNT(*) FROM bronze_enrollment").fetchone()[0] - before
    log("bronze_loaded", rows_added=added)
    return added


def silver(con, buggy_insert: bool) -> None:
    """Clean, type and dedupe. Default path is idempotent (same result on rerun)."""
    latest = """
        SELECT patient_id, site_id, trial_id,
               TRY_CAST(enrolled_on AS DATE) AS enrolled_on, trial_arm,
               TRY_CAST(load_date AS DATE) AS load_date, ingested_at
        FROM (
            SELECT *, ROW_NUMBER() OVER (PARTITION BY patient_id ORDER BY ingested_at DESC) AS rn
            FROM bronze_enrollment
        ) WHERE rn = 1
    """
    if buggy_insert:
        # DRILL 3: the bug. Plain INSERT appends again on every rerun -> duplicates.
        con.execute(f"INSERT INTO silver_enrollment {latest}")
        log("silver_written", mode="INSERT (not idempotent)")
        return
    # Merge equivalent: replace any existing rows for these keys, inside one transaction.
    con.execute("BEGIN")
    con.execute(f"CREATE OR REPLACE TEMP TABLE incoming AS {latest}")
    con.execute("DELETE FROM silver_enrollment WHERE patient_id IN (SELECT patient_id FROM incoming)")
    con.execute("INSERT INTO silver_enrollment SELECT * FROM incoming")
    con.execute("COMMIT")
    log("silver_written", mode="MERGE (idempotent)")


def gold(con) -> None:
    con.execute("""
        CREATE OR REPLACE TABLE gold_enrollment_by_site AS
        SELECT trial_id, site_id, COUNT(*) AS patients_enrolled, MAX(enrolled_on) AS last_enrollment
        FROM silver_enrollment
        GROUP BY trial_id, site_id
        ORDER BY trial_id, site_id
    """)
    log("gold_built", rows=con.execute("SELECT COUNT(*) FROM gold_enrollment_by_site").fetchone()[0])


def quality_gate(con) -> list:
    checks = {
        "duplicate_keys": "SELECT COUNT(*) - COUNT(DISTINCT patient_id) FROM silver_enrollment",
        "null_keys": "SELECT COUNT(*) FROM silver_enrollment WHERE patient_id IS NULL OR site_id IS NULL",
        "null_trial_arm": "SELECT COUNT(*) FROM silver_enrollment WHERE trial_arm IS NULL",
        "bad_dates": "SELECT COUNT(*) FROM silver_enrollment WHERE enrolled_on IS NULL OR enrolled_on > current_date + 365",
        "invalid_arm": "SELECT COUNT(*) FROM silver_enrollment WHERE trial_arm NOT IN ('A', 'B')",
        "gold_total_mismatch": """
            SELECT (SELECT COUNT(*) FROM silver_enrollment)
                 - (SELECT COALESCE(SUM(patients_enrolled), 0) FROM gold_enrollment_by_site)
        """,
    }
    failed = []
    for name, sql in checks.items():
        value = con.execute(sql).fetchone()[0]
        ok = value == 0
        log("quality_check", check=name, value=value, passed=ok)
        if not ok:
            failed.append(name)
    return failed


def export_gold(con, path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    con.execute(f"COPY gold_enrollment_by_site TO '{path}' (HEADER, DELIMITER ',')")
    log("gold_exported", path=path)


def show_history(con) -> None:
    rows = con.execute("SELECT * FROM run_history ORDER BY run_at").fetchall()
    print(f"{'run_at':<20} {'day':<11} {'mode':<8} {'bronze':>7} {'silver':>7} {'gold':>5}  status")
    for r in rows:
        print(f"{str(r[0])[:19]:<20} {r[1]:<11} {r[2]:<8} {r[3]:>7} {r[4]:>7} {r[5]:>5}  {r[6]}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--day", default="2026-11-30")
    parser.add_argument("--data", default="data")
    parser.add_argument("--buggy-insert", action="store_true", help="DRILL 3: append instead of merge")
    parser.add_argument("--history", action="store_true", help="show previous runs and exit")
    parser.add_argument("--reset", action="store_true", help="delete the local database and start clean")
    args = parser.parse_args()

    os.makedirs("local", exist_ok=True)
    if args.reset and os.path.exists(DB_PATH):
        os.remove(DB_PATH)
        log("reset", path=DB_PATH)

    con = duckdb.connect(DB_PATH)
    setup(con)
    if args.history:
        show_history(con)
        return 0

    folder = os.path.join(args.data, "landing", f"date={args.day}")
    if not os.path.isdir(folder) or not any(f.endswith(".csv") for f in os.listdir(folder)):
        log("no_input", folder=folder, hint="run scripts/generate_data.py first")
        return 1

    log("job_started", day=args.day, mode="buggy" if args.buggy_insert else "merge")
    bronze_rows = bronze(con, folder)
    silver(con, args.buggy_insert)
    gold(con)
    failed = quality_gate(con)

    silver_rows = con.execute("SELECT COUNT(*) FROM silver_enrollment").fetchone()[0]
    gold_rows = con.execute("SELECT COUNT(*) FROM gold_enrollment_by_site").fetchone()[0]
    status = "FAILED: " + ",".join(failed) if failed else "OK"
    con.execute("INSERT INTO run_history VALUES (now(), ?, ?, ?, ?, ?, ?)",
                [args.day, "buggy" if args.buggy_insert else "merge", bronze_rows, silver_rows, gold_rows, status])

    if failed:
        log("job_failed", failed_checks=failed, action="gold NOT exported; customers keep yesterday's data")
        return 1
    export_gold(con, os.path.join(args.data, "gold", "gold.csv"))
    log("job_succeeded", silver_rows=silver_rows, gold_rows=gold_rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
