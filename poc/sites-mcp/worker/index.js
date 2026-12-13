import { readLimitedJSON, registerTestQuestion, startJob, startRegisteredCrosscheck, workerEndpoint } from "./jobs.js";
import { crosscheckTool } from "./crosscheck-contract.js";

const MODERN = "2026-07-28";
const LEGACY = "2025-11-25";
const SERVER = { name: "crosscheck-sites-mcp-poc", version: "0.4.5" };
const TOOLS = [
  {
    name: "ping",
    description: "Return pong, an execution ID, and the hosted server's clock for a connectivity check.",
    inputSchema: { type: "object", properties: {}, additionalProperties: false },
    annotations: { readOnlyHint: true, openWorldHint: false },
  },
  {
    name: "echo",
    description: "Return a supplied test string unchanged, with the execution ID and server time.",
    inputSchema: {
      type: "object",
      properties: { message: { type: "string", maxLength: 512 } },
      required: ["message"],
      additionalProperties: false,
    },
    annotations: { readOnlyHint: true, openWorldHint: false },
  },
  {
    name: "local_worker_echo",
    description: "Queue a synthetic text sample for the owner's Mac and wait for its echo and execution receipt. Use only non-sensitive test text.",
    inputSchema: {
      type: "object",
      properties: {
        message: { type: "string", minLength: 1, maxLength: 256 },
        delay_seconds: { type: "integer", enum: [0, 10, 30, 60, 120] },
      },
      required: ["message", "delay_seconds"],
      additionalProperties: false,
    },
    annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: false, openWorldHint: false },
  },
  crosscheckTool,
];

function response(id, result) {
  return Response.json({ jsonrpc: "2.0", id, result });
}

function error(id, code, message, status = 200) {
  return Response.json({ jsonrpc: "2.0", id, error: { code, message } }, { status });
}

function isObject(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function callTool(name, args, modern) {
  let result;
  if (name === "ping" && isObject(args) && Object.keys(args).length === 0) {
    result = "pong";
  } else if (name === "echo" && isObject(args) && Object.keys(args).length === 1 &&
             typeof args.message === "string" && [...args.message].length <= 512) {
    result = args.message;
  } else {
    return {
      ...(modern ? { resultType: "complete" } : {}),
      isError: true,
      content: [{ type: "text", text: "Unknown tool or invalid arguments." }],
    };
  }

  const execution_id = crypto.randomUUID();
  const executed_at = new Date().toISOString();
  // No input text, identity headers, request URLs, or credentials in the audit log.
  console.info(JSON.stringify({ event: "crosscheck_mcp_executed", tool: name, execution_id, executed_at }));
  const structuredContent = { value: result, execution_id, executed_at };
  return {
    ...(modern ? { resultType: "complete" } : {}),
    structuredContent,
    content: [{ type: "text", text: JSON.stringify(structuredContent) }],
  };
}

export default {
  async fetch(request, env) {
    const { pathname } = new URL(request.url);
    if (pathname === "/" && request.method === "GET") {
      return new Response("CrossCheck Sites MCP PoC", {
        headers: { "content-type": "text/plain; charset=utf-8" },
      });
    }
    if (pathname === "/worker/claim" || pathname === "/worker/complete") {
      return workerEndpoint(request, env, pathname);
    }
    if (pathname === "/owner/test-questions") {
      return registerTestQuestion(request, env);
    }
    if (pathname !== "/mcp") return new Response("Not found", { status: 404 });
    if (request.method !== "POST") {
      return new Response(null, { status: 405, headers: { allow: "POST" } });
    }
    if (request.headers.get("content-type")?.split(";")[0].trim().toLowerCase() !== "application/json") {
      return error(null, -32600, "Content-Type must be application/json.", 415);
    }

    const { body, error: bodyError } = await readLimitedJSON(request, 256 * 1024);
    if (bodyError === 413) return error(null, -32600, "Request too large.", 413);
    if (bodyError) return error(null, -32700, "Invalid JSON.", 400);
    if (!isObject(body) || body.jsonrpc !== "2.0" || typeof body.method !== "string") {
      return error(null, -32600, "Invalid JSON-RPC request.", 400);
    }
    const { id, method, params = {} } = body;
    if (id === undefined) return new Response(null, { status: 202 });
    if ((typeof id !== "string" && !Number.isInteger(id)) || !isObject(params)) {
      return error(null, -32600, "Invalid request ID or parameters.", 400);
    }
    const version = request.headers.get("mcp-protocol-version") ??
      params._meta?.["io.modelcontextprotocol/protocolVersion"];
    const modern = version === MODERN;
    const methodHeader = request.headers.get("mcp-method");
    const nameHeader = request.headers.get("mcp-name");
    if ((methodHeader && methodHeader !== method) ||
        (method === "tools/call" && nameHeader && nameHeader !== params.name)) {
      return error(id, -32020, "MCP routing header does not match the body.", 400);
    }

    switch (method) {
      case "server/discover":
        return response(id, { supportedVersions: [MODERN], capabilities: { tools: {} }, serverInfo: SERVER });
      case "initialize":
        return response(id, { protocolVersion: LEGACY, capabilities: { tools: {} }, serverInfo: SERVER });
      case "ping": // Protocol ping has no bearing on execution of the ping tool.
        return response(id, {});
      case "tools/list":
        return response(id, modern ? { resultType: "complete", tools: TOOLS } : { tools: TOOLS });
      case "tools/call":
        if (params.name === "local_worker_echo" || params.name === "crosscheck") {
          const result = params.name === "crosscheck" ?
            await startRegisteredCrosscheck(request, env, params.arguments) :
            await startJob(request, env, params.arguments, "echo");
          return response(id, {
            ...(modern ? { resultType: "complete" } : {}),
            ...(result.status === "completed" || result.status === "b_complete" ? {} : { isError: true }),
            structuredContent: result,
            content: [{ type: "text", text: JSON.stringify(result) }],
          });
        }
        return response(id, callTool(params.name, params.arguments ?? {}, modern));
      default:
        return error(id, -32601, "Method not found.");
    }
  },
};
