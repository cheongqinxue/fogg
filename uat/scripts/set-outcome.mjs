import { readFile, rename, writeFile } from "node:fs/promises";
import { dirname, isAbsolute, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { parse, stringify } from "yaml";

const uatRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const resultsRoot = resolve(uatRoot, "results");
const [runArgument, stepArgument, outcome, ...remarksParts] = process.argv.slice(2);
const stepIndex = Number(stepArgument) - 1;
const remarks = remarksParts.join(" ").trim();

if (
  !runArgument ||
  !Number.isInteger(stepIndex) ||
  stepIndex < 0 ||
  !["pass", "fail"].includes(outcome) ||
  !remarks
) {
  console.error(
    "Usage: node uat/scripts/set-outcome.mjs <absolute-run-directory> <step-number> <pass-or-fail> \"<remarks>\"",
  );
  process.exit(2);
}

const runDirectory = isAbsolute(runArgument) ? resolve(runArgument) : resolve(uatRoot, runArgument);
const runRelative = relative(resultsRoot, runDirectory);
if (runRelative === ".." || runRelative.startsWith(`..${sep}`) || isAbsolute(runRelative)) {
  throw new Error("Run directory must be inside uat/results/.");
}

const reportPath = resolve(runDirectory, "report.yaml");
const report = parse(await readFile(reportPath, "utf8"));
if (!Array.isArray(report.results) || stepIndex >= report.results.length) {
  throw new Error(`No step ${stepIndex + 1} exists in this run report.`);
}
report.results[stepIndex].outcome = outcome;
report.results[stepIndex].remarks = remarks;

const temporaryPath = `${reportPath}.tmp`;
await writeFile(temporaryPath, stringify(report, { defaultStringType: "QUOTE_DOUBLE" }), "utf8");
await rename(temporaryPath, reportPath);
