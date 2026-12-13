ALTER TABLE crosscheck_jobs ADD COLUMN provider TEXT NOT NULL DEFAULT 'gpt'
  CHECK (provider IN ('gpt', 'claude'));
