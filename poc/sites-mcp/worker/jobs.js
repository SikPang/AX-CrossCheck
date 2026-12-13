const DELAYS = new Set([0, 10, 30, 60, 120]);
const PICKUP_MS = 12_000;
const FINISH_GRACE_MS = 10_000;
const RETENTION_MS = 15 * 60_000;
const WAIT_POLL_MS = 4000;
const MAX_PENDING = 4;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const TOKEN = /^[0-9a-f]{64}$/;
const UNPAIRED_SURROGATE = /[\uD800-\uDFFF]/u;

const utc = (epoch) => new Date(epoch).toISOString();
const query = (db, sql, ...args) => db.prepare(sql).bind(...args);
const json = (body, status = 200) => Response.json(body, {
  status,
  headers: { "cache-control": "no-store" },
});

function audit(event, jobId, at, details = {}) {
  console.info(JSON.stringify({ event, job_id: jobId, at: utc(at), ...details }));
}

function fail(status, job = null) {
  return job ? {
    status, job_id: job.id, queued_at: utc(job.queued_at),
    ...(job.claimed_at == null ? {} : { claimed_at: utc(job.claimed_at) }),
  } : { status };
}

function validArguments(args) {
  return args && Object.keys(args).length === 2 && DELAYS.has(args.delay_seconds) &&
    typeof args.message === "string" && args.message.length > 0 &&
    [...args.message].length <= 256 && !UNPAIRED_SURROGATE.test(args.message);
}

async function expire(db, now) {
  const [expired] = await db.batch([
    query(db, `UPDATE crosscheck_jobs SET
      status = CASE WHEN status = 'queued' THEN 'worker_unavailable' ELSE 'worker_timeout' END,
      message = NULL
      WHERE (status = 'queued' AND claim_by <= ?)
         OR (status = 'claimed' AND deadline_at <= ?)
      RETURNING id, status`, now, now),
    query(db, "DELETE FROM crosscheck_jobs WHERE deadline_at <= ?", now - RETENTION_MS),
  ]);
  for (const job of expired.results) audit("crosscheck_job_expired", job.id, now, { status: job.status });
}

function completed(job, message) {
  return {
    status: "completed", job_id: job.id, execution_id: job.execution_id, value: message,
    delay_seconds: job.delay_seconds,
    queued_at: utc(job.queued_at), claimed_at: utc(job.claimed_at),
    worker_started_at: job.worker_started_at, worker_finished_at: job.worker_finished_at,
    completed_at: utc(job.completed_at),
  };
}

async function waitForResult(db, job, message, signal) {
  let interval = 500;
  while (!signal.aborted) {
    const cutoff = job.status === "queued" ? job.claim_by : job.deadline_at;
    await new Promise((resolve) => setTimeout(resolve, Math.max(0, Math.min(interval, cutoff - Date.now()))));
    const now = Date.now();
    job = await query(db, "SELECT * FROM crosscheck_jobs WHERE id = ?", job.id).first();
    if (!job) return fail("job_not_found");
    if (job.status === "completed") {
      audit("crosscheck_job_mcp_result", job.id, now, { execution_id: job.execution_id });
      return completed(job, message);
    }
    if (job.status === "worker_unavailable" || job.status === "worker_timeout") return fail(job.status, job);
    const newCutoff = job.status === "queued" ? job.claim_by : job.deadline_at;
    if (now >= newCutoff) {
      await expire(db, now);
      continue;
    }
    interval = WAIT_POLL_MS;
  }
  audit("crosscheck_job_request_closed", job.id, Date.now());
  return fail("request_closed", job);
}

export async function localWorkerEcho(request, env, args) {
  if (!request.headers.get("oai-authenticated-user-id")) return fail("chat_user_required");
  if (!validArguments(args)) return fail("invalid_arguments");
  if (!env?.DB || !TOKEN.test(env.CROSSCHECK_WORKER_TOKEN ?? "")) return fail("queue_unavailable");

  const now = Date.now();
  const id = crypto.randomUUID();
  try {
    await expire(env.DB, now);
    const job = await query(env.DB, `INSERT INTO crosscheck_jobs
      (id, status, message, delay_seconds, queued_at, claim_by, deadline_at)
      SELECT ?, 'queued', ?, ?, ?, ?, ?
      WHERE (SELECT COUNT(*) FROM crosscheck_jobs WHERE status IN ('queued', 'claimed')) < ?
      RETURNING *`,
    id, args.message, args.delay_seconds, now, now + PICKUP_MS,
    now + PICKUP_MS + args.delay_seconds * 1000 + FINISH_GRACE_MS, MAX_PENDING).first();
    if (!job) return fail("queue_full");
    audit("crosscheck_job_queued", id, now, { delay_seconds: args.delay_seconds });
    return await waitForResult(env.DB, job, args.message, request.signal);
  } catch {
    audit("crosscheck_job_db_error", id, Date.now());
    return fail("queue_unavailable");
  }
}

async function authorized(request, secret) {
  const presented = request.headers.get("x-crosscheck-worker-token") ?? "";
  if (!TOKEN.test(presented) || !TOKEN.test(secret ?? "")) return false;
  const encoder = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", encoder.encode(secret),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign", "verify"]);
  const tag = await crypto.subtle.sign("HMAC", key, encoder.encode(secret));
  return crypto.subtle.verify("HMAC", key, tag, encoder.encode(presented));
}

async function claim(db, now) {
  await expire(db, now);
  // A claimed job is never queued again. Losing the claim response or crashing
  // makes the job time out without starting a second execution.
  const job = await query(db, `UPDATE crosscheck_jobs SET status = 'claimed', claimed_at = ?
    WHERE id = (SELECT id FROM crosscheck_jobs WHERE status = 'queued' AND claim_by > ?
      ORDER BY queued_at, id LIMIT 1)
    RETURNING id, message, delay_seconds, deadline_at`, now, now).first();
  if (!job) return new Response(null, { status: 204, headers: { "cache-control": "no-store" } });
  audit("crosscheck_job_claimed", job.id, now);
  return json({ job_id: job.id, message: job.message, delay_seconds: job.delay_seconds,
    seconds_remaining: Math.max(0, (job.deadline_at - Date.now()) / 1000) });
}

function validTime(value) {
  return typeof value === "string" && Number.isFinite(Date.parse(value)) &&
    new Date(Date.parse(value)).toISOString() === value;
}

async function complete(db, request, now) {
  if (request.headers.get("content-type")?.split(";")[0].trim().toLowerCase() !== "application/json") {
    return json({ status: "invalid_result" }, 415);
  }
  const reader = request.body?.getReader();
  if (!reader) return json({ status: "invalid_result" }, 400);
  const bytes = new Uint8Array(4096);
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    if (size + value.length > bytes.length) {
      await reader.cancel();
      return json({ status: "invalid_result" }, 413);
    }
    bytes.set(value, size);
    size += value.length;
  }
  let body;
  try { body = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(0, size))); }
  catch { return json({ status: "invalid_result" }, 400); }
  if (!body || typeof body.job_id !== "string" || !UUID.test(body.job_id) ||
      typeof body.execution_id !== "string" || !UUID.test(body.execution_id) ||
      typeof body.value !== "string" || [...body.value].length > 256 || UNPAIRED_SURROGATE.test(body.value) ||
      !validTime(body.worker_started_at) || !validTime(body.worker_finished_at) ||
      body.worker_started_at > body.worker_finished_at) {
    return json({ status: "invalid_result" }, 400);
  }
  now = Math.max(now, Date.now());
  const updated = await query(db, `UPDATE crosscheck_jobs
    SET status = 'completed', completed_at = ?, execution_id = ?, worker_started_at = ?,
        worker_finished_at = ?, message = NULL
    WHERE id = ? AND status = 'claimed' AND deadline_at > ? AND message = ?
    RETURNING id`, now, body.execution_id, body.worker_started_at, body.worker_finished_at,
  body.job_id, now, body.value).first();
  if (updated) {
    audit("crosscheck_job_completed", body.job_id, now, { execution_id: body.execution_id });
    return json({ status: "completed" });
  }
  const existing = await query(db, "SELECT status, execution_id FROM crosscheck_jobs WHERE id = ?", body.job_id).first();
  if (existing?.status === "completed" && existing.execution_id === body.execution_id) {
    return json({ status: "already_completed" });
  }
  await expire(db, now);
  return json({ status: "result_rejected" }, 409);
}

export async function workerEndpoint(request, env, path) {
  if (request.method !== "POST") return json({ status: "method_not_allowed" }, 405);
  if (!await authorized(request, env?.CROSSCHECK_WORKER_TOKEN)) return json({ status: "unauthorized" }, 401);
  if (!env?.DB) return json({ status: "queue_unavailable" }, 503);
  try {
    const now = Date.now();
    return await (path === "/worker/claim" ? claim(env.DB, now) : complete(env.DB, request, now));
  } catch {
    return json({ status: "queue_unavailable" }, 503);
  }
}
