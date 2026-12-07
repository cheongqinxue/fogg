import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { resolve } from "node:path";
import { launchFoggExtensionBrowser } from "../../lib/extension.js";

test("restore extension sign-in on a fresh tab", async () => {
  const runDirectory = process.env.UAT_RUN_DIR;
  if (!runDirectory) throw new Error("Start this scenario with ./uat/run.sh.");
  const extension = await launchFoggExtensionBrowser(resolve(runDirectory, "artifacts"), {
    recordTrace: false,
  });
  const record = (outcome: "pass" | "fail", remarks: string) => {
    execFileSync(process.execPath, [
      resolve("scripts/set-outcome.mjs"), runDirectory, "1", outcome, remarks,
    ]);
  };
  try {
    expect(extension.context.pages().every((page) => page.url() === "about:blank")).toBe(true);
    const page = await extension.context.newPage();
    await page.goto("https://www.gltjp.com/en/article/item/20174/", {
      waitUntil: "domcontentloaded",
    });
    await expect(page.locator("#fogg-mechanical-orb")).toBeVisible({ timeout: 20_000 });
    await extension.clickShadowElement(page, ".split-flap-board");
    await expect.poll(async () =>
      (await extension.readShadowElement(page, ".chat-content")).hidden,
    ).toBe(false);
    record("pass", "Opened authenticated chat in a fresh tab without entering credentials.");
  } catch (error) {
    record("fail", String(error));
    throw error;
  } finally {
    await extension.close();
  }
});
