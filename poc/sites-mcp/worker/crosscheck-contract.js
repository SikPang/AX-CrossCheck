const encoder = new TextEncoder();
const MAX_RESULT_BYTES = 120 * 1024;
const textWithin = (value, bytes) => typeof value === "string" &&
  value.trim().length > 0 && !/[\uD800-\uDFFF]/u.test(value) && encoder.encode(value).length <= bytes;
const EFFORTS = ["low", "medium", "high", "xhigh", "max"];

function normalizeForComparison(value) {
  return value.normalize("NFKC").toUpperCase().toLowerCase().replace(/[\p{White_Space}\uFEFF]+/gu, " ").trim();
}

export function independentInput(args, verifiedQuestion) {
  if (!args || Object.keys(args).length !== 7 || !textWithin(verifiedQuestion, 8192) ||
      args.question !== verifiedQuestion ||
      !textWithin(args.initial_answer, 16384) || typeof args.context !== "string" ||
      (args.context !== "" && (!textWithin(args.context, 4096) || !verifiedQuestion.includes(args.context))) ||
      args.provider !== "gpt" || args.model !== "gpt-6.1-sol" ||
      !EFFORTS.includes(args.reasoning_effort) || typeof args.web_search !== "boolean") return null;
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
  return textWithin(result.answer, MAX_RESULT_BYTES) &&
    encoder.encode(JSON.stringify(result)).length <= MAX_RESULT_BYTES &&
    Array.isArray(result.sources) && result.sources.length <= 24 &&
    result.metadata && typeof result.metadata === "object";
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
