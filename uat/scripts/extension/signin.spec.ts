import { expect, test, type Page } from "@playwright/test";
import { readdir, readFile, writeFile } from "node:fs/promises";
import { relative, resolve } from "node:path";
import { parse, stringify } from "yaml";
import { launchFoggExtensionBrowser } from "../../lib/extension.js";

const scenarioUrl = "https://www.gltjp.com/en/article/item/20174/";

type UatReport = {
  test_title: string;
  run: string;
  results: Array<{
    step: string;
    expected: string;
    outcome: "pass" | "fail";
    remarks: string;
  }>;
  artifacts: Array<{ path: string; caption: string }>;
};

async function readReport(reportPath: string): Promise<UatReport> {
  return parse(await readFile(reportPath, "utf8")) as UatReport;
}

async function writeReport(reportPath: string, report: UatReport): Promise<void> {
  await writeFile(reportPath, stringify(report, { defaultStringType: "QUOTE_DOUBLE" }), "utf8");
}

async function recordOutcome(
  reportPath: string,
  stepNumber: number,
  outcome: "pass" | "fail",
  remarks: string,
): Promise<void> {
  const report = await readReport(reportPath);
  report.results[stepNumber - 1].outcome = outcome;
  report.results[stepNumber - 1].remarks = remarks;
  await writeReport(reportPath, report);
}

async function registerArtifact(
  reportPath: string,
  runDirectory: string,
  artifactPath: string,
  caption: string,
): Promise<void> {
  const report = await readReport(reportPath);
  const path = relative(runDirectory, artifactPath);
  if (!report.artifacts.some((artifact) => artifact.path === path)) {
    report.artifacts.push({ path, caption });
    await writeReport(reportPath, report);
  }
}

async function registerArtifacts(reportPath: string, runDirectory: string): Promise<void> {
  const artifactsDirectory = resolve(runDirectory, "artifacts");
  async function visit(directory: string): Promise<void> {
    for (const entry of await readdir(directory, { withFileTypes: true })) {
      const path = resolve(directory, entry.name);
      if (entry.isDirectory()) {
        await visit(path);
        continue;
      }
      const caption = entry.name.endsWith(".webm")
        ? "Browser video recording of the scenario attempt."
        : entry.name.endsWith(".zip")
          ? "Playwright trace for diagnosing the browser run."
          : entry.name === "auth-http-events.jsonl"
            ? "Sanitized auth request paths and HTTP status codes; contains no request bodies or tokens."
            : entry.name.endsWith(".png")
              ? `Browser screenshot captured during ${entry.name.replace(/\.png$/, "").replaceAll("-", " ")}.`
              : "Playwright or diagnostic artifact generated during the run.";
      await registerArtifact(reportPath, runDirectory, path, caption);
    }
  }
  await visit(artifactsDirectory);
}

async function captureStep(
  page: Page,
  reportPath: string,
  runDirectory: string,
  stepNumber: number,
  caption: string,
): Promise<void> {
  const screenshotPath = resolve(
    runDirectory,
    "artifacts",
    `step-${String(stepNumber).padStart(2, "0")}.png`,
  );
  await page.screenshot({ path: screenshotPath, fullPage: true });
  await registerArtifact(reportPath, runDirectory, screenshotPath, caption);
}

test("extension sign-in journey", async () => {
  const runDirectory = process.env.UAT_RUN_DIR;
  if (!runDirectory) throw new Error("Start this scenario with ./uat/run.sh.");
  const artifactsDirectory = resolve(runDirectory, "artifacts");
  const reportPath = resolve(runDirectory, "report.yaml");
  const email = process.env.UAT_LOGIN_EMAIL;
  const password = process.env.UAT_LOGIN_PASSWORD;
  if (!email || !password) {
    throw new Error("Set UAT_LOGIN_EMAIL and UAT_LOGIN_PASSWORD for the local debug account.");
  }

  const extension = await launchFoggExtensionBrowser(artifactsDirectory, { recordTrace: false });
  const authEvents: Array<{ at: string; method: string; path: string; status: number }> = [];
  try {
    const page = extension.context.pages()[0] ?? (await extension.context.newPage());

    await test.step("1. Navigate to the scenario page", async () => {
      const response = await page.goto(scenarioUrl, { waitUntil: "domcontentloaded" });
      await expect.poll(() => page.url()).toContain("gltjp.com/en/article/item/20174/");
      await recordOutcome(
        reportPath,
        1,
        "pass",
        `The page loaded with HTTP ${response?.status() ?? "unknown"}. The scenario specifies no further expected result for navigation.`,
      );
    });

    await test.step("2. Verify the assistant appears", async () => {
      await expect
        .poll(
          async () => {
            try {
              const board = await extension.readShadowElement(page, ".split-flap-board");
              return !board.hidden;
            } catch {
              // The extension injects its content script asynchronously after navigation.
              return false;
            }
          },
          { timeout: 20_000, message: "The FOGG flip-panel board should be injected into the page." },
        )
        .toBe(true);
      const board = await extension.readShadowElement(page, ".split-flap-board");
      expect(board.hidden).toBe(false);
      await captureStep(
        page,
        reportPath,
        runDirectory,
        2,
        "Screenshot showing the FOGG assistant on the scenario page.",
      );
      await recordOutcome(
        reportPath,
        2,
        "pass",
        "The airport-style flip-panel assistant appeared at the bottom-right. Screenshot: artifacts/step-02.png.",
      );
    });

    await test.step("3. Open the assistant sign-in prompt", async () => {
      await extension.clickShadowElement(page, ".split-flap-board");
      await expect
        .poll(async () => !(await extension.readShadowElement(page, ".dialogue")).hidden, {
          timeout: 5_000,
        })
        .toBe(true);
      await expect
        .poll(async () => (await extension.readShadowElement(page, ".sign-in-link")).hidden, {
          timeout: 20_000,
        })
        .toBe(false);
      const signIn = await extension.readShadowElement(page, ".sign-in-link");
      expect(signIn.hidden).toBe(false);
      await captureStep(
        page,
        reportPath,
        runDirectory,
        3,
        "Screenshot showing the assistant dialogue and sign-in action.",
      );
      await recordOutcome(
        reportPath,
        3,
        "pass",
        "The assistant dialogue opened and displayed its sign-in action. Screenshot: artifacts/step-03.png.",
      );
    });

    const authPagePromise = extension.context.waitForEvent("page", { timeout: 20_000 });
    let authPage: Page | undefined;
    await test.step("4. Open the FOGG login page", async () => {
      await extension.clickShadowElement(page, ".sign-in-link");
      authPage = await authPagePromise;
      authPage.on("response", (response) => {
        const url = new URL(response.url());
        if (url.pathname.includes("/auth/")) {
          authEvents.push({
            at: new Date().toISOString(),
            method: response.request().method(),
            path: url.pathname,
            status: response.status(),
          });
        }
      });
      await authPage.waitForLoadState("domcontentloaded");
      await expect(authPage.locator('input[type="email"]')).toBeVisible({ timeout: 20_000 });
      await captureStep(
        authPage,
        reportPath,
        runDirectory,
        4,
        "Screenshot of the FOGG login page opened from the extension.",
      );
      await recordOutcome(
        reportPath,
        4,
        "pass",
        `Extension sign-in opened the FOGG login page at ${new URL(authPage.url()).origin}. Screenshot: artifacts/step-04.png.`,
      );
    });

    await test.step("5. Sign in with the local debug account", async () => {
      if (!authPage) throw new Error("The FOGG login page did not open.");
      await authPage.locator('input[type="email"]').fill(email);
      await authPage.locator('input[type="password"]').fill(password);
      await authPage.getByRole("button", { name: "Sign in", exact: true }).click();
      await expect
        .poll(async () => (await extension.readShadowElement(page, ".chat-content")).hidden, {
          timeout: 30_000,
        })
        .toBe(false);
      await captureStep(
        page,
        reportPath,
        runDirectory,
        5,
        "Screenshot showing the extension's authenticated chat view after login.",
      );
      await writeFile(
        resolve(artifactsDirectory, "auth-http-events.jsonl"),
        authEvents.map((event) => JSON.stringify(event)).join("\n") + "\n",
        "utf8",
      );
      await recordOutcome(
        reportPath,
        5,
        "pass",
        "Login returned to the extension and opened its authenticated chat view. Screenshot: artifacts/step-05.png.",
      );
    });
  } catch (error) {
    const message = error instanceof Error ? `${error.name}: ${error.message}` : String(error);
    const report = await readReport(reportPath);
    const failedIndex = report.results.findIndex((result) => result.remarks === "Not run.");
    if (failedIndex >= 0) {
      const visiblePage = extension.context.pages().at(-1);
      if (visiblePage) {
        await captureStep(
          visiblePage,
          reportPath,
          runDirectory,
          failedIndex + 1,
          `Screenshot of the browser state when step ${failedIndex + 1} failed.`,
        ).catch(() => undefined);
      }
      await recordOutcome(reportPath, failedIndex + 1, "fail", message);
    }
    throw error;
  } finally {
    await extension.close();
    if (authEvents.length > 0) {
      await writeFile(
        resolve(artifactsDirectory, "auth-http-events.jsonl"),
        authEvents.map((event) => JSON.stringify(event)).join("\n") + "\n",
        "utf8",
      );
    }
    await registerArtifacts(reportPath, runDirectory);
  }
});
