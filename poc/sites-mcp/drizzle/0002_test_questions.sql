CREATE TABLE crosscheck_test_questions (
  id TEXT PRIMARY KEY NOT NULL,
  question_payload TEXT,
  expires_at INTEGER NOT NULL,
  job_id TEXT
);
--> statement-breakpoint
CREATE INDEX crosscheck_test_questions_expiry ON crosscheck_test_questions (expires_at);
