import { copyFile, cp, mkdir, readFile } from "node:fs/promises";

const dir = new URL("./", import.meta.url);
const manifest = JSON.parse(await readFile(new URL(".openai/hosting.json", dir), "utf8"));
if (!manifest.project_id || !manifest.capabilities?.includes("mcp") || manifest.static) {
  throw new Error("A Site project ID and an MCP Worker manifest are required.");
}
await Promise.all(["dist/server/", "dist/.openai/"].map((path) =>
  mkdir(new URL(path, dir), { recursive: true })));
await Promise.all([
  copyFile(new URL("worker/index.js", dir), new URL("dist/server/index.js", dir)),
  copyFile(new URL("worker/jobs.js", dir), new URL("dist/server/jobs.js", dir)),
  copyFile(new URL("worker/crosscheck-contract.js", dir), new URL("dist/server/crosscheck-contract.js", dir)),
  copyFile(new URL(".openai/hosting.json", dir), new URL("dist/.openai/hosting.json", dir)),
  cp(new URL("drizzle/", dir), new URL("dist/.openai/drizzle/", dir), { recursive: true }),
]);
