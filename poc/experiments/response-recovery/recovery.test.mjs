import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { cpSync, mkdtempDisposableSync, readdirSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { DatabaseSync } from "node:sqlite";
import { test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

const site = fileURLToPath(new URL("../../sites-mcp/", import.meta.url));
const fixtureFile = (name) => fileURLToPath(new URL(name, import.meta.url));
const question = "Original synthetic recovery question?";
const draft = "private A draft";
const answer = "synthetic B result";
const providerOptions = {
  provider: "gpt", model: "gpt-6.1-sol", reasoning_effort: "medium", web_search: false,
};
const owner = "test-owner";
const workerToken = "a".repeat(64);
const registrationToken = "b".repeat(64);
const workerHeaders = {
  "x-crosscheck-worker-token": workerToken,
  "x-crosscheck-gpt-enabled": "1",
};

async function fixture(t, candidate) {
  const sandbox = mkdtempDisposableSync(join(tmpdir(), "crosscheck-recovery-"));
  const dbFile = join(sandbox.path, "queue.sqlite");
  let sql = new DatabaseSync(dbFile);
  t.after(() => {
    sql.close();
    sandbox.remove();
  });
  const migrations = resolve(site, "drizzle");
  for (const file of readdirSync(migrations).filter((path) => path.endsWith(".sql")).sort()) {
    sql.exec(readFileSync(join(migrations, file), "utf8"));
  }
  if (candidate) {
    cpSync(resolve(site, "worker"), join(sandbox.path, "worker"), { recursive: true });
    execFileSync("git", ["apply", "--unidiff-zero", fixtureFile("candidate.patch")], { cwd: sandbox.path });
    sql.exec("ALTER TABLE crosscheck_jobs ADD COLUMN owner_id TEXT");
    sql.exec("ALTER TABLE crosscheck_jobs ADD COLUMN result_expires_at INTEGER");
  }
  const entry = pathToFileURL(join(candidate ? sandbox.path : site, "worker", "index.js")).href;
  const worker = (await import(entry)).default;
  const env = {
    CROSSCHECK_WORKER_TOKEN: workerToken,
    CROSSCHECK_REGISTRATION_TOKEN: registrationToken,
    DB: {
      prepare: (statement) => ({ bind: (...args) => ({
        first: async () => sql.prepare(statement).get(...args),
        run: async () => sql.prepare(statement).run(...args),
        statement, args,
      }) }),
      batch: async (statements) => {
        sql.exec("BEGIN");
        try {
          const results = statements.map(({ statement, args }) => ({
            results: sql.prepare(statement).all(...args),
          }));
          sql.exec("COMMIT");
          return results;
        } catch (error) {
          sql.exec("ROLLBACK");
          throw error;
        }
      },
    },
  };
  const events = [];
  let onQueued;
  let onCompletion;
  t.mock.method(console, "info", (line) => {
    const event = JSON.parse(line);
    events.push(event);
    if (event.event === "crosscheck_job_queued") onQueued?.();
    if (event.event === "crosscheck_job_completed") onCompletion?.();
  });
  const post = (path, body, headers = {}, signal) => worker.fetch(new Request("https://experiment.invalid" + path, {
    method: "POST", headers: { "content-type": "application/json", ...headers },
    body: JSON.stringify(body), signal,
  }), env);
  async function tool(name, args, identity, signal) {
    const response = await post("/mcp", {
      jsonrpc: "2.0", id: 1, method: "tools/call", params: { name, arguments: args },
    }, identity ? { "oai-authenticated-user-id": identity } : {}, signal);
    if (candidate) assert.equal(response.headers.get("cache-control"), "no-store");
    return (await response.json()).result;
  }
  const row = () => sql.prepare("SELECT * FROM crosscheck_jobs").get();

  let calls = 0;
  const deliveries = [];
  const starts = [];

  async function runLocalWorker(mode = "complete") {
    const child = spawn("python3", ["-B", fixtureFile("mock_worker.py"), mode], {
      stdio: ["pipe", "pipe", "inherit"],
    });
    t.after(() => { if (child.exitCode === null && child.signalCode === null) child.kill(); });
    starts.push(child.pid);
    const closed = once(child, "close");
    for await (const line of createInterface({ input: child.stdout })) {
      const { operation, payload } = JSON.parse(line);
      let result;
      if (operation === "claim") {
        const response = await post("/worker/claim", {}, workerHeaders);
        assert.ok([200, 204].includes(response.status));
        result = response.status === 204 ? null : await response.json();
      } else if (operation === "infer") {
        assert.deepEqual(JSON.parse(payload.prompt), { question, context: "" });
        assert.equal(payload.provider, providerOptions.provider);
        assert.ok(!JSON.stringify(payload).includes(draft));
        calls++;
        result = { status: "b_complete", answer, sources: [], metadata: {} };
      } else {
        assert.equal(operation, "complete");
        const response = await post("/worker/complete", payload, workerHeaders);
        assert.equal(response.status, 200);
        const { status } = await response.json();
        deliveries.push({ status, payload });
        result = mode === "lose_completion_ack" && status === "completed" ? "lost_ack" : status;
      }
      child.stdin.write(JSON.stringify(result) + "\n");
    }
    return (await closed)[0];
  }

  async function start(signal) {
    const response = await post("/owner/test-questions", { question, ...providerOptions }, {
      "x-crosscheck-registration-token": registrationToken,
    });
    assert.equal(response.status, 201);
    const { test_question_id } = await response.json();
    const args = { test_question_id, question, context: "", initial_answer: draft, ...providerOptions };
    const queued = new Promise((done) => { onQueued = done; });
    const original = tool("crosscheck", args, owner, signal);
    await Promise.race([queued, original.then((value) => {
      assert.fail("Response returned before queueing: " + JSON.stringify(value));
    })]);
    return {
      original,
      duplicate: () => tool("crosscheck", args, owner),
      read: (identity = owner, registration = test_question_id) =>
        tool("get_crosscheck_result", { test_question_id: registration }, identity),
    };
  }

  return {
    start, row, events, runLocalWorker, deliveries, starts, calls: () => calls,
    abortOnCompletion: (controller) => { onCompletion = () => controller.abort(); },
    reopenDB: () => { sql.close(); sql = new DatabaseSync(dbFile); },
  };
}

const testOptions = { timeout: 10_000 };
for (const candidate of [false, true]) {
  const label = candidate ? "candidate" : "baseline";

  test(label + " response dropped after handler returned", testOptions, async (t) => {
    const f = await fixture(t, candidate);
    const job = await f.start();
    assert.equal(await f.runLocalWorker(), 0);
    const discardedResponse = await job.original;
    assert.equal(discardedResponse.structuredContent.answer, answer);
    assert.equal(f.events.filter(({ event }) => event === "crosscheck_job_mcp_result").length, 1);
    const { id, execution_id, payload, result_expires_at, completed_at } = f.row();

    const duplicates = await Promise.all([job.duplicate(), job.duplicate()]);
    for (const duplicate of duplicates) {
      assert.deepEqual(duplicate.structuredContent, { status: "test_question_already_used", job_id: id });
    }
    if (!candidate) {
      assert.equal(payload, null);
      assert.equal((await job.read()).isError, true);
    } else {
      assert.ok(payload);
      assert.ok(!payload.includes(answer));
      assert.equal(result_expires_at - completed_at, 60_000);
      const [first, second] = await Promise.all([job.read(), job.read()]);
      assert.equal(first.structuredContent.answer, answer);
      assert.deepEqual(first.structuredContent, second.structuredContent);
      assert.deepEqual([first.structuredContent.job_id, first.structuredContent.execution_id], [id, execution_id]);
      assert.equal(f.row().payload, payload);
    }
    assert.equal(f.events.filter(({ event }) => event === "crosscheck_job_queued").length, 1);
    assert.equal(f.calls(), 1);
  });

  test(label + " abort after committed result and retry lost Worker acknowledgement", testOptions, async (t) => {
    const f = await fixture(t, candidate);
    const controller = new AbortController();
    const job = await f.start(controller.signal);
    f.abortOnCompletion(controller);
    assert.equal(await f.runLocalWorker("lose_completion_ack"), 0);
    assert.equal((await job.original).structuredContent.status, "request_closed");
    assert.equal(f.events.filter(({ event }) => event === "crosscheck_job_mcp_result").length, 0);
    assert.deepEqual(f.deliveries.map(({ status }) => status), ["completed", "already_completed"]);
    assert.deepEqual(f.deliveries[0].payload, f.deliveries[1].payload);

    f.reopenDB();
    assert.equal(await f.runLocalWorker("restart"), 1);
    assert.notEqual(f.starts[0], f.starts[1]);
    assert.equal(f.calls(), 1);
    if (candidate) {
      const result = (await job.read()).structuredContent;
      assert.equal(result.answer, answer);
      assert.equal(result.job_id, f.deliveries[0].payload.job_id);
      assert.equal(result.execution_id, f.deliveries[0].payload.execution_id);
      assert.equal(f.row().result_status, "b_complete");
    } else {
      assert.equal(f.row().payload, null);
      assert.equal(f.row().result_status, "request_closed");
    }
  });
}

test("candidate lookup authenticates owner and clears expired ciphertext", testOptions, async (t) => {
  const f = await fixture(t, true);
  const job = await f.start();
  assert.equal(await f.runLocalWorker(), 0);
  await job.original;

  const noIdentity = await job.read(null);
  assert.deepEqual(noIdentity.structuredContent, { status: "chat_user_required" });
  const differentIdentity = await job.read("other-user");
  const missingRegistration = await job.read(owner, crypto.randomUUID());
  assert.deepEqual(differentIdentity.structuredContent, { status: "job_not_found" });
  assert.deepEqual(differentIdentity, missingRegistration);

  const { result_expires_at, deadline_at } = f.row();
  const clock = t.mock.method(Date, "now", () => result_expires_at - 1);
  assert.equal((await job.read()).structuredContent.answer, answer);
  clock.mock.mockImplementation(() => result_expires_at);
  assert.ok(f.row().payload, "no traffic has triggered physical cleanup");
  const expired = await job.read();
  assert.equal(expired.structuredContent.status, "result_expired");
  assert.ok(!Object.hasOwn(expired.structuredContent, "answer"));
  assert.equal(f.row().payload, null);
  clock.mock.mockImplementation(() => deadline_at + 15 * 60_000);
  assert.deepEqual((await job.read()).structuredContent, { status: "job_not_found" });
  assert.equal(f.row(), undefined);
  assert.equal(f.calls(), 1);
});

test("candidate Worker exit after Mock inference without result commit", testOptions, async (t) => {
  const f = await fixture(t, true);
  const controller = new AbortController();
  const job = await f.start(controller.signal);
  assert.equal(await f.runLocalWorker("exit_before_submit"), 23);
  assert.equal(await f.runLocalWorker("restart"), 1);
  assert.notEqual(f.starts[0], f.starts[1]);
  assert.equal(f.calls(), 1);
  assert.equal(f.deliveries.length, 0);
  assert.equal(f.row().payload, null);
  assert.equal((await job.read()).structuredContent.status, "claimed");
  controller.abort();
  assert.equal((await job.original).structuredContent.status, "request_closed");
  assert.equal((await job.read()).structuredContent.status, "worker_timeout");
});
