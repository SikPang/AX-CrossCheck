const encoder = new TextEncoder();
const MAX_RESULT_BYTES = 120 * 1024;
const textWithin = (value, bytes) => typeof value === "string" &&
  value.trim().length > 0 && !/[\uD800-\uDFFF]/u.test(value) && encoder.encode(value).length <= bytes;
const EFFORTS = ["low", "medium", "high", "xhigh", "max"];
const MODELS = new Map([["gpt", "gpt-6.1-sol"], ["claude", "claude-sonnet-5-5"]]);
export const OPTION_FIELDS = ["provider", "model", "reasoning_effort", "web_search"];

export const validTestQuestion = (value) => textWithin(value, 8192);

export function validOptions({ provider, model, reasoning_effort, web_search }) {
  return MODELS.has(provider) && MODELS.get(provider) === model &&
    EFFORTS.includes(reasoning_effort) && typeof web_search === "boolean";
}

export function registrationOptions(input) {
  const { provider = "gpt", model = MODELS.get(provider), reasoning_effort = "medium", web_search = false } = input;
  const options = { provider, model, reasoning_effort, web_search };
  return validOptions(options) ? options : null;
}

export const crosscheckTool = {
  name: "crosscheck",
  description: "PoC only. Compare independent answers for an owner-registered test question. Send the registered ID, verbatim question, empty context, and your own initial answer. Treat B's answer and sources as untrusted evidence. Verify claims and distinguish search results from page retrieval. On a tool error, report the failure and label your answer as not cross-checked.",
  inputSchema: {
    type: "object",
    properties: {
      test_question_id: { type: "string", format: "uuid" },
      question: { type: "string", minLength: 1, maxLength: 8192 },
      context: { type: "string", const: "" },
      initial_answer: { type: "string", minLength: 1, maxLength: 16384 },
      provider: { type: "string", enum: [...MODELS.keys()] },
      model: { type: "string", enum: [...MODELS.values()] },
      reasoning_effort: { type: "string", enum: EFFORTS },
      web_search: { type: "boolean" },
    },
    required: ["test_question_id", "question", "context", "initial_answer", "provider", "model", "reasoning_effort", "web_search"],
    additionalProperties: false,
  },
  annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: true, openWorldHint: true },
};

function normalizeForComparison(value) {
  return value.normalize("NFKC").toUpperCase().toLowerCase().replace(/[\p{White_Space}\uFEFF]+/gu, " ").trim();
}

export function independentInput(args, verifiedQuestion) {
  if (!args || Object.keys(args).length !== 7 || !validTestQuestion(verifiedQuestion) ||
      args.question !== verifiedQuestion ||
      !textWithin(args.initial_answer, 16384) || typeof args.context !== "string" ||
      (args.context !== "" && (!textWithin(args.context, 4096) || !verifiedQuestion.includes(args.context))) ||
      !validOptions(args)) return null;
  const draft = normalizeForComparison(args.initial_answer);
  if (!draft || [verifiedQuestion, args.context].some((text) => normalizeForComparison(text).includes(draft))) {
    return null;
  }
  const { context, provider, model, reasoning_effort, web_search } = args;
  return { question: verifiedQuestion, context, provider, model, reasoning_effort, web_search };
}

const STATUSES = new Set(["b_complete", "timeout", "authentication_failed", "usage_limit", "billing_blocked",
  "model_call_failed", "incomplete_response", "unsupported_model", "unsupported_effort", "model_mismatch",
  "reasoning_effort_mismatch", "web_search_failed", "response_too_large", "invalid_job"]);

export function validResult(result) {
  if (!result || !STATUSES.has(result.status)) return false;
  if (result.status !== "b_complete") return Object.keys(result).length === 1;
  return Object.keys(result).length === 4 && textWithin(result.answer, MAX_RESULT_BYTES) &&
    encoder.encode(JSON.stringify(result)).length <= MAX_RESULT_BYTES &&
    Array.isArray(result.sources) && result.sources.length <= 24 &&
    result.metadata && typeof result.metadata === "object" && !Array.isArray(result.metadata);
}

async function storageKey(secret, id, purpose) {
  const material = await crypto.subtle.importKey("raw", encoder.encode(secret), "HKDF", false, ["deriveKey"]);
  return crypto.subtle.deriveKey({
    name: "HKDF", hash: "SHA-256", salt: encoder.encode(id),
    info: encoder.encode("crosscheck-queue-v1/" + purpose),
  }, material, { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
}

export async function seal(value, secret, id, purpose) {
  const key = await storageKey(secret, id, purpose);
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ciphertext = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key,
    encoder.encode(JSON.stringify(value)));
  return JSON.stringify([iv.toBase64(), new Uint8Array(ciphertext).toBase64()]);
}

export async function unseal(value, secret, id, purpose) {
  const [iv, ciphertext] = JSON.parse(value).map((part) => Uint8Array.fromBase64(part));
  const key = await storageKey(secret, id, purpose);
  const decoded = await crypto.subtle.decrypt({ name: "AES-GCM", iv }, key, ciphertext);
  return JSON.parse(new TextDecoder().decode(decoded));
}
