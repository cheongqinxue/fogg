import { copyFile, mkdir, readFile, writeFile } from "node:fs/promises";
import { dirname, isAbsolute, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { stringify } from "yaml";

const scriptDirectory = dirname(fileURLToPath(import.meta.url));
const uatRoot = resolve(scriptDirectory, "..");
const testsRoot = resolve(uatRoot, "tests");
const resultsRoot = resolve(uatRoot, "results");

function readSection(markdown, heading) {
  const lines = markdown.split(/\r?\n/);
  const headingIndex = lines.findIndex((line) => line.trim() === `# ${heading}`);
  if (headingIndex < 0) return "";
  const content = [];
  for (const line of lines.slice(headingIndex + 1)) {
    if (/^#\s/.test(line)) break;
    content.push(line);
  }
  return content.join("\n");
}

function parseScenario(markdown) {
  const testTitle = readSection(markdown, "Goal")
    .split(/\r?\n/)
    .map((line) => line.trim())
    .find(Boolean);
  if (!testTitle) throw new Error("Scenario must have a non-empty '# Goal' section.");

  const sequenceSection = readSection(markdown, "Sequence of Events");
  if (!sequenceSection) throw new Error("Scenario must have a '# Sequence of Events' section.");

  const results = [];
  let current;
  for (const rawLine of sequenceSection.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (/^\d+\.\s+/.test(line)) {
      if (current) results.push(current);
      current = {
        step: line,
        expected: "Expected: Not specified",
        outcome: "fail",
        remarks: "Not run.",
      };
    } else if (current && /^Expected:\s*/.test(line)) {
      current.expected = line;
    }
  }
  if (current) results.push(current);
  if (results.length === 0) throw new Error("Scenario sequence has no numbered steps.");
  return { test_title: testTitle, results };
}

const scenarioArgument = process.argv[2];
const overwriteLast = process.argv[3] === "--overwrite-last";
if (!scenarioArgument) {
  console.error("Usage: node uat/scripts/prepare-run.mjs tests/<area>/<scenario>.md");
  process.exit(2);
}

const scenarioPath = isAbsolute(scenarioArgument)
  ? resolve(scenarioArgument)
  : resolve(uatRoot, scenarioArgument);
const scenarioRelative = relative(testsRoot, scenarioPath);
if (
  scenarioRelative === ".." ||
  scenarioRelative.startsWith(`..${sep}`) ||
  isAbsolute(scenarioRelative) ||
  !scenarioRelative.endsWith(".md")
) {
  throw new Error("Scenario must be a Markdown file inside uat/tests/.");
}

const markdown = await readFile(scenarioPath, "utf8");
const { test_title, results } = parseScenario(markdown);
const run = new Date().toISOString();
const runName = run.replaceAll(":", "-").replaceAll(".", "-");
const scenarioDirectory = resolve(resultsRoot, scenarioRelative.slice(0, -3));
await mkdir(scenarioDirectory, { recursive: true });

let runDirectory;
if (overwriteLast) {
  const { readdir, rm } = await import("node:fs/promises");
  const existingRuns = (await readdir(scenarioDirectory, { withFileTypes: true }))
    .filter((entry) => entry.isDirectory())
    .map((entry) => entry.name)
    .sort()
    .reverse();
  if (existingRuns.length === 0) throw new Error("There is no previous run to overwrite.");
  runDirectory = resolve(scenarioDirectory, existingRuns[0]);
  await rm(resolve(runDirectory, "artifacts"), { recursive: true, force: true });
  await rm(resolve(runDirectory, "report.yaml"), { force: true });
  await rm(resolve(runDirectory, "scenario.md"), { force: true });
} else {
  runDirectory = resolve(scenarioDirectory, runName);
  let collision = 1;
  while (true) {
    try {
      await mkdir(runDirectory);
      break;
    } catch (error) {
      if (error.code !== "EEXIST") throw error;
      runDirectory = resolve(scenarioDirectory, `${runName}-${collision}`);
      collision += 1;
    }
  }
}

await mkdir(resolve(runDirectory, "artifacts"), { recursive: true });
await copyFile(scenarioPath, resolve(runDirectory, "scenario.md"));
await writeFile(
  resolve(runDirectory, "report.yaml"),
  stringify(
    {
      test_title,
      run,
      results,
      artifacts: [{ path: "scenario.md", caption: "Scenario Markdown used for this run." }],
    },
    { defaultStringType: "QUOTE_DOUBLE" },
  ),
  "utf8",
);
console.log(runDirectory);
