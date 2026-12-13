import { execFileSync } from "node:child_process";
import { writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import { expect, test } from "@playwright/test";
import { startFixtureSite } from "../../lib/fixture-site.js";
import { launchFoggExtensionBrowser } from "../../lib/extension.js";

type SeedEvidence = {
  ideas: {
    idea_id: string;
    status: string;
    title: string;
    location_name: string | null;
    location_resolution: string | null;
    place_name: string | null;
    country_code: string | null;
    parent_region: string | null;
  }[];
};

function readEvidence(): SeedEvidence {
  return JSON.parse(execFileSync(
    resolve("../.venv/bin/python"),
    [resolve("scripts/extension/retrieval-evidence.py")],
    { encoding: "utf8" },
  )) as SeedEvidence;
}

test("recall the saved Japan idea from a casual chat", async () => {
  test.setTimeout(180_000);
  const runDirectory = process.env.UAT_RUN_DIR;
  if (!runDirectory) throw new Error("Start this scenario with ./uat/run.sh.");
  const artifacts = resolve(runDirectory, "artifacts");
  const fixtureSite = await startFixtureSite();
  const extension = await launchFoggExtensionBrowser(artifacts, { recordTrace: false });
  let step = 1;
  const record = (number: number, outcome: "pass" | "fail", remarks: string) => {
    execFileSync(process.execPath, [
      resolve("scripts/set-outcome.mjs"), runDirectory, String(number), outcome, remarks,
    ]);
  };
  try {
    const page = extension.context.pages()[0] ?? await extension.context.newPage();
    const response = await page.goto(`${fixtureSite.origin}/japan`, { waitUntil: "load" });
    expect(response?.ok()).toBe(true);
    await expect(page.getByRole("heading", { name: "A few notes about Japan" })).toBeVisible();
    await expect(page.locator("body")).not.toContainText(/zenk[oō]ji|善光寺/i);
    await page.screenshot({ path: resolve(artifacts, "japan-page.png") });
    record(step++, "pass", "The local Japan travel-notes page loaded and does not mention Zenkōji.");

    await expect(page.locator("#fogg-mechanical-orb")).toBeVisible({ timeout: 20_000 });
    await extension.clickShadowElement(page, ".split-flap-board");
    await expect.poll(async () =>
      (await extension.readShadowElement(page, ".chat-content")).hidden,
    ).toBe(false);
    record(step++, "pass", "Authenticated extension chat opened without requesting sign-in.");

    const priorAnswers = await extension.readShadowTexts(page, ".messages", ".ta-message.assistant");
    await extension.pointerClickShadowElement(page, "textarea");
    await page.keyboard.insertText("Hey, Japan is interesting.");
    await page.keyboard.press("Control+Enter");
    await expect.poll(async () => {
      const userMessages = await extension.readShadowTexts(page, ".messages", ".ta-message.user");
      return userMessages.at(-1);
    }, { timeout: 10_000 }).toBe("Hey, Japan is interesting.");

    let answer = "";
    let replyError = "";
    let displayedInternalOutput = false;
    await expect.poll(async () => {
      const messages = await extension.readShadowTexts(page, ".messages", ".ta-message.assistant");
      const newAnswers = messages.slice(priorAnswers.length);
      answer = newAnswers.at(-1) ?? "";
      if (!displayedInternalOutput && newAnswers.some((message) =>
        /\{\s*"(?:objectives?|explicit_requirements|research_requested|grade|decision|comment)"\s*:/.test(message),
      )) {
        displayedInternalOutput = true;
        await page.screenshot({ path: resolve(artifacts, "visible-internal-output.png") });
      }
      [replyError = ""] = await extension.readShadowTexts(page, ".chat-content form", ".status.error");
      const submit = await extension.readShadowElement(page, 'form button[type="submit"]');
      return !submit.disabled && Boolean(answer || replyError);
    }, { timeout: 120_000, intervals: [500] }).toBe(true);
    await writeFile(resolve(artifacts, "visible-reply.txt"), answer + "\n");
    const recalledTemple = /zenk(?:o|ō|ou)[ -]?ji|善光寺/i.test(answer) && /nagano|長野/i.test(answer);
    const replyFailure = [
      replyError,
      displayedInternalOutput ? "Chat displayed internal intent or tool evaluation JSON." : "",
      recalledTemple ? "" : "The visible reply did not mention Zenkōji in Nagano.",
    ].filter(Boolean).join(" ");
    if (!replyFailure) {
      await page.screenshot({ path: resolve(artifacts, "recalled-zenkoji.png") });
      record(step++, "pass", `The assistant recalled the saved Nagano temple idea: ${answer}`);
    } else {
      await page.screenshot({ path: resolve(artifacts, "recall-response.png") });
      record(step++, "fail", `${replyFailure} Visible reply: ${answer || "(empty)"}`);
    }

    const finalEvidence = readEvidence();
    expect(finalEvidence.ideas).toHaveLength(5);
    expect(finalEvidence.ideas.every((idea) => idea.status === "ready")).toBe(true);
    const temple = finalEvidence.ideas.find((idea) =>
      idea.place_name && /zenk[oō][ -]?ji|善光寺/i.test(idea.place_name),
    );
    expect(temple).toBeDefined();
    expect(temple?.country_code).toBe("JP");
    expect(temple?.parent_region).toMatch(/nagano|長野/i);
    expect(finalEvidence.ideas.filter((idea) => idea !== temple).every((idea) => !idea.place_name)).toBe(true);
    await writeFile(resolve(artifacts, "retrieval-seed.json"), JSON.stringify(finalEvidence, null, 2) + "\n");
    record(step++, "pass", "The isolated database still contains five ready ideas and one linked Zenkōji place.");
    if (replyFailure) throw new Error(replyFailure);
  } catch (error) {
    if (step <= 4) {
      record(step, "fail", String(error));
      await extension.context.pages()[0]?.screenshot({
        path: resolve(artifacts, `step-${step}-failure.png`),
      }).catch(() => undefined);
    }
    for (let next = step + 1; next <= 4; next++) {
      record(next, "fail", `Blocked by step ${step}.`);
    }
    throw error;
  } finally {
    await extension.close();
    await fixtureSite.close();
  }
});
