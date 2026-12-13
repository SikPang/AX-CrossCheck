import {
  independentInput, OPTION_FIELDS, registrationOptions, seal, unseal, validResult, validTestQuestion,
} from "./crosscheck-contract.js";

const DELAYS = new Set([0, 10, 30, 60, 120]);
const PICKUP_MS = 12_000;
const FINISH_GRACE_MS = 10_000;
const RETENTION_MS = 15 * 60_000;
const WAIT_POLL_MS = 4000;
const MAX_PENDING = 4;
const CROSSCHECK_EXECUTION_MS = 90_000;
const CROSSCHECK_RETURN_MS = 15_000;
const VERIFIED_REQUEST_PREFIX = "verified-v1:";
const TEST_QUESTION_TTL_MS = 15 * 60_000;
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
      message = NULL, payload = NULL
      WHERE (status = 'queued' AND claim_by <= ?)
         OR (status = 'claimed' AND deadline_at <= ?)
      RETURNING id, status`, now, now),
    query(db, "UPDATE crosscheck_jobs SET payload = NULL WHERE status = 'completed' AND deadline_at <= ? AND payload IS NOT NULL", now),
    query(db, "DELETE FROM crosscheck_jobs WHERE deadline_at <= ?", now - RETENTION_MS),
    query(db, "UPDATE crosscheck_test_questions SET question_payload = NULL WHERE expires_at <= ? AND question_payload IS NOT NULL", now),
    query(db, "DELETE FROM crosscheck_test_questions WHERE expires_at <= ?", now - RETENTION_MS),
  ]);
  for (const job of expired.results) audit("crosscheck_job_expired", job.id, now, { status: job.status });
}

function completed(job) {
  return {
    job_id: job.id, execution_id: job.execution_id,
    queued_at: utc(job.queued_at), claimed_at: utc(job.claimed_at),
    worker_started_at: job.worker_started_at, worker_finished_at: job.worker_finished_at,
    worker_elapsed_ms: job.worker_elapsed_ms,
    completed_at: utc(job.completed_at),
  };
}

async function discard(db, id) {
  await query(db, `UPDATE crosscheck_jobs SET message = NULL, payload = NULL,
    status = CASE status WHEN 'queued' THEN 'worker_unavailable' WHEN 'claimed' THEN 'worker_timeout' ELSE status END,
    result_status = 'request_closed' WHERE id = ?`, id).run();
}

async function waitForResult(db, job, message, signal, secret) {
  let interval = 500;
  while (!signal.aborted) {
    const cutoff = job.status === "queued" ? job.claim_by : job.deadline_at;
    await new Promise((resolve) => setTimeout(resolve, Math.max(0, Math.min(interval, cutoff - Date.now()))));
    if (signal.aborted) break;
    const now = Date.now();
    job = await query(db, "SELECT * FROM crosscheck_jobs WHERE id = ?", job.id).first();
    if (!job) return fail("job_not_found");
    if (job.status === "completed") {
      let result;
      if (job.kind === "echo") {
        result = { status: "completed", value: message, delay_seconds: job.delay_seconds };
      } else {
        if (!job.payload) return fail(job.result_status === "request_closed" ? "request_closed" : "result_expired", job);
        // Remove the persisted result before returning the response. Only the
        // initiating MCP invocation has a code path to consume a result.
        await query(db, "UPDATE crosscheck_jobs SET payload = NULL WHERE id = ?", job.id).run();
        result = await unseal(job.payload, secret, job.id, "result");
      }
      audit("crosscheck_job_mcp_result", job.id, now, { execution_id: job.execution_id });
      return { ...result, ...completed(job) };
    }
    if (job.status === "worker_unavailable" || job.status === "worker_timeout") return fail(job.status, job);
    const newCutoff = job.status === "queued" ? job.claim_by : job.deadline_at;
    if (now >= newCutoff) {
      await expire(db, now);
      continue;
    }
    interval = WAIT_POLL_MS;
  }
  await discard(db, job.id);
  audit("crosscheck_job_request_closed", job.id, Date.now());
  return fail("request_closed", job);
}

async function findTestQuestion(db, id) {
  return query(db, "SELECT * FROM crosscheck_test_questions WHERE id = ?", id).first();
}

function testQuestionStatus(registration, now) {
  if (!registration) return fail("test_question_not_found");
  if (registration.job_id) return { status: "test_question_already_used", job_id: registration.job_id };
  if (registration.expires_at <= now) return fail("test_question_expired");
  return null;
}

export async function startRegisteredCrosscheck(request, env, args) {
  if (!request.headers.get("oai-authenticated-user-id")) return fail("chat_user_required");
  const { test_question_id: testQuestionId, ...input } = args ?? {};
  if (!testQuestionId) return fail("original_question_unverified");
  if (typeof testQuestionId !== "string" || !UUID.test(testQuestionId) ||
      input.context !== "" || typeof input.web_search !== "boolean") return fail("invalid_arguments");
  if (!env?.DB || !TOKEN.test(env.CROSSCHECK_WORKER_TOKEN ?? "")) return fail("queue_unavailable");
  try {
    const registration = await findTestQuestion(env.DB, testQuestionId);
    const status = testQuestionStatus(registration, Date.now());
    if (status) {
      if (status.status === "test_question_expired") await expire(env.DB, Date.now());
      return status;
    }
    const registered = await unseal(registration.question_payload, env.CROSSCHECK_WORKER_TOKEN,
      testQuestionId, "registered-question");
    // Pre-4.5 registrations use the same GPT defaults as the previous CLI.
    const data = typeof registered === "string" ? { question: registered } : registered;
    const { question } = data;
    const options = registrationOptions(data);
    if (input.question !== question) return fail("test_question_mismatch");
    if (!options || OPTION_FIELDS.some((key) => input[key] !== options[key])) return fail("test_question_options_mismatch");
    return await startJob(request, env, { ...input, ...options }, "crosscheck", question, testQuestionId);
  } catch {
    return fail("queue_unavailable");
  }
}

export async function startJob(request, env, args, kind, verifiedQuestion, testQuestionId) {
  if (!request.headers.get("oai-authenticated-user-id")) return fail("chat_user_required");
  // Only host-verified text can populate this parameter. Tool arguments,
  // caller-supplied headers, and request metadata do not establish provenance.
  if (kind === "crosscheck" && typeof verifiedQuestion !== "string") {
    return fail("original_question_unverified");
  }
  const independent = kind === "crosscheck" ? independentInput(args, verifiedQuestion) : null;
  if (kind === "crosscheck" ? !independent : !validArguments(args)) return fail("invalid_arguments");
  if (!env?.DB || !TOKEN.test(env.CROSSCHECK_WORKER_TOKEN ?? "")) return fail("queue_unavailable");

  const now = Date.now();
  const id = crypto.randomUUID();
  const delay = kind === "echo" ? args.delay_seconds : 0;
  const message = kind === "echo" ? args.message : null;
  const budget = independent ? CROSSCHECK_EXECUTION_MS + CROSSCHECK_RETURN_MS : delay * 1000 + FINISH_GRACE_MS;
  // The A draft never reaches D1, Worker logs, or the Local Worker.
  try {
    const payload = independent ? VERIFIED_REQUEST_PREFIX +
      await seal(independent, env.CROSSCHECK_WORKER_TOKEN, id, "verified-request") : null;
    await expire(env.DB, now);
    const insert = `INSERT INTO crosscheck_jobs
      (id, status, kind, payload, message, delay_seconds, queued_at, claim_by, deadline_at, provider)
      SELECT ?, 'queued', ?, ?, ?, ?, ?, ?, ?, ?
      WHERE (SELECT COUNT(*) FROM crosscheck_jobs WHERE status IN ('queued', 'claimed')) < ?`;
    const values = [id, kind, payload, message, delay, now, now + PICKUP_MS,
      now + PICKUP_MS + budget, independent?.provider ?? "gpt", MAX_PENDING];
    let job;
    if (testQuestionId) {
      const [inserted] = await env.DB.batch([
        query(env.DB, insert + ` AND EXISTS (SELECT 1 FROM crosscheck_test_questions
          WHERE id = ? AND job_id IS NULL AND expires_at > ?) RETURNING *`, ...values, testQuestionId, Date.now()),
        query(env.DB, `UPDATE crosscheck_test_questions SET job_id = ?, question_payload = NULL
          WHERE id = ? AND job_id IS NULL AND EXISTS (SELECT 1 FROM crosscheck_jobs WHERE id = ?)`,
        id, testQuestionId, id),
      ]);
      job = inserted.results[0];
      if (!job) {
        const current = await findTestQuestion(env.DB, testQuestionId);
        return testQuestionStatus(current, Date.now()) ?? fail("queue_full");
      }
    } else {
      job = await query(env.DB, insert + " RETURNING *", ...values).first();
    }
    if (!job) return fail("queue_full");
    audit("crosscheck_job_queued", id, now, independent ?
      { kind, provider: independent.provider, initial_answer_supplied: true, web_search: independent.web_search,
        ...(testQuestionId ? { test_question_id: testQuestionId } : {}) } : { delay_seconds: delay });
    return await waitForResult(env.DB, job, message, request.signal, env.CROSSCHECK_WORKER_TOKEN);
  } catch {
    try { await discard(env.DB, id); } catch { /* The next request runs expiry cleanup. */ }
    audit("crosscheck_job_db_error", id, Date.now());
    return fail("queue_unavailable");
  }
}

async function authorized(request, secret, header = "x-crosscheck-worker-token") {
  const presented = request.headers.get(header) ?? "";
  if (!TOKEN.test(presented) || !TOKEN.test(secret ?? "")) return false;
  const encoder = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", encoder.encode(secret),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign", "verify"]);
  const tag = await crypto.subtle.sign("HMAC", key, encoder.encode(secret));
  return crypto.subtle.verify("HMAC", key, tag, encoder.encode(presented));
}

export async function registerTestQuestion(request, env) {
  if (request.method !== "POST") return json({ status: "method_not_allowed" }, 405);
  if (!await authorized(request, env?.CROSSCHECK_REGISTRATION_TOKEN, "x-crosscheck-registration-token")) {
    return json({ status: "unauthorized" }, 401);
  }
  if (!env?.DB || !TOKEN.test(env.CROSSCHECK_WORKER_TOKEN ?? "")) return json({ status: "queue_unavailable" }, 503);
  if (request.headers.get("content-type")?.split(";")[0].trim().toLowerCase() !== "application/json") {
    return json({ status: "invalid_arguments" }, 415);
  }
  try {
    const { body, error } = await readLimitedJSON(request, 64 * 1024);
    if (error || !body || Object.keys(body).some((key) => key !== "question" && !OPTION_FIELDS.includes(key)) ||
        !validTestQuestion(body.question)) {
      return json({ status: "invalid_arguments" }, error ?? 400);
    }
    const options = registrationOptions(body);
    if (!options) return json({ status: "invalid_arguments" }, 400);
    const now = Date.now();
    const id = crypto.randomUUID();
    const expiry = now + TEST_QUESTION_TTL_MS;
    const payload = await seal({ question: body.question, ...options },
      env.CROSSCHECK_WORKER_TOKEN, id, "registered-question");
    await expire(env.DB, now);
    await query(env.DB, "INSERT INTO crosscheck_test_questions (id, question_payload, expires_at) VALUES (?, ?, ?)",
      id, payload, expiry).run();
    return json({ status: "registered", test_question_id: id, expires_at: utc(expiry) }, 201);
  } catch {
    return json({ status: "queue_unavailable" }, 503);
  }
}

async function claim(db, now, secret, gptEnabled, claudeEnabled) {
  await expire(db, now);
  // A claimed job is never queued again. Losing the claim response or crashing
  // makes the job time out without starting a second execution.
  const job = await query(db, `UPDATE crosscheck_jobs SET status = 'claimed', claimed_at = ?
    WHERE id = (SELECT id FROM crosscheck_jobs WHERE status = 'queued' AND claim_by > ?
      AND (kind = 'echo' OR (substr(payload, 1, ?) = ? AND
        ((provider = 'gpt' AND ? = 1) OR (provider = 'claude' AND ? = 1))))
      ORDER BY queued_at, id LIMIT 1)
    RETURNING id, kind, message, delay_seconds, deadline_at, payload`, now, now,
  VERIFIED_REQUEST_PREFIX.length, VERIFIED_REQUEST_PREFIX, Number(gptEnabled), Number(claudeEnabled)).first();
  if (!job) return new Response(null, { status: 204, headers: { "cache-control": "no-store" } });
  audit("crosscheck_job_claimed", job.id, now);
  const data = job.kind === "echo" ? { message: job.message, delay_seconds: job.delay_seconds } : {
    input: await unseal(job.payload.slice(VERIFIED_REQUEST_PREFIX.length), secret, job.id, "verified-request"),
  };
  if (job.kind === "crosscheck") {
    const cleared = await query(db, "UPDATE crosscheck_jobs SET payload = NULL WHERE id = ? AND status = 'claimed' AND deadline_at > ? RETURNING id", job.id, Date.now()).first();
    if (!cleared) return new Response(null, { status: 204 });
  }
  return json({ job_id: job.id, kind: job.kind, ...data,
    seconds_remaining: Math.max(0, (job.deadline_at - Date.now()) / 1000) });
}

function validTime(value) {
  return typeof value === "string" && Number.isFinite(Date.parse(value)) &&
    new Date(Date.parse(value)).toISOString() === value;
}

export async function readLimitedJSON(request, limit) {
  const reader = request.body?.getReader();
  if (!reader) return { error: 400 };
  const bytes = new Uint8Array(limit);
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    if (size + value.length > bytes.length) {
      await reader.cancel();
      return { error: 413 };
    }
    bytes.set(value, size);
    size += value.length;
  }
  try { return { body: JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(0, size))) }; }
  catch { return { error: 400 }; }
}

async function complete(db, request, secret) {
  if (request.headers.get("content-type")?.split(";")[0].trim().toLowerCase() !== "application/json") {
    return json({ status: "invalid_result" }, 415);
  }
  const { body, error } = await readLimitedJSON(request, 128 * 1024);
  if (error) return json({ status: "invalid_result" }, error);
  const crosscheck = body?.kind === "crosscheck";
  const elapsed = body?.worker_elapsed_ms ?? null;
  if (!body || typeof body.job_id !== "string" || !UUID.test(body.job_id) ||
      typeof body.execution_id !== "string" || !UUID.test(body.execution_id) ||
      (crosscheck ? !validResult(body.result) :
        (typeof body.value !== "string" || [...body.value].length > 256 || UNPAIRED_SURROGATE.test(body.value))) ||
      ((crosscheck || elapsed !== null) && (!Number.isInteger(elapsed) || elapsed < 0 || elapsed > 150000)) ||
      !validTime(body.worker_started_at) || !validTime(body.worker_finished_at) ||
      (elapsed === null && body.worker_started_at > body.worker_finished_at)) {
    return json({ status: "invalid_result" }, 400);
  }
  const payload = crosscheck ? await seal(body.result, secret, body.job_id, "result") : null;
  const now = Date.now();
  const updated = await query(db, `UPDATE crosscheck_jobs
    SET status = 'completed', completed_at = ?, execution_id = ?, worker_started_at = ?,
        worker_finished_at = ?, worker_elapsed_ms = ?, message = NULL, payload = ?, result_status = ?
    WHERE id = ? AND status = 'claimed' AND deadline_at > ? AND kind = ?
      AND (kind = 'crosscheck' OR message = ?)
    RETURNING id`, now, body.execution_id, body.worker_started_at, body.worker_finished_at,
    elapsed, payload, crosscheck ? body.result.status : "completed", body.job_id, now,
    crosscheck ? "crosscheck" : "echo", crosscheck ? null : body.value).first();
  if (updated) {
    audit("crosscheck_job_completed", body.job_id, now, {
      execution_id: body.execution_id, worker_elapsed_ms: elapsed,
      ...(crosscheck ? { result_status: body.result.status } : {}),
    });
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
    const secret = env.CROSSCHECK_WORKER_TOKEN;
    return await (path === "/worker/claim" ?
      claim(env.DB, now, secret, request.headers.get("x-crosscheck-gpt-enabled") === "1",
        request.headers.get("x-crosscheck-claude-enabled") === "1") :
      complete(env.DB, request, secret));
  } catch {
    return json({ status: "queue_unavailable" }, 503);
  }
}
