import { readdir, readFile, rename, writeFile } from "node:fs/promises";
import { dirname, isAbsolute, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { parse, stringify } from "yaml";

const uatRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const resultsRoot = resolve(uatRoot, "results");
const runArgument = process.argv[2];
if (!runArgument) throw new Error("Usage: node uat/scripts/register-artifacts.mjs <run-directory>");

const runDirectory = isAbsolute(runArgument) ? resolve(runArgument) : resolve(uatRoot, runArgument);
const runRelative = relative(resultsRoot, runDirectory);
if (runRelative === ".." || runRelative.startsWith(`..${sep}`) || isAbsolute(runRelative)) {
  throw new Error("Run directory must be inside uat/results/.");
}

const reportPath = resolve(runDirectory, "report.yaml");
const artifactsRoot = resolve(runDirectory, "artifacts");
const report = parse(await readFile(reportPath, "utf8"));
if (!Array.isArray(report.artifacts)) throw new Error("Report is missing its artifacts register.");

function captionFor(path) {
  if (path.endsWith(".png")) return `Screenshot evidence: ${path.split(sep).at(-1)}.`;
  if (path.endsWith(".webm")) return "Browser video recording of the scenario attempt.";
  if (path.endsWith(".zip")) return "Playwright trace for diagnosing the browser run.";
  if (path.endsWith("phoenix-spans.json")) {
    return "Arize Phoenix spans for this UAT run, including LLM inputs and outputs.";
  }
  if (path.endsWith("phoenix-timeline.txt")) {
    return "Phoenix execution timeline and outgoing chat event timeline, each with timestamps.";
  }
  if (path.endsWith("chat-stream.jsonl")) {
    return "Timestamped chat SSE bodies emitted by the isolated API, without HTTP headers.";
  }
  if (path.endsWith("visible-reply.txt")) {
    return "Reply text read from the browser chat after streaming.";
  }
  if (path.endsWith("error-context.md")) return "Playwright browser and assertion context at failure.";
  if (path.endsWith(".last-run.json")) return "Playwright runner status metadata.";
  if (path.endsWith("auth-http-events.jsonl")) {
    return "Sanitized auth request paths and HTTP status codes; no request bodies or tokens.";
  }
  return "Diagnostic artifact generated during the run.";
}

async function visit(directory) {
  for (const entry of await readdir(directory, { withFileTypes: true })) {
    const absolutePath = resolve(directory, entry.name);
    if (entry.isDirectory()) {
      await visit(absolutePath);
      continue;
    }
    const path = relative(runDirectory, absolutePath);
    if (!report.artifacts.some((artifact) => artifact.path === path)) {
      report.artifacts.push({ path, caption: captionFor(path) });
    }
  }
}

await visit(artifactsRoot);
const temporaryPath = `${reportPath}.tmp`;
await writeFile(temporaryPath, stringify(report, { defaultStringType: "QUOTE_DOUBLE" }), "utf8");
await rename(temporaryPath, reportPath);
console.log(`Registered ${report.artifacts.length} artifacts in ${reportPath}`);
