CREATE TABLE crosscheck_jobs (
  id TEXT PRIMARY KEY NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('queued', 'claimed', 'completed', 'worker_unavailable', 'worker_timeout')),
  message TEXT,
  delay_seconds INTEGER NOT NULL,
  queued_at INTEGER NOT NULL,
  claim_by INTEGER NOT NULL,
  deadline_at INTEGER NOT NULL,
  claimed_at INTEGER,
  completed_at INTEGER,
  execution_id TEXT,
  worker_started_at TEXT,
  worker_finished_at TEXT
);
--> statement-breakpoint
CREATE INDEX crosscheck_jobs_queue ON crosscheck_jobs (status, queued_at);
