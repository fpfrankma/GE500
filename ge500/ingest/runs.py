"""Pipeline-run bookkeeping.

Every ingest is wrapped in an IngestRun:
  1. The run row is inserted and COMMITTED immediately (status 'running'), so a
     hard crash leaves visible evidence instead of silence.
  2. All ingest writes happen in one transaction that ALSO flips the run to
     'success' — data and success marker commit atomically.
  3. On any exception the data transaction is rolled back and the failure is
     recorded in a fresh transaction. A temporary API outage can therefore never
     leave partial price rows behind.

The long backfills commit item by item or interval by interval inside one run, so
that an interruption loses only the last one. They say so with commits_as_it_goes,
and a failed run then records how many rows it had already stored.
"""

from __future__ import annotations

import logging
from datetime import datetime

import psycopg

log = logging.getLogger(__name__)


class IngestRun:
    def __init__(
        self,
        conn: psycopg.Connection,
        job_name: str,
        endpoint: str | None = None,
        target_interval: datetime | None = None,
        commits_as_it_goes: bool = False,
    ):
        self.conn = conn
        self.job_name = job_name
        self.endpoint = endpoint
        self.target_interval = target_interval
        self.commits_as_it_goes = commits_as_it_goes
        self.run_id: int | None = None
        self.rows_received = 0
        self.rows_inserted = 0
        self.rows_skipped = 0
        # For jobs that ask for many things and carry on when one fails.
        self.requests = 0
        self.failed_requests = 0

    def __enter__(self) -> "IngestRun":
        with self.conn.cursor() as cur:
            cur.execute(
                """INSERT INTO pipeline_runs (job_name, endpoint, target_interval)
                   VALUES (%s, %s, %s) RETURNING run_id""",
                (self.job_name, self.endpoint, self.target_interval),
            )
            self.run_id = cur.fetchone()[0]
        self.conn.commit()  # crash-visible marker
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc_type is None:
            note = (f"{self.failed_requests} of {self.requests} requests failed"
                    if self.failed_requests else None)
            with self.conn.cursor() as cur:
                cur.execute(
                    """UPDATE pipeline_runs
                       SET finished_at = clock_timestamp(), status = 'success',
                           rows_received = %s, rows_inserted = %s, rows_skipped = %s, error = %s,
                           target_interval = %s
                       WHERE run_id = %s""",
                    (self.rows_received, self.rows_inserted, self.rows_skipped, note,
                     self.target_interval, self.run_id),
                )
            self.conn.commit()  # atomically commits ingest writes + success marker
            log.info(
                "%s ok: received=%d inserted=%d skipped=%d",
                self.job_name, self.rows_received, self.rows_inserted, self.rows_skipped,
            )
            if note:
                log.warning("%s: %s", self.job_name, note)
            return False

        self.conn.rollback()
        try:
            with self.conn.cursor() as cur:
                cur.execute(
                    """UPDATE pipeline_runs
                       SET finished_at = clock_timestamp(), status = 'failure',
                           rows_received = %s, rows_inserted = %s, rows_skipped = %s,
                           error = %s
                       WHERE run_id = %s""",
                    (self.rows_received, self.rows_inserted if self.commits_as_it_goes else 0,
                     self.rows_skipped if self.commits_as_it_goes else 0, f"{exc_type.__name__}: {exc}"[:2000], self.run_id),
                )
            self.conn.commit()
        except psycopg.Error:
            log.exception("could not record failure for run %s", self.run_id)
        log.error("%s FAILED: %s", self.job_name, exc)
        return False  # propagate
