import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { EventEmitter, once } from "node:events";
import { cpSync, mkdtempDisposableSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { test } from "node:test";
import { pathToFileURL } from "node:url";
import worker from "./worker/index.js";

const version = "2026-07-28";
const post = (method, params = {}, headers = {}) => worker.fetch(new Request("https://mcp.example/mcp", {
  method: "POST",
  headers: { "content-type": "application/json", ...headers },
  body: JSON.stringify({ jsonrpc: "2.0", id: 7, method, params }),
}));

test("both discovery paths advertise the diagnostic tools and local worker echo", async () => {
  assert.deepEqual((await (await post("server/discover")).json()).result.supportedVersions, [version]);
  assert.equal((await (await post("initialize")).json()).result.protocolVersion, "2025-11-25");
  const list = (await (await post("tools/list", {}, { "mcp-protocol-version": version })).json()).result;
  assert.equal(list.resultType, "complete");
  assert.deepEqual(list.tools.map(({ name }) => name), ["ping", "echo", "local_worker_echo", "crosscheck"]);
});

function fixture(t, { entrypoint = worker, migrate } = {}) {
  const sql = new DatabaseSync(":memory:");
  t.after(() => sql.close());
  sql.exec(readFileSync(new URL("drizzle/0000_local_worker_jobs.sql", import.meta.url), "utf8"));
  if (migrate) migrate(sql);
  else sql.exec(readFileSync(new URL("drizzle/0001_crosscheck_jobs.sql", import.meta.url), "utf8"));
  const events = new EventEmitter();
  const queued = once(events, "queued");
  const logger = t.mock.method(console, "info", (raw) => {
    if (JSON.parse(raw).event === "crosscheck_job_queued") events.emit("queued");
  });
  const token = "a".repeat(64);
  const env = {
    CROSSCHECK_WORKER_TOKEN: token,
    DB: {
      prepare: (statement) => ({ bind: (...args) => ({
        first: async () => sql.prepare(statement).get(...args),
        run: async () => sql.prepare(statement).run(...args),
        sql: statement, args,
      }) }),
      batch: async (statements) => statements.map(({ sql: statement, args }) => ({
        results: sql.prepare(statement).all(...args),
      })),
    },
  };
  const request = (path, body, headers, signal) => entrypoint.fetch(new Request("https://mcp.example" + path, {
    method: "POST", headers: { "content-type": "application/json", ...headers },
    body: JSON.stringify(body), signal,
  }), env);
  return {
    sql, logger, queued, nextQueued: () => once(events, "queued"),
    enqueue: (delay_seconds, message, identity = "site-owner") => request("/mcp", {
      jsonrpc: "2.0", id: 7, method: "tools/call",
      params: { name: "local_worker_echo", arguments: { message, delay_seconds } },
    }, identity ? { "oai-authenticated-user-id": identity } : {}),
    crosscheck: (args, signal) => request("/mcp", { jsonrpc: "2.0", id: 7, method: "tools/call",
      params: { name: "crosscheck", arguments: args },
    }, { "oai-authenticated-user-id": "site-owner" }, signal),
    claim: (secret = token, gpt = false) => request("/worker/claim", {},
      { "x-crosscheck-worker-token": secret, "x-crosscheck-gpt-enabled": gpt ? "1" : "0" }),
    complete: (args) => request("/worker/complete", args, { "x-crosscheck-worker-token": token }),
    row: () => sql.prepare("SELECT * FROM crosscheck_jobs").get(),
  };
}

const flush = () => new Promise((resolve) => setImmediate(resolve));
const receipt = (job, value = job.message) => ({
  job_id: job.job_id, execution_id: crypto.randomUUID(), value,
  worker_started_at: new Date().toISOString(), worker_finished_at: new Date().toISOString(),
});

const crosscheckArgs = {
  question: "original question", context: "", initial_answer: "private draft marker",
  provider: "gpt", model: "gpt-6.1-sol", reasoning_effort: "medium", web_search: false,
};

test("a repeated draft in the question or excerpt is rejected before enqueue", async (t) => {
  const f = fixture(t);
  for (const [initial_answer, duplicatedDraft] of [
    ["KEEP ANSWER 42", "keep\tanswer\n42"],
    ["전각 ＧＰＴ", "전각   gpt"],
    ["42", "42"],
  ]) {
    const question = "original question\n" + duplicatedDraft;
    for (const context of ["", duplicatedDraft]) {
      const result = (await (await f.crosscheck({
        ...crosscheckArgs, initial_answer, question, context,
      })).json()).result;
      assert.equal(result.isError, true);
      assert.equal(result.structuredContent.status, "invalid_arguments");
    }
  }
  assert.equal(f.row(), undefined);
  assert.equal(f.logger.mock.callCount(), 0);
});

test("dist contains the upgrade for an existing Site and its Worker can enqueue both tools", async (t) => {
  const checkout = mkdtempDisposableSync(join(tmpdir(), "crosscheck-sites-build-"));
  t.after(() => checkout.remove());
  for (const path of ["build.mjs", ".openai", "drizzle", "worker"]) {
    cpSync(new URL(path, import.meta.url), join(checkout.path, path), { recursive: true });
  }
  const build = join(checkout.path, "build.mjs");
  execFileSync(process.execPath, [build]);
  const { default: entrypoint } = await import(pathToFileURL(join(checkout.path, "dist/server/index.js")).href);
  const migrations = new URL("dist/.openai/drizzle/", pathToFileURL(build));
  const journal = JSON.parse(readFileSync(new URL("meta/_journal.json", migrations), "utf8"));
  assert.equal(journal.entries[0].tag, "0000_local_worker_jobs");
  assert.equal(journal.entries[1].tag, "0001_crosscheck_jobs");
  const initial = "INSERT INTO crosscheck_jobs (id, status, delay_seconds, queued_at, claim_by, deadline_at) VALUES (?, 'completed', 0, ?, ?, ?)";
  const oldId = crypto.randomUUID();
  const f = fixture(t, {
    entrypoint,
    migrate(db) {
      const now = Date.now();
      db.prepare(initial).run(oldId, now, now, now);
      for (const { tag } of journal.entries.slice(1)) {
        db.exec(readFileSync(new URL(tag + ".sql", migrations), "utf8"));
      }
    },
  });
  assert.equal(f.sql.prepare("SELECT kind FROM crosscheck_jobs WHERE id = ?").get(oldId).kind, "echo");
  const echoReply = f.enqueue(0, "echo after upgrade");
  await f.queued;
  const echoJob = await (await f.claim()).json();
  assert.equal((await f.complete(receipt(echoJob))).status, 200);
  assert.equal((await (await echoReply).json()).result.structuredContent.value, "echo after upgrade");
  const crossQueued = f.nextQueued();
  const crossReply = f.crosscheck(crosscheckArgs);
  await crossQueued;
  const crossJob = await (await f.claim(undefined, true)).json();
  assert.equal(crossJob?.kind, "crosscheck");
  const result = { status: "b_complete", answer: "fake answer", sources: [], metadata: {} };
  assert.equal((await f.complete({
    ...receipt(crossJob), kind: "crosscheck", worker_elapsed_ms: 25, result,
  })).status, 200);
  assert.equal((await (await crossReply).json()).result.structuredContent.answer, result.answer);
});

test("GPT job stores only encrypted payloads, omits the draft, and consumes the result", async (t) => {
  const f = fixture(t);
  const bad = await f.crosscheck({ ...crosscheckArgs, context: crosscheckArgs.initial_answer });
  assert.equal((await bad.json()).result.isError, true);
  const reply = f.crosscheck(crosscheckArgs);
  await f.queued;
  assert.equal((await f.claim()).status, 204);
  assert.ok(f.row().payload);
  assert.equal(f.row().message, null);
  assert.ok(!JSON.stringify(f.row()).includes(crosscheckArgs.initial_answer));
  assert.ok(!JSON.stringify(f.row()).includes(crosscheckArgs.question));
  const claims = await Promise.all([f.claim(undefined, true), f.claim(undefined, true)]);
  assert.deepEqual(claims.map(({ status }) => status).sort(), [200, 204]);
  const job = await claims.find(({ status }) => status === 200).json();
  const { initial_answer: draft, ...expected } = crosscheckArgs;
  assert.deepEqual(job.input, expected);
  assert.equal(f.row().payload, null);
  const result = { status: "b_complete", answer: "한".repeat(5000), sources: [], metadata: {} };
  const body = { ...receipt(job), kind: "crosscheck", worker_elapsed_ms: 45, result };
  assert.equal((await f.complete(body)).status, 200);
  assert.ok(f.row().payload);
  assert.ok(!f.row().payload.includes(result.answer));
  assert.equal((await (await f.complete(body)).json()).status, "already_completed");
  const returned = (await (await reply).json()).result.structuredContent;
  assert.equal(returned.answer, result.answer);
  assert.equal(returned.worker_elapsed_ms, 45);
  assert.equal(f.row().payload, null);
  assert.ok(!JSON.stringify(f.logger.mock.calls.map(({ arguments: args }) => args)).includes(draft));
});

test("GPT failures return an MCP error and clear the result payload", async (t) => {
  const f = fixture(t);
  const reply = f.crosscheck(crosscheckArgs);
  await f.queued;
  const claim = await f.claim(undefined, true);
  const job = await claim.json();
  assert.equal((await f.complete({
    ...receipt(job), kind: "crosscheck", worker_elapsed_ms: 90_000, result: { status: "timeout" },
  })).status, 200);
  const result = (await (await reply).json()).result;
  assert.equal(result.isError, true);
  assert.equal(result.structuredContent.status, "timeout");
  assert.equal(f.row().payload, null);
});

test("cancel and pickup expiry both erase the encrypted GPT question", async (t) => {
  for (const cancelled of [true, false]) {
    const f = fixture(t);
    const controller = new AbortController();
    t.mock.timers.enable({ apis: ["setTimeout", "Date"], now: Date.now() });
    const reply = f.crosscheck(crosscheckArgs, controller.signal);
    await f.queued;
    assert.ok(f.row().payload);
    if (cancelled) controller.abort();
    t.mock.timers.tick(13_000);
    await flush();
    t.mock.timers.tick(1);
    const result = (await (await reply).json()).result;
    assert.equal(result.structuredContent.status, cancelled ? "request_closed" : "worker_unavailable");
    assert.equal(f.row().payload, null);
    t.mock.timers.reset();
  }
});

test("queue authenticates, claims once, and correlates all receipts without retaining the message", async (t) => {
  const f = fixture(t);
  const message = "한글 테스트 🧪";
  assert.equal((await (await f.enqueue(0, message, "")).json()).result.structuredContent.status, "chat_user_required");
  assert.equal((await (await f.enqueue(7, message)).json()).result.structuredContent.status, "invalid_arguments");
  assert.equal((await (await f.enqueue(0, "\ud800")).json()).result.structuredContent.status, "invalid_arguments");
  assert.equal((await f.claim("b".repeat(64))).status, 401);

  const reply = f.enqueue(0, message);
  await flush();
  const claims = await Promise.all([f.claim(), f.claim()]);
  assert.deepEqual(claims.map(({ status }) => status).sort(), [200, 204]);
  const job = await claims.find(({ status }) => status === 200).json();
  assert.equal(job.message, message);
  assert.equal(job.job_id, f.row().id);
  assert.equal((await f.complete(receipt(job, "wrong"))).status, 409);
  const output = receipt(job);
  assert.equal((await (await f.complete(output)).json()).status, "completed");
  assert.equal((await (await f.complete(output)).json()).status, "already_completed");
  assert.equal((await f.complete(receipt(job))).status, 409);
  const result = (await (await reply).json()).result.structuredContent;
  assert.equal(result.status, "completed");
  assert.equal(result.value, message);
  assert.equal(result.job_id, job.job_id);
  assert.equal(result.execution_id, output.execution_id);
  assert.equal(f.row().message, null);
  const events = f.logger.mock.calls.map(({ arguments: args }) => JSON.parse(args[0]));
  assert.deepEqual(events.map((e) => e.event), [
    "crosscheck_job_queued", "crosscheck_job_claimed", "crosscheck_job_completed", "crosscheck_job_mcp_result",
  ]);
  assert.ok(events.every((e) => e.job_id === job.job_id && !Object.hasOwn(e, "message")));
});

test("queue expires an absent or disconnected worker and rejects late results", async (t) => {
  const f = fixture(t);
  t.mock.timers.enable({ apis: ["setTimeout", "Date"], now: Date.now() });
  for (const claimed of [false, true]) {
    const reply = f.enqueue(0, "test");
    await flush();
    const job = claimed ? await (await f.claim()).json() : null;
    t.mock.timers.tick(23_000);
    await flush();
    t.mock.timers.tick(1);
    await flush();
    const response = (await (await reply).json()).result;
    assert.equal(response.isError, true);
    assert.equal(response.structuredContent.status, claimed ? "worker_timeout" : "worker_unavailable");
    assert.equal(f.sql.prepare("SELECT message FROM crosscheck_jobs WHERE id = ?")
      .get(response.structuredContent.job_id).message, null);
    if (job) assert.equal((await f.complete(receipt(job))).status, 409);
  }
  assert.equal((await f.claim()).status, 204);
  t.mock.timers.tick(17 * 60_000);
  assert.equal((await f.claim()).status, 204);
  assert.equal(f.sql.prepare("SELECT COUNT(*) AS count FROM crosscheck_jobs").get().count, 0);
});

test("a 120-second job can complete before the application's deadline", async (t) => {
  const f = fixture(t);
  t.mock.timers.enable({ apis: ["setTimeout", "Date"], now: Date.now() });
  const reply = f.enqueue(120, "test");
  await flush();
  const job = await (await f.claim()).json();
  t.mock.timers.tick(120_000);
  await flush();
  assert.equal(job.delay_seconds, 120);
  assert.equal(job.seconds_remaining, 142);
  assert.equal((await f.complete(receipt(job))).status, 200);
  t.mock.timers.tick(4000);
  assert.equal((await (await reply).json()).result.structuredContent.status, "completed");
});

test("executions return independently generated receipts matching server logs", async (t) => {
  const log = t.mock.method(console, "info", () => {});
  const message = "CrossCheck 4.2.1 · 한글 🧪";
  const receipts = [];
  for (const [name, args, expected] of [["ping", {}, "pong"], ["echo", { message }, message]]) {
    const result = (await (await post("tools/call", { name, arguments: args }, {
      "mcp-protocol-version": version, "mcp-method": "tools/call", "mcp-name": name,
    })).json()).result;
    const receipt = result.structuredContent;
    receipts.push(receipt);
    assert.equal(receipt.value, expected);
    assert.match(receipt.execution_id, /^[0-9a-f-]{36}$/);
    assert.equal(new Date(receipt.executed_at).toISOString(), receipt.executed_at);
    assert.deepEqual(JSON.parse(result.content[0].text), receipt);
    assert.deepEqual(JSON.parse(log.mock.calls.at(-1).arguments[0]), {
      event: "crosscheck_mcp_executed", tool: name,
      execution_id: receipt.execution_id, executed_at: receipt.executed_at,
    });
  }
  assert.notEqual(receipts[0].execution_id, receipts[1].execution_id);
  assert.equal(log.mock.callCount(), 2);
});

test("bad calls and protocol ping never emit an execution receipt", async (t) => {
  const log = t.mock.method(console, "info", () => {});
  assert.deepEqual((await (await post("ping")).json()).result, {});
  assert.equal((await (await post("tools/call", { name: "echo" })).json()).result.isError, true);
  assert.equal((await (await post("tools/call", { name: "ping" }, { "mcp-name": "echo" })).json()).error.code, -32020);
  assert.equal(log.mock.callCount(), 0);
});
