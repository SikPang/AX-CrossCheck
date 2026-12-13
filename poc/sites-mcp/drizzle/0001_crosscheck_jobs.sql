ALTER TABLE crosscheck_jobs ADD COLUMN kind TEXT NOT NULL DEFAULT 'echo';
--> statement-breakpoint
ALTER TABLE crosscheck_jobs ADD COLUMN payload TEXT;
--> statement-breakpoint
ALTER TABLE crosscheck_jobs ADD COLUMN result_status TEXT;
--> statement-breakpoint
ALTER TABLE crosscheck_jobs ADD COLUMN worker_elapsed_ms INTEGER;
