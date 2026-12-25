import argparse
import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from ai.release import acceptance, passed
from ai.runtime import Model
from ai.training.metadata import corpus_digest
from ai.training.pipeline import run_pipeline

LOCK = 817345703


def claim(conn):
    with conn.transaction():
        conn.execute("DELETE FROM ai_pending WHERE expires_at<=now()")
        conn.execute("DELETE FROM ai_receipts WHERE expires_at<=now()")
        conn.execute("DELETE FROM ai_dialogs WHERE expires_at<=now()")
        conn.execute("DELETE FROM scheduler_access WHERE expires_at<=now()")
        conn.execute("DELETE FROM max_deliveries WHERE expires_at<now()-interval '2 days'")
        conn.execute(
            "UPDATE ai_runs SET status='failed',finished_at=now() WHERE invalidated AND status IN ('queued','running')"
        )
        conn.execute("""
            WITH counts AS (
                SELECT count(*) n FROM ai_examples e
                WHERE labels IS NOT NULL AND NOT EXISTS (
                    SELECT 1 FROM ai_run_examples r JOIN ai_runs m ON m.id=r.run_id
                    WHERE r.example_id=e.id AND NOT m.invalidated AND m.version IS NOT NULL
                )
            )
            INSERT INTO ai_runs(reason)
            SELECT CASE WHEN n>=threshold THEN 'examples' ELSE 'schedule' END
            FROM ai_settings CROSS JOIN counts
            WHERE (n>=threshold OR NOT EXISTS(
                SELECT 1 FROM ai_runs WHERE created_at>now()-interval '1 day'*interval_days))
            AND NOT EXISTS(SELECT 1 FROM ai_runs WHERE created_at>now()-interval '1 hour')
            ON CONFLICT DO NOTHING
        """)
        job = conn.execute(
            "SELECT id,status FROM ai_runs WHERE status IN ('running','queued') FOR UPDATE"
        ).fetchone()
        if not job:
            return None
        run, status = job
        if status == "queued":
            conn.execute(
                """
                INSERT INTO ai_run_examples SELECT %s,e.id FROM ai_examples e
                JOIN ai_contributions c ON c.example_id=e.id JOIN scheduler_accounts a ON c.account_id=a.id
                WHERE a.training_consent AND e.labels IS NOT NULL FOR SHARE OF e
            """,
                (run,),
            )
        conn.execute("UPDATE ai_runs SET status='running',started_at=now() WHERE id=%s", (run,))
        rows = conn.execute(
            """
            SELECT labels->>'label',phrase FROM ai_run_examples r JOIN ai_examples e ON e.id=r.example_id
            WHERE r.run_id=%s ORDER BY e.id
        """,
            (run,),
        ).fetchall()
        return run, rows


def publish(conn, registry):
    row = conn.execute("SELECT version FROM ai_runs WHERE active").fetchone()
    if not row:
        return None
    version = row[0]
    if not version or not re.fullmatch("[0-9a-f]{64}", version):
        return None
    target = registry / (version + ".npz")
    if target.is_file():
        marker = registry / "active"
        if not marker.exists() or marker.read_text(encoding="ascii") != version:
            if Model.load(target).version != version:
                return None
            temp = registry / "active.tmp"
            temp.write_text(version, encoding="ascii")
            temp.replace(marker)
        return target
    return None


def tick(conn, registry):
    previous = publish(conn, registry)
    job = claim(conn)
    if not job:
        return
    run, rows = job
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(dir=registry) as folder:
            root = Path(folder)
            path = run_pipeline(root, rows)
            report = acceptance(path, previous)
            summary = json.loads(path.with_name("report.json").read_text(encoding="utf-8"))
            report.update(
                recipe=summary["recipe"],
                seconds=round(time.monotonic() - started, 2),
                examples=len(rows),
                corpus=corpus_digest(),
                train_peak_bytes=max(
                    json.loads(p.read_text(encoding="utf-8")).get("peak_memory_bytes") or 0
                    for p in root.glob("*/report.json")
                ),
            )
            with conn.transaction():
                (invalid,) = conn.execute(
                    "SELECT invalidated FROM ai_runs WHERE id=%s FOR UPDATE", (run,)
                ).fetchone()
                if invalid:
                    conn.execute("UPDATE ai_runs SET status='failed',finished_at=now() WHERE id=%s", (run,))
                    return
                dest = registry / (report["version"] + ".npz")
                if not dest.exists():
                    shutil.move(path, dest)
                conn.execute(
                    "UPDATE ai_runs SET status=%s,metrics=%s,version=%s,finished_at=now() WHERE id=%s",
                    ("verified" if passed(report) else "failed", Jsonb(report), report["version"], run),
                )
    except Exception as error:
        conn.execute(
            "UPDATE ai_runs SET status='failed',metrics=%s,finished_at=now() WHERE id=%s",
            (Jsonb({"failure": type(error).__name__}), run),
        )
        print("training failed:", type(error).__name__, flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    args.registry.mkdir(parents=True, exist_ok=True)
    dsn = os.environ["SCHEDULER_AI_TRAIN_DATABASE_URL"]
    if not os.getenv("TEST_DATABASE_URL") or dsn == os.getenv("TEST_DATABASE_URL"):
        parser.error("use an isolated test database")
    with psycopg.connect(dsn, autocommit=True) as conn:
        if not conn.execute("SELECT pg_try_advisory_lock(%s)", (LOCK,)).fetchone()[0]:
            return
        while True:
            tick(conn, args.registry)
            if args.once:
                return
            time.sleep(15)


if __name__ == "__main__":
    main()
